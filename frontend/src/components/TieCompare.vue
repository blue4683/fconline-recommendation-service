<script setup lang="ts">
/** 같은 OVR 합의 최저 비용 조합을 기본 스쿼드와 나란히 비교한다. 값은 파서가 검사한 것을 그대로 쓴다. */
import { computed } from 'vue';
import { paidPrice, type SquadRowV2, type SquadV2, type TieStatScores } from '../contracts/webAgentV2';
import { groupDigits, koreanUnits } from '../utils/format';

export type TieView = 'base' | 'lowest';

const props = defineProps<{
  base: SquadV2;
  lowest: SquadV2;
  /** 두 스쿼드 모두 계산할 수 있을 때만 있다. */
  scores?: TieStatScores;
  /** 팀컬러를 적용한 OVR 합으로 비교한 결과. */
  teamBasis: boolean;
}>();

/** 전술 보드·선수 표·선수 상세가 보이는 쪽. */
const view = defineModel<TieView>('view', { required: true });

const OPTIONS = [
  { id: 'base', label: '예산 활용' },
  { id: 'lowest', label: '최저 비용' },
] as const;

const squads = computed(() => [props.base, props.lowest]);

const ovrOf = (row: SquadRowV2): number => (props.teamBasis ? row.team_color_ovr! : row.raw_ovr);
const totalOvr = (squad: SquadV2): number => (props.teamBasis ? squad.team_color!.total_ovr : squad.total_ovr);

const summary = computed(() => {
  const owned = props.base.purchase_price !== undefined || props.lowest.purchase_price !== undefined;
  const rows = [
    {
      key: 'ovr',
      label: props.teamBasis ? '팀컬러 적용 OVR 합' : 'OVR 합',
      values: squads.value.map((squad) => ({ text: String(totalOvr(squad)), exact: undefined as string | undefined })),
    },
    {
      key: 'price',
      label: owned ? '구매 비용' : '비용',
      values: squads.value.map((squad) => {
        const paid = paidPrice(squad).toString();
        return { text: `${koreanUnits(paid)} BP`, exact: `${groupDigits(paid)} BP` };
      }),
    },
    {
      key: 'salary',
      label: '급여',
      values: squads.value.map((squad) => ({ text: groupDigits(squad.total_salary), exact: undefined })),
    },
  ];
  if (props.scores) {
    rows.push({
      key: 'score',
      label: '능력치 점수 (실험)',
      values: [props.scores.base, props.scores.lowest_cost].map((text) => ({ text, exact: undefined })),
    });
  }
  return rows;
});

/** 카드나 강화가 다른 자리만 적는다. */
const changed = computed(() => {
  const others = new Map(props.lowest.rows.map((row) => [row.slot, row]));
  const scores = new Map(props.scores?.slots.map((item) => [item.slot, item]) ?? []);
  return props.base.rows.flatMap((row) => {
    const other = others.get(row.slot)!;
    if (other.spid === row.spid && other.reinforce_level === row.reinforce_level) return [];
    const score = scores.get(row.slot);
    return [
      {
        slot: row.slot,
        players: [
          { option: OPTIONS[0].label, row, score: score?.base },
          { option: OPTIONS[1].label, row: other, score: score?.lowest_cost },
        ],
      },
    ];
  });
});
</script>

<template>
  <section class="tie" data-testid="tie-compare" aria-label="같은 OVR 합의 비용 비교">
    <table class="tie-table">
      <thead>
        <tr>
          <th scope="col" class="tie-item">항목</th>
          <th v-for="option in OPTIONS" :key="option.id" scope="col">
            <button type="button" :aria-pressed="view === option.id" :data-testid="`tie-view-${option.id}`" @click="view = option.id">
              {{ option.label }}
            </button>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="line in summary" :key="line.key" :data-testid="`tie-${line.key}`">
          <th scope="row">{{ line.label }}</th>
          <td v-for="(value, i) in line.values" :key="i" class="mono" :data-option="OPTIONS[i]!.label" :title="value.exact">
            {{ value.text }}
          </td>
        </tr>
      </tbody>
    </table>

    <h3 class="tie-why">왜 비싼가</h3>
    <table class="tie-table tie-changed" data-testid="tie-changed">
      <thead>
        <tr>
          <th scope="col" class="tie-item">자리</th>
          <th v-for="option in OPTIONS" :key="option.id" scope="col">{{ option.label }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in changed" :key="item.slot">
          <th scope="row">{{ item.slot }}</th>
          <td v-for="player in item.players" :key="player.option" :data-option="player.option">
            <strong>{{ player.row.name }} +{{ player.row.reinforce_level }}</strong>
            <span class="mono" :title="`${groupDigits(player.row.price)} BP`">
              {{ koreanUnits(player.row.price) }} BP<template v-if="player.row.owned"> · 보유</template>
            </span>
            <span class="mono">OVR {{ ovrOf(player.row) }}<template v-if="player.score"> · 점수 {{ player.score }}</template></span>
          </td>
        </tr>
      </tbody>
    </table>
    <p class="tie-note">
      OVR 합은 같습니다. 가격 차이에는 능력치뿐 아니라 키·체형·개인기·특성처럼 아직 수집하지 않은 정보가 반영됐을 수 있습니다.
    </p>
  </section>
</template>

<style scoped>
.tie {
  display: grid;
  gap: 0.625rem;
  padding: 0.9375rem 1.125rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  font-size: 0.8125rem;
}

.tie-table {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}

.tie-table th,
.tie-table td {
  padding: 0.4375rem 0.5625rem;
  border-top: 1px solid var(--border-subtle);
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
}

.tie-table thead th {
  border-top: 0;
  color: var(--ink-muted);
  font-weight: 600;
}

.tie-table th.tie-item {
  width: 8rem;
}

.tie-table th[scope='row'] {
  color: var(--ink-muted);
  font-weight: 600;
}

.tie-table td {
  color: var(--ink-primary);
}

.tie-table td > strong,
.tie-table td > span {
  display: block;
}

.tie-table td > span {
  font-size: 0.75rem;
  color: var(--ink-secondary);
}

.tie-table button {
  min-height: 2.25rem;
  width: 100%;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--bg-elevated);
  color: var(--ink-primary);
  font-weight: 600;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
}

.tie-table button:hover {
  background: var(--bg-hover);
}

.tie-table button[aria-pressed='true'] {
  background: var(--accent-emerald);
  border-color: transparent;
  color: var(--accent-emerald-ink);
  font-weight: 700;
}

.tie-why {
  margin: 0;
  font-size: 0.8125rem;
  font-weight: 700;
  color: var(--ink-primary);
}

.tie-note {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

/* 좁은 화면에서는 두 선택지를 위아래로 쌓고 값마다 이름을 붙인다. */
@media (max-width: 34rem) {
  .tie-table,
  .tie-table thead,
  .tie-table tbody {
    display: block;
  }

  .tie-table tr {
    display: grid;
    gap: 0.25rem;
    padding: 0.375rem 0;
    border-top: 1px solid var(--border-subtle);
  }

  .tie-table th,
  .tie-table td {
    padding: 0;
    border-top: 0;
  }

  .tie-table th.tie-item,
  /* 값마다 이름이 붙으므로 바뀐 자리 표의 머리글은 숨긴다. */
  .tie-table.tie-changed thead {
    display: none;
  }

  .tie-table td::before {
    content: attr(data-option) ' ';
    color: var(--ink-muted);
    font-size: 0.75rem;
  }
}
</style>
