<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { CARD_STAT_LABELS, CARD_STAT_SPECS, type CardDetail, type StatGroup } from '../contracts/agentCard';
import type { FinalStatus, SquadRow } from '../contracts/webAgentV1';
import {
  groupSlots,
  isFinalV2,
  isScored,
  MULTI_FACTOR,
  OVR_VALUE,
  SCORE_LIMITS,
  scoreText,
  STAT_SCORE,
  type ConditionsV2,
  type FinalResultV2,
  type PlayerGroup,
  type ObjectiveStage,
  type SquadRowV2,
  type StageName,
  type StageStatus,
} from '../contracts/webAgentV2';
import { diagnosisText } from '../utils/diagnosis';
import type { AnyFinalResult, Outcome } from '../services/agentSession';
import type { CardFetcher, TeamColorFetcher } from '../services/cards';
import { BONUS_STAT_LABELS, TEAM_COLOR_CLUBS, type TeamColorCard } from '../contracts/teamColor';
import { bigIntRatioPercent, formatScore, formatTime, groupDigits, koreanUnits } from '../utils/format';
import { OBJECTIVE_COPY, placementLabel } from '../utils/objective';
import type { AdjustAction } from '../utils/adjustments';
import ActivitySpinner from './ActivitySpinner.vue';
import FormationPitch from './FormationPitch.vue';
import SquadTable from './SquadTable.vue';
import StretchPanel from './StretchPanel.vue';
import { canStretch } from '../utils/stretch';
import TieCompare, { type TieView } from './TieCompare.vue';

const props = defineProps<{
  outcome: Outcome;
  expired: boolean;
  observedAt?: string | null;
  fetchCard?: CardFetcher | null;
  fetchTeamColor?: TeamColorFetcher | null;
  /** 선수 지정을 쓸 수 없는 이유. */
  adjustBlocked?: string | null;
  /** 예산 확장 버튼을 쓸 수 있는 연결인지. */
  stretchAllowed?: boolean;
  stretchOutcome?: Outcome | null;
  stretchRunning?: boolean;
  stretchExpired?: boolean;
}>();

const emit = defineEmits<{ adjust: [action: AdjustAction]; stretch: [] }>();

/** 팀컬러 적용 전환. 다음 추천에도 유지하도록 부모가 가진다. */
const teamColorWanted = defineModel<boolean>('teamColor', { default: false });

type Tone = 'ok' | 'info' | 'warn' | 'bad';

const FIELD_LABELS: Record<string, string> = {
  price_cap: '예산',
  salary_cap: '급여 상한',
  team_color: '클럽',
  formation: '포메이션',
  allowed_reinforcements: '허용 강화',
  unsupported: '미지원 조건',
  player_rules: '선수 조건',
  focus: '공격 우선 조건',
  original: '원문',
  adjustments: '선수 지정',
};

const STATUS_COPY: Record<FinalStatus, { title: string; note: string | null; tone: Tone }> = {
  optimal: {
    title: '조건을 지키는 최적 스쿼드입니다',
    note: '주어진 합성 자료와 조건에서 OVR 합이 가장 높은 조합입니다. 실제 경기 성능을 보장하지 않습니다.',
    tone: 'ok',
  },
  feasible: {
    title: '조건을 지키는 스쿼드입니다. 최적인지는 확인하지 못했습니다',
    note: '제한 시간 안에 더 나은 조합이 없는지 증명하지 못했습니다.',
    tone: 'info',
  },
  needs_clarification: {
    title: '조건을 보완해 다시 요청해 주세요',
    note: '아래 사유를 고친 완전한 요청을 새로 보내면 됩니다. 이전 요청과 합치지 않습니다.',
    tone: 'warn',
  },
  infeasible: {
    title: '보유한 자료에서는 조건을 만족하는 스쿼드가 없습니다',
    note: '현재 합성 자료 기준의 결과이며, 조건 자체가 불가능하다는 뜻은 아닙니다.',
    tone: 'warn',
  },
  unknown: {
    title: '제한 시간 안에 결론을 내지 못했습니다',
    note: '해가 없다는 뜻이 아닙니다. 조건을 바꾸거나 다시 요청할 수 있습니다.',
    tone: 'warn',
  },
  data_expired: {
    title: '자료 기한이 지나 결과를 보여 줄 수 없습니다',
    note: '자료가 갱신된 뒤 다시 요청해 주세요.',
    tone: 'bad',
  },
  internal_error: {
    title: '서버 내부 오류로 결과를 만들지 못했습니다',
    note: '다시 시도하려면 요청을 새로 보내 주세요.',
    tone: 'bad',
  },
  llm_unavailable: {
    title: '언어 모델을 사용할 수 없어 요청을 처리하지 못했습니다',
    note: '다시 시도하려면 요청을 새로 보내 주세요.',
    tone: 'bad',
  },
};

const SELECTION_CHECK = '모델의 조건 선택을 검증하지 못해 추천하지 않았습니다';
const ERROR_TITLES: Record<string, string> = {
  selection_provider_error: '조건 추출 모델을 사용할 수 없어 요청을 처리하지 못했습니다',
  request_deadline: '응답 기한 안에 추천을 끝내지 못했습니다',
  invalid_selection: SELECTION_CHECK,
  candidate_set_mismatch: SELECTION_CHECK,
  invalid_context_selection: SELECTION_CHECK,
  unknown_candidate: SELECTION_CHECK,
  duplicate_candidate: SELECTION_CHECK,
  field_mismatch: SELECTION_CHECK,
  incomplete_coverage: SELECTION_CHECK,
  invalid_registry: SELECTION_CHECK,
  price_unavailable: '지금 가격을 확인할 수 없어 추천을 만들지 못했습니다',
  crawl_limit_reached: '오늘 확인할 수 있는 횟수를 모두 썼습니다',
  crawl_timeout: '가격을 확인하는 데 시간이 걸리고 있습니다',
};

const MULTI_NOTE: Partial<Record<FinalStatus, string>> = {
  optimal: '필드 OVR → GK OVR → 실험 다요소 점수 순서의 단계 목표를 확인한 조합입니다. 실험 점수이며 실제 경기 성능을 보장하지 않습니다.',
  feasible: '조건은 모두 지켰지만 일부 단계의 최적성은 제한 시간 안에 확인하지 못했습니다. 아래 단계 요약을 확인해 주세요.',
};

const STAT_NOTE: Partial<Record<FinalStatus, string>> = {
  optimal: '실험 능력치 점수로 필드를 먼저 채우고 남은 급여로 골키퍼를 고른 조합입니다. 실험 점수이며 실제 경기 성능을 보장하지 않습니다.',
  feasible: '조건은 모두 지켰지만 필드 우선·골키퍼 순서의 최적성은 제한 시간 안에 확인하지 못했습니다.',
};

