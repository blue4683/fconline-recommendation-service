<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import type { ProgressPayload } from '../contracts/webAgentV1';
import { collapseSteps, latestStep, parseCollectRatio } from '../utils/progress';
import ActivitySpinner from './ActivitySpinner.vue';

const props = withDefaults(
  defineProps<{
    started: boolean;
    steps: ProgressPayload[];
    running: boolean;
    startedAt?: number | null;
    now?: () => number;
  }>(),
  {
    startedAt: null,
    now: () => Date.now(),
  },
);

const STAGE_LABELS: Record<string, string> = { agent: '조건·구성', collect: '가격 확인', render: '결과 확인' };

/** 같은 단계가 이어서 오면(가격 확인 중 12/28) 마지막 것만 보인다. */
const shown = computed(() => collapseSteps(props.steps));
const collecting = computed(() => props.steps.some((step) => step.stage === 'collect'));
const currentStep = computed(() => latestStep(shown.value));
const isCollectingNow = computed(() => props.running && currentStep.value?.stage === 'collect');
const collectRatio = computed(() => (isCollectingNow.value ? parseCollectRatio(currentStep.value) : null));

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
    class="progress"
    :data-state="running ? (isCollectingNow ? 'collecting' : 'running') : 'done'"
    aria-label="진행 단계"
  >
    <div class="progress-head">
      <div class="head-left">
        <ActivitySpinner v-if="running" :size="14" class="head-spinner" />
        <span v-else class="done-badge" aria-hidden="true">✓</span>
        <span class="title">실행 로그</span>
        <span v-if="running" class="live-pulse-dot head-dot" aria-hidden="true" />
      </div>

      <span v-if="running" class="timer mono" data-testid="search-timer">
        경과 {{ formatElapsed(elapsedSeconds) }} / {{ collecting ? '가격 확인에 몇 분이 걸릴 수 있습니다' : '탐색 최대 90초' }}
      </span>
      <span v-else class="done-label mono">단계 완료</span>
    </div>

    <!-- 확정 진행률: 서버가 보낸 가격 확인 비율(done/expected)이 있을 때만 role=progressbar를 노출한다. -->
    <div v-if="running && collectRatio !== null" class="bar-wrap">
      <div class="bar-meta">
        <span class="bar-caption">실시간 가격 확인 진행</span>
        <span class="bar-ratio mono" data-testid="collect-ratio">
          {{ collectRatio.done }} / {{ collectRatio.expected }} ({{ collectRatio.percent }}%)
        </span>
      </div>
      <div
        class="apple-progress-track"
        role="progressbar"
        aria-label="가격 확인 진행률"
        :aria-valuenow="collectRatio.done"
        aria-valuemin="0"
        :aria-valuemax="collectRatio.expected"
        :aria-valuetext="`${collectRatio.done}/${collectRatio.expected} (${collectRatio.percent}%)`"
        data-testid="collect-progress-bar"
      >
        <div class="apple-progress-determinate" :style="{ width: `${collectRatio.percent}%` }" />
      </div>
    </div>

    <!-- 미확정 활동 트랙: 완료 시각을 알 수 없는 탐색 구간은 가짜 퍼센트 없이 시각적 활동만 표시한다. -->
    <div v-else-if="running" class="apple-progress-track" aria-hidden="true" data-testid="indeterminate-track">
      <div class="apple-progress-indeterminate" />
    </div>

    <p v-if="!started && running" class="waiting">
      서버 응답을 기다리고 있습니다. 최적 스쿼드 탐색은 최대 90초까지 걸릴 수 있습니다.
    </p>
    <ol v-if="shown.length" class="steps" aria-live="polite">
      <li
        v-for="(step, i) in shown"
        :key="`${step.stage}-${i}`"
        class="step-pill"
        :class="{
          current: running && i === shown.length - 1,
          completed: !running || i < shown.length - 1,
        }"
        :data-active-stage="running && i === shown.length - 1 ? step.stage : undefined"
      >
        <ActivitySpinner v-if="running && i === shown.length - 1" :size="13" class="step-spinner" />
        <span v-else class="step-check" aria-hidden="true">✓</span>
        <span class="stage mono" :data-stage="step.stage">{{ STAGE_LABELS[step.stage] ?? step.stage }}</span>
        <span class="message">{{ step.message }}</span>
      </li>
    </ol>
    <p v-else-if="started" class="waiting">
      요청을 받았습니다.{{ running ? ' 최적 조합을 탐색하고 있습니다 (최대 90초).' : '' }}
    </p>
  </section>
</template>

<style scoped>
.progress {
  display: grid;
  gap: 0.625rem;
  padding: 0.75rem 0.9375rem;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-size: 0.75rem;
}

.progress[data-state='running'] {
  border-color: var(--accent-emerald-ring);
}

.progress[data-state='collecting'] {
  border-color: var(--status-crawl-ring);
}

.progress-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 0.75rem;
}

.head-left {
  display: inline-flex;
  align-items: center;
  gap: 0.4375rem;
}

.head-spinner,
.head-dot {
  color: var(--accent-emerald);
}

.progress[data-state='collecting'] .head-spinner,
.progress[data-state='collecting'] .head-dot {
  color: var(--status-crawl);
}

.done-badge {
  width: 1rem;
  height: 1rem;
  border-radius: var(--radius-pill);
  background: var(--accent-emerald-bright);
  color: #ffffff;
  display: inline-grid;
  place-items: center;
  font-size: 0.625rem;
  font-weight: 700;
}

.title {
  font-weight: 700;
  color: var(--ink-primary);
}

.timer {
  padding: 0.1875rem 0.625rem;
  border-radius: var(--radius-pill);
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  color: var(--ink-primary);
  font-size: 0.75rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.done-label {
  color: var(--status-verified);
  font-weight: 600;
}

.bar-wrap {
  display: grid;
  gap: 0.375rem;
}

.bar-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}

.bar-caption {
  font-weight: 600;
  color: var(--status-crawl);
}

.bar-ratio {
  font-weight: 700;
  color: var(--ink-primary);
}

.waiting {
  color: var(--ink-secondary);
}

.steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}

.step-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0.3125rem 0.6875rem;
  border-radius: var(--radius-pill);
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  color: var(--ink-secondary);
}

.step-pill.current {
  background: var(--accent-emerald-dim);
  border-color: var(--accent-emerald-ring);
  color: var(--ink-primary);
}

.step-pill.current[data-active-stage='collect'] {
  background: var(--status-crawl-bg);
  border-color: var(--status-crawl-ring);
}

.step-spinner {
  color: var(--accent-emerald);
}

.step-pill.current[data-active-stage='collect'] .step-spinner {
  color: var(--status-crawl);
}

.step-check {
  width: 0.9375rem;
  height: 0.9375rem;
  border-radius: var(--radius-pill);
  background: var(--accent-emerald-bright);
  color: #ffffff;
  display: inline-grid;
  place-items: center;
  font-size: 0.625rem;
  font-weight: 700;
  flex-shrink: 0;
}

.stage {
  color: var(--status-verified);
  font-weight: 700;
}

.step-pill.current[data-active-stage='collect'] .stage {
  color: var(--status-crawl);
}

.current .message {
  color: var(--ink-primary);
  font-weight: 600;
}
</style>
