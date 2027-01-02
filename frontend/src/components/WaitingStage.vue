<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { FORMATION_SLOTS, type ProgressPayload } from '../contracts/webAgentV1';
import { collapseSteps, collectSubject, latestStep, parseCollectRatio } from '../utils/progress';
import ActivitySpinner from './ActivitySpinner.vue';

const props = withDefaults(
  defineProps<{
    started: boolean;
    steps: readonly ProgressPayload[];
    running: boolean;
    startedAt?: number | null;
    now?: () => number;
    formation?: string;
  }>(),
  {
    startedAt: null,
    now: () => Date.now(),
    formation: '4-2-3-1',
  },
);

const SPOTS: Readonly<Record<string, readonly [number, number]>> = {
  GK: [50, 88],
  RCB: [63, 73],
  LCB: [37, 73],
  RB: [87, 70],
  LB: [13, 70],
  CDM: [50, 57],
  RDM: [63, 55],
  LDM: [37, 55],
  RCM: [64, 44],
  LCM: [36, 44],
  RM: [84, 42],
  LM: [16, 42],
  CAM: [50, 31],
  RAM: [75, 29],
  LAM: [25, 29],
  RW: [78, 17],
  LW: [22, 17],
  ST: [50, 11],
  RS: [61, 12],
  LS: [39, 12],
};

const collapsed = computed(() => collapseSteps(props.steps));
const active = computed(() => latestStep(collapsed.value));
const isCollecting = computed(() => active.value?.stage === 'collect');
const isRendering = computed(() => active.value?.stage === 'render');
const collectRatio = computed(() => (isCollecting.value ? parseCollectRatio(active.value) : null));
const isDetail = computed(() => collectSubject(active.value) === '선수 정보');
const collected = computed(() => props.steps.some((step) => step.stage === 'collect'));

const RING_RADIUS = 34;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;
const ringOffset = computed(() => {
  const ratio = collectRatio.value;
  if (!ratio) return RING_CIRCUMFERENCE;
  return RING_CIRCUMFERENCE * (1 - ratio.percent / 100);
});

const slots = computed(() => FORMATION_SLOTS[props.formation] ?? FORMATION_SLOTS['4-2-3-1'] ?? []);

function spotStyle(slot: string, index: number) {
  const [x, y] = SPOTS[slot] ?? [50, 50];
  return {
    left: `${x}%`,
    top: `${y}%`,
    animationDelay: `${index * 110}ms`,
  };
}

const headline = computed(() => {
  if (isCollecting.value) {
    return isDetail.value ? '뽑힌 선수의 정보를 확인하고 있습니다' : '최신 카드 시세를 확인하고 있습니다';
  }
  if (isRendering.value) return '최종 결과와 유효 기한을 확인하고 있습니다';
  if (!props.started) return '서버 응답을 기다리고 있습니다';
  return '최적의 11명 스쿼드를 탐색하고 있습니다';
});

const badgeText = computed(() => {
  if (isCollecting.value) {
    const label = `실시간 ${collectSubject(active.value)} 확인 중`;
    return collectRatio.value ? `${label} · ${collectRatio.value.done} / ${collectRatio.value.expected}` : label;
  }
  if (isRendering.value) return '독립 검증 · 기한 확인 중';
  if (!props.started) return '요청 전달 중';
  return 'CP-SAT 조합 최적화 실행 중';
});

const description = computed(() => {
  if (isCollecting.value) {
    if (isDetail.value) {
      return '점수 계산에 필요한 선수의 신체·특성 정보를 새로 확인합니다. 확인이 끝나면 다시 계산합니다.';
    }
    return 'DB에 없거나 유효 기한이 지난 카드의 가격만 새로 확인합니다. 확인이 끝나면 자동으로 최적 스쿼드 탐색으로 이어집니다.';
  }
  if (isRendering.value) {
    return '검증된 11명 조합과 자료 유효 기한을 마지막으로 대조하고 있습니다. 확인이 끝나면 결과를 한 번에 표시합니다.';
  }
  return '결과는 서버 검증이 끝난 뒤 한 번에 표시됩니다. OR-Tools CP-SAT 조합 최적화와 독립 검증기 재확인을 수행하고 있습니다.';
});