const FOCUS_NOTE: Partial<Record<FinalStatus, string>> = {
  optimal: '필드 점수를 먼저 구한 뒤 5점까지 양보해 공격수 점수를 우선하고, 골키퍼를 고른 조합입니다. 실험 점수이며 실제 경기 성능을 보장하지 않습니다.',
  feasible: '조건은 모두 지켰지만 필드·공격·골키퍼 순서의 최적성은 제한 시간 안에 확인하지 못했습니다.',
};

const VALUE_NOTE: Partial<Record<FinalStatus, string>> = {
  optimal: 'OVR 합을 최댓값에서 3점까지 양보해 총비용을 가장 적게 한 조합입니다. 실험 방식이며 실제 경기 성능을 보장하지 않습니다.',
  feasible: '조건은 모두 지켰지만 비용 최소까지는 제한 시간 안에 확인하지 못했습니다.',
};

const STAGE_LABELS: Record<StageName, string> = {
  outfield_ovr: '필드 OVR 최대',
  gk_ovr: 'GK OVR',
  multi_factor: '다요소 합',
};

const STAGE_STATUS: Record<StageStatus, string> = {
  optimal: '최적 확인',
  incomplete: '시간 내 미확정',
  not_run: '실행 안 함',
};

const OBJECTIVE_UNAVAILABLE = {
  title: '고른 추천 방식을 지금 서버에서 사용할 수 없습니다',
  note: '서버가 실행 전에 요청을 거절했습니다. OVR 방식으로 바꾸거나 자동으로 다시 보내지 않습니다. 방식 목록을 다시 확인한 뒤 사용 가능한 방식을 골라 새로 보내 주세요.',
  tone: 'warn' as Tone,
};

const HTTP_COPY: Record<number, { title: string; note: string; tone: Tone }> = {
  409: {
    title: '다른 추천 요청이 진행 중입니다',
    note: '서버는 한 번에 한 요청만 처리합니다. 진행 중인 요청이 끝난 뒤 다시 보내 주세요. 자동으로 다시 보내지 않습니다.',
    tone: 'warn',
  },
  413: {
    title: '요청 본문이 서버 한도를 넘었습니다',
    note: '요청 문장을 줄여 다시 보내 주세요.',
    tone: 'warn',
  },
  422: {
    title: '서버가 요청 형식을 받지 않았습니다',
    note: '조건 해석 결과가 아니라 요청 자체가 거절된 것입니다. 새로고침 뒤에도 반복되면 웹과 서버의 계약 버전을 확인해야 합니다.',
    tone: 'bad',
  },
  403: {
    title: '이 화면의 주소가 서버 허용 목록에 없습니다',
    note: 'http://localhost:5173 또는 http://127.0.0.1:5173 개발 서버에서 연 화면만 요청을 보낼 수 있습니다.',
    tone: 'bad',
  },
  408: {
    title: '요청을 기한 안에 다 보내지 못했습니다',
    note: '네트워크 상태를 확인한 뒤 요청을 새로 보내 주세요.',
    tone: 'bad',
  },
  415: {
    title: '서버가 JSON이 아닌 요청을 거절했습니다',
    note: '요청이 JSON으로 전송되지 않았습니다. 웹과 서버의 계약 버전을 확인해야 합니다.',
    tone: 'bad',
  },
  503: {
    title: '추천 서버가 아직 준비되지 않았습니다',
    note: '모델 확인이 끝나지 않았거나 자료 기한이 지난 상태일 수 있습니다. 서버 준비 뒤 다시 보내 주세요.',
    tone: 'bad',
  },
};

const final = computed<AnyFinalResult | null>(() => (props.outcome.kind === 'final' ? props.outcome.result : null));
const v2 = computed<FinalResultV2 | null>(() => (final.value && isFinalV2(final.value) ? final.value : null));
const multi = computed(() => v2.value?.objective.id === MULTI_FACTOR);
/** 선수 점수를 보이는 방식(OVR이 아닌 방식). */
const scored = computed(() => v2.value !== null && isScored(v2.value.objective.id));
const teamBasis = computed(() => v2.value?.objective.ovr_basis === 'team_color');

/** 가성비가 최댓값에서 실제로 얼마를 양보했는지. 비교 기준이 없는 절약 금액은 적지 않는다. */
const valueSummary = computed(() => {
  const result = v2.value;
  const value = result?.objective.value;
  if (!result?.squad || !value || !showSquad.value) return null;
  const reached = teamBasis.value ? result.squad.team_color!.total_ovr : result.squad.total_ovr;
  const top = result.status === 'optimal' ? '최고' : '확인한 최고';
  const gap = value.max_ovr - reached;
  const label = teamBasis.value ? '팀컬러 적용 OVR 합' : 'OVR 합';
  return `${label} ${reached} · ${top} ${value.max_ovr}${gap === 0 ? '과 같음' : `보다 ${gap} 낮음`}`;
});
const objectiveCopy = computed(() => OBJECTIVE_COPY[v2.value?.objective.id ?? 'ovr']);
const scoreBarMax = computed(() => SCORE_LIMITS[v2.value?.objective.id === STAT_SCORE ? 'stat_score' : 'gk_priority_multi_factor'].row);
const showSquad = computed(() => final.value?.squad != null && !props.expired);

/** 같은 OVR 합의 최저 비용 비교. 보이는 스쿼드를 바꿔도 결과 자체는 바뀌지 않는다. */
const tie = computed(() => (showSquad.value ? (v2.value?.tie ?? null) : null));
const lowest = computed(() => (tie.value?.status === 'found' ? tie.value : null));
const tieView = ref<TieView>('base');
const shownSquad = computed(() =>
  tieView.value === 'lowest' && lowest.value ? lowest.value.squad : (final.value?.squad ?? null),
);
const diagnosis = computed(() => {
  const result = v2.value;
  if (!result?.diagnosis || !result.conditions || props.expired) return null;
  return diagnosisText(result.diagnosis, result.conditions);
});

const selectedSlot = ref<string | null>(null);

type CardPanelState =
  | { kind: 'idle' }
  | { kind: 'loading'; key: string }
  | { kind: 'ok'; key: string; card: CardDetail }
  | { kind: 'error'; key: string; message: string };

const cardCache = ref<Record<string, CardDetail>>({});
const cardState = ref<CardPanelState>({ kind: 'idle' });
let cardAbort: AbortController | null = null;
let cardGen = 0;

onUnmounted(() => {
  cardAbort?.abort();
  cardAbort = null;
});

watch(
  () => final.value,
  () => {
    cardCache.value = {};
    tieView.value = 'base';
  },
);

watch(
  () => final.value?.squad?.rows,
  (rows) => {
    if (!rows || rows.length === 0) {
      selectedSlot.value = null;
      return;
    }
    const preferred = rows.find((r) => r.slot === 'ST') ?? rows[rows.length - 1] ?? rows[0];
    selectedSlot.value = preferred?.slot ?? null;
  },
  { immediate: true },
);

const selectedPlayer = computed<(SquadRow | SquadRowV2) | null>(() => {
  const rows = shownSquad.value?.rows;
  if (!rows || !showSquad.value) return null;
  return rows.find((r) => r.slot === selectedSlot.value) ?? rows[0] ?? null;
});

