<script setup lang="ts">
import { computed, ref } from 'vue';
import { REQUEST_EXAMPLES, REQUEST_FORMAT } from '../contracts/requestFormat';
import { MAX_MESSAGE_CODE_POINTS } from '../contracts/webAgentV1';
import { codePointLength, isBlank } from '../utils/format';
import ActivitySpinner from './ActivitySpinner.vue';

const props = withDefaults(
  defineProps<{
    running: boolean;
    blockedReason: string | null;
    runningLabel?: string;
  }>(),
  {
    runningLabel: '계산 중',
  },
);

const emit = defineEmits<{ submit: [message: string] }>();

const message = ref('');

const examples = REQUEST_EXAMPLES;
const format = REQUEST_FORMAT;

const length = computed(() => codePointLength(message.value));
const tooLong = computed(() => length.value > MAX_MESSAGE_CODE_POINTS);
const blank = computed(() => isBlank(message.value));
const disabled = computed(() => props.running || blank.value || tooLong.value || props.blockedReason !== null);

const hint = computed(() => {
  if (props.running) return '진행 중인 요청이 끝나면 다시 보낼 수 있습니다.';
  if (props.blockedReason) return props.blockedReason;
  if (tooLong.value) return `${MAX_MESSAGE_CODE_POINTS.toLocaleString('ko-KR')}자를 넘었습니다. 줄여서 보내 주세요. 자동으로 자르지 않습니다.`;
  if (blank.value) return '조건을 입력하거나 우측 프리셋에서 예시를 고르세요.';
  return null;
});

function submit(): void {
  if (disabled.value) return;
  emit('submit', message.value);
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    submit();
  }
}
</script>

<template>
  <form class="composer" @submit.prevent="submit">
    <div class="input-row">
      <label class="visually-hidden" for="request-message">스쿼드 조건 입력</label>
      <textarea
        id="request-message"
        v-model="message"
        class="input"
        rows="2"
        placeholder="예: 예산 50억, 리버풀, 4-2-3-1, 5~8강으로 구성해줘"
        aria-describedby="request-help request-count request-hint"
        :aria-invalid="tooLong"
        @keydown="onKeydown"
      />
      <button type="submit" class="send" :class="{ busy: running }" :disabled="disabled">
        <ActivitySpinner v-if="running" :size="15" />
        <svg v-else viewBox="0 0 20 20" width="16" height="16" fill="currentColor" aria-hidden="true">
          <path d="M5.5 3.8a.75.75 0 0 1 1.13-.65l10 6.2a.75.75 0 0 1 0 1.3l-10 6.2A.75.75 0 0 1 5.5 16.2V3.8Z" />
        </svg>
        <span>{{ running ? runningLabel : '최적 스쿼드 계산' }}</span>
      </button>
    </div>

    <div class="toolbar">
      <div class="toolbar-left">
        <p v-if="hint" id="request-hint" class="hint" role="status">{{ hint }}</p>
        <span v-else class="hint-ready">Ctrl+Enter로 즉시 계산</span>
      </div>

      <div class="toolbar-right">
        <span id="request-count" class="count mono" :class="{ over: tooLong }">
          {{ length.toLocaleString('ko-KR') }} / {{ MAX_MESSAGE_CODE_POINTS.toLocaleString('ko-KR') }}자
        </span>

        <details class="drawer-toggle">
          <summary>예시 프리셋 ({{ examples.length }})</summary>
          <div class="drawer-panel examples-grid" aria-label="예시 조건 채우기">
            <button v-for="text in examples" :key="text" type="button" class="example" :disabled="running" @click="message = text">
              {{ text }}
            </button>
          </div>
        </details>

        <details id="request-help" class="drawer-toggle">
          <summary>입력 형식</summary>
          <div class="drawer-panel help-body">
            <p>예산·클럽·포메이션·강화 네 가지 조건을 쉼표, 공백 또는 /로 나눠 적어 주세요. 급여 상한은 315으로 고정되어 입력을 생략할 수 있습니다. 다른 급여 값은 수정 안내를 반환합니다.</p>
            <dl class="format">
              <div v-for="item in format" :key="item.label">
                <dt>{{ item.label }}</dt>
                <dd>{{ item.example }}</dd>
              </div>
            </dl>
          </div>
        </details>
      </div>
    </div>
  </form>
