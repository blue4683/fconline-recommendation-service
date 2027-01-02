/**
 * web-agent.v2 — 요청마다 고른 추천 방식과 다요소 점수를 더한 웹 계약 (docs/web-agent-v2-contract.md).
 * 서버 DTO(FRS/api/agent_contract.py WebFinalV2)처럼 v1 검사를 그대로 재사용하고 v2 필드만 따로 검사한다.
 * 맞지 않으면 보정하지 않고 거부한다. 점수는 서버 문자열을 그대로 쓰며 다시 계산·반올림하지 않는다.
 * 대조에 필요한 정수 연산은 BigInt로만 한다(부동소수점 미사용).
 */
import {
  CONTRACT_VERSION,
  arr,
  decimalString,
  MAX_BP_DIGITS,
  exactKeys,
  fail,
  int,
  obj,
  oneOf,
  parseEnvelopeAs,
  parseFinal,
  parseSquad,
  FORMATION_SLOTS,
  str,
  type Conditions,
  type EnvelopeOf,
  type FinalResult,
  type Obj,
  type Squad,
  type SquadRow,
} from './webAgentV1';
import { parseTeamColor, type TeamColor } from './teamColor';

export const CONTRACT_VERSION_V2 = 'web-agent.v2';

export const OBJECTIVE_IDS = ['ovr', 'gk_priority_multi_factor', 'stat_score', 'ovr_value'] as const;
export type ObjectiveId = (typeof OBJECTIVE_IDS)[number];
export const DEFAULT_OBJECTIVE: ObjectiveId = 'ovr';
export const MULTI_FACTOR: ObjectiveId = 'gk_priority_multi_factor';
export const STAT_SCORE: ObjectiveId = 'stat_score';
export const OVR_VALUE: ObjectiveId = 'ovr_value';
/** 선수 점수와 정책 출처가 있는 방식. 그 밖의 방식은 OVR만 쓴다. */
export const isScored = (id: ObjectiveId): boolean => id === MULTI_FACTOR || id === STAT_SCORE;

/** 선수 지정 상한 (docs/squad-options-contract.md §2). */
export const ADJUSTMENT_LIMITS = { exclude: 50, pin: 11, owned: 30 } as const;
export const EXCLUDE_SCOPES = ['person', 'card'] as const;

export interface ExcludeItem {
  scope: (typeof EXCLUDE_SCOPES)[number];
  id: string;
}
export interface OwnedItem {
  spid: string;
  reinforce_level: number;
}
export interface PinItem extends OwnedItem {
  slot: string;
}
export interface Adjustments {
  exclude?: ExcludeItem[];
  pin?: PinItem[];
  owned?: OwnedItem[];
}

export const STAGE_NAMES = ['outfield_ovr', 'gk_ovr', 'multi_factor'] as const;
export type StageName = (typeof STAGE_NAMES)[number];
export const STAGE_STATUSES = ['optimal', 'incomplete', 'not_run'] as const;
export type StageStatus = (typeof STAGE_STATUSES)[number];

/** 방식별 선수 1명 점수 상한(1unit=0.01점)과 11명 합계 상한. 서버 DTO와 같고, 넘으면 자르지 않고 거부한다. */
export const SCORE_LIMITS = {
  gk_priority_multi_factor: { row: 10000, total: 110000 },
  // 능력치 200 + 약발 3 + 신체 3 + 특성 4.5
  stat_score: { row: 21050, total: 231550 },
} as const;

/** 선수 조건의 대상 (docs/player-conditions-contract.md). 2선은 "2선 포함"일 때만 더한다. */
export const PLAYER_GROUPS = ['attackers', 'attackers_and_second_line'] as const;
export type PlayerGroup = (typeof PLAYER_GROUPS)[number];
const ATTACKER_SLOTS = ['ST', 'LS', 'RS', 'LW', 'RW'] as const;
export const GROUP_SLOTS: Record<PlayerGroup, readonly string[]> = {
  attackers: ATTACKER_SLOTS,
  attackers_and_second_line: [...ATTACKER_SLOTS, 'CAM', 'LAM', 'RAM', 'LM', 'RM'],
};

/** 요청 포메이션에 실제로 있는 대상 자리. 같은 이름의 자리는 한 번만 적는다. */
export function groupSlots(formation: string, group: PlayerGroup): string[] {
  const present = new Set(FORMATION_SLOTS[formation] ?? []);
  return GROUP_SLOTS[group].filter((slot) => present.has(slot));
}

export interface PlayerRule {
  group: PlayerGroup;
  attribute: 'weak_foot';
  min: number;
}

/** 예산 확장 요청의 유일한 값 (docs/budget-options-contract.md §3). */
export const BUDGET_STRETCH = 10;

/** 확장 요청의 지출 상한. 서버와 같은 정수 계산이다. */
export const stretchedCap = (priceCap: string): bigint => (BigInt(priceCap) * 110n) / 100n;

/** 예산 초과율. 0.1% 단위로 올림한 문자열이다. */
export function overPercent(amount: bigint, priceCap: bigint): string {
  const tenths = (amount * 1000n + priceCap - 1n) / priceCap;
  return `${tenths / 10n}.${tenths % 10n}`;
}