watch(
  [selectedPlayer, () => props.fetchCard],
  async ([player, fetcher]) => {
    cardAbort?.abort();
    cardAbort = null;
    const gen = ++cardGen;
    if (!player) {
      cardState.value = { kind: 'idle' };
      return;
    }
    const key = `${player.spid}:${player.reinforce_level}`;
    const cached = cardCache.value[key];
    if (cached) {
      cardState.value = { kind: 'ok', key, card: cached };
      return;
    }
    if (!fetcher) {
      cardState.value = { kind: 'idle' };
      return;
    }
    cardState.value = { kind: 'loading', key };
    const controller = new AbortController();
    cardAbort = controller;
    try {
      const res = await fetcher(player.spid, player.reinforce_level, controller.signal);
      if (gen !== cardGen || controller.signal.aborted) return;
      if (res.kind === 'ok') {
        cardCache.value = { ...cardCache.value, [key]: res.card };
        cardState.value = { kind: 'ok', key, card: res.card };
      } else if (res.kind === 'error') {
        cardState.value = { kind: 'error', key, message: res.message };
      } else if (res.kind === 'unreachable') {
        cardState.value = { kind: 'error', key, message: '서버에 연결하지 못해 선수 상세를 불러오지 못했습니다.' };
      } else {
        cardState.value = { kind: 'error', key, message: res.detail };
      }
    } catch (error) {
      if (gen !== cardGen || controller.signal.aborted) return;
      cardState.value = {
        kind: 'error',
        key,
        message: error instanceof Error ? error.message : '선수 상세 조회 중 오류가 발생했습니다.',
      };
    }
  },
  { immediate: true },
);

const activeCard = computed<CardDetail | null>(() => {
  if (cardState.value.kind !== 'ok' || !selectedPlayer.value) return null;
  const key = `${selectedPlayer.value.spid}:${selectedPlayer.value.reinforce_level}`;
  return cardState.value.key === key ? cardState.value.card : null;
});

const cardSeasons = computed<Record<string, string | null>>(() => {
  const out: Record<string, string | null> = {};
  for (const [k, card] of Object.entries(cardCache.value)) {
    out[k] = card.season;
  }
  return out;
});

const cardPositionOvrs = computed<{ pos: string; ovr: number }[]>(() => {
  const card = activeCard.value;
  if (!card) return [];
  const seen = new Set<string>();
  const out: { pos: string; ovr: number }[] = [];
  for (const pos of card.positions) {
    const ovr = card.position_ovr[pos];
    if (typeof ovr === 'number') {
      seen.add(pos);
      out.push({ pos, ovr });
    }
  }
  for (const [pos, ovr] of Object.entries(card.position_ovr)) {
    if (!seen.has(pos)) out.push({ pos, ovr });
  }
  return out;
});

const cardStatGroups = computed<{ group: StatGroup | '기타 능력치'; items: { key: string; label: string; value: number }[] }[]>(() => {
  const card = activeCard.value;
  if (!card) return [];
  const groupsOrder: StatGroup[] = ['공격 · 패스', '스피드 · 피지컬', '수비', 'GK'];
  const knownKeys = new Set<string>();
  const result: { group: StatGroup | '기타 능력치'; items: { key: string; label: string; value: number }[] }[] = [];
  for (const group of groupsOrder) {
    const items: { key: string; label: string; value: number }[] = [];
    for (const spec of CARD_STAT_SPECS) {
      if (spec.group !== group) continue;
      knownKeys.add(spec.key);
      if (Object.prototype.hasOwnProperty.call(card.stats, spec.key)) {
        items.push({ key: spec.key, label: spec.label, value: card.stats[spec.key]! });
      }
    }
    if (items.length > 0) result.push({ group, items });
  }
  const extra: { key: string; label: string; value: number }[] = [];
  for (const [key, value] of Object.entries(card.stats)) {
    if (!knownKeys.has(key)) extra.push({ key, label: key, value });
  }
  if (extra.length > 0) result.push({ group: '기타 능력치', items: extra });
  return result;
});

const activeCardStatCount = computed(() => (activeCard.value ? Object.keys(activeCard.value.stats).length : 0));

function footDisplay(card: CardDetail): string {
  if (card.left_foot === null && card.right_foot === null) return '미상';
  return `L${card.left_foot ?? '-'} / R${card.right_foot ?? '-'}`;
}

const teamColor = computed(() => {
  // v1 스쿼드에는 팀컬러 필드가 없다.
  const squad = shownSquad.value as Partial<NonNullable<FinalResultV2['squad']>> | null;
  return showSquad.value ? (squad?.team_color ?? null) : null;
});
const colorOn = computed(() => teamColorWanted.value && teamColor.value !== null);

/** 보너스 규칙이 없는 클럽. 전환 버튼이 없는 이유를 오류가 아닌 안내로 적는다. */
const clubWithoutColor = computed(() => {
  const club = final.value?.conditions?.team_color;
  return showSquad.value && !teamColor.value && club && !TEAM_COLOR_CLUBS.includes(club) ? club : null;
});

const colorSummary = computed(() => {
  const c = teamColor.value;
  if (!c) return '';
  return [
    `${c.club.name} ${c.club.tier}단계(${c.club.members}명)`,
    ...c.enhancements.map((e) => `${e.name} ${e.tier}단계(${e.min_level}강 이상 ${e.members}명)`),
  ].join(' · ');
});

type TeamColorState =
  | { kind: 'idle' }
  | { kind: 'ok'; key: string; card: TeamColorCard }
  | { kind: 'error'; key: string; message: string };

const colorState = ref<TeamColorState>({ kind: 'idle' });
let colorAbort: AbortController | null = null;

onUnmounted(() => colorAbort?.abort());

const colorQuery = computed(() => {
  const player = selectedPlayer.value;
  const color = teamColor.value;
  const rows = shownSquad.value?.rows;
  if (!colorOn.value || !player || !color || !rows) return null;
  return {
    spid: player.spid,
    level: player.reinforce_level,
    club: color.club.name,
    members8: rows.filter((r) => r.reinforce_level >= 8).length,
    members11: rows.filter((r) => r.reinforce_level >= 11).length,
  };
});

watch(
  [() => JSON.stringify(colorQuery.value), () => props.fetchTeamColor],
  async () => {
    colorAbort?.abort();
    colorAbort = null;
    colorState.value = { kind: 'idle' };
    const query = colorQuery.value;
    const fetcher = props.fetchTeamColor;
    if (!query || !fetcher) return;
    const key = `${query.spid}:${query.level}`;
    const controller = new AbortController();
    colorAbort = controller;
    try {
      const res = await fetcher(query, controller.signal);
      if (controller.signal.aborted) return;
      colorState.value = res.kind === 'ok' ? { kind: 'ok', key, card: res.card } : { kind: 'error', key, message: res.message };
    } catch {
      if (!controller.signal.aborted) {
        colorState.value = { kind: 'error', key, message: '팀컬러 적용 능력치를 불러오지 못했습니다.' };
      }
    }
  },
  { immediate: true },
);