const footnote = computed(() => {
  if (isDetail.value) {
    return '확인과 계산을 여러 번 반복해 몇 분이 걸릴 수 있습니다. 화면을 닫아도 서버에서 진행 중인 수집·계산이 취소된다고 보장하지 않습니다.';
  }
  if (isCollecting.value) {
    return '가격 확인에는 몇 분이 걸릴 수 있습니다. 화면을 닫아도 서버에서 진행 중인 수집·계산이 취소된다고 보장하지 않습니다.';
  }
  if (collected.value) {
    return '탐색은 한 번에 최대 90초가 걸릴 수 있습니다. 선수 정보를 더 확인하면 계산을 다시 합니다.';
  }
  return '탐색은 최대 90초(전체 요청 제한 150초)가 걸릴 수 있습니다. 가격을 새로 확인해야 하면 그 시간이 더해집니다.';
});

const elapsedSeconds = ref(0);
let timerId: ReturnType<typeof setInterval> | null = null;

function updateElapsed(): void {
  if (props.startedAt == null) {
    elapsedSeconds.value = 0;
    return;
  }
  elapsedSeconds.value = Math.max(0, Math.floor((props.now() - props.startedAt) / 1000));
}

function stopTimer(): void {
  if (timerId !== null) {
    clearInterval(timerId);
    timerId = null;
  }
}

watch(
  [() => props.running, () => props.startedAt],
  ([isRunning]) => {
    stopTimer();
    updateElapsed();
    if (isRunning) {
      timerId = setInterval(updateElapsed, 1000);
    }
  },
  { immediate: true },
);

onUnmounted(stopTimer);

function formatElapsed(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}
</script>

<template>
  <section
    class="waiting-stage"
    :data-stage-mode="isCollecting ? 'collect' : isRendering ? 'render' : 'solve'"
    data-testid="pending"
    aria-live="polite"
    aria-label="작업 진행 중"
  >
    <!-- 배경 전술 보드 와이어프레임 (검증 전 선수/수치를 표시하지 않는 빈 위치 지정자) -->
    <svg class="pitch-lines" viewBox="0 0 800 640" preserveAspectRatio="none" aria-hidden="true">
      <rect x="44" y="24" width="712" height="592" rx="8" fill="none" stroke="currentColor" stroke-width="1.5" />
      <line x1="44" y1="320" x2="756" y2="320" stroke="currentColor" stroke-width="1.5" />
      <circle cx="400" cy="320" r="76" fill="none" stroke="currentColor" stroke-width="1.5" />
      <circle cx="400" cy="320" r="4" fill="currentColor" />
      <rect x="235" y="24" width="330" height="104" fill="none" stroke="currentColor" stroke-width="1.5" />
      <rect x="325" y="24" width="150" height="44" fill="none" stroke="currentColor" stroke-width="1.5" />
      <rect x="235" y="512" width="330" height="104" fill="none" stroke="currentColor" stroke-width="1.5" />
      <rect x="325" y="572" width="150" height="44" fill="none" stroke="currentColor" stroke-width="1.5" />
    </svg>

    <div
      v-for="(slot, idx) in slots"
      :key="slot"
      class="skeleton-slot"
      :style="spotStyle(slot, idx)"
      aria-hidden="true"
    >
      <span class="skeleton-label mono">{{ slot }}</span>
    </div>

    <!-- 플로팅 Apple Liquid Glass 진행 시트 -->
    <div class="glass-sheet">
      <!-- 확정 진행 원형 링 (실측 가격 확인 비율이 있을 때만) -->
      <div v-if="collectRatio !== null" class="progress-ring" aria-hidden="true" data-testid="waiting-ring">
        <svg viewBox="0 0 84 84" width="84" height="84" class="ring-svg">
          <circle cx="42" cy="42" :r="RING_RADIUS" fill="none" stroke="var(--seg-bg)" stroke-width="6" />
          <circle
            cx="42"
            cy="42"
            :r="RING_RADIUS"
            fill="none"
            stroke="var(--status-crawl)"
            stroke-width="6"
            stroke-linecap="round"
            :stroke-dasharray="RING_CIRCUMFERENCE"
            :stroke-dashoffset="ringOffset"
            class="ring-fill"
          />
        </svg>
        <span class="ring-pct mono">{{ collectRatio.percent }}%</span>
      </div>

      <!-- 미확정 활동 표시기 (탐색 / 검증 / 비율 미상 대기) -->
      <div v-else class="spinner-badge" :class="{ crawl: isCollecting }">
        <ActivitySpinner :size="34" />
      </div>

      <div class="sheet-copy">
        <div class="status-pill" :class="{ crawl: isCollecting }">
          <span class="live-pulse-dot" aria-hidden="true" />
          <span>{{ badgeText }}</span>
        </div>
        <h2 class="pending-lead">{{ headline }}</h2>
        <p class="pending-sub">{{ description }}</p>
      </div>

      <div class="sheet-detail">
        <div class="detail-row">
          <span class="detail-msg">{{ active?.message ?? '서버 응답을 기다리고 있습니다.' }}</span>
          <span class="detail-clock mono">{{ formatElapsed(elapsedSeconds) }}</span>
        </div>
        <div class="apple-progress-track" aria-hidden="true">
          <div
            v-if="collectRatio !== null"
            class="apple-progress-determinate"
            :style="{ width: `${collectRatio.percent}%` }"
          />
          <div v-else class="apple-progress-indeterminate" />
        </div>
        <p class="detail-footnote">{{ footnote }}</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.waiting-stage {
  position: relative;
  width: 100%;
  min-height: 30rem;
  border-radius: var(--radius-xl);
  overflow: hidden;
  background: radial-gradient(ellipse at 50% 38%, var(--bg-pitch-center) 0%, var(--bg-pitch) 62%, var(--bg-pitch-edge) 100%);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
  display: grid;
  place-items: center;
  padding: clamp(1.25rem, 3vw, 2.5rem);
}

