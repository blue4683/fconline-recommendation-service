<script setup lang="ts">
import { computed } from 'vue';
import type { Squad, SquadRow } from '../contracts/webAgentV1';
import type { SquadV2 } from '../contracts/webAgentV2';
import { formatScore, groupDigits } from '../utils/format';
import { placementLabel } from '../utils/objective';

const props = defineProps<{
  squad: Squad | SquadV2;
  scores?: boolean;
  scoreLabel?: string;
  teamColor?: boolean;
  selectedSlot?: string | null;
  pinnedSlots?: readonly string[];
}>();

const emit = defineEmits<{ select: [slot: string] }>();

function rowScore(row: SquadRow): string {
  return 'score' in row && typeof row.score === 'string' ? row.score : '';
}

function totalScore(): string {
  const s = props.squad;
  return 'total_score' in s && typeof s.total_score === 'string' ? s.total_score : '';
}
function isOwned(row: SquadRow): boolean {
  return 'owned' in row && row.owned === true;
}

const purchase = computed(() => ('purchase_price' in props.squad ? (props.squad.purchase_price ?? null) : null));

function totalOvr(): number {
  const s = props.squad;
  return props.teamColor && 'team_color' in s && s.team_color ? s.team_color.total_ovr : s.total_ovr;
}
</script>

<template>
  <div class="report-table-card">
    <div class="table-head">
      <span class="data-label">SCOUTING ROSTER · 11 VERIFIED SLOTS</span>
      <span class="table-hint">행을 클릭하면 위 전술 보드와 상세 인스펙터가 연동됩니다</span>
    </div>
    <div class="table-wrap" tabindex="0" role="region" aria-label="스쿼드 표, 좁은 화면에서는 가로로 스크롤됩니다">
      <table>
        <caption class="visually-hidden">검증된 스쿼드 11명</caption>
        <thead>
          <tr>
            <th scope="col" class="col-label">SLOT</th>
            <th scope="col" class="col-label">PLAYER</th>
            <th scope="col" class="col-label num">GRADE</th>
            <th scope="col" class="col-label num">OVR</th>
            <th scope="col" class="col-label num">PERF</th>
            <th v-if="scores" scope="col" class="col-label num">{{ scoreLabel ?? 'SCORE (EXP)' }}</th>
            <th scope="col" class="col-label num">PRICE (BP)</th>
            <th scope="col" class="col-label num">PAY</th>
            <th scope="col" class="col-label">ROLE</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in squad.rows"
            :key="row.slot"
            data-testid="squad-row"
            class="roster-row"
            :class="{ selected: selectedSlot === row.slot }"
            @click="emit('select', row.slot)"
          >
            <th scope="row" class="slot-cell display-num">{{ row.slot }}</th>
            <td class="name">
              {{ row.name }}
              <span v-if="pinnedSlots?.includes(row.slot)" class="owned-tag" data-testid="row-pinned">고정</span>
              <span v-if="isOwned(row)" class="owned-tag" data-testid="row-owned">보유</span>
              <span v-if="'assumed_trait' in row && row.assumed_trait" class="owned-tag" data-testid="row-assumed-trait">특성 가정: {{ row.assumed_trait }}</span>
              <span class="id mono">spid {{ row.spid }}</span>
            </td>
            <td class="num">
              <span class="grade-tag" :data-tier="row.reinforce_level >= 8 ? 'platinum' : 'gold'">{{ row.reinforce_level }}강</span>
            </td>
            <td class="num strong" data-testid="row-ovr">
              <template v-if="teamColor && 'team_color_ovr' in row">{{ row.team_color_ovr }} <small class="gain">+{{ row.team_color_bonus }}</small></template>
              <template v-else>{{ row.raw_ovr }}</template>
            </td>
            <td class="num">{{ formatScore(row.performance) }}</td>
            <td v-if="scores" class="num strong" data-testid="row-score">{{ rowScore(row) }}</td>
            <td class="num" data-testid="row-price">{{ groupDigits(row.price) }}</td>
            <td class="num" data-testid="row-salary">{{ groupDigits(row.salary) }}</td>
            <td class="role-cell">{{ placementLabel(row.placement_type) }}</td>
          </tr>
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" colspan="3" class="total-label">TOTAL (11)</th>
            <td class="num" data-testid="total-ovr">{{ totalOvr() }}</td>
            <td class="num">{{ formatScore(squad.performance) }}</td>
            <td v-if="scores" class="num" data-testid="total-score">{{ totalScore() }}</td>
            <td class="num" data-testid="total-price">{{ groupDigits(squad.total_price) }}</td>
            <td class="num" data-testid="total-salary">{{ groupDigits(squad.total_salary) }}</td>
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
    <p v-if="purchase !== null" class="purchase mono" data-testid="purchase-price">
      구매 비용 {{ groupDigits(purchase) }} BP · 스쿼드 가치 {{ groupDigits(squad.total_price) }} BP
    </p>
  </div>
</template>

<style scoped>
.owned-tag {
  background: var(--accent-emerald-dim);
  border-radius: 6px;
  padding: 0.0625rem 0.375rem;
  margin-left: 0.25rem;
  font-size: 0.6875rem;
  font-weight: 700;
  color: var(--status-verified);
}

.purchase {
  padding: 0.6875rem 1.125rem;
  font-size: 0.75rem;
  color: var(--ink-secondary);
  background: var(--bg-elevated);
  border-top: 1px solid var(--border-subtle);
  overflow-wrap: anywhere;
}

.gain {
  font-size: 0.6875rem;
  color: var(--status-verified);
}

.report-table-card {
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.table-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 1rem;
  padding: 0.875rem 1.125rem;
  border-bottom: 1px solid var(--border-subtle);
}

.table-hint {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.table-wrap {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--step--1);
  white-space: nowrap;
}

th,
td {
  padding: 0.6875rem 1rem;
  text-align: left;
  border-bottom: 1px solid var(--border-subtle);
  vertical-align: middle;
}

.col-label {
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--ink-muted);
  background: var(--bg-elevated);
}

.roster-row {
  cursor: pointer;
  transition: background-color 140ms ease;
}

.roster-row:hover {
  background: var(--bg-elevated);
}

.roster-row.selected {
  background: var(--accent-emerald-dim);
}

.slot-cell {
  font-size: 0.875rem;
  font-weight: 700;
  color: var(--ink-primary);
}

.num {
  text-align: right;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.strong {
  font-weight: 700;
  color: var(--ink-primary);
}

.name {
  font-weight: 600;
  color: var(--ink-primary);
}

.id {
  display: block;
  font-weight: 400;
  font-size: 0.6875rem;
  color: var(--ink-muted);
}

.role-cell {
  color: var(--ink-muted);
  font-size: 0.75rem;
}

tfoot th,
tfoot td {
  border-bottom: 0;
  border-top: 1px solid var(--border-strong);
  background: var(--bg-elevated);
  font-weight: 700;
  color: var(--ink-primary);
}

.total-label {
  font-size: 0.75rem;
  letter-spacing: 0.04em;
}
</style>
