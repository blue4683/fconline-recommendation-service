<script setup lang="ts">
import { computed } from 'vue';
import type { ProgressPayload } from '../contracts/webAgentV1';
import type { SquadV2 } from '../contracts/webAgentV2';
import type { AnyFinalResult, Outcome } from '../services/agentSession';
import type { Phase } from '../services/useRecommendation';
import { diagnosisText } from '../utils/diagnosis';
import { bigIntRatioPercent, formatTime, groupDigits, koreanUnits } from '../utils/format';
import { collectSubject, latestStep, parseCollectRatio } from '../utils/progress';
import ActivitySpinner from './ActivitySpinner.vue';

const props = withDefaults(
  defineProps<{
    phase: Phase;
    outcome: Outcome | null;
    expired: boolean;
    observedAt: string | null;
    steps?: readonly ProgressPayload[];
  }>(),
  {
    steps: () => [],
  },
);

type StripTone = 'idle' | 'running' | 'collecting' | 'verified' | 'info' | 'warn' | 'alert';

const final = computed<AnyFinalResult | null>(() => (props.outcome?.kind === 'final' ? props.outcome.result : null));
const isV2 = computed(() => final.value !== null && 'objective' in final.value);

const activeStep = computed(() => (props.phase === 'running' ? latestStep(props.steps) : null));
const collectRatio = computed(() => (activeStep.value?.stage === 'collect' ? parseCollectRatio(activeStep.value) : null));

const view = computed<{
  tone: StripTone;
  badge: string;
  alertReason: string | null;
  runningCopy?: string;
}>(() => {
  if (props.phase === 'running') {
    if (activeStep.value?.stage === 'collect') {
      const ratioText = collectRatio.value ? ` (${collectRatio.value.done}/${collectRatio.value.expected} · ${collectRatio.value.percent}%)` : '';
      return {
        tone: 'collecting',
        badge: collectSubject(activeStep.value) === '가격' ? 'COLLECTING · LIVE PRICE SYNC' : 'COLLECTING · LIVE PLAYER SYNC',
        alertReason: null,
        runningCopy: `${activeStep.value.message}${ratioText}`,
      };
    }
    return {
      tone: 'running',
      badge: 'SOLVING · CP-SAT STREAM',
      alertReason: null,
      runningCopy: activeStep.value?.message ?? '최적 스쿼드 조합을 탐색하고 독립 검증기로 재확인합니다',
    };
  }
  const o = props.outcome;
  if (!o) {
    return { tone: 'idle', badge: 'STANDBY · CP-SAT VERIFIER', alertReason: null };
  }
  if (o.kind === 'final') {
    if (props.expired) {
      return {
        tone: 'alert',
        badge: 'EXPIRED · TTL OVER',
        alertReason: '유효 기한이 경과하여 추천 결과를 회수했습니다. 최신 상태로 새 요청을 보내 주세요.',
      };
    }
    switch (o.result.status) {
      case 'optimal':
        return { tone: 'verified', badge: 'VERIFIED · CP-SAT OPTIMAL', alertReason: null };
      case 'feasible':
        return { tone: 'info', badge: 'VERIFIED · FEASIBLE (UNPROVEN)', alertReason: null };
      case 'infeasible': {
        const c = o.result.conditions;
        if (c && 'diagnosis' in o.result && o.result.diagnosis) {
          return { tone: 'alert', badge: 'INFEASIBLE · NO SOLUTION', alertReason: diagnosisText(o.result.diagnosis, c) };
        }
        const reason = c
          ? `예산 ${koreanUnits(c.price_cap)} · 급여 ${groupDigits(c.salary_cap)} 이하 · ${c.team_color} ${c.formation} 조건을 만족하는 11인 조합이 현재 자료에 없습니다.`
          : '주어진 예산·급여 상한 조건을 만족하는 11인 조합이 현재 자료에 없습니다.';
        return { tone: 'alert', badge: 'INFEASIBLE · NO SOLUTION', alertReason: reason };
      }
      case 'data_expired':
        return {
          tone: 'alert',
          badge: 'BLOCKED · DATA EXPIRED',
          alertReason: '기준 자료의 유효기간(24h)이 만료되어 추천을 중단했습니다.',
        };
      case 'needs_clarification':
        return {
          tone: 'warn',
          badge: 'INPUT REQUIRED · CLARIFY',
          alertReason: '누락되었거나 지원 범위를 벗어난 조건이 있어 확인이 필요합니다.',
        };
      case 'unknown':
        return {
          tone: 'warn',
          badge: 'TIMEOUT · UNKNOWN',
          alertReason: '제한 시간 내 최적해 유무를 확정하지 못했습니다.',
        };
      case 'internal_error':
      case 'llm_unavailable':
        return {
          tone: 'alert',
          badge: `ERROR · ${o.result.status.toUpperCase()}`,
          alertReason: '요청 처리 중 서버 오류가 발생했습니다.',
        };
    }
  }
  if (o.kind === 'transport_error' && o.status === 409 && o.code === 'objective_unavailable') {
    return {
      tone: 'alert',
      badge: 'HTTP 409 · OBJECTIVE UNAVAILABLE',
      alertReason: '선택한 추천 방식을 현재 서버에서 사용할 수 없습니다.',
    };
  }
  if (o.kind === 'aborted') {
    return { tone: 'warn', badge: 'ABORTED', alertReason: '요청 읽기를 중단했습니다.' };
  }
  return {
    tone: 'alert',
    badge: o.kind === 'server_error' ? `ERROR · ${o.code.toUpperCase()}` : 'ALERT · REQUEST FAILED',
    alertReason: o.kind === 'server_error' ? o.message : o.detail,
  };
});