export interface ConditionsV2 extends Conditions {
  player_rules?: PlayerRule[];
  focus?: { group: PlayerGroup };
  adjustments?: Adjustments;
  /** 확장 요청의 결과에만 있다. price_cap은 입력한 원래 예산이다. */
  budget_stretch?: typeof BUDGET_STRETCH;
}

export interface StreamRequestV2 {
  contract_version: typeof CONTRACT_VERSION_V2;
  request_id: string;
  message: string;
  objective: ObjectiveId;
  adjustments?: Adjustments;
  /** 확장 버튼이 보낸 요청에만 있다. */
  budget_stretch?: typeof BUDGET_STRETCH;
}

export interface SquadRowV2 extends SquadRow {
  score_units: number | null;
  score: string | null;
  /** squad.team_color가 있을 때만 있다. */
  team_color_bonus?: number;
  team_color_ovr?: number;
  /** conditions.player_rules가 있을 때만 있다. null은 양발 관측 없음이다. */
  weak_foot?: number | null;
  /** 보유 카드에만 있다. 가격은 참고가격 그대로다. */
  owned?: true;
  /** 8강 이상에서 고른 것으로 계산한 특성. 능력치 점수 결과에만 있다. */
  assumed_trait?: string;
}

export interface SquadV2 extends Squad {
  rows: SquadRowV2[];
  outfield_ovr: number;
  gk_ovr: number;
  total_score_units: number | null;
  total_score: string | null;
  team_color?: TeamColor;
  /** 보유 지정이 있을 때만 있다. 보유 카드를 뺀 구매 비용이다. */
  purchase_price?: string;
  /** 확장 결과가 실제로 예산을 넘었을 때만 있다. */
  over_budget?: OverBudget;
}

export interface OverBudget {
  amount: string;
  percent: string;
}

/** 해 없음 진단. 예산만 풀고 확인한 사유다. */
export type Diagnosis =
  | { reason: 'budget'; min_price: string }
  | { reason: 'position'; slots: string[] }
  | { reason: 'combination' };

/** 두 스쿼드의 능력치 점수(실험). 스쿼드를 고르는 데는 쓰지 않는다. */
export interface TieStatScores {
  policy: ObjectivePolicy;
  base: string;
  lowest_cost: string;
  slots: { slot: string; base: string; lowest_cost: string }[];
}

/** 같은 OVR 합의 최저 비용 비교. found가 아니면 스쿼드가 없다. */
export type Tie =
  | { status: 'found'; squad: SquadV2; stat_scores?: TieStatScores }
  | { status: 'same' | 'unchecked' };

export interface ObjectivePolicy {
  policy_id: string;
  version: string;
  status: 'experimental';
}

export interface ObjectiveStage {
  name: StageName;
  status: StageStatus;
  value: number | null;
}

export interface ObjectiveResult {
  id: ObjectiveId;
  policy: ObjectivePolicy | null;
  stages: ObjectiveStage[];
  /** 가성비 성공 결과에만 있다. */
  value?: { max_ovr: number; concession: number };
  /** 팀컬러 적용 OVR로 골랐을 때만 있다. */
  ovr_basis?: 'team_color';
}

export interface FinalResultV2 extends Omit<FinalResult, 'squad' | 'conditions'> {
  conditions: ConditionsV2 | null;
  squad: SquadV2 | null;
  objective: ObjectiveResult;
  /** infeasible에만 있다. */
  diagnosis?: Diagnosis;
  /** 확장이 아닌 ovr의 optimal에는 항상 있고 다른 결과에는 없다. */
  tie?: Tie;
  /** 가격을 확인하지 못해 뺀 카드가 있을 때만 있다. */
  data_notice?: DataNotice;
}

export interface DataNotice {
  /** 가격을 확인하지 못해 뺀 카드 수 */
  unpriced_cards?: number;
  /** 상세를 확인하지 못해 뺀 카드 수. 능력치 점수 결과에만 있다. */
  unchecked_cards?: number;
}

export type AgentEventV2 = EnvelopeOf<FinalResultV2>;

// ---------------------------------------------------------------------------
// 점수 표기

const SCORE_TEXT = /^(0|[1-9][0-9]*)\.[0-9]{2}$/;
const HEX64 = /^[0-9a-f]{64}$/;

/**
 * 정수 점수(1unit=0.01점)의 정확한 두 자리 표기. 서버 `_score_text`와 같은 정수 나눗셈이다.
 * 표시는 서버 문자열을 쓰고, 이 함수는 대조와 단계 요약 값(문자열이 오지 않는 정수)에만 쓴다.
 */
export function scoreText(units: number): string {
  const u = BigInt(units);
  return `${u / 100n}.${(u % 100n).toString().padStart(2, '0')}`;
}

function scoreUnits(value: unknown, path: string, max: number): number | null {
  return value === null ? null : int(value, path, 0, max);
}

function scoreString(value: unknown, path: string): string | null {
  if (value === null) return null;
  const s = str(value, path);
  if (!SCORE_TEXT.test(s)) fail(path, '소수점 아래 두 자리의 점수 문자열이 필요합니다');
  return s;
}

