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
        <polygon points="105,22 695,22 778,658 22,658" fill="none" stroke="currentColor" stroke-width="1.5" />
        <line x1="65" y1="330" x2="735" y2="330" stroke="currentColor" stroke-width="1.5" />
        <ellipse cx="400" cy="330" rx="96" ry="70" fill="none" stroke="currentColor" stroke-width="1.5" />
        <circle cx="400" cy="330" r="3.5" fill="currentColor" />
        <polygon points="260,22 540,22 555,108 245,108" fill="none" stroke="currentColor" stroke-width="1.5" />
        <polygon points="335,22 465,22 472,56 328,56" fill="none" stroke="currentColor" stroke-width="1.5" />
        <polygon points="220,545 580,545 605,658 195,658" fill="none" stroke="currentColor" stroke-width="1.5" />
        <polygon points="315,612 485,612 496,658 304,658" fill="none" stroke="currentColor" stroke-width="1.5" />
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
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: radial-gradient(ellipse at 50% 42%, var(--bg-pitch-center) 0%, var(--bg-pitch) 68%, #091b13 100%);
  border: 1px solid var(--border-subtle);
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
  font-size: 0.8125rem;
  font-weight: 700;
  color: #c5e3d3;
  letter-spacing: 0.04em;
}

.empty-plus {
  width: 78px;
  height: 76px;
  border: 1px dashed rgba(168, 224, 195, 0.34);
  border-radius: var(--radius-md);
  background: rgba(12, 29, 22, 0.65);
  display: grid;
  place-items: center;
  color: rgba(197, 227, 211, 0.7);
  font-size: 1.25rem;
  font-weight: 500;
}

.empty-pill {
  font-size: 0.625rem;
  color: #b7d7c6;
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  background: rgba(8, 20, 15, 0.82);
  border: 1px solid rgba(168, 224, 195, 0.2);
}

/* 다크 크롬 선수 카드 + 외부 가격 필 */
.slot-anchor {
  position: absolute;
  transform: translate(-50%, -50%);
  display: grid;
  justify-items: center;
  gap: 4px;
}

.pitch-node {
  width: 98px;
  height: 94px;
  padding: 6px 7px 5px;
  background: linear-gradient(165deg, #212c36 0%, #141b22 100%);
  border: 1px solid #354555;
  border-top: 2px solid #ca8a04;
  border-radius: var(--radius-md);
  display: grid;
  grid-template-rows: auto 1fr;
  align-content: space-between;
  text-align: left;
  cursor: pointer;
  color: var(--ink-primary);
  transition: transform 140ms ease, border-color 140ms ease, background-color 140ms ease;
}

.pitch-node[data-tier='platinum'] {
  border-top-color: #94a3b8;
}

.pitch-node:hover {
  border-color: #647b91;
  transform: translateY(-2px);
}

.pitch-node.selected {
  border: 2px solid var(--accent-emerald);
  background: linear-gradient(165deg, #1d352a 0%, #121d18 100%);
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
  font-size: 1.375rem;
  font-weight: 700;
  color: #ffffff;
}

.pos {
  font-size: 0.75rem;
  font-weight: 700;
  color: var(--ink-muted);
  letter-spacing: 0.04em;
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
  color: var(--ink-muted);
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
  color: var(--ink-primary);
  line-height: 1;
}

.grade-tag {
  padding: 0 3px;
  font-size: 0.625rem;
  line-height: 1.3;
}

.card-body {
  display: grid;
  align-self: end;
  gap: 1px;
  padding-top: 4px;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  min-width: 0;
}

.season-tag {
  display: inline-block;
  width: fit-content;
  max-width: 100%;
  font-size: 0.5625rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--accent-emerald);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.name {
  display: block;
  font-size: 0.75rem;
  font-weight: 700;
  color: #f8fafc;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.off-tag {
  font-size: 0.625rem;
  font-weight: 600;
  color: var(--text-muted, #cbd5e1);
}

.sub-score {
  font-size: 0.625rem;
  font-weight: 600;
  color: var(--status-verified);
}

.price-pill {
  max-width: 148px;
  padding: 1px 7px;
  border-radius: var(--radius-sm);
  background: rgba(11, 16, 20, 0.92);
  border: 1px solid #2b3a47;
  color: #e2e8f0;
  font-size: 0.625rem;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pitch-footer {
  margin-top: 0.625rem;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.formation-tag {
  padding: 0.125rem 0.5rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  font-size: 0.875rem;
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
    width: 68px;
    height: 66px;
    padding: 4px;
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
    padding: 0 2px;
    font-size: 0.5625rem;
  }
  .season-tag {
  display: inline-block;
  width: fit-content;
  max-width: 100%;
  font-size: 0.5625rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--accent-emerald);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.name {
    font-size: 0.625rem;
  }
  .price-pill {
    max-width: 96px;
    font-size: 0.5625rem;
    padding: 0 4px;
  }
}
</style>
