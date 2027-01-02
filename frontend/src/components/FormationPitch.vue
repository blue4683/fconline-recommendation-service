<script setup lang="ts">
import { computed } from 'vue';
import { FORMATION_SLOTS, type SquadRow } from '../contracts/webAgentV1';
import type { SquadRowV2 } from '../contracts/webAgentV2';
import { groupDigits, koreanUnits } from '../utils/format';
import { placementLabel } from '../utils/objective';

const props = defineProps<{
  formation: string;
  rows: (SquadRow | SquadRowV2)[];
  selectedSlot?: string | null;
  showScore?: boolean;
  teamColor?: boolean;
  emptyMode?: boolean;
  pinnedSlots?: readonly string[];
  cardSeasons?: Readonly<Record<string, string | null>>;
}>();

function seasonLabel(row: SquadRow | SquadRowV2): string | null {
  return props.cardSeasons?.[`${row.spid}:${row.reinforce_level}`] ?? null;
}

const emit = defineEmits<{ select: [slot: string] }>();

const SPOTS: Record<string, [number, number]> = {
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

function spotStyle(slot: string) {
  const [x, y] = SPOTS[slot] ?? [50, 50];
  return { left: `${x}%`, top: `${y}%` };
}

function compactBp(price: string): string {
  return `${koreanUnits(price)} BP`;
}

function rowScore(row: SquadRow | SquadRowV2): string | null {
  return props.showScore && 'score' in row && typeof row.score === 'string' ? row.score : null;
}

const emptySlots = computed(() => FORMATION_SLOTS[props.formation] ?? FORMATION_SLOTS['4-2-3-1']!);
</script>

<template>
  <figure class="pitch-figure">
    <div
      class="pitch"
      :class="{ empty: emptyMode }"
      role="region"
      :aria-label="emptyMode ? `${formation} 전술 보드 대기 화면` : `${formation} 전술 보드. 선수를 선택하면 우측 스카우팅 상세 패널이 갱신됩니다.`"
    >
      <svg class="pitch-lines" viewBox="0 0 800 680" preserveAspectRatio="none" aria-hidden="true">
        <rect x="44" y="24" width="712" height="632" rx="10" fill="none" stroke="currentColor" stroke-width="1.5" />
        <line x1="44" y1="340" x2="756" y2="340" stroke="currentColor" stroke-width="1.5" />
        <circle cx="400" cy="340" r="80" fill="none" stroke="currentColor" stroke-width="1.5" />
        <circle cx="400" cy="340" r="4" fill="currentColor" />
        <rect x="235" y="24" width="330" height="108" fill="none" stroke="currentColor" stroke-width="1.5" />
        <rect x="325" y="24" width="150" height="46" fill="none" stroke="currentColor" stroke-width="1.5" />
        <rect x="235" y="548" width="330" height="108" fill="none" stroke="currentColor" stroke-width="1.5" />
        <rect x="325" y="610" width="150" height="46" fill="none" stroke="currentColor" stroke-width="1.5" />
      </svg>

      <template v-if="emptyMode">
        <div
          v-for="slot in emptySlots"
          :key="slot"
          class="empty-slot"
          :style="spotStyle(slot)"
          aria-hidden="true"
        >
          <span class="empty-pos display-num">{{ slot }}</span>
          <span class="empty-plus" aria-hidden="true">+</span>
          <span class="empty-pill mono">0 BP</span>
        </div>
      </template>

      <template v-else>
        <div
          v-for="row in rows"
          :key="row.slot"
          class="slot-anchor"
          :style="spotStyle(row.slot)"
        >
          <button
            type="button"
            class="pitch-node"
            :class="{ selected: selectedSlot === row.slot }"
            :data-tier="row.reinforce_level >= 8 ? 'platinum' : 'gold'"
            :aria-pressed="selectedSlot === row.slot"
            :data-slot="row.slot"
            @click="emit('select', row.slot)"
          >
            <span class="card-head">
              <span class="head-left">
                <span class="ovr display-num">{{ teamColor && 'team_color_ovr' in row ? row.team_color_ovr : row.raw_ovr }}</span>
                <!-- 줄을 늘리면 카드 아래 점수가 가격표에 가리므로 증가분은 자리 옆에 둔다. -->
                <span class="pos-line">
                  <span class="pos display-num">{{ row.slot }}</span>
                  <span v-if="teamColor && 'team_color_bonus' in row" class="gain mono">+{{ row.team_color_bonus }}</span>
                </span>
              </span>
              <span class="head-right">
                <span class="pay-hex" :title="`급여 ${groupDigits(row.salary)}`">
                  <svg viewBox="0 0 28 30" class="hex-svg" aria-hidden="true">
                    <polygon points="14,1.5 26,8.25 26,21.75 14,28.5 2,21.75 2,8.25" fill="none" stroke="currentColor" stroke-width="1.8" />
                  </svg>
                  <span class="pay-num mono">{{ groupDigits(row.salary) }}</span>
                </span>
                <span class="grade-tag" :data-tier="row.reinforce_level >= 8 ? 'platinum' : 'gold'">+{{ row.reinforce_level }}</span>
              </span>
            </span>

            <span class="card-body">
              <span v-if="seasonLabel(row)" class="season-tag mono" data-testid="pitch-season">{{ seasonLabel(row) }}</span>
              <span class="name" :title="row.name">{{ row.name }}</span>
              <span v-if="pinnedSlots?.includes(row.slot) || ('owned' in row && row.owned)" class="off-tag" data-testid="pitch-mark">{{
                [pinnedSlots?.includes(row.slot) ? '고정' : '', 'owned' in row && row.owned ? '보유' : ''].filter(Boolean).join('·')
              }}</span>
              <span v-if="rowScore(row)" class="sub-score mono">{{ rowScore(row) }}점</span>
              <span v-if="row.placement_type === 'off_position'" class="off-tag" data-testid="pitch-off-position">{{ placementLabel(row.placement_type) }}</span>
            </span>
          </button>
          <span class="price-pill mono" :title="`${groupDigits(row.price)} BP`">{{ compactBp(row.price) }}</span>
        </div>
      </template>
    </div>

    <figcaption v-if="!emptyMode" class="pitch-footer">
      <span class="formation-tag display-num">{{ formation }}</span>
      <span class="pitch-hint">카드를 선택하면 우측 스카우팅 인스펙터가 갱신됩니다.</span>
    </figcaption>
  </figure>
</template>

<style scoped>
.pos-line {
  display: flex;
  align-items: baseline;
  gap: 0.1875rem;
}

.gain {
  font-size: 0.625rem;
  font-weight: 700;
  color: var(--status-verified);
}

.pitch-figure {
  margin: 0;
}

.pitch {
  position: relative;
  width: 100%;
  min-height: 41rem;
  aspect-ratio: 800 / 680;
  border-radius: var(--radius-xl);
  overflow: hidden;
  background: radial-gradient(ellipse at 50% 40%, var(--bg-pitch-center) 0%, var(--bg-pitch) 64%, var(--bg-pitch-edge) 100%);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
}

.pitch-lines {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  color: var(--pitch-line);
  pointer-events: none;
}

/* 빈 슬롯 */
.empty-slot {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 84px;
  display: grid;
  justify-items: center;
  gap: 4px;
}

.empty-pos {
  font-size: 0.75rem;
  font-weight: 700;
  color: rgba(255, 255, 255, 0.88);
  letter-spacing: 0.03em;
}

.empty-plus {
  width: 78px;
  height: 74px;
  border: 1.5px dashed rgba(255, 255, 255, 0.34);
  border-radius: 13px;
  background: rgba(255, 255, 255, 0.08);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  display: grid;
  place-items: center;
  color: rgba(255, 255, 255, 0.72);
  font-size: 1.25rem;
  font-weight: 500;
}

.empty-pill {
  font-size: 0.625rem;
  color: rgba(255, 255, 255, 0.82);
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(6px);
}

/* Apple 적응형 글래스 선수 카드 + 외부 가격 필 */
.slot-anchor {
  position: absolute;
  transform: translate(-50%, -50%);
  display: grid;
  justify-items: center;
  gap: 4px;
}

.pitch-node {
  width: 100px;
  min-height: 94px;
  padding: 7px 8px 6px;
  background: var(--pitch-card-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1.5px solid var(--pitch-card-border);
  border-radius: 13px;
  box-shadow: var(--pitch-card-shadow);
  display: grid;
  grid-template-rows: auto 1fr;
  align-content: space-between;
  text-align: left;
  cursor: pointer;
  color: var(--pitch-card-ink);
  transition: transform 160ms cubic-bezier(0.22, 1, 0.36, 1), border-color 160ms ease, box-shadow 160ms ease;
}

.pitch-node:hover {
  transform: translateY(-2px) scale(1.02);
  border-color: var(--accent-emerald-bright);
}

.pitch-node.selected {
  border: 2px solid var(--accent-emerald-bright);
  box-shadow: 0 0 0 3px var(--accent-emerald-ring), var(--pitch-card-shadow);
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 2px;
}

.head-left {
  display: grid;
  line-height: 0.95;
  gap: 2px;
}

.ovr {
  font-size: 1.3125rem;
  font-weight: 700;
  color: var(--pitch-card-ink);
}

.pos {
  font-size: 0.6875rem;
  font-weight: 700;
  color: var(--pitch-card-sub);
  letter-spacing: 0.02em;
}

.head-right {
  display: grid;
  justify-items: end;
  gap: 3px;
}

.pay-hex {
  position: relative;
  width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  color: var(--pitch-card-sub);
}

.hex-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.pay-num {
  position: relative;
  font-size: 0.5625rem;
  font-weight: 700;
  color: var(--pitch-card-ink);
  line-height: 1;
}

.grade-tag {
  padding: 0 4px;
  font-size: 0.625rem;
  line-height: 1.3;
}

.card-body {
  display: grid;
  align-self: end;
  gap: 1px;
  padding-top: 5px;
  margin-top: 4px;
  border-top: 1px solid var(--border-subtle);
  min-width: 0;
}

.season-tag {
  display: inline-block;
  width: fit-content;
  max-width: 100%;
  font-size: 0.5625rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  color: var(--accent-emerald);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.name {
  display: block;
  font-size: 0.75rem;
  font-weight: 700;
  color: var(--pitch-card-ink);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.off-tag {
  font-size: 0.625rem;
  font-weight: 600;
  color: var(--pitch-card-sub);
}

.sub-score {
  font-size: 0.625rem;
  font-weight: 700;
  color: var(--status-verified);
}

.price-pill {
  max-width: 148px;
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: rgba(0, 0, 0, 0.72);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  color: #f5f5f7;
  font-size: 0.625rem;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pitch-footer {
  margin-top: 0.6875rem;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.formation-tag {
  padding: 0.1875rem 0.625rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  background: var(--bg-shell);
  font-size: 0.8125rem;
  font-weight: 700;
  color: var(--ink-primary);
}

@media (max-width: 38rem) {
  .pitch {
    min-height: 35rem;
    aspect-ratio: 68 / 104;
  }
  .empty-slot {
    width: 60px;
    gap: 2px;
  }
  .empty-plus {
    width: 50px;
    height: 42px;
    font-size: 1rem;
  }
  .pitch-node {
    width: 70px;
    min-height: 66px;
    padding: 4px 5px;
    border-radius: 10px;
  }
  .ovr {
    font-size: 1rem;
  }
  .pos {
    font-size: 0.625rem;
  }
  .pay-hex {
    width: 18px;
    height: 18px;
  }
  .pay-num {
    font-size: 0.5rem;
  }
  .grade-tag {
    padding: 0 3px;
    font-size: 0.5625rem;
  }
  .name {
    font-size: 0.625rem;
  }
  .price-pill {
    max-width: 96px;
    font-size: 0.5625rem;
    padding: 1px 6px;
  }
}
</style>