export function parsePolicy(value: unknown, path: string): ObjectivePolicy {
  const o = obj(value, path);
  exactKeys(o, path, ['policy_id', 'version', 'status']);
  const version = str(o.version, `${path}.version`);
  if (!HEX64.test(version)) fail(`${path}.version`, '64자리 16진 정책 해시가 필요합니다');
  return {
    policy_id: str(o.policy_id, `${path}.policy_id`, { nonEmpty: true }),
    version,
    status: oneOf(o.status, ['experimental'] as const, `${path}.status`),
  };
}

function parseStage(value: unknown, path: string): ObjectiveStage {
  const o = obj(value, path);
  exactKeys(o, path, ['name', 'status', 'value']);
  return {
    name: oneOf(o.name, STAGE_NAMES, `${path}.name`),
    status: oneOf(o.status, STAGE_STATUSES, `${path}.status`),
    // 단계 요약은 다요소 방식에만 있다.
    value: scoreUnits(o.value, `${path}.value`, SCORE_LIMITS.gk_priority_multi_factor.total),
  };
}

function parseObjective(value: unknown, path: string): ObjectiveResult {
  const o = obj(value, path);
  exactKeys(o, path, ['id', 'policy', 'stages'], ['value', 'ovr_basis']);
  const id = oneOf(o.id, OBJECTIVE_IDS, `${path}.id`);
  const policy = o.policy === null ? null : parsePolicy(o.policy, `${path}.policy`);
  const stages = arr(o.stages, `${path}.stages`).map((s, i) => parseStage(s, `${path}.stages[${i}]`));
  if (!isScored(id) && (policy !== null || stages.length > 0)) fail(path, 'OVR 방식에는 정책·단계가 없어야 합니다');
  if (isScored(id) && policy === null) fail(`${path}.policy`, '점수 방식에는 정책 출처가 필요합니다');
  if (id === STAT_SCORE && stages.length > 0) fail(`${path}.stages`, '능력치 점수 방식에는 단계 요약이 없어야 합니다');
  const result: ObjectiveResult = { id, policy, stages };
  if (has(o, 'value')) {
    if (id !== OVR_VALUE) fail(`${path}.value`, '가성비 방식에만 있습니다');
    const value = obj(o.value, `${path}.value`);
    exactKeys(value, `${path}.value`, ['max_ovr', 'concession']);
    result.value = {
      max_ovr: int(value.max_ovr, `${path}.value.max_ovr`, 0, 2640),
      concession: int(value.concession, `${path}.value.concession`, 0, 2640),
    };
  }
  if (has(o, 'ovr_basis')) {
    if (isScored(id)) fail(`${path}.ovr_basis`, 'OVR 방식에만 있습니다');
    result.ovr_basis = oneOf(o.ovr_basis, ['team_color'] as const, `${path}.ovr_basis`);
  }
  return result;
}

function parseOwned(value: unknown, path: string, extraKeys: readonly string[] = []): OwnedItem {
  const o = obj(value, path);
  exactKeys(o, path, [...extraKeys, 'spid', 'reinforce_level']);
  return {
    spid: decimalString(o.spid, `${path}.spid`, 30),
    reinforce_level: int(o.reinforce_level, `${path}.reinforce_level`, 5, 11),
  };
}

/** 적용한 제외·고정·보유. 빈 목록과 빈 객체는 서버가 싣지 않으므로 거부한다. */
export function parseAdjustments(value: unknown, path: string): Adjustments {
  const o = obj(value, path);
  exactKeys(o, path, [], ['exclude', 'pin', 'owned']);
  const list = <T>(key: keyof typeof ADJUSTMENT_LIMITS, parse: (v: unknown, p: string) => T, id: (v: T) => string): T[] => {
    const items = arr(o[key], `${path}.${key}`).map((v, i) => parse(v, `${path}.${key}[${i}]`));
    if (items.length === 0 || items.length > ADJUSTMENT_LIMITS[key]) fail(`${path}.${key}`, '항목 수가 범위를 벗어났습니다');
    if (new Set(items.map(id)).size !== items.length) fail(`${path}.${key}`, '중복 항목이 있습니다');
    return items;
  };
  const out: Adjustments = {};
  if (has(o, 'exclude')) {
    out.exclude = list(
      'exclude',
      (v, p) => {
        const item = obj(v, p);
        exactKeys(item, p, ['scope', 'id']);
        return { scope: oneOf(item.scope, EXCLUDE_SCOPES, `${p}.scope`), id: decimalString(item.id, `${p}.id`, 30) };
      },
      (v) => `${v.scope}:${v.id}`,
    );
  }
  if (has(o, 'pin')) {
    out.pin = list(
      'pin',
      (v, p) => ({ ...parseOwned(v, p, ['slot']), slot: str(obj(v, p).slot, `${p}.slot`, { nonEmpty: true }) }),
      (v) => v.slot,
    );
  }
  if (has(o, 'owned')) out.owned = list('owned', parseOwned, (v) => `${v.spid}:${v.reinforce_level}`);
  if (Object.keys(out).length === 0) fail(path, '비어 있을 수 없습니다');
  return out;
}

const has = (o: Obj, key: string) => Object.prototype.hasOwnProperty.call(o, key);