.pitch-lines {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  color: var(--pitch-line);
  pointer-events: none;
}

.skeleton-slot {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 72px;
  height: 66px;
  border-radius: var(--radius-md);
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.18);
  display: grid;
  place-items: center;
  pointer-events: none;
  animation: slot-breathe 2.2s ease-in-out infinite;
}

.skeleton-label {
  font-size: 0.6875rem;
  font-weight: 700;
  color: rgba(255, 255, 255, 0.55);
}

@keyframes slot-breathe {
  0%, 100% { opacity: 0.34; }
  50% { opacity: 0.68; }
}

.glass-sheet {
  position: relative;
  z-index: 1;
  width: min(32rem, 100%);
  padding: clamp(1.5rem, 3vw, 2rem);
  border-radius: var(--radius-xl);
  background: var(--bg-glass-strong);
  backdrop-filter: saturate(180%) blur(24px);
  -webkit-backdrop-filter: saturate(180%) blur(24px);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-glass);
  display: grid;
  gap: 1.25rem;
  text-align: center;
}

.progress-ring {
  position: relative;
  width: 84px;
  height: 84px;
  margin: 0 auto;
  display: grid;
  place-items: center;
}

.ring-svg {
  transform: rotate(-90deg);
}

.ring-fill {
  transition: stroke-dashoffset 320ms cubic-bezier(0.22, 1, 0.36, 1);
}

.ring-pct {
  position: absolute;
  font-size: 1rem;
  font-weight: 700;
  color: var(--ink-primary);
}

.spinner-badge {
  width: 72px;
  height: 72px;
  margin: 0 auto;
  border-radius: 20px;
  background: var(--accent-emerald-dim);
  color: var(--accent-emerald);
  display: grid;
  place-items: center;
}

.spinner-badge.crawl {
  background: var(--status-crawl-bg);
  color: var(--status-crawl);
}

.sheet-copy {
  display: grid;
  justify-items: center;
  gap: 0.5rem;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.4375rem;
  padding: 0.25rem 0.75rem;
  border-radius: var(--radius-pill);
  background: var(--accent-emerald-dim);
  color: var(--accent-emerald);
  font-size: 0.75rem;
  font-weight: 700;
}

.status-pill.crawl {
  background: var(--status-crawl-bg);
  color: var(--status-crawl);
}

.pending-lead {
  font-size: 1.25rem;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink-primary);
}

.pending-sub {
  font-size: 0.875rem;
  color: var(--ink-secondary);
  line-height: 1.55;
  max-width: 44ch;
}

.sheet-detail {
  padding: 0.875rem 1rem;
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  text-align: left;
  display: grid;
  gap: 0.5rem;
}

.detail-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  font-size: 0.75rem;
}

.detail-msg {
  font-weight: 600;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.detail-clock {
  font-weight: 700;
  color: var(--ink-secondary);
  flex-shrink: 0;
}

.detail-footnote {
  font-size: 0.75rem;
  color: var(--ink-muted);
  line-height: 1.45;
}

@media (max-width: 38rem) {
  .waiting-stage {
    min-height: 24rem;
  }
  .skeleton-slot {
    width: 52px;
    height: 46px;
  }
}
</style>
