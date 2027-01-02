<script setup lang="ts">
/** 예산 10% 확장 버튼과 기본 추천 대비 비교. 값은 파서가 검사한 것을 그대로 쓴다. */
import { computed } from 'vue';
import { paidPrice, type FinalResultV2 } from '../contracts/webAgentV2';
import type { Outcome } from '../services/agentSession';
import { groupDigits, koreanUnits } from '../utils/format';
import { compareStretch } from '../utils/stretch';
import ActivitySpinner from './ActivitySpinner.vue';

const props = defineProps<{
  base: FinalResultV2;
  /** 확장 요청의 결과. 누르기 전에는 없다. */
  outcome: Outcome | null;
  running: boolean;
  expired: boolean;
}>();

const emit = defineEmits<{ ask: [] }>();

const result = computed(() => (props.outcome?.kind === 'final' ? (props.outcome.result as FinalResultV2) : null));

/** 결과를 받지 못한 이유. 사용자가 다시 누를 수 있고 자동으로 다시 보내지 않는다. */
const failure = computed(() => {
  const o = props.outcome;
  if (o === null || o.kind === 'final') return null;
  if (o.kind === 'server_error') return o.message;
  if (o.kind === 'aborted') return '요청 읽기를 멈췄습니다.';
  return o.detail;
});

const comparison = computed(() => (result.value && !props.expired ? compareStretch(props.base, result.value) : null));

const view = computed(() => {
  const found = comparison.value;
  if (found === null || found.kind === 'incomparable' || found.kind === 'no_squad') return null;
  const { squad, confirmed, total } = found;
  const label = result.value!.objective.ovr_basis ? '팀컬러 적용 OVR 합' : 'OVR 합';
  const over = squad.over_budget;
  const delta = found.kind === 'compared' ? found.delta : null;
  const changed = found.kind === 'compared' ? found.changed : new Set<string>();

  let headline: string | null = null;
  if (delta !== null && delta > 0) {
    headline = over
      ? `예산보다 ${koreanUnits(over.amount)} BP(+${over.percent}%) 더 쓰면 ${label} +${delta}`
      : `예산 안에서 ${label} +${delta} 조합이 있습니다.`;
  } else if (delta === 0 && confirmed) {
    headline = `예산을 10% 넘겨도 ${label}은 ${total} 그대로입니다.`;
  } else if (found.kind === 'fresh') {
    headline = over
      ? `예산보다 ${koreanUnits(over.amount)} BP(+${over.percent}%) 더 쓰면 스쿼드를 구성할 수 있습니다.`
      : '스쿼드를 구성했습니다.';
  } else {
    headline = `확인한 조합의 ${label}은 ${total}입니다.`;
  }

  // 확인한 "그대로"는 한 줄이면 된다. 최저 비용을 못 구했던 경우에만 확장 쪽 조합을 보인다.
  const showSquad = !(delta === 0 && confirmed) || props.base.tie?.status === 'unchecked';
  const paid = paidPrice(squad).toString();
  return {
    headline,
    confirmed,
    badge: showSquad && over ? `예산 +${over.percent}%` : null,
    changedCount: delta !== null && delta > 0 ? changed.size : null,
    squad: showSquad ? squad : null,
    changed,
    teamBasis: Boolean(result.value!.objective.ovr_basis),
    paid,
    purchase: squad.purchase_price !== undefined,
  };
});
</script>