function parsePlayerRule(value: unknown, path: string): PlayerRule {
  const o = obj(value, path);
  exactKeys(o, path, ['group', 'attribute', 'min']);
  return {
    group: oneOf(o.group, PLAYER_GROUPS, `${path}.group`),
    attribute: oneOf(o.attribute, ['weak_foot'] as const, `${path}.attribute`),
    min: int(o.min, `${path}.min`, 1, 5),
  };
}

/** 선택 항목을 떼어 검사한다. 항목이 있으면 비거나 null일 수 없다. */
type ConditionExtras = Pick<ConditionsV2, 'player_rules' | 'focus' | 'adjustments' | 'budget_stretch'>;

function splitConditions(value: unknown, path: string): { rest: unknown; extra: ConditionExtras } {
  if (value === null || value === undefined) return { rest: value, extra: {} };
  const rest: Obj = { ...obj(value, path) };
  const extra: ConditionExtras = {};
  if (has(rest, 'player_rules')) {
    const rules = arr(rest.player_rules, `${path}.player_rules`);
    if (rules.length !== 1) fail(`${path}.player_rules`, '조건 1개가 필요합니다');
    extra.player_rules = [parsePlayerRule(rules[0], `${path}.player_rules[0]`)];
    delete rest.player_rules;
  }
  if (has(rest, 'focus')) {
    const focus = obj(rest.focus, `${path}.focus`);
    exactKeys(focus, `${path}.focus`, ['group']);
    extra.focus = { group: oneOf(focus.group, PLAYER_GROUPS, `${path}.focus.group`) };
    delete rest.focus;
  }
  if (has(rest, 'adjustments')) {
    extra.adjustments = parseAdjustments(rest.adjustments, `${path}.adjustments`);
    delete rest.adjustments;
  }
  if (has(rest, 'budget_stretch')) {
    if (rest.budget_stretch !== BUDGET_STRETCH) fail(`${path}.budget_stretch`, '예산 확장은 10만 지원합니다');
    extra.budget_stretch = BUDGET_STRETCH;
    delete rest.budget_stretch;
  }
  return { rest, extra };
}

/** 지정(제외·고정·보유)과 결과 행을 대조하고 보유 표시와 구매 비용을 확인한다. */
function withAdjustments(squad: SquadV2, rawRows: Obj[], rawPurchase: unknown, conditions: ConditionsV2, path: string): SquadV2 {
  const { exclude = [], pin = [], owned = [] } = conditions.adjustments ?? {};
  const same = (row: SquadRow, item: OwnedItem) => row.spid === item.spid && row.reinforce_level === item.reinforce_level;
  for (const [i, row] of squad.rows.entries()) {
    if (exclude.some((x) => x.id === (x.scope === 'person' ? row.person_id : row.spid))) {
      fail(`${path}.rows[${i}]`, '제외한 선수가 있습니다');
    }
  }
  for (const item of pin) {
    const row = squad.rows.find((r) => r.slot === item.slot);
    if (!row || !same(row, item)) fail(`${path}.rows`, '고정한 선수가 그 자리에 없습니다');
  }
  const rows = squad.rows.map((row, i) => {
    const isOwned = owned.some((item) => same(row, item));
    const flag = rawRows[i]!.owned;
    if (flag !== (isOwned ? true : undefined)) fail(`${path}.rows[${i}].owned`, '보유 지정과 다릅니다');
    return isOwned ? { ...row, owned: true as const } : row;
  });
  if ((rawPurchase === undefined) !== (owned.length === 0)) {
    fail(`${path}.purchase_price`, '보유 지정이 있을 때만 있어야 합니다');
  }
  const paid = rows.reduce((total, r) => total + (r.owned ? 0n : BigInt(r.price)), 0n);
  const cap = conditions.budget_stretch ? stretchedCap(conditions.price_cap) : BigInt(conditions.price_cap);
  if (paid > cap) fail(`${path}.purchase_price`, '예산 상한을 초과합니다');
  if (rawPurchase === undefined) return { ...squad, rows };
  const purchase = decimalString(rawPurchase, `${path}.purchase_price`, MAX_BP_DIGITS + 2);
  if (purchase !== paid.toString()) fail(`${path}.purchase_price`, '보유 카드를 뺀 합계와 일치하지 않습니다');
  return { ...squad, rows, purchase_price: purchase };
}

/** 약발 값이 조건 대상 자리에서 하한을 지키는지 대조한다. */
function weakFoot(value: unknown, row: SquadRow, conditions: ConditionsV2, path: string): number | null {
  const weak = value === null ? null : int(value, path, 1, 5);
  for (const rule of conditions.player_rules ?? []) {
    if (groupSlots(conditions.formation, rule.group).includes(row.slot) && (weak === null || weak < rule.min)) {
      fail(path, '약발 조건에 맞지 않습니다');
    }
  }
  return weak;
}

/** v2 전용 키가 모두 있는지 확인하고, v1 검사에 넘길 사본에서 뺀다. */
function split(o: Obj, path: string, keys: readonly string[]): { rest: Obj; extra: Obj } {
  const rest: Obj = { ...o };
  const extra: Obj = {};
  for (const key of keys) {
    if (!Object.prototype.hasOwnProperty.call(o, key)) fail(`${path}.${key}`, '필수 필드가 없습니다');
    extra[key] = o[key];
    delete rest[key];
  }
  return { rest, extra };
}