const squad = computed(() => (final.value && !props.expired ? final.value.squad : null));
const conditions = computed(() => final.value?.conditions ?? null);

const squadV2 = computed(() => (squad.value && 'outfield_ovr' in squad.value ? (squad.value as SquadV2) : null));
/** 팀컬러 적용 OVR로 고른 결과는 그 합계를 먼저 보인다. */
const teamTotal = computed(() => {
  const result = final.value;
  if (!result || !('objective' in result) || result.objective.ovr_basis !== 'team_color') return null;
  return squadV2.value?.team_color?.total_ovr ?? null;
});
const purchase = computed(() => squadV2.value?.purchase_price ?? null);

const salaryPercent = computed(() => {
  if (!squad.value || !conditions.value) return 0;
  return bigIntRatioPercent(squad.value.total_salary, conditions.value.salary_cap);
});

const timeStampText = computed(() => {
  if (props.observedAt) return `시세 관측: ${formatTime(props.observedAt)}`;
  if (final.value?.snapshot?.t0) return `요청 기준: ${formatTime(final.value.snapshot.t0)}`;
  return '급여 상한 315 · 24h TTL';
});
</script>

<template>
  <div class="status-strip" :data-tone="view.tone" data-testid="status-strip" role="region" aria-label="스쿼드 검증 요약 바">
    <div v-if="squad && conditions" class="kpi-bar">
      <div class="kpi-cell">
        <span class="cell-head">
          <span class="dot" aria-hidden="true" />
          <span class="badge-mono mono">{{ view.badge }}</span>
        </span>
        <strong class="cell-main">{{ conditions.team_color }} · {{ conditions.formation }}</strong>
        <span class="cell-sub mono">{{ conditions.allowed_reinforcements.map((l) => `${l}강`).join(', ') }}</span>
      </div>

      <div class="kpi-cell">
        <span class="data-label">급여</span>
        <strong class="cell-main display-num">
          <span class="val-accent">{{ groupDigits(squad.total_salary) }}</span><span class="val-dim"> / {{ groupDigits(conditions.salary_cap) }}</span>
        </strong>
        <span class="meter-row">
          <span class="meter-track" aria-hidden="true">
            <span class="meter-fill" :style="{ width: `${salaryPercent}%` }" />
          </span>
          <span class="cell-sub mono">{{ salaryPercent }}%</span>
        </span>
      </div>

      <div class="kpi-cell">
        <span class="data-label">{{ teamTotal === null ? 'OVR 합계' : '팀컬러 적용 OVR 합계' }}</span>
        <strong class="cell-main display-num" data-testid="summary-ovr">{{ teamTotal ?? squad.total_ovr }}</strong>
        <span v-if="teamTotal !== null" class="cell-sub mono">기본 {{ squad.total_ovr }}</span>
        <span v-if="isV2 && final?.squad && 'outfield_ovr' in final.squad" class="cell-sub mono">
          필드 · GK <span data-testid="summary-ovr-split">{{ final.squad.outfield_ovr }} · {{ final.squad.gk_ovr }}</span>
        </span>
      </div>

      <div class="kpi-cell">
        <span class="data-label">{{ purchase === null ? '스쿼드 가치 (BP)' : '구매 비용 (BP)' }}</span>
        <strong class="cell-main display-num" data-testid="summary-price">
          {{ koreanUnits(purchase ?? squad.total_price) }} BP
        </strong>
        <span v-if="purchase !== null" class="cell-sub mono" data-testid="summary-value">
          스쿼드 가치 {{ koreanUnits(squad.total_price) }} BP
        </span>
        <span class="cell-sub mono">{{ groupDigits(purchase ?? squad.total_price) }} · {{ timeStampText }}</span>
      </div>
    </div>

    <div v-else class="single-strip">
      <div class="strip-left">
        <ActivitySpinner v-if="phase === 'running'" :size="15" class="strip-spinner" />
        <span v-else class="dot" aria-hidden="true" />
        <span class="badge-mono mono">{{ view.badge }}</span>
      </div>
      <p v-if="view.alertReason" class="alert-reason">{{ view.alertReason }}</p>
      <span v-else-if="view.runningCopy" class="running-copy">{{ view.runningCopy }}</span>
      <span v-else class="standby-copy">OR-Tools CP-SAT 조합 최적화 및 독립 검증기</span>
      <span class="strip-right mono">{{ timeStampText }}</span>
    </div>
  </div>
