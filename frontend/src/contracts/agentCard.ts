/**
 * agent-card.v1 (GET /cards/{spid}?level={5..11}) 계약 파서와 능력치 라벨.
 * docs/agent-card-contract.md 기준으로 없는 필드(키/체중/체형 등)를 만들지 않고,
 * season === null 이나 6~11강 증분 누락 능력치도 그대로 보존한다.
 */
import {
  MAX_SALARY,
  arr,
  decimalString,
  exactKeys,
  fail,
  int,
  isoTime,
  obj,
  str,
} from './webAgentV1';

export const SCHEMA_VERSION_CARD = 'agent-card.v1';

export const CARD_ERROR_CODES = [
  'card_not_found',
  'level_not_observed',
  'data_expired',
  'unsupported_level',
  'agent_unavailable',
] as const;

export type CardErrorCode = (typeof CARD_ERROR_CODES)[number];

export interface CardDetail {
  schema_version: typeof SCHEMA_VERSION_CARD;
  spid: string;
  name: string;
  season_id: number;
  season: string | null;
  reinforce_level: number;
  positions: string[];
  position_ovr: Readonly<Record<string, number>>;
  stats: Readonly<Record<string, number>>;
  left_foot: number | null;
  right_foot: number | null;
  salary: string | null;
  observed_at: string;
}

export type StatGroup = '공격 · 패스' | '스피드 · 피지컬' | '수비' | 'GK';

export interface StatSpec {
  key: string;
  label: string;
  group: StatGroup;
}

/** docs/agent-card-contract.md 18개 스탯 키와 FRS/schema/keyword.json 공식 한글명. */
export const CARD_STAT_SPECS: readonly StatSpec[] = [
  { key: 'goal_determination', label: '골 결정력', group: '공격 · 패스' },
  { key: 'composure', label: '침착성', group: '공격 · 패스' },
  { key: 'short_pass', label: '짧은 패스', group: '공격 · 패스' },
  { key: 'cross', label: '크로스', group: '공격 · 패스' },
  { key: 'dribble', label: '드리블', group: '공격 · 패스' },
  { key: 'agility', label: '민첩성', group: '공격 · 패스' },
  { key: 'speed', label: '속력', group: '스피드 · 피지컬' },
  { key: 'accelartion', label: '가속력', group: '스피드 · 피지컬' },
  { key: 'struggle', label: '몸싸움', group: '스피드 · 피지컬' },
  { key: 'stamina', label: '스태미너', group: '스피드 · 피지컬' },
  { key: 'header', label: '헤더', group: '스피드 · 피지컬' },
  { key: 'jump', label: '점프', group: '스피드 · 피지컬' },
  { key: 'intercept', label: '가로채기', group: '수비' },
  { key: 'tackle', label: '태클', group: '수비' },
  { key: 'man-to-man_defense', label: '대인 수비', group: '수비' },
  { key: 'gk_diving', label: 'GK 다이빙', group: 'GK' },
  { key: 'gk_reaction_speed', label: 'GK 반응속도', group: 'GK' },
  { key: 'gk_positioning', label: 'GK 위치 선정', group: 'GK' },
];

export const CARD_STAT_LABELS: Readonly<Record<string, string>> = Object.fromEntries(
  CARD_STAT_SPECS.map((spec) => [spec.key, spec.label]),
);

const CARD_KEYS = [
  'schema_version',
  'spid',
  'name',
  'season_id',
  'season',
  'reinforce_level',
  'positions',
  'position_ovr',
  'stats',
  'left_foot',
  'right_foot',
  'salary',
  'observed_at',
] as const;

export const CARD_ERROR_MESSAGES: Readonly<Record<CardErrorCode, string>> = {
  card_not_found: '현재 관측 배치에서 해당 선수 카드를 찾지 못했습니다.',
  level_not_observed: '요청한 강화 단계의 능력치가 현재 배치에 관측되지 않았습니다.',
  data_expired: '관측 자료의 유효기간(24시간)이 만료되어 선수 상세를 불러올 수 없습니다.',
  unsupported_level: '지원하지 않는 강화 단계입니다. (5~11강만 조회 가능)',
  agent_unavailable: '서버의 선수 상세 조회 기능이 현재 비활성화되어 있습니다.',
};

function parseIntRecord(raw: unknown, path: string, min: number, max: number): Record<string, number> {
  const o = obj(raw, path);
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(o)) {
    if (k.trim() === '') fail(`${path}.${k}`, '빈 키는 허용되지 않습니다');
    out[k] = int(v, `${path}.${k}`, min, max);
  }
  return out;
}

export function parseCardDetail(value: unknown): CardDetail {
  const o = obj(value, 'card');
  exactKeys(o, 'card', CARD_KEYS);
  if (o.schema_version !== SCHEMA_VERSION_CARD) {
    fail('card.schema_version', `지원하지 않는 카드 스키마입니다: ${String(o.schema_version)}`);
  }
  const positions = arr(o.positions, 'card.positions').map((p, i) =>
    str(p, `card.positions[${i}]`, { nonEmpty: true }),
  );
  return {
    schema_version: SCHEMA_VERSION_CARD,
    spid: decimalString(o.spid, 'card.spid'),
    name: str(o.name, 'card.name', { nonEmpty: true }),
    season_id: int(o.season_id, 'card.season_id', 0, 1_000_000),
    season: o.season === null ? null : str(o.season, 'card.season', { nonEmpty: true }),
    reinforce_level: int(o.reinforce_level, 'card.reinforce_level', 5, 11),
    positions,
    position_ovr: parseIntRecord(o.position_ovr, 'card.position_ovr', 0, 200),
    stats: parseIntRecord(o.stats, 'card.stats', 0, 300),
    left_foot: o.left_foot === null ? null : int(o.left_foot, 'card.left_foot', 1, 5),
    right_foot: o.right_foot === null ? null : int(o.right_foot, 'card.right_foot', 1, 5),
    salary: o.salary === null ? null : decimalString(o.salary, 'card.salary', 20, MAX_SALARY),
    observed_at: isoTime(o.observed_at, 'card.observed_at'),
  };
}

const EXPECTED_STATUS: Readonly<Record<CardErrorCode, number>> = {
  card_not_found: 404,
  level_not_observed: 404,
  data_expired: 409,
  unsupported_level: 422,
  agent_unavailable: 503,
};

export function parseCardError(value: unknown, status: number): CardErrorCode {
  const root = obj(value, 'error');
  const detail = obj(root.detail, 'error.detail');
  const rawCode = detail.code;
  if (typeof rawCode !== 'string' || !(CARD_ERROR_CODES as readonly string[]).includes(rawCode)) {
    fail('error.detail.code', `알 수 없는 카드 오류 코드입니다: ${String(rawCode)}`);
  }
  const code = rawCode as CardErrorCode;
  if (EXPECTED_STATUS[code] !== status) {
    fail('error.status', `오류 코드 ${code}에 맞지 않는 HTTP ${status} 응답입니다.`);
  }
  return code;
}