/** 지금 보이는 선수의 팀컬러 상세. 규칙 버전이 스쿼드와 다르면 섞지 않는다. */
const colorCard = computed<TeamColorCard | null>(() => {
  const state = colorState.value;
  const player = selectedPlayer.value;
  if (state.kind !== 'ok' || !player || !colorOn.value) return null;
  if (state.key !== `${player.spid}:${player.reinforce_level}`) return null;
  return state.card.rules_version === teamColor.value?.rules_version ? state.card : null;
});

function statValue(key: string, base: number): number {
  return colorCard.value?.stats[key] ?? base;
}

function playerOvr(row: SquadRow | SquadRowV2): number {
  return colorOn.value && 'team_color_ovr' in row ? row.team_color_ovr! : row.raw_ovr;
}

function statLabel(key: string): string {
  return CARD_STAT_LABELS[key] ?? BONUS_STAT_LABELS[key] ?? key;
}

const pinnedSlots = computed(() => v2.value?.conditions?.adjustments?.pin?.map((p) => p.slot) ?? []);

function adjust(type: 'person' | 'card' | 'pin' | 'owned'): void {
  const player = selectedPlayer.value;
  if (!player) return;
  const { name, spid, person_id, reinforce_level, slot } = player;
  if (type === 'person') emit('adjust', { type: 'exclude', scope: 'person', id: person_id, name });
  else if (type === 'card') emit('adjust', { type: 'exclude', scope: 'card', id: spid, name });
  else if (type === 'pin') emit('adjust', { type: 'pin', slot, spid, reinforce_level, name });
  else emit('adjust', { type: 'owned', spid, reinforce_level, name });
}

function selectPlayer(slot: string): void {
  selectedSlot.value = slot;
}

function barPercent(value: number, max: number): number {
  if (max <= 0 || value <= 0) return 0;
  return Math.min(100, Math.round((value / max) * 100));
}

function selectedScoreUnits(row: SquadRow | SquadRowV2): number | null {
  return 'score_units' in row && typeof row.score_units === 'number' ? row.score_units : null;
}

function selectedScoreText(row: SquadRow | SquadRowV2): string | null {
  return 'score' in row && typeof row.score === 'string' ? row.score : null;
}

function stageValue(stage: ObjectiveStage): string {
  if (stage.value === null) return '—';
  return stage.name === 'multi_factor' ? `${scoreText(stage.value)}점` : String(stage.value);
}

const header = computed<{ title: string; note: string | null; tone: Tone; detail?: string }>(() => {
  const o = props.outcome;
  switch (o.kind) {
    case 'final':
      if (props.expired) {
        return {
          title: '이 추천은 기한이 지났습니다',
          note: '만료된 결과는 현재 추천으로 쓸 수 없습니다. 필요하면 요청을 새로 보내 주세요.',
          tone: 'bad',
          detail: o.result.snapshot?.valid_until ? `유효 기한 ${formatTime(o.result.snapshot.valid_until)}` : undefined,
        };
      }
      const copy = STATUS_COPY[o.result.status];
      if (isFinalV2(o.result) && o.result.objective.id === MULTI_FACTOR && MULTI_NOTE[o.result.status]) {
        return { ...copy, note: MULTI_NOTE[o.result.status]! };
      }
      if (isFinalV2(o.result) && o.result.objective.id === STAT_SCORE && STAT_NOTE[o.result.status]) {
        const notes = o.result.conditions?.focus ? FOCUS_NOTE : STAT_NOTE;
        return { ...copy, note: notes[o.result.status]! };
      }
      if (isFinalV2(o.result) && o.result.objective.id === OVR_VALUE && VALUE_NOTE[o.result.status]) {
        return { ...copy, note: VALUE_NOTE[o.result.status]! };
      }
      if (isFinalV2(o.result) && o.result.objective.ovr_basis && o.result.status === 'optimal') {
        return { ...copy, note: '팀컬러를 적용한 OVR 합이 가장 높은 조합입니다. 실제 경기 성능을 보장하지 않습니다.' };
      }
      if (o.result.data_mode === 'observed' && o.result.status === 'optimal') {
        return { ...copy, note: '관측 자료와 조건에서 OVR 합이 가장 높은 조합입니다. 실제 경기 성능을 보장하지 않습니다.' };
      }
      if (o.result.data_mode === 'observed' && o.result.status === 'infeasible') {
        return {
          ...copy,
          note: '보유한 관측 자료 기준의 결과입니다. 수집하지 않은 클럽이나 누락된 자료가 있을 수 있으며, 게임 전체에서 불가능하다는 뜻은 아닙니다.',
        };
      }
      return copy;
    case 'server_error':
      return { title: ERROR_TITLES[o.code] ?? '추천 중 오류가 발생했습니다', note: o.message, tone: 'bad', detail: `오류 코드 ${o.code}` };
    case 'protocol_error':
      return {
        title: '서버 응답이 약속한 형식과 달라 결과를 표시하지 않습니다',
        note: '다시 시도하려면 요청을 새로 보내 주세요.',
        tone: 'bad',
        detail: o.detail,
      };
    case 'transport_error': {
      if (o.status === 409 && o.code === 'objective_unavailable') {
        return { ...OBJECTIVE_UNAVAILABLE, detail: 'HTTP 409 objective_unavailable' };
      }
      const http = o.status === undefined ? undefined : HTTP_COPY[o.status];
      if (http) return { ...http, detail: `HTTP ${o.status}` };
      return { title: '서버와 통신하지 못했습니다', note: o.detail, tone: 'bad' };
    }
    case 'aborted':
      return { title: '요청 읽기를 멈췄습니다', note: '서버 계산이 함께 취소되었는지는 알 수 없습니다.', tone: 'warn' };
  }
  return { title: '', note: null, tone: 'info' };
});

function groupLabel(formation: string, group: PlayerGroup): string {
  const name = group === 'attackers' ? '공격수' : '공격수·2선';
  return `${name}(${groupSlots(formation, group).join('·')})`;
}

/** 공격 우선 대상 자리의 급여·비용 합과 전체 대비 비율. 행의 값만 BigInt로 더한다. */
const focusSummary = computed(() => {
  const result = v2.value;
  const focus = result?.conditions?.focus;
  if (!result?.squad || !result.conditions || !focus || !showSquad.value) return null;
  const slots = groupSlots(result.conditions.formation, focus.group);
  const rows = result.squad.rows.filter((r) => slots.includes(r.slot));
  const sum = (key: 'salary' | 'price') => rows.reduce((total, r) => total + BigInt(r[key]), 0n).toString();
  const salary = sum('salary');
  const price = sum('price');
  return {
    label: groupLabel(result.conditions.formation, focus.group),
    salary: groupDigits(salary),
    totalSalary: groupDigits(result.squad.total_salary),
    salaryPercent: bigIntRatioPercent(salary, result.squad.total_salary),
    price: koreanUnits(price),
    priceExact: groupDigits(price),
    totalPrice: koreanUnits(result.squad.total_price),
    pricePercent: bigIntRatioPercent(price, result.squad.total_price),
  };
});

