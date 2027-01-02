<script setup lang="ts">
import { computed } from 'vue';
import type { ObjectiveOption, ObjectiveReason } from '../contracts/agentObjectives';
import type { ObjectiveId } from '../contracts/webAgentV2';
import type { ObjectivesCheck } from '../services/objectives';
import { OBJECTIVE_COPY } from '../utils/objective';
import ActivitySpinner from './ActivitySpinner.vue';

const props = defineProps<{
  check: ObjectivesCheck | null;
  checking: boolean;
  modelValue: ObjectiveId;
  disabled: boolean;
}>();

const emit = defineEmits<{ 'update:modelValue': [value: ObjectiveId] }>();

const REASON_COPY: Record<ObjectiveReason, string> = {
  not_configured: '서버에 다요소 정책이 설정되지 않았습니다.',
  policy_mismatch: '서버의 정책 파일과 기대 해시가 맞지 않습니다.',
  synthetic_material: '합성 자료에는 양발 정보가 없어 다요소 점수를 계산할 수 없습니다.',
  agent_unavailable: '추천 서버가 준비되지 않았습니다.',
  missing_abilities: '보유한 자료에 다요소 점수에 필요한 능력치가 없어 사용할 수 없습니다.',
};

function reasonCopy(id: ObjectiveId, reason: ObjectiveReason): string {
  if (id === 'stat_score' && reason === 'synthetic_material') {
    return '합성 자료에는 양발 정보가 없어 능력치 점수를 계산할 수 없습니다.';
  }
  return REASON_COPY[reason];
}

const options = computed<ObjectiveOption[]>(() => (props.check?.kind === 'listed' ? props.check.listing.objectives : []));

const status = computed(() => {
  const c = props.check;
  if (props.checking || c === null) return '추천 방식 목록을 확인하고 있습니다.';
  if (c.kind === 'unreachable') return '추천 방식 목록을 받지 못했습니다. 서버를 확인한 뒤 다시 확인을 눌러 주세요.';
  if (c.kind === 'invalid') return `추천 방식 목록을 해석하지 못했습니다 (${c.detail}).`;
  return null;
});

function choose(id: ObjectiveId): void {
  emit('update:modelValue', id);
}
</script>

<template>
  <fieldset class="objective" :disabled="disabled" data-testid="objective-picker">
    <legend class="visually-hidden">추천 방식</legend>
    <p v-if="status" class="status" data-testid="objective-status">
      <ActivitySpinner v-if="checking || check === null" :size="13" />
      <span>{{ status }}</span>
    </p>

    <div v-if="options.length" class="bar">
      <span class="bar-label">추천 방식</span>
      <div class="seg-group">
        <label
          v-for="option in options"
          :key="option.id"
          class="seg-option"
          :class="{ off: !option.available, active: modelValue === option.id }"
          :data-objective="option.id"
        >
          <input
            type="radio"
            name="objective"
            :value="option.id"
            :checked="modelValue === option.id"
            :disabled="!option.available"
            class="visually-hidden"
            @change="choose(option.id)"
          />
          <span class="name">{{ OBJECTIVE_COPY[option.id].name }}</span>
          <span v-if="option.id !== 'ovr'" class="badge" data-testid="objective-experimental">실험</span>
        </label>
      </div>
      <span class="bar-note">방식은 여기서만 정합니다 (언어 모델이 방식을 바꾸지 않습니다)</span>
    </div>

    <div v-if="options.length" class="meta-row">
      <template v-for="option in options" :key="`${option.id}-meta`">
        <span v-if="option.policy" class="mono meta-item" data-testid="objective-policy">
          {{ OBJECTIVE_COPY[option.id].policyName }} {{ option.policy.policy_id }} ({{ option.policy.version.slice(0, 12) }})
        </span>
        <span v-if="option.parameters" class="mono meta-item">
          GK 양보 {{ option.parameters.gk_exchange }} · 허용폭 {{ option.parameters.outfield_tolerance }}/{{ option.parameters.gk_tolerance }} · {{ option.parameters.search_seconds }}초
        </span>
        <span v-if="!option.available && option.reason" class="reason" data-testid="objective-reason">
          {{ OBJECTIVE_COPY[option.id].short }} 사용 불가: {{ reasonCopy(option.id, option.reason) }}
        </span>
      </template>
    </div>
  </fieldset>
</template>

<style scoped>
.objective {
  border: 0;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 0.4375rem;
  font-size: 0.8125rem;
  min-width: 0;
}

.bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.875rem;
}

.bar-label {
  font-size: 0.75rem;
  font-weight: 600;
  color: var(--ink-muted);
}

.seg-group {
  display: inline-flex;
  flex-wrap: wrap;
  padding: 3px;
  gap: 2px;
  border-radius: 11px;
  background: var(--seg-bg);
}

.seg-option {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0.3125rem 0.75rem;
  min-height: 2rem;
  border-radius: var(--radius-sm);
  color: var(--ink-secondary);
  cursor: pointer;
  font-weight: 500;
  transition: background-color 160ms ease, color 160ms ease, box-shadow 160ms ease;
}

.seg-option:hover:not(.off) {
  color: var(--ink-primary);
}

.seg-option.active {
  background: var(--seg-thumb);
  color: var(--ink-primary);
  font-weight: 600;
  box-shadow: var(--seg-shadow);
}

.seg-option.off {
  color: var(--ink-muted);
  cursor: not-allowed;
  opacity: 0.55;
}

.badge {
  background: var(--status-warn-bg);
  color: var(--status-warn);
  border-radius: 6px;
  padding: 0.0625rem 0.3125rem;
  font-size: 0.6875rem;
  font-weight: 700;
}

.bar-note {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 1rem;
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.reason {
  color: var(--status-warn);
}

.status {
  display: inline-flex;
  align-items: center;
  gap: 0.4375rem;
  color: var(--ink-secondary);
}
</style>