<template>
  <section class="stretch" :class="{ busy: running }" data-testid="stretch" aria-label="예산 10% 확장">
    <div v-if="running" class="stretch-running-wrap">
      <p class="running-row" role="status" data-testid="stretch-running">
        <ActivitySpinner :size="15" class="stretch-spinner" />
        <span>예산의 110%까지 다시 찾고 있습니다.</span>
      </p>
      <div class="apple-progress-track" aria-hidden="true">
        <div class="apple-progress-indeterminate" />
      </div>
    </div>
    <template v-else-if="result === null">
      <p v-if="failure" class="warn" data-testid="stretch-failure">확장 결과를 받지 못했습니다. {{ failure }}</p>
      <button type="button" data-testid="stretch-ask" @click="emit('ask')">예산 10%까지 넘겨 보기</button>
    </template>
    <p v-else-if="expired" class="warn" data-testid="stretch-expired">확장 결과의 기한이 지났습니다. 다시 추천해 주세요.</p>
    <p v-else-if="comparison?.kind === 'incomparable'" class="warn" data-testid="stretch-incomparable">
      기본 결과와 자료나 OVR 기준이 달라 비교하지 않습니다. 다시 추천해 주세요.
    </p>
    <div v-else-if="comparison?.kind === 'no_squad'" data-testid="stretch-none">
      <p>확장 범위에서도 스쿼드를 받지 못했습니다.</p>
      <p v-if="result.answer">{{ result.answer }}</p>
    </div>
    <template v-else-if="view">
      <p class="headline" data-testid="stretch-headline">
        {{ view.headline }}
        <span v-if="view.badge" class="badge" data-testid="stretch-badge">{{ view.badge }}</span>
      </p>
      <p v-if="!view.confirmed" class="warn" data-testid="stretch-unconfirmed">확장 계산의 최적성은 확인하지 못했습니다.</p>
      <p v-if="view.changedCount !== null" data-testid="stretch-changed">바뀌는 선수 {{ view.changedCount }}명</p>
      <template v-if="view.squad">
        <h3 class="squad-title">확장 스쿼드</h3>
        <p class="mono" :title="`${groupDigits(view.paid)} BP`" data-testid="stretch-cost">
          {{ view.purchase ? '구매 비용' : '비용' }} {{ koreanUnits(view.paid) }} BP · 급여 {{ groupDigits(view.squad.total_salary) }}
        </p>
        <ul class="players" aria-label="확장 스쿼드">
          <li v-for="row in view.squad.rows" :key="row.slot" data-testid="stretch-row" :data-changed="view.changed.has(row.slot)">
            <span class="slot">{{ row.slot }}</span>
            <span class="who">
              <strong>{{ row.name }} +{{ row.reinforce_level }}</strong>
              <span v-if="view.changed.has(row.slot)" class="tag">바뀜</span>
              <span v-if="row.owned" class="tag">보유</span>
            </span>
            <span class="meta mono" :title="`${groupDigits(row.price)} BP`">
              {{ koreanUnits(row.price) }} BP · OVR {{ view.teamBasis ? row.team_color_ovr : row.raw_ovr }}
            </span>
          </li>
        </ul>
      </template>
    </template>
  </section>
</template>

<style scoped>
.stretch {
  display: grid;
  gap: 0.5rem;
  padding: 0.875rem 1.125rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  font-size: 0.8125rem;
  color: var(--ink-primary);
}

.stretch.busy {
  border-color: var(--accent-emerald-ring);
  background: var(--accent-emerald-dim);
}

.stretch-running-wrap {
  display: grid;
  gap: 0.5rem;
}

.running-row {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  font-weight: 600;
}

.stretch-spinner {
  color: var(--accent-emerald);
}

.stretch p {
  margin: 0;
}

.stretch button {
  justify-self: start;
  min-height: 2.375rem;
  padding: 0 1.125rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  background: var(--bg-elevated);
  color: var(--ink-primary);
  font-weight: 600;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.stretch button:hover {
  background: var(--bg-hover);
  border-color: var(--border-strong);
}

.headline {
  font-weight: 700;
}

.squad-title {
  margin: 0.25rem 0 0;
  font-size: 0.8125rem;
  font-weight: 700;
}

.warn {
  color: var(--status-warn);
}

.badge,
.tag {
  display: inline-block;
  margin-left: 0.375rem;
  padding: 0.0625rem 0.4375rem;
  border-radius: var(--radius-pill);
  background: var(--status-warn-bg);
  color: var(--status-warn);
  font-size: 0.75rem;
  font-weight: 700;
}

.players {
  margin: 0;
  padding: 0;
  list-style: none;
}

.players li {
  display: grid;
  grid-template-columns: 3rem minmax(0, 1fr) auto;
  gap: 0.5rem;
  padding: 0.375rem 0;
  border-top: 1px solid var(--border-subtle);
  overflow-wrap: anywhere;
}

.slot {
  color: var(--ink-muted);
  font-weight: 700;
}

.meta {
  text-align: right;
}

/* 좁은 화면에서는 가격과 OVR을 이름 아래로 내린다. */
@media (max-width: 34rem) {
  .players li {
    grid-template-columns: 3rem minmax(0, 1fr);
    row-gap: 0.125rem;
  }

  .players li > .meta {
    grid-column: 2;
    text-align: left;
  }
}
</style>