const ADJUSTMENT_LABELS = { exclude: '제외', pin: '고정', owned: '보유' } as const;

function conditionLines(c: ConditionsV2) {
  const extra = [
    ...(c.player_rules ?? []).map((rule) => ({
      label: '선수 조건',
      value: `${groupLabel(c.formation, rule.group)} 약발 ${rule.min} 이상`,
      exact: null,
    })),
    ...(['exclude', 'pin', 'owned'] as const)
      .filter((key) => c.adjustments?.[key])
      .map((key) => ({ label: ADJUSTMENT_LABELS[key], value: `${c.adjustments![key]!.length}건`, exact: null })),
    ...(c.focus ? [{ label: '우선 조건', value: `${groupLabel(c.formation, c.focus.group)} 점수 우선`, exact: null }] : []),
  ];
  return [
    { label: '예산', value: `${koreanUnits(c.price_cap)} BP`, exact: `${groupDigits(c.price_cap)} BP` },
    { label: '급여 상한', value: groupDigits(c.salary_cap), exact: null },
    { label: '클럽', value: c.team_color, exact: null },
    { label: '포메이션', value: c.formation, exact: null },
    { label: '허용 강화', value: c.allowed_reinforcements.map((l) => `${l}강`).join(', '), exact: null },
    ...extra,
  ];
}

function versionText(v: Record<string, string>): string {
  return Object.entries(v)
    .map(([k, value]) => `${k} ${value}`)
    .join(', ');
}
</script>

