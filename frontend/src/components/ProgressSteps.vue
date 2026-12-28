<script setup lang="ts">
import type { ProgressPayload } from '../contracts/webAgentV1';

defineProps<{
  started: boolean;
  steps: ProgressPayload[];
  running: boolean;
}>();

const STAGE_LABELS: Record<string, string> = { agent: '조건·구성', render: '결과 확인' };
</script>

<template>
  <section class="progress" aria-label="진행 단계">
    <span class="title">실행 로그</span>
    <p v-if="!started && running" class="waiting">서버 응답을 기다리고 있습니다.</p>
    <ol v-if="steps.length" class="steps" aria-live="polite">
      <li
        v-for="(step, i) in steps"
        :key="i"
        :class="{ current: running && i === steps.length - 1 }"
      >
        <span class="stage mono" :data-stage="step.stage">{{ STAGE_LABELS[step.stage] ?? step.stage }}</span>
        <span class="message">{{ step.message }}</span>
      </li>
    </ol>
    <p v-else-if="started" class="waiting">요청을 받았습니다.</p>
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