const ROW_V2 = ['score_units', 'score'] as const;
const SQUAD_V2 = ['outfield_ovr', 'gk_ovr', 'total_score_units', 'total_score'] as const;

const ROW_TEAM_COLOR = ['team_color_bonus', 'team_color_ovr'] as const;

function assumedTrait(value: unknown, level: number, objective: ObjectiveResult, path: string): string {
  if (objective.id !== STAT_SCORE || level < 8) fail(path, '8강 이상의 능력치 점수 결과에만 있습니다');
  if (typeof value !== 'string' || !value.trim()) fail(path, '특성 이름이 필요합니다');
  return value;
}

/** 팀컬러 행 값이 기본 OVR·적용 목록·합계와 맞는지 대조한다. */
function withTeamColor(squad: SquadV2, raw: unknown, rowExtras: Obj[], club: string | undefined, path: string): SquadV2 {
  const color = parseTeamColor(raw, `${path}.team_color`);
  if (color.club.name !== club) fail(`${path}.team_color.club.name`, '요청 클럽과 다릅니다');
  for (const [i, item] of color.enhancements.entries()) {
    if (item.members !== squad.rows.filter((r) => r.reinforce_level >= item.min_level).length) {
      fail(`${path}.team_color.enhancements[${i}].members`, '강화 인원이 행과 다릅니다');
    }
  }
  const rows = squad.rows.map((row, i) => {
    const rp = `${path}.rows[${i}]`;
    const bonus = int(rowExtras[i]!.team_color_bonus, `${rp}.team_color_bonus`, 0, 40);
    const ovr = int(rowExtras[i]!.team_color_ovr, `${rp}.team_color_ovr`, 0, 240);
    const best = Math.max(0, ...color.enhancements.filter((e) => row.reinforce_level >= e.min_level).map((e) => e.all_stats));
    if (bonus !== color.club.all_stats + best) fail(`${rp}.team_color_bonus`, '적용 팀컬러와 다릅니다');
    if (ovr !== row.raw_ovr + bonus) fail(`${rp}.team_color_ovr`, '기본 OVR과 보너스의 합이 아닙니다');
    return { ...row, team_color_bonus: bonus, team_color_ovr: ovr };
  });
  if (color.total_ovr !== rows.reduce((a, r) => a + r.team_color_ovr, 0)) {
    fail(`${path}.team_color.total_ovr`, '행 합계와 일치하지 않습니다');
  }
  return { ...squad, rows, team_color: color };
}

/** 실제 지불액. 보유 지정이 있으면 구매 비용이다. */
export const paidPrice = (squad: SquadV2): bigint => BigInt(squad.purchase_price ?? squad.total_price);

/** OVR 합의 기준. 팀컬러를 적용해 고른 결과는 적용 합이다. */
export const referenceOvr = (squad: SquadV2, objective: ObjectiveResult): number =>
  objective.ovr_basis ? squad.team_color!.total_ovr : squad.total_ovr;

/** 초과 표시는 지불액이 예산을 넘을 때만 있고, 값은 다시 계산한 것과 같아야 한다. */
function withOverBudget(squad: SquadV2, raw: unknown, conditions: ConditionsV2, path: string): SquadV2 {
  const cap = BigInt(conditions.price_cap);
  const amount = paidPrice(squad) - cap;
  const op = `${path}.over_budget`;
  if (raw === undefined) {
    if (amount > 0n) fail(op, '예산을 넘긴 결과에 초과 표시가 없습니다');
    return squad;
  }
  if (!conditions.budget_stretch || amount <= 0n) fail(op, '예산을 넘긴 확장 결과에만 있습니다');
  const over = obj(raw, op);
  exactKeys(over, op, ['amount', 'percent']);
  if (over.amount !== amount.toString()) fail(`${op}.amount`, '초과액이 지불액과 다릅니다');
  if (over.percent !== overPercent(amount, cap)) fail(`${op}.percent`, '초과율이 초과액과 다릅니다');
  return { ...squad, over_budget: { amount: amount.toString(), percent: overPercent(amount, cap) } };
}

/** v1 검사에 넘길 표와 v2 전용 값. */
interface SplitSquad {
  body: Obj;
  extra: Obj;
  rowExtras: Obj[];
  rawRows: Obj[];
  teamColor: unknown;
  purchase: unknown;
  overBudget: unknown;
}