<template>
  <section class="result" :data-tone="header.tone" aria-live="polite" data-testid="result">
    <header class="report-header">
      <div class="report-title-row">
        <h2 class="headline" data-testid="result-title">{{ header.title }}</h2>
        <span v-if="final && !expired" class="mode-tag" data-testid="result-data-mode">
          {{ final.data_mode === 'observed' ? '넥슨 데이터센터 관측 자료 · 참고가격' : '합성 가상 리그 자료 · 가상 선수' }}
        </span>
      </div>
      <p v-if="header.note" class="note">{{ header.note }}</p>
      <p v-if="header.detail" class="detail mono">{{ header.detail }}</p>
    </header>

    <template v-if="final && !expired">
      <div v-if="v2" class="objective-line" data-testid="result-objective">
        <span class="obj-item">
          <strong>{{ objectiveCopy.name }}</strong>
          <span v-if="v2.objective.id !== 'ovr'" class="badge">실험</span>
        </span>
        <span v-if="scored && v2.squad?.total_score" class="mono score-badge">
          {{ objectiveCopy.totalName }} <strong data-testid="summary-score">{{ v2.squad.total_score }}</strong>
        </span>
        <span v-if="v2.objective.policy" class="obj-policy mono" data-testid="result-policy">
          {{ objectiveCopy.policyName }} {{ v2.objective.policy.policy_id }} ({{ v2.objective.policy.version.slice(0, 12) }})
        </span>
      </div>

      <p v-if="valueSummary" class="focus-summary" data-testid="value-summary">
        <span class="mono">{{ valueSummary }}</span>
      </p>

      <p v-if="focusSummary" class="focus-summary" data-testid="focus-summary">
        <strong>{{ focusSummary.label }}</strong>
        <span class="mono">급여 {{ focusSummary.salary }} / {{ focusSummary.totalSalary }} ({{ focusSummary.salaryPercent }}%)</span>
        <span class="mono" :title="`${focusSummary.priceExact} BP`">비용 {{ focusSummary.price }} / {{ focusSummary.totalPrice }} BP ({{ focusSummary.pricePercent }}%)</span>
        <span>급여·비용이 늘어나는 것은 보장하지 않습니다.</span>
      </p>

      <p v-if="diagnosis" class="diagnosis" data-testid="diagnosis">{{ diagnosis }}</p>
      <div v-if="v2?.data_notice && !expired" class="data-notice-list" data-testid="data-notice">
        <p v-if="v2.data_notice.unpriced_cards" class="data-notice">
          가격을 확인하지 못한 카드 {{ v2.data_notice.unpriced_cards }}장을 빼고 추천했습니다.
        </p>
        <p v-if="v2.data_notice.unchecked_cards" class="data-notice">
          상세를 확인하지 못한 카드 {{ v2.data_notice.unchecked_cards }}장을 빼고 추천했습니다.
        </p>
      </div>

      <TieCompare
        v-if="lowest && v2?.squad"
        v-model:view="tieView"
        :base="v2.squad"
        :lowest="lowest.squad"
        :scores="lowest.stat_scores"
        :team-basis="teamBasis"
      />
      <p v-else-if="tie" class="tie-line" data-testid="tie-line">
        {{ tie.status === 'same' ? '같은 OVR 합에서 더 싼 조합이 없습니다.' : '최저 비용 조합은 확인하지 못했습니다.' }}
      </p>

      <ul v-if="final.issues.length" class="issues" data-testid="issues">
        <li v-for="(issue, i) in final.issues" :key="i">
          <span class="issue-field">{{ FIELD_LABELS[issue.field] ?? issue.field }}</span>
          <span>{{ issue.message }}</span>
        </li>
      </ul>

      <div v-if="final.status === 'needs_clarification'" class="supported-line">
        <p>지원 클럽: {{ final.supported.clubs.join(', ') }}</p>
        <p>지원 포메이션: {{ final.supported.formations.join(', ') }}</p>
        <p>추천 강화: {{ final.supported.reinforcements.map((l) => `${l}강`).join(', ') }}</p>
      </div>

      <div v-if="teamColor" class="team-color-bar" data-testid="team-color-bar">
        <div class="team-color-toggle" role="group" aria-label="능력치 표시 방식">
          <button type="button" :aria-pressed="!colorOn" data-testid="team-color-off" @click="teamColorWanted = false">기본</button>
          <button type="button" :aria-pressed="colorOn" data-testid="team-color-on" @click="teamColorWanted = true">팀컬러 적용</button>
        </div>
        <p data-testid="team-color-summary">{{ colorSummary }}</p>
        <p class="team-color-note">
          {{ teamBasis ? '팀컬러를 적용한 OVR로 골랐습니다.' : '추천은 기본 능력치로 골랐습니다.' }}<template v-if="colorOn"> 팀컬러 OVR은 세부 능력치 보너스를 제외한 값입니다.</template>
        </p>
      </div>
      <p v-else-if="clubWithoutColor" class="team-color-note" data-testid="team-color-none">
        {{ clubWithoutColor }} 팀컬러 보너스는 아직 지원하지 않습니다. 추천과 표시 능력치는 기본값입니다.
      </p>

      <!-- 넓은 전술 보드 (좌) + 통합 다크 스카우팅 인스펙터 (우) -->
      <StretchPanel
        v-if="stretchAllowed && v2 && !expired && canStretch(v2)"
        :base="v2"
        :outcome="stretchOutcome ?? null"
        :running="stretchRunning ?? false"
        :expired="stretchExpired ?? false"
        @ask="emit('stretch')"
      />

      <div v-if="showSquad && shownSquad && final.conditions" class="squad-layout">
        <FormationPitch
          class="pitch-col"
          :formation="final.conditions.formation"
          :rows="shownSquad.rows"
          :selected-slot="selectedSlot"
          :show-score="scored"
          :team-color="colorOn"
          :card-seasons="cardSeasons"
          :pinned-slots="pinnedSlots"
          @select="selectPlayer"
        />

        <aside class="inspector-panel">
          <section v-if="selectedPlayer" class="drawer" data-testid="scouting-drawer" aria-label="선택 선수 스카우팅 상세">
            <div class="drawer-head">
              <div class="drawer-title">
                <span class="slot-pill display-num">{{ selectedPlayer.slot }}</span>
                <span v-if="activeCard?.season" class="season-pill mono" data-testid="card-season">{{ activeCard.season }}</span>
                <h3 class="player-name">{{ selectedPlayer.name }}</h3>
                <span class="grade-tag" :data-tier="selectedPlayer.reinforce_level >= 8 ? 'platinum' : 'gold'">
                  +{{ selectedPlayer.reinforce_level }}
                </span>
              </div>
              <span class="mono ids">spid {{ selectedPlayer.spid }} · id {{ selectedPlayer.person_id }}</span>
            </div>

            <div class="adjust-actions" role="group" :aria-label="`${selectedPlayer.name} 지정`" data-testid="drawer-adjust">
              <button type="button" :disabled="!!adjustBlocked" data-testid="exclude-person" @click="adjust('person')">제외(모든 시즌)</button>
              <button type="button" :disabled="!!adjustBlocked" data-testid="exclude-card" @click="adjust('card')">이 카드만 제외</button>
              <button type="button" :disabled="!!adjustBlocked" data-testid="pin-slot" @click="adjust('pin')">이 자리에 고정</button>
              <button type="button" :disabled="!!adjustBlocked" data-testid="mark-owned" @click="adjust('owned')">보유</button>
            </div>
            <p v-if="adjustBlocked" class="drawer-honesty">{{ adjustBlocked }}</p>

            <div class="stat-bars">
              <div class="stat-row">
                <span class="stat-name">포지션 OVR</span>
                <span class="stat-track"><span class="stat-fill" :style="{ width: `${barPercent(playerOvr(selectedPlayer), 150)}%` }" /></span>
                <span class="stat-val display-num" data-testid="drawer-ovr">
                  {{ playerOvr(selectedPlayer) }}<small v-if="playerOvr(selectedPlayer) !== selectedPlayer.raw_ovr" class="gain">+{{ playerOvr(selectedPlayer) - selectedPlayer.raw_ovr }}</small>
                </span>
              </div>
              <div class="stat-row">
                <span class="stat-name">성능 (OVR/2)</span>
                <span class="stat-track"><span class="stat-fill" :style="{ width: `${barPercent(selectedPlayer.performance, 75)}%` }" /></span>
                <span class="stat-val mono">{{ formatScore(selectedPlayer.performance) }}</span>
              </div>
              <div v-if="scored && selectedScoreText(selectedPlayer)" class="stat-row">
                <span class="stat-name">{{ objectiveCopy.scoreName }}</span>
                <span class="stat-track">
                  <span
                    class="stat-fill gold"
                    :style="{ width: `${barPercent(selectedScoreUnits(selectedPlayer) ?? 0, scoreBarMax)}%` }"
                  />
                </span>
                <span class="stat-val mono">{{ selectedScoreText(selectedPlayer) }}</span>
              </div>
            </div>

            <dl class="drawer-meta">
              <div>
                <dt>급여</dt>
                <dd class="mono">{{ groupDigits(activeCard?.salary ?? selectedPlayer.salary) }}</dd>
              </div>
              <div>
                <dt>가격</dt>
                <dd class="mono">
                  {{ koreanUnits(selectedPlayer.price) }} BP ({{ groupDigits(selectedPlayer.price) }})<template v-if="'owned' in selectedPlayer && selectedPlayer.owned"> · 보유</template>
                </dd>
              </div>
              <div v-if="'assumed_trait' in selectedPlayer && selectedPlayer.assumed_trait">
                <dt>특성 가정</dt>
                <dd data-testid="drawer-assumed-trait">8강에서 {{ selectedPlayer.assumed_trait }}을(를) 고른 것으로 계산</dd>
              </div>
              <div>
                <dt>배치 · 클럽</dt>
                <dd>{{ placementLabel(selectedPlayer.placement_type, '기본 포지션') }} · {{ final.conditions.team_color }}</dd>
              </div>
              <template v-if="activeCard">
                <div>
                  <dt>시즌</dt>
                  <dd class="mono" data-testid="card-season-meta">{{ activeCard.season ?? '시즌 미상' }}</dd>
                </div>
                <div>
                  <dt>양발</dt>
                  <dd class="mono" data-testid="card-feet">{{ footDisplay(activeCard) }}</dd>
                </div>
              </template>
              <div v-if="observedAt || final.snapshot || activeCard">
                <dt>기준 시각</dt>
                <dd class="mono">
                  <template v-if="activeCard">카드 관측 {{ formatTime(activeCard.observed_at) }}</template>
                  <template v-else-if="observedAt">시세 관측 {{ formatTime(observedAt) }}<template v-if="final.snapshot"> · </template></template>
                  <template v-if="!activeCard && final.snapshot">요청 {{ formatTime(final.snapshot.t0) }}</template>
                </dd>
              </div>
            </dl>

            <div v-if="cardState.kind === 'loading'" class="card-status mono" data-testid="card-loading">
              <ActivitySpinner :size="14" />
              <span>세부 능력치를 불러오는 중입니다…</span>
            </div>
            <div v-else-if="cardState.kind === 'error'" class="card-error" data-testid="card-error" role="status">
              {{ cardState.message }}
            </div>
            <div v-else-if="activeCard" class="card-detail" data-testid="card-detail">
              <div v-if="cardPositionOvrs.length" class="pos-ovrs" aria-label="포지션별 OVR">
                <span v-for="item in cardPositionOvrs" :key="item.pos" class="pos-ovr-chip mono">
                  <strong>{{ item.pos }}</strong> {{ colorCard?.position_ovr[item.pos] ?? item.ovr }}
                </span>
              </div>

              <div v-if="cardStatGroups.length" class="detail-groups">
                <div v-for="grp in cardStatGroups" :key="grp.group" class="stat-group">
                  <h4 class="group-title">{{ grp.group }}</h4>
                  <ul class="stat-grid">
                    <li v-for="stat in grp.items" :key="stat.key" class="stat-item" :data-stat="stat.key">
                      <span class="s-label">{{ stat.label }}</span>
                      <span class="stat-track compact">
                        <span class="stat-fill" :style="{ width: `${barPercent(statValue(stat.key, stat.value), 160)}%` }" />
                      </span>
                      <span class="s-val mono">
                        {{ statValue(stat.key, stat.value) }}<small v-if="statValue(stat.key, stat.value) !== stat.value" class="gain">+{{ statValue(stat.key, stat.value) - stat.value }}</small>
                      </span>
                    </li>
                  </ul>
                </div>
              </div>
              <p v-else class="drawer-honesty">표시할 세부 능력치가 현재 카드 응답에 없습니다.</p>
              <ul v-if="colorCard?.missing_stats.length" class="drawer-honesty" data-testid="team-color-missing">
                <li v-for="key in colorCard.missing_stats" :key="key">
                  {{ statLabel(key) }} +{{ colorCard.club.stats[key] }} (기본값 미수집)
                </li>
              </ul>
              <p v-if="colorOn && colorState.kind === 'error'" class="card-error" role="status" data-testid="team-color-error">
                {{ colorState.message }} 세부 능력치는 기본값입니다.
              </p>
              <p v-if="activeCardStatCount > 0 && activeCardStatCount < CARD_STAT_SPECS.length" class="drawer-honesty">
                강화 증분이 관측되지 않은 일부 능력치는 제외되었습니다.
              </p>
            </div>
            <p v-else-if="!props.fetchCard" class="drawer-honesty">
              세부 능력치 조회는 연결된 스튜디오에서 선수를 선택하면 불러옵니다.
            </p>
          </section>

          <dl class="conditions-list">
            <div v-for="line in conditionLines(final.conditions)" :key="line.label">
              <dt>{{ line.label }}</dt>
              <dd class="mono" :title="line.exact ?? undefined">{{ line.value }}</dd>
            </div>
          </dl>

          <section v-if="v2 && v2.objective.stages.length" class="stages" data-testid="stages">
            <h3 class="data-label">CP-SAT STAGES</h3>
            <ol>
              <li v-for="stage in v2.objective.stages" :key="stage.name" :data-stage="stage.name" :data-status="stage.status">
                <span class="stage-name">{{ STAGE_LABELS[stage.name] }}</span>
                <span class="stage-status">{{ STAGE_STATUS[stage.status] }}</span>
                <span class="stage-value mono">{{ stageValue(stage) }}</span>
              </li>
            </ol>
          </section>

          <div v-if="final.answer" class="answer">
            <p data-testid="answer">{{ final.answer }}</p>
            <p class="source">
              {{ final.narration_source === 'llm_checked' ? '언어 모델이 쓰고 표의 수치와 대조한 설명입니다.' : '정해진 문장 틀로 만든 설명입니다.' }}
            </p>
          </div>
        </aside>
      </div>

      <template v-else>
        <dl v-if="final.conditions" class="conditions-list inline">
          <div v-for="line in conditionLines(final.conditions)" :key="line.label">
            <dt>{{ line.label }}</dt>
            <dd class="mono">{{ line.value }}</dd>
          </div>
        </dl>
        <div v-if="final.answer" class="answer">
          <p data-testid="answer">{{ final.answer }}</p>
          <p class="source">
            {{ final.narration_source === 'llm_checked' ? '언어 모델이 쓰고 표의 수치와 대조한 설명입니다.' : '정해진 문장 틀로 만든 설명입니다.' }}
          </p>
        </div>
      </template>

      <SquadTable
        v-if="showSquad && shownSquad"
        :squad="shownSquad"
        :scores="scored"
        :team-color="colorOn"
        :pinned-slots="pinnedSlots"
        :score-label="multi ? 'SCORE (EXP)' : 'STAT SCORE (EXP)'"
        :selected-slot="selectedSlot"
        @select="selectPlayer"
      />

      <footer class="provenance mono">
        <p v-if="final.snapshot">
          요청 기준 {{ formatTime(final.snapshot.t0) }}<template v-if="final.snapshot.valid_until"> · 유효 기한 {{ formatTime(final.snapshot.valid_until) }}</template>
        </p>
        <p>적용 버전: {{ versionText(final.versions) }}</p>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.result {
  --tone: var(--status-info);
  display: grid;
  gap: 1rem;
}