</template>

<style scoped>
.composer {
  display: grid;
  gap: 0.75rem;
}

.input-row {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 0.75rem;
  align-items: stretch;
}

.input {
  width: 100%;
  resize: vertical;
  min-height: 3.375rem;
  padding: 0.75rem 0.9375rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  color: var(--ink-primary);
  line-height: 1.5;
  font-size: var(--step-0);
  transition: border-color 160ms ease, box-shadow 160ms ease, background-color 160ms ease;
}

.input:focus-visible {
  background: var(--bg-shell);
  border-color: var(--accent-emerald);
  box-shadow: 0 0 0 3px var(--accent-emerald-ring);
  outline: none;
}

.send {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  border: 0;
  border-radius: var(--radius-md);
  padding: 0 1.375rem;
  min-height: 3.375rem;
  background: var(--accent-emerald);
  color: var(--accent-emerald-ink);
  font-weight: 600;
  font-size: var(--step--1);
  cursor: pointer;
  white-space: nowrap;
  box-shadow: 0 2px 8px var(--accent-emerald-ring);
  transition: background-color 160ms ease, transform 120ms ease, box-shadow 160ms ease;
}

.send:hover:not(:disabled) {
  background: var(--accent-emerald-hover);
}

.send:active:not(:disabled) {
  transform: scale(0.985);
}

.send:disabled {
  background: var(--bg-elevated);
  color: var(--ink-muted);
  box-shadow: none;
  border: 1px solid var(--border-subtle);
  cursor: not-allowed;
}

.send.busy:disabled {
  background: var(--accent-emerald-dim);
  border-color: var(--accent-emerald-ring);
  color: var(--accent-emerald);
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.5rem 1rem;
  font-size: 0.75rem;
}

.toolbar-left {
  display: flex;
  align-items: center;
  min-height: 1.875rem;
}

.hint {
  color: var(--ink-secondary);
}

.hint-ready {
  color: var(--status-verified);
  font-weight: 600;
}

.toolbar-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}

.count {
  color: var(--ink-muted);
  margin-right: 0.25rem;
}

.count.over {
  color: var(--status-alert);
  font-weight: 700;
}

.drawer-toggle {
  position: relative;
}

.drawer-toggle summary {
  list-style: none;
  display: inline-flex;
  align-items: center;
  padding: 0.3125rem 0.75rem;
  min-height: 1.875rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  background: var(--bg-elevated);
  color: var(--ink-secondary);
  font-weight: 500;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
}

.drawer-toggle summary:hover,
.drawer-toggle[open] summary {
  color: var(--ink-primary);
  background: var(--bg-hover);
  border-color: var(--border-strong);
}

.drawer-panel {
  margin-top: 0.625rem;
  padding: 0.875rem;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.examples-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr));
  gap: 0.4375rem;
  width: min(46rem, 88vw);
}

.example {
  padding: 0.5rem 0.75rem;
  min-height: 2.25rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  color: var(--ink-primary);
  font-size: 0.75rem;
  text-align: left;
  cursor: pointer;
  transition: background-color 120ms ease, border-color 120ms ease, color 120ms ease;
}

.example:hover:not(:disabled) {
  border-color: var(--accent-emerald);
  background: var(--accent-emerald-dim);
}

.example:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.help-body {
  display: grid;
  gap: 0.5rem;
  width: min(42rem, 88vw);
  color: var(--ink-secondary);
}

.format {
  margin: 0;
  display: grid;
  gap: 0.3125rem;
  padding-top: 0.5rem;
  border-top: 1px solid var(--border-subtle);
}

.format div {
  display: grid;
  grid-template-columns: 4.5rem 1fr;
  gap: 0.5rem;
}

.format dt {
  color: var(--ink-primary);
  font-weight: 600;
}

.format dd {
  margin: 0;
}

@media (max-width: 48rem) {
  .input-row {
    grid-template-columns: 1fr;
  }
  .input {
    font-size: 1rem;
  }
  .send {
    min-height: 2.75rem;
  }
  .drawer-toggle summary {
    min-height: 2.375rem;
  }
}
</style>