function splitSquad(value: unknown, path: string, hasRules: boolean): SplitSquad {
  const body: Obj = { ...obj(value, path) };
  const hasTeamColor = has(body, 'team_color');
  const teamColor = hasTeamColor ? body.team_color : undefined;
  delete body.team_color;
  const purchase = has(body, 'purchase_price') ? body.purchase_price : undefined;
  delete body.purchase_price;
  // null은 생략이 아니다. 아래 검사가 객체가 아닌 값을 거부한다.
  const overBudget = has(body, 'over_budget') ? body.over_budget : undefined;
  delete body.over_budget;
  const rawRows = arr(body.rows, `${path}.rows`).map((r, i) => obj(r, `${path}.rows[${i}]`));
  body.rows = rawRows.map((r) => {
    const row = { ...r };
    delete row.owned;
    delete row.assumed_trait;
    return row;
  });
  const squad = split(body, path, SQUAD_V2);
  const rows = arr(squad.rest.rows, `${path}.rows`).map((r, i) =>
    split(
      obj(r, `${path}.rows[${i}]`),
      `${path}.rows[${i}]`,
      [...ROW_V2, ...(hasTeamColor ? ROW_TEAM_COLOR : []), ...(hasRules ? ['weak_foot'] : [])],
    ),
  );
  return {
    body: { ...squad.rest, rows: rows.map((r) => r.rest) },
    extra: squad.extra,
    rowExtras: rows.map((r) => r.extra),
    rawRows,
    teamColor,
    purchase,
    overBudget,
  };
}

/** v1 검사를 통과한 표에 v2 검사를 더한다. 기본 스쿼드와 최저 비용 스쿼드가 함께 쓴다. */
function completeSquad(
  base: Squad,
  parts: SplitSquad,
  conditions: ConditionsV2,
  objective: ObjectiveResult,
  path: string,
): SquadV2 {
  // OVR 방식은 점수가 없어야 하며, 있으면 아래 방식 대조에서 거부한다.
  const limits = SCORE_LIMITS[objective.id === STAT_SCORE ? 'stat_score' : 'gk_priority_multi_factor'];
  const hasRules = conditions.player_rules !== undefined;
  const rows: SquadRowV2[] = base.rows.map((row, i) => {
    const rp = `${path}.rows[${i}]`;
    const units = scoreUnits(parts.rowExtras[i]!.score_units, `${rp}.score_units`, limits.row);
    const score = scoreString(parts.rowExtras[i]!.score, `${rp}.score`);
    if ((units === null) !== (score === null)) fail(rp, '점수와 정수 점수는 함께 있거나 함께 없어야 합니다');
    if (units !== null && score !== scoreText(units)) fail(`${rp}.score`, '정수 점수의 정확한 두 자리 표기가 아닙니다');
    const scoredRow: SquadRowV2 = { ...row, score_units: units, score };
    const raw = parts.rawRows[i]!;
    if (has(raw, 'assumed_trait')) {
      scoredRow.assumed_trait = assumedTrait(raw.assumed_trait, row.reinforce_level, objective, `${rp}.assumed_trait`);
    }
    if (!hasRules) return scoredRow;
    return { ...scoredRow, weak_foot: weakFoot(parts.rowExtras[i]!.weak_foot, row, conditions, `${rp}.weak_foot`) };
  });
  const outfield_ovr = int(parts.extra.outfield_ovr, `${path}.outfield_ovr`, 0, 2000);
  const gk_ovr = int(parts.extra.gk_ovr, `${path}.gk_ovr`, 0, 200);
  const total_score_units = scoreUnits(parts.extra.total_score_units, `${path}.total_score_units`, limits.total);
  const total_score = scoreString(parts.extra.total_score, `${path}.total_score`);

  const keepers = rows.filter((r) => r.slot === 'GK');
  if (keepers.length !== 1 || keepers[0]!.raw_ovr !== gk_ovr) fail(`${path}.gk_ovr`, 'GK 행의 OVR과 일치하지 않습니다');
  if (outfield_ovr + gk_ovr !== base.total_ovr) fail(`${path}.outfield_ovr`, '필드와 GK OVR의 합이 OVR 합과 다릅니다');

  const scored = rows.map((r) => r.score_units);
  if (total_score_units === null) {
    if (scored.some((s) => s !== null) || total_score !== null) fail(path, 'OVR 방식에는 점수가 없어야 합니다');
  } else {
    if (scored.some((s) => s === null)) fail(path, '점수 방식에는 모든 선수의 점수가 필요합니다');
    const sum = scored.reduce<bigint>((acc, s) => acc + BigInt(s!), 0n);
    if (sum !== BigInt(total_score_units)) fail(`${path}.total_score_units`, '행 점수 합과 일치하지 않습니다');
    if (total_score !== scoreText(total_score_units)) fail(`${path}.total_score`, '정수 합계의 정확한 두 자리 표기가 아닙니다');
  }
  let squad: SquadV2 = { ...base, rows, outfield_ovr, gk_ovr, total_score_units, total_score };
  if (parts.teamColor !== undefined) squad = withTeamColor(squad, parts.teamColor, parts.rowExtras, conditions.team_color, path);
  squad = withAdjustments(squad, parts.rawRows, parts.purchase, conditions, path);
  squad = withOverBudget(squad, parts.overBudget, conditions, path);
  if (isScored(objective.id) !== (total_score_units !== null)) fail(path, '방식과 점수 유무가 일치하지 않습니다');
  if (objective.ovr_basis && !squad.team_color) {
    fail(`${path}.team_color`, '팀컬러 적용 OVR로 고른 결과에는 팀컬러가 필요합니다');
  }
  return squad;
}

/** 보유가 있거나 확장 결과면 예산은 총액 대신 withAdjustments가 지불액으로 검사한다. */
const checksTotal = (extra: ConditionExtras): boolean =>
  extra.adjustments?.owned === undefined && extra.budget_stretch === undefined;