.result[data-tone='ok'] {
  --tone: var(--status-verified);
}

.result[data-tone='warn'] {
  --tone: var(--status-warn);
}

.result[data-tone='bad'] {
  --tone: var(--status-alert);
}

.report-header {
  display: grid;
  gap: 0.3125rem;
  padding: 1rem 1.25rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
}

.result[data-tone='bad'] .report-header {
  border-color: var(--status-alert-border);
  background: var(--status-alert-bg);
}

.report-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.5rem 1rem;
}

.headline {
  font-size: 1.125rem;
  line-height: 1.3;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--tone);
  text-wrap: balance;
}

.mode-tag {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.note {
  color: var(--ink-secondary);
  max-width: 72ch;
  font-size: 0.8125rem;
  line-height: 1.5;
}

.adjust-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.4375rem;
}

.adjust-actions button {
  min-height: 2.125rem;
  padding: 0.3125rem 0.625rem;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--bg-elevated);
  color: var(--ink-primary);
  font-size: 0.75rem;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.adjust-actions button:hover:not(:disabled) {
  background: var(--bg-hover);
  border-color: var(--border-strong);
}

.adjust-actions button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.detail {
  font-size: 0.75rem;
  color: var(--ink-muted);
  overflow-wrap: anywhere;
}

.objective-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1rem;
  padding: 0.625rem 1rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-size: 0.8125rem;
  color: var(--ink-primary);
}

.diagnosis,
.data-notice,
.tie-line {
  font-size: 0.8125rem;
  color: var(--ink-primary);
  padding: 0.6875rem 1rem;
  border-radius: var(--radius-md);
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
}

.data-notice-list {
  display: grid;
  gap: 0.5rem;
}

.data-notice {
  background: var(--status-warn-bg);
  border-color: rgba(255, 149, 0, 0.3);
  color: var(--status-warn);
  font-weight: 600;
}

.diagnosis {
  background: var(--status-alert-bg);
  border-color: var(--status-alert-border);
  color: var(--status-alert);
  font-weight: 600;
}

.focus-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 1rem;
  padding: 0.625rem 1rem;
  border-radius: var(--radius-md);
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  font-size: 0.8125rem;
  color: var(--ink-primary);
}

.obj-item {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
}

.score-badge {
  color: var(--status-verified);
}

.obj-policy {
  font-size: 0.75rem;
  color: var(--ink-muted);
  overflow-wrap: anywhere;
}

.badge {
  background: var(--status-warn-bg);
  color: var(--status-warn);
  border-radius: 6px;
  padding: 0.0625rem 0.375rem;
  font-size: 0.6875rem;
  font-weight: 700;
}