</template>

<style scoped>
.status-strip {
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.status-strip[data-tone='verified'] {
  border-color: var(--accent-emerald-ring);
}

.status-strip[data-tone='running'] {
  border-color: var(--accent-emerald-ring);
  background: var(--accent-emerald-dim);
}

.status-strip[data-tone='collecting'] {
  border-color: var(--status-crawl-ring);
  background: var(--status-crawl-bg);
}

.status-strip[data-tone='alert'] {
  border-color: var(--status-alert-border);
  background: var(--status-alert-bg);
}

.status-strip[data-tone='warn'] {
  border-color: rgba(255, 149, 0, 0.35);
  background: var(--status-warn-bg);
}

.kpi-bar {
  display: grid;
  grid-template-columns: 1.25fr 0.9fr 0.85fr 1.4fr;
}

.kpi-cell {
  padding: 0.9375rem 1.25rem;
  border-left: 1px solid var(--border-subtle);
  display: grid;
  gap: 0.25rem;
  align-content: start;
  min-width: 0;
}

.kpi-cell:first-child {
  border-left: 0;
}

.cell-head {
  display: inline-flex;
  align-items: center;
  gap: 0.4375rem;
}

.cell-main {
  font-size: clamp(1.25rem, 2vw, 1.5rem);
  font-weight: 700;
  line-height: 1.2;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.val-accent {
  color: var(--accent-emerald);
}

.val-dim {
  font-size: 0.9375rem;
  font-weight: 500;
  color: var(--ink-muted);
}

.cell-sub {
  font-size: 0.75rem;
  color: var(--ink-muted);
  overflow-wrap: anywhere;
}

.meter-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.meter-track {
  flex: 1 1 auto;
  height: 5px;
  background: var(--seg-bg);
  border-radius: var(--radius-pill);
  overflow: hidden;
}

.meter-fill {
  display: block;
  height: 100%;
  border-radius: var(--radius-pill);
  background: var(--accent-emerald-bright);
  transition: width 240ms ease;
}

.single-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 1rem;
  padding: 0.75rem 1.125rem;
  font-size: 0.8125rem;
}

.strip-left {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  flex-shrink: 0;
}

.strip-spinner {
  color: var(--accent-emerald);
}

.status-strip[data-tone='collecting'] .strip-spinner {
  color: var(--status-crawl);
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-pill);
  background: var(--ink-muted);
}

.status-strip[data-tone='verified'] .dot,
.status-strip[data-tone='idle'] .dot {
  background: var(--accent-emerald-bright);
}

.status-strip[data-tone='running'] .dot {
  background: var(--accent-emerald-bright);
}

.status-strip[data-tone='collecting'] .dot,
.status-strip[data-tone='info'] .dot {
  background: var(--status-crawl);
}

.status-strip[data-tone='warn'] .dot {
  background: var(--status-warn-bright);
}

.status-strip[data-tone='alert'] .dot {
  background: var(--status-alert-bright);
}

.badge-mono {
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  color: var(--ink-primary);
}

.status-strip[data-tone='verified'] .badge-mono,
.status-strip[data-tone='running'] .badge-mono {
  color: var(--status-verified);
}

.status-strip[data-tone='collecting'] .badge-mono {
  color: var(--status-crawl);
}

.status-strip[data-tone='alert'] .badge-mono {
  color: var(--status-alert);
}

.status-strip[data-tone='warn'] .badge-mono {
  color: var(--status-warn);
}

.alert-reason {
  color: var(--status-alert);
  font-weight: 500;
  flex: 1 1 auto;
  overflow-wrap: anywhere;
}

.status-strip[data-tone='warn'] .alert-reason {
  color: var(--status-warn);
}

.running-copy {
  color: var(--ink-primary);
  font-weight: 500;
  flex: 1 1 auto;
}

.standby-copy {
  color: var(--ink-muted);
  flex: 1 1 auto;
}

.strip-right {
  font-size: 0.75rem;
  color: var(--ink-muted);
  flex-shrink: 0;
}

@media (max-width: 56rem) {
  .kpi-bar {
    grid-template-columns: repeat(2, 1fr);
  }
  .kpi-cell {
    border-top: 1px solid var(--border-subtle);
  }
  .kpi-cell:nth-child(1),
  .kpi-cell:nth-child(2) {
    border-top: 0;
  }
  .kpi-cell:nth-child(odd) {
    border-left: 0;
  }
}

@media (max-width: 34rem) {
  .kpi-bar {
    grid-template-columns: 1fr;
  }
  .kpi-cell {
    border-left: 0;
    border-top: 1px solid var(--border-subtle);
  }
  .kpi-cell:first-child {
    border-top: 0;
  }
}
</style>