function parseDiagnosis(value: unknown, path: string, conditions: ConditionsV2): Diagnosis {
  const o = obj(value, path);
  const reason = oneOf(o.reason, ['budget', 'position', 'combination'] as const, `${path}.reason`);
  if (reason === 'budget') {
    exactKeys(o, path, ['reason', 'min_price']);
    const min_price = decimalString(o.min_price, `${path}.min_price`, MAX_BP_DIGITS + 2);
    if (BigInt(min_price) <= BigInt(conditions.price_cap)) fail(`${path}.min_price`, '예산보다 커야 합니다');
    return { reason, min_price };
  }
  if (reason === 'position') {
    exactKeys(o, path, ['reason', 'slots']);
    const slots = arr(o.slots, `${path}.slots`).map((v, i) => str(v, `${path}.slots[${i}]`));
    const known = FORMATION_SLOTS[conditions.formation]!;
    if (slots.length === 0 || new Set(slots).size !== slots.length || !slots.every((s) => known.includes(s))) {
      fail(`${path}.slots`, '요청 포메이션의 자리가 필요합니다');
    }
    return { reason, slots };
  }
  exactKeys(o, path, ['reason']);
  return { reason };
}

/** 소수 두 자리 점수 문자열과 정수 점수(1unit=0.01점). */
function scoreAmount(value: unknown, path: string, max: number): [string, bigint] {
  const text = scoreString(value, path);
  if (text === null) fail(path, '점수가 필요합니다');
  const units = BigInt(text.replace('.', ''));
  if (units > BigInt(max)) fail(path, '점수 상한을 넘었습니다');
  return [text, units];
}

function parseStatScores(value: unknown, path: string, formation: string): TieStatScores {
  const o = obj(value, path);
  exactKeys(o, path, ['policy', 'base', 'lowest_cost', 'slots']);
  const order = FORMATION_SLOTS[formation]!;
  const limits = SCORE_LIMITS.stat_score;
  const raw = arr(o.slots, `${path}.slots`);
  if (raw.length !== order.length) fail(`${path}.slots`, '11개 자리가 필요합니다');
  const sums = { base: 0n, lowest_cost: 0n };
  const slots = raw.map((v, i) => {
    const sp = `${path}.slots[${i}]`;
    const item = obj(v, sp);
    exactKeys(item, sp, ['slot', 'base', 'lowest_cost']);
    if (item.slot !== order[i]) fail(`${sp}.slot`, '포메이션 자리 순서와 다릅니다');
    const [base, baseUnits] = scoreAmount(item.base, `${sp}.base`, limits.row);
    const [lowest_cost, lowestUnits] = scoreAmount(item.lowest_cost, `${sp}.lowest_cost`, limits.row);
    sums.base += baseUnits;
    sums.lowest_cost += lowestUnits;
    return { slot: order[i]!, base, lowest_cost };
  });
  const [base, baseTotal] = scoreAmount(o.base, `${path}.base`, limits.total);
  const [lowest_cost, lowestTotal] = scoreAmount(o.lowest_cost, `${path}.lowest_cost`, limits.total);
  if (sums.base !== baseTotal || sums.lowest_cost !== lowestTotal) fail(path, '자리별 점수 합과 합계가 다릅니다');
  return { policy: parsePolicy(o.policy, `${path}.policy`), base, lowest_cost, slots };
}

/**
 * final payload 검사(v2). 서버 WebFinalV2와 같은 순서다.
 * 1) v2 필드를 떼어 v1 parseFinal로 기존 불변 조건(11명·자리·합계·상한·상태 구조)을 검사한다.
 * 2) 점수 표기·합계, 필드/GK OVR 분리, 방식별 정책·단계 구조를 검사한다.
 */