.issues {
  list-style: none;
  margin: 0;
  padding: 0;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.issues li {
  display: grid;
  grid-template-columns: 6.5rem 1fr;
  gap: 1rem;
  padding: 0.75rem 1.125rem;
  border-top: 1px solid var(--border-subtle);
  font-size: 0.8125rem;
}

.issues li:first-child {
  border-top: 0;
}

.issue-field {
  font-weight: 700;
  color: var(--status-warn);
}

.supported-line {
  padding: 0.875rem 1.125rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  display: grid;
  gap: 0.25rem;
  font-size: 0.8125rem;
  color: var(--ink-secondary);
}

.squad-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 22.5rem;
  gap: 1.125rem;
  align-items: start;
}

.inspector-panel {
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  padding: 1.125rem;
  display: grid;
  gap: 1rem;
  min-width: 0;
}

.drawer {
  display: grid;
  gap: 0.875rem;
}

.drawer-head {
  display: grid;
  gap: 0.3125rem;
  padding-bottom: 0.75rem;
  border-bottom: 1px solid var(--border-subtle);
}

.drawer-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.4375rem;
}

.slot-pill {
  padding: 0.125rem 0.5rem;
  background: var(--accent-emerald);
  color: var(--accent-emerald-ink);
  border-radius: 7px;
  font-size: 0.75rem;
  font-weight: 700;
}

.player-name {
  font-size: 1.125rem;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink-primary);
}

.ids {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.stat-bars {
  display: grid;
  gap: 0.5625rem;
}

.stat-row {
  display: grid;
  grid-template-columns: 5.5rem 1fr 3.25rem;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.75rem;
}

.stat-name {
  color: var(--ink-muted);
}

.stat-track {
  display: block;
  height: 4px;
  border-radius: var(--radius-pill);
  background: var(--seg-bg);
  overflow: hidden;
}

.stat-fill {
  display: block;
  height: 100%;
  border-radius: var(--radius-pill);
  background: var(--accent-emerald-bright);
}

.stat-fill.gold {
  background: var(--status-warn-bright);
}

.stat-val {
  text-align: right;
  font-weight: 700;
  font-size: 0.875rem;
  color: var(--ink-primary);
}

.drawer-meta {
  margin: 0;
  display: grid;
  gap: 0.375rem;
  padding: 0.75rem;
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  font-size: 0.75rem;
}

.drawer-meta div {
  display: grid;
  grid-template-columns: 4.5rem 1fr;
  gap: 0.5rem;
}

.drawer-meta dt {
  color: var(--ink-muted);
}

.drawer-meta dd {
  margin: 0;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.drawer-honesty {
  font-size: 0.6875rem;
  color: var(--ink-muted);
}

.season-pill {
  padding: 0.125rem 0.4375rem;
  border-radius: 7px;
  background: var(--bg-elevated);
  color: var(--ink-secondary);
  font-size: 0.6875rem;
  font-weight: 700;
}

.card-status {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.625rem 0.75rem;
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 0.75rem;
  color: var(--ink-secondary);
}

.card-error {
  padding: 0.625rem 0.75rem;
  border-radius: var(--radius-md);
  background: var(--status-alert-bg);
  border: 1px solid var(--status-alert-border);
  font-size: 0.75rem;
  color: var(--status-alert);
}

.card-detail {
  display: grid;
  gap: 0.75rem;
  padding-top: 0.625rem;
  border-top: 1px solid var(--border-subtle);
}

.pos-ovrs {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
}

.pos-ovr-chip {
  padding: 0.1875rem 0.5rem;
  border-radius: var(--radius-pill);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 0.6875rem;
  color: var(--ink-secondary);
}

.pos-ovr-chip strong {
  color: var(--ink-primary);
}

.detail-groups {
  display: grid;
  gap: 0.625rem;
}

.stat-group {
  display: grid;
  gap: 0.3125rem;
}

.group-title {
  margin: 0;
  font-size: 0.6875rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  color: var(--ink-muted);
}

.stat-grid {
  margin: 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 0.3125rem;
}

.stat-item {
  display: grid;
  grid-template-columns: 5.5rem 1fr 2.5rem;
  align-items: center;
  gap: 0.375rem;
  font-size: 0.75rem;
}

.s-label {
  color: var(--ink-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.stat-track.compact {
  height: 3px;
}

.s-val {
  text-align: right;
  font-weight: 700;
  color: var(--ink-primary);
  font-variant-numeric: tabular-nums;
}

.conditions-list {
  margin: 0;
  display: grid;
  gap: 0.3125rem;
  font-size: 0.75rem;
  padding: 0.75rem;
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
}

.conditions-list div {
  display: grid;
  grid-template-columns: 4.75rem 1fr;
  gap: 0.5rem;
}

.conditions-list dt {
  color: var(--ink-muted);
}

.conditions-list dd {
  margin: 0;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.conditions-list.inline {
  max-width: 34rem;
}

.stages {
  display: grid;
  gap: 0.375rem;
  padding-top: 0.75rem;
  border-top: 1px solid var(--border-subtle);
}

.stages ol {
  margin: 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 0.25rem;
}

.stages li {
  display: grid;
  grid-template-columns: 6.5rem 6.5rem 1fr;
  gap: 0.5rem;
  padding: 0.25rem 0;
  font-size: 0.75rem;
  color: var(--ink-secondary);
}

.stages li[data-status='incomplete'] .stage-status,
.stages li[data-status='not_run'] .stage-status {
  color: var(--status-warn);
}

.stage-value {
  text-align: right;
  color: var(--ink-primary);
}

.team-color-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1rem;
  padding: 0.6875rem 1rem;
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  font-size: 0.8125rem;
  color: var(--ink-secondary);
}

.team-color-toggle {
  display: inline-flex;
  padding: 3px;
  gap: 2px;
  background: var(--seg-bg);
  border-radius: 10px;
}

.team-color-toggle button {
  border: 0;
  padding: 0.3125rem 0.75rem;
  border-radius: 7px;
  background: transparent;
  color: var(--ink-secondary);
  font-weight: 500;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease, box-shadow 140ms ease;
}

.team-color-toggle button[aria-pressed='true'] {
  background: var(--seg-thumb);
  color: var(--ink-primary);
  font-weight: 600;
  box-shadow: var(--seg-shadow);
}

.team-color-note {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.gain {
  margin-left: 0.125rem;
  font-size: 0.6875rem;
  color: var(--status-verified);
}

.answer {
  padding-top: 0.75rem;
  border-top: 1px solid var(--border-subtle);
  display: grid;
  gap: 0.25rem;
  font-size: 0.8125rem;
  line-height: 1.55;
  color: var(--ink-secondary);
}

.answer .source {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.provenance {
  border-top: 1px solid var(--border-subtle);
  padding-top: 0.75rem;
  font-size: 0.75rem;
  color: var(--ink-muted);
  overflow-wrap: anywhere;
  display: grid;
  gap: 0.25rem;
}

@media (max-width: 62rem) {
  .squad-layout {
    grid-template-columns: 1fr;
  }
}
</style>
