<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { CARD_QUERY_LENGTH, type CardSearchItem } from '../contracts/cardSearch';
import { SUPPORTED_CLUBS, SUPPORTED_REINFORCEMENTS } from '../contracts/webAgentV1';
import type { CardSearcher, CardSearchResponse } from '../services/cardSearch';
import { actionKey, actionLabel, type AdjustAction } from '../utils/adjustments';
import { groupDigits } from '../utils/format';
import ActivitySpinner from './ActivitySpinner.vue';

const props = defineProps<{
  items: readonly AdjustAction[];
  search: CardSearcher | null;
  /** 지정을 쓸 수 없는 이유. 있으면 찾기와 다시 추천을 막고 이유를 적는다. */
  blocked?: string | null;
  notice?: string | null;
  /** 마지막 결과의 클럽과 자리. 자리가 없으면 고정할 수 없다. */
  club?: string | null;
  slots?: readonly string[];
  canRerun: boolean;
}>();

const emit = defineEmits<{ add: [action: AdjustAction]; remove: [key: string]; clear: []; rerun: [] }>();

const club = ref<string>(props.club ?? SUPPORTED_CLUBS[0]);
watch(
  () => props.club,
  (value) => {
    if (value) club.value = value;
  },
);
const name = ref('');
const level = ref(8);
const searching = ref(false);
const found = ref<CardSearchResponse | null>(null);
const pinSlot = ref<Record<string, string>>({});
let generation = 0;

const canSearch = computed(() => !props.blocked && props.search !== null && name.value.trim().length > 0 && !searching.value);

async function run(): Promise<void> {
  if (!canSearch.value) return;
  const mine = ++generation;
  searching.value = true;
  const response = await props.search!({ club: club.value, q: name.value, level: level.value });
  if (mine !== generation) return;
  found.value = response;
  searching.value = false;
}

const ovrText = (item: CardSearchItem) => item.positions.map((p) => `${p} ${item.position_ovr[p]}`).join(' · ');
const itemKey = (item: CardSearchItem) => `${item.spid}:${item.reinforce_level}`;

function pin(item: CardSearchItem): void {
  const slot = pinSlot.value[itemKey(item)];
  if (!slot) return;
  emit('add', { type: 'pin', slot, spid: item.spid, reinforce_level: item.reinforce_level, name: item.name });
}
</script>