export function parseFinalV2(value: unknown): FinalResultV2 {
  const path = 'final';
  const o = obj(value, path);
  const top = split(o, path, ['objective']);
  const versions = obj(o.versions, `${path}.versions`);
  if (versions.web_contract !== CONTRACT_VERSION_V2) fail(`${path}.versions.web_contract`, `${CONTRACT_VERSION_V2}이 필요합니다`);

  const { rest: conditionsBody, extra: conditionExtras } = splitConditions(o.conditions, `${path}.conditions`);
  const hasRules = conditionExtras.player_rules !== undefined;
  const v1Body: Obj = {
    ...top.rest,
    conditions: conditionsBody,
    versions: { ...versions, web_contract: CONTRACT_VERSION },
  };
  delete v1Body.diagnosis;
  delete v1Body.tie;
  delete v1Body.data_notice;
  let parts: SplitSquad | null = null;
  if (o.squad !== null && o.squad !== undefined) {
    parts = splitSquad(o.squad, `${path}.squad`, hasRules);
    v1Body.squad = parts.body;
  }
  const checkBudget = checksTotal(conditionExtras);
  const base = parseFinal(v1Body, { checkBudget });
  const conditions: ConditionsV2 | null = base.conditions === null ? null : { ...base.conditions, ...conditionExtras };
  const objective = parseObjective(top.extra.objective, `${path}.objective`);
  const squad =
    base.squad !== null && parts !== null
      ? completeSquad(base.squad, parts, conditions!, objective, `${path}.squad`)
      : null;

  const success = base.status === 'optimal' || base.status === 'feasible';
  const multiFactor = objective.id === MULTI_FACTOR;
  if (objective.stages.length > 0 && !(success && multiFactor)) {
    fail(`${path}.objective.stages`, '단계 요약은 다요소 성공 결과에만 있습니다');
  }
  if (success && multiFactor) {
    // 서버는 세 단계를 실행 순서(필드 OVR → GK OVR → 다요소)로 보낸다. 웹은 이 순서만 받는다.
    const names = objective.stages.map((s) => s.name).join();
    if (names !== STAGE_NAMES.join()) fail(`${path}.objective.stages`, '필드 OVR·GK OVR·다요소 세 단계가 순서대로 필요합니다');
  }

  if ((objective.value !== undefined) !== (success && objective.id === OVR_VALUE)) {
    fail(`${path}.objective.value`, '가성비 성공 결과에만 있어야 합니다');
  }
  if (objective.value && squad) {
    const reached = referenceOvr(squad, objective);
    const { max_ovr, concession } = objective.value;
    if (reached > max_ovr || reached < max_ovr - concession) fail(`${path}.objective.value`, 'OVR 합이 양보 범위를 벗어났습니다');
  }

  if (conditions?.focus && objective.id !== STAT_SCORE) {
    fail(`${path}.conditions.focus`, '공격 점수 우선은 능력치 점수 방식에만 있습니다');
  }
  if (conditions?.budget_stretch && objective.id !== DEFAULT_OBJECTIVE) {
    fail(`${path}.conditions.budget_stretch`, '예산 확장은 OVR 방식에만 있습니다');
  }

  const result: FinalResultV2 = {
    ...base,
    conditions,
    versions: { ...base.versions, web_contract: CONTRACT_VERSION_V2 },
    squad,
    objective,
  };
  if (has(o, 'data_notice')) {
    const np = `${path}.data_notice`;
    if (conditions === null) fail(np, '조건을 정한 결과에만 있습니다');
    const notice = obj(o.data_notice, np);
    exactKeys(notice, np, [], ['unpriced_cards', 'unchecked_cards']);
    const counts: DataNotice = {};
    for (const key of ['unpriced_cards', 'unchecked_cards'] as const) {
      if (has(notice, key)) counts[key] = int(notice[key], `${np}.${key}`, 1, Number.MAX_SAFE_INTEGER);
    }
    if (!Object.keys(counts).length) fail(np, '안내할 카드 수가 없습니다');
    if (counts.unchecked_cards !== undefined && objective.id !== STAT_SCORE) {
      fail(`${np}.unchecked_cards`, '능력치 점수 결과에만 있습니다');
    }
    result.data_notice = counts;
  }
  if (has(o, 'diagnosis')) {
    if (base.status !== 'infeasible' || conditions === null) fail(`${path}.diagnosis`, '해 없음 결과에만 있습니다');
    result.diagnosis = parseDiagnosis(o.diagnosis, `${path}.diagnosis`, conditions);
  }
  const comparable = base.status === 'optimal' && objective.id === DEFAULT_OBJECTIVE && !conditions?.budget_stretch;
  if (comparable && !has(o, 'tie')) fail(`${path}.tie`, '확장이 아닌 OVR 방식의 optimal 결과에는 비교가 필요합니다');
  if (has(o, 'tie')) {
    const tp = `${path}.tie`;
    if (!comparable || squad === null) fail(tp, '확장이 아닌 OVR 방식의 optimal 결과에만 있습니다');
    const tie = obj(o.tie, tp);
    const status = oneOf(tie.status, ['found', 'same', 'unchecked'] as const, `${tp}.status`);
    if (status !== 'found') {
      exactKeys(tie, tp, ['status']);
      result.tie = { status };
    } else {
      exactKeys(tie, tp, ['status', 'squad'], ['stat_scores']);
      const other = splitSquad(tie.squad, `${tp}.squad`, hasRules);
      const parsed = parseSquad(other.body, `${tp}.squad`, conditions!, checkBudget);
      const lowest = completeSquad(parsed, other, conditions!, objective, `${tp}.squad`);
      if (referenceOvr(lowest, objective) !== referenceOvr(squad, objective)) fail(`${tp}.squad`, 'OVR 합이 기본 스쿼드와 다릅니다');
      if (paidPrice(lowest) >= paidPrice(squad)) fail(`${tp}.squad`, '비용이 기본 스쿼드보다 적어야 합니다');
      result.tie = { status, squad: lowest };
      if (has(tie, 'stat_scores')) {
        result.tie.stat_scores = parseStatScores(tie.stat_scores, `${tp}.stat_scores`, conditions!.formation);
      }
    }
  }
  return result;
}

/** v2 SSE 한 이벤트. envelope의 contract_version도 web-agent.v2여야 한다. */
export function parseEnvelopeV2(eventName: string, data: string): AgentEventV2 {
  return parseEnvelopeAs(eventName, data, CONTRACT_VERSION_V2, parseFinalV2);
}

export function isFinalV2(result: FinalResult | FinalResultV2): result is FinalResultV2 {
  return Object.prototype.hasOwnProperty.call(result, 'objective');
}
