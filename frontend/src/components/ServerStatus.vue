<script setup lang="ts">
import { computed } from 'vue';
import type { HealthReason } from '../contracts/agentHealth';
import type { HealthCheck } from '../services/health';
import { formatTime } from '../utils/format';
import ActivitySpinner from './ActivitySpinner.vue';

const props = defineProps<{
  baseUrl: string;
  check: HealthCheck | null;
  checking: boolean;
  locked: boolean;
  now: () => number;
}>();

const emit = defineEmits<{ refresh: [] }>();

const REASON_COPY: Record<HealthReason, { title: string; note: string }> = {
  data_expired: {
    title: '서버의 자료 기한이 지났습니다',
    note: '유효한 자료가 준비된 뒤 다시 확인해 주세요. 기한을 늘려 쓰지 않습니다.',
  },
  model_unverified: {
    title: '서버가 시작할 때 모델을 확인하지 못했습니다',
    note: 'Ollama와 지정한 모델 상태를 확인한 뒤 서버를 다시 시작해야 합니다.',
  },
  not_configured: {
    title: '서버 시작 설정이 없습니다',
    note: '서버의 시작 설정이 비어 있어 요청을 받지 않습니다.',
  },
};

const view = computed(() => {
  const c = props.check;
  if (props.checking || c === null) return { tone: 'info', title: '서버 상태를 확인하고 있습니다', note: null };
  switch (c.kind) {
    case 'ready':
      return { tone: 'ok', title: '서버 준비됨', note: null };
    case 'unavailable':
      return { tone: 'bad', ...REASON_COPY[c.health.reason!] };
    case 'unreachable':
      return {
        tone: 'bad',
        title: '서버에 연결하지 못했습니다',
        note: `${props.baseUrl} 서버가 켜져 있는지, 이 화면을 http://localhost:5173 또는 http://127.0.0.1:5173 에서 열었는지 확인해 주세요.`,
      };
    case 'invalid':
      return { tone: 'bad', title: '서버 상태 응답을 해석하지 못했습니다', note: c.detail };
  }
  return { tone: 'info', title: '', note: null };
});

const health = computed(() => (props.check?.kind === 'ready' || props.check?.kind === 'unavailable' ? props.check.health : null));

const observedRuns = computed(() => {
  const material = health.value?.material;
  if (health.value?.data_mode !== 'observed' || !material) return null;
  return [...new Set(Object.values(material.batches))].join(', ');
});

const pastValidUntil = computed(() => {
  const until = health.value?.material?.valid_until;
  return props.check?.kind === 'ready' && until !== undefined && props.now() >= Date.parse(until);
});
</script>

<template>
  <section class="server" :data-tone="view.tone" aria-live="polite" data-testid="server-status">
    <div class="head">
      <div class="title-wrap">
        <ActivitySpinner v-if="checking || check === null" :size="14" class="title-spinner" />
        <span v-else class="status-dot" aria-hidden="true" />
        <h2 class="title" data-testid="server-title">{{ view.title }}</h2>
      </div>
      <div class="inline-facts" v-if="health">
        <span v-if="health.data_mode" data-testid="server-data-mode">
          {{ health.data_mode === 'observed' ? '넥슨 데이터센터 관측 자료' : '합성 가상 리그 자료' }}
        </span>
        <span v-if="observedRuns" class="mono" data-testid="server-observed-run">{{ observedRuns }}</span>
        <span v-if="health.selector === 'rule'" data-testid="server-model-free">모델 없이 동작</span>
        <span v-else-if="health.model" class="mono">
          {{ health.model.name }} <span class="quiet" :title="health.model.digest">{{ health.model.digest.slice(0, 12) }}</span>
        </span>
      </div>
      <button type="button" class="refresh" :disabled="checking || locked" @click="emit('refresh')">다시 확인</button>
    </div>

    <p v-if="view.note" class="note">{{ view.note }}</p>

    <div v-if="health?.material || health?.model?.checked_at" class="time-row mono">
      <span v-if="health.material">관측 시각 <span data-testid="server-observed-at">{{ formatTime(health.material.observed_at) }}</span></span>
      <span v-if="health.material">유효 기한 <span data-testid="server-valid-until">{{ formatTime(health.material.valid_until) }}</span></span>
      <span v-if="health.model?.checked_at">모델 확인 {{ formatTime(health.model.checked_at) }}</span>
    </div>

    <p v-if="health?.data_mode === 'observed'" class="note">가격은 참고가격이며 거래를 보장하지 않습니다. 현재 기준 절대 BP이며 별도로 환산하지 않습니다.</p>
    <p v-if="pastValidUntil" class="warn" data-testid="server-past-deadline">
      이 화면의 시계로는 유효 기한이 지났습니다. 다시 확인해 주세요.
    </p>
    <p v-if="check?.kind === 'ready' && check.health.busy" class="warn" data-testid="server-busy">
      확인한 시점에 서버가 다른 요청을 처리 중이었습니다. 보내면 거절될 수 있습니다.
    </p>
  </section>
</template>

<style scoped>
.server {
  --tone: var(--status-info);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 0.75rem 0.9375rem;
  display: grid;
  gap: 0.375rem;
  font-size: 0.8125rem;
}

.server[data-tone='ok'] {
  --tone: var(--status-verified);
}

.server[data-tone='bad'] {
  --tone: var(--status-alert);
  border-color: var(--status-alert-border);
  background: var(--status-alert-bg);
}

.head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 1rem;
}

.title-wrap {
  display: inline-flex;
  align-items: center;
  gap: 0.4375rem;
  color: var(--tone);
}

.title-spinner {
  color: var(--tone);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-pill);
  background: var(--tone);
}

.title {
  font-size: var(--step--1);
  font-weight: 700;
  color: var(--tone);
}

.inline-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem 0.875rem;
  flex: 1 1 auto;
  font-size: 0.75rem;
  color: var(--ink-secondary);
}

.refresh {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  background: var(--bg-shell);
  padding: 0.25rem 0.75rem;
  min-height: 1.875rem;
  font-size: 0.75rem;
  font-weight: 600;
  color: var(--ink-primary);
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.refresh:hover:not(:disabled) {
  background: var(--bg-hover);
  border-color: var(--border-strong);
}

.refresh:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.time-row {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 1rem;
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.note {
  color: var(--ink-secondary);
  font-size: 0.75rem;
  overflow-wrap: anywhere;
}

.quiet {
  color: var(--ink-muted);
}

.warn {
  color: var(--status-warn);
  font-size: 0.75rem;
  font-weight: 500;
}
</style>
