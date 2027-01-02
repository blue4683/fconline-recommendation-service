<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import type { ProgressPayload } from '../contracts/webAgentV1';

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

const STAGE_LABELS: Record<string, string> = { agent: '조건·구성', collect: '자료 확인', render: '결과 확인' };

/** 같은 단계가 이어서 오면(가격 확인 중 12/28) 마지막 것만 보인다. */
const shown = computed(() => props.steps.filter((step, i) => step.stage !== props.steps[i + 1]?.stage));
const collecting = computed(() => props.steps.some((step) => step.stage === 'collect'));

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
  <section class="progress" aria-label="진행 단계">
    <span class="title">실행 로그</span>
    <span v-if="running" class="timer mono" data-testid="search-timer">
      경과 {{ formatElapsed(elapsedSeconds) }} / {{ collecting ? '자료 확인에 몇 분이 걸릴 수 있습니다' : '탐색 최대 90초' }}
    </span>
    <p v-if="!started && running" class="waiting">
      서버 응답을 기다리고 있습니다. 최적 스쿼드 탐색은 최대 90초까지 걸릴 수 있습니다.
    </p>
    <ol v-if="shown.length" class="steps" aria-live="polite">
      <li
        v-for="(step, i) in shown"
        :key="i"
        :class="{ current: running && i === shown.length - 1 }"
      >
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
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1rem;
  padding: 0.5rem 0.75rem;
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-size: 0.75rem;
}

.title {
  font-weight: 700;
  color: var(--ink-secondary);
}

.timer {
  padding: 0.125rem 0.5rem;
  border-radius: var(--radius-sm);
  background: rgba(16, 185, 129, 0.12);
  border: 1px solid rgba(16, 185, 129, 0.3);
  color: var(--status-verified);
  font-size: 0.6875rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.waiting {
  color: var(--ink-muted);
}

.steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1.25rem;
}

.steps li {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  color: var(--ink-muted);
}

.stage {
  color: var(--status-verified);
  font-weight: 600;
}

.current .message {
  color: var(--ink-primary);
  font-weight: 600;
}
</style>