<template>
  <section class="adjust" aria-label="선수 지정" data-testid="adjust-panel">
    <div class="adjust-head">
      <h2 class="data-label">선수 지정</h2>
      <p v-if="blocked" class="note" data-testid="adjust-blocked">{{ blocked }}</p>
      <p v-else-if="items.length === 0" class="note">결과의 선수 상세나 선수 찾기에서 제외·고정·보유를 지정합니다.</p>
    </div>

    <ul v-if="items.length" class="chips">
      <li v-for="item in items" :key="actionKey(item)" class="chip" data-testid="adjust-chip">
        <span>{{ actionLabel(item) }}</span>
        <button type="button" :aria-label="`${actionLabel(item)} 지우기`" @click="emit('remove', actionKey(item))">×</button>
      </li>
    </ul>
    <p v-if="notice" class="note" role="status">{{ notice }}</p>
    <div v-if="items.length" class="actions">
      <button type="button" class="act primary" data-testid="adjust-rerun" :disabled="!canRerun" @click="emit('rerun')">다시 추천</button>
      <button type="button" class="act" data-testid="adjust-clear" @click="emit('clear')">전체 지우기</button>
      <span class="note">지정을 바꿔도 자동으로 다시 계산하지 않습니다.</span>
    </div>

    <details class="search">
      <summary>선수 찾기</summary>
      <form class="search-form" @submit.prevent="run">
        <label>클럽
          <select v-model="club">
            <option v-for="c in SUPPORTED_CLUBS" :key="c" :value="c">{{ c }}</option>
          </select>
        </label>
        <label>이름
          <input v-model="name" type="search" :maxlength="CARD_QUERY_LENGTH" data-testid="search-name" />
        </label>
        <label>강화
          <select v-model.number="level">
            <option v-for="l in SUPPORTED_REINFORCEMENTS" :key="l" :value="l">{{ l }}강</option>
          </select>
        </label>
        <button type="submit" class="act" :disabled="!canSearch" data-testid="search-run">
          <ActivitySpinner v-if="searching" :size="13" />
          <span>찾기</span>
        </button>
      </form>
      <p v-if="searching" class="note searching-line" role="status">
        <ActivitySpinner :size="13" />
        <span>찾는 중입니다…</span>
      </p>
      <p v-else-if="found?.kind === 'error'" class="note" role="status" data-testid="search-error">{{ found.message }}</p>
      <template v-else-if="found?.kind === 'ok'">
        <p v-if="found.items.length === 0" class="note" role="status">이 이름의 카드가 없습니다.</p>
        <ul v-else class="results">
          <li v-for="item in found.items" :key="itemKey(item)" data-testid="search-item">
            <p class="item-name">{{ item.name }} <span class="note">{{ item.season ?? '시즌 미상' }} · {{ item.reinforce_level }}강</span></p>
            <p class="note mono">{{ ovrText(item) }} · 급여 {{ item.salary ?? '미상' }} · {{ item.price === null ? '가격 미상' : `${groupDigits(item.price)} BP` }}</p>
            <div class="actions">
              <button type="button" class="act" @click="emit('add', { type: 'exclude', scope: 'person', id: item.person_id, name: item.name })">제외(모든 시즌)</button>
              <button type="button" class="act" @click="emit('add', { type: 'exclude', scope: 'card', id: item.spid, name: item.name })">이 카드만 제외</button>
              <button type="button" class="act" @click="emit('add', { type: 'owned', spid: item.spid, reinforce_level: item.reinforce_level, name: item.name })">보유</button>
              <select v-model="pinSlot[itemKey(item)]" :aria-label="`${item.name} 고정 자리`" :disabled="!slots?.length">
                <option :value="undefined">자리 선택</option>
                <option v-for="s in slots ?? []" :key="s" :value="s">{{ s }}</option>
              </select>
              <button type="button" class="act" :disabled="!pinSlot[itemKey(item)]" @click="pin(item)">고정</button>
            </div>
          </li>
        </ul>
        <p v-if="found.truncated" class="note">OVR이 높은 20건만 보입니다. 이름을 더 적어 주세요.</p>
        <p v-if="!slots?.length && found.items.length" class="note">자리 고정은 추천 결과가 있어야 고를 수 있습니다.</p>
      </template>
    </details>
  </section>
</template>

<style scoped>
.adjust {
  display: grid;
  gap: 0.625rem;
  padding-top: 0.875rem;
  border-top: 1px solid var(--border-subtle);
  min-width: 0;
}

.adjust-head,
.actions,
.chips,
.search-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
}

.note {
  font-size: 0.75rem;
  color: var(--ink-muted);
  overflow-wrap: anywhere;
}

.searching-line {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  color: var(--ink-secondary);
}

.chips,
.results {
  list-style: none;
  padding: 0;
  margin: 0;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  max-width: 100%;
  padding: 0.1875rem 0.25rem 0.1875rem 0.75rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  background: var(--bg-elevated);
  font-size: 0.8125rem;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.chip button,
.act,
select,
input {
  min-height: 2.125rem;
  padding: 0.25rem 0.6875rem;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--bg-elevated);
  color: var(--ink-primary);
  font-size: 0.8125rem;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.chip button {
  min-width: 1.875rem;
  min-height: 1.875rem;
  border-radius: var(--radius-pill);
  background: var(--bg-shell);
  cursor: pointer;
}

.act {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.375rem;
  font-weight: 600;
  cursor: pointer;
}

.act:hover:not(:disabled) {
  background: var(--bg-hover);
  border-color: var(--border-strong);
}

.act.primary {
  background: var(--accent-emerald);
  border-color: transparent;
  color: var(--accent-emerald-ink);
}

.act.primary:hover:not(:disabled) {
  background: var(--accent-emerald-hover);
}

.act:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

summary {
  cursor: pointer;
  font-size: 0.8125rem;
  font-weight: 600;
  color: var(--ink-secondary);
}

.search-form {
  margin-top: 0.5rem;
}

.search-form label {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  font-size: 0.75rem;
  color: var(--ink-secondary);
}

.results {
  display: grid;
  gap: 0.5rem;
  margin-top: 0.625rem;
}

.results li {
  display: grid;
  gap: 0.375rem;
  padding: 0.625rem 0.75rem;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.item-name {
  font-size: 0.875rem;
  font-weight: 700;
  color: var(--ink-primary);
}

@media (max-width: 52rem) {
  select,
  input {
    font-size: 1rem;
  }
}
</style>
