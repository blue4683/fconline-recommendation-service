/**
 * 팀컬러 표시 항목(docs/gk-concession-team-color.md §2).
 * web-agent.v2 squad의 선택 항목과 agent-card-team-color.v1 상세를 검사한다.
 * 보너스는 서버가 계산한다. 웹은 합이 맞는지만 대조하고 맞지 않으면 거부한다.
 */
import { arr, decimalString, exactKeys, fail, int, obj, str, type Obj } from './webAgentV1';

export const SCHEMA_VERSION_TEAM_COLOR = 'agent-card-team-color.v1';

/** 서버에 팀컬러 보너스 규칙이 있는 클럽. 그 밖의 클럽 결과에는 squad.team_color가 없는 것이 정상이다. */
export const TEAM_COLOR_CLUBS: readonly string[] = ['리버풀', '첼시', '바이에른 뮌헨'];

export interface ClubColor {
  name: string;
  tier: number;
  members: number;
  all_stats: number;
  stats: Readonly<Record<string, number>>;
}

export interface Enhancement {
  name: string;
  tier: number;
  min_level: number;
  members: number;
  all_stats: number;
}

export interface TeamColor {
  rules_version: string;
  club: ClubColor;
  enhancements: Enhancement[];
  total_ovr: number;
}

export interface TeamColorCard {
  schema_version: typeof SCHEMA_VERSION_TEAM_COLOR;
  rules_version: string;
  spid: string;
  reinforce_level: number;
  all_stats: number;
  stats: Readonly<Record<string, number>>;
  position_ovr: Readonly<Record<string, number>>;
  club: ClubColor;
  enhancement: Enhancement | null;
  missing_stats: string[];
}

/** 팀컬러 문구에 쓰는 세부 능력치 이름. 카드 18개 밖의 키만 더 있으면 된다. */
export const BONUS_STAT_LABELS: Readonly<Record<string, string>> = {
  reaction_speed: '반응 속도',
  ball_control: '볼 컨트롤',
  shooting_power: '슛 파워',
};

const HEX64 = /^[0-9a-f]{64}$/;

function rulesVersion(value: unknown, path: string): string {
  const version = str(value, path);
  if (!HEX64.test(version)) fail(path, '64자리 16진 규칙 해시가 필요합니다');
  return version;
}

function numbers(value: unknown, path: string, max: number): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [key, v] of Object.entries(obj(value, path))) out[key] = int(v, `${path}.${key}`, 0, max);
  return out;
}

function parseClub(value: unknown, path: string): ClubColor {
  const o = obj(value, path);
  exactKeys(o, path, ['name', 'tier', 'members', 'all_stats', 'stats']);
  return {
    name: str(o.name, `${path}.name`, { nonEmpty: true }),
    tier: int(o.tier, `${path}.tier`, 1, 4),
    members: int(o.members, `${path}.members`, 11, 11),
    all_stats: int(o.all_stats, `${path}.all_stats`, 0, 20),
    stats: numbers(o.stats, `${path}.stats`, 20),
  };
}

function parseEnhancement(value: unknown, path: string): Enhancement {
  const o = obj(value, path);
  exactKeys(o, path, ['name', 'tier', 'min_level', 'members', 'all_stats']);
  return {
    name: str(o.name, `${path}.name`, { nonEmpty: true }),
    tier: int(o.tier, `${path}.tier`, 1, 2),
    min_level: int(o.min_level, `${path}.min_level`, 5, 11),
    members: int(o.members, `${path}.members`, 1, 11),
    all_stats: int(o.all_stats, `${path}.all_stats`, 0, 20),
  };
}

export function parseTeamColor(value: unknown, path: string): TeamColor {
  const o = obj(value, path);
  exactKeys(o, path, ['rules_version', 'club', 'enhancements', 'total_ovr']);
  return {
    rules_version: rulesVersion(o.rules_version, `${path}.rules_version`),
    club: parseClub(o.club, `${path}.club`),
    enhancements: arr(o.enhancements, `${path}.enhancements`).map((e, i) =>
      parseEnhancement(e, `${path}.enhancements[${i}]`),
    ),
    total_ovr: int(o.total_ovr, `${path}.total_ovr`, 0, 2500),
  };
}

export function parseTeamColorCard(value: unknown): TeamColorCard {
  const path = 'team_color_card';
  const o: Obj = obj(value, path);
  exactKeys(o, path, [
    'schema_version',
    'rules_version',
    'spid',
    'reinforce_level',
    'all_stats',
    'stats',
    'position_ovr',
    'club',
    'enhancement',
    'missing_stats',
  ]);
  if (o.schema_version !== SCHEMA_VERSION_TEAM_COLOR) fail(`${path}.schema_version`, '지원하지 않는 스키마입니다');
  return {
    schema_version: SCHEMA_VERSION_TEAM_COLOR,
    rules_version: rulesVersion(o.rules_version, `${path}.rules_version`),
    spid: decimalString(o.spid, `${path}.spid`),
    reinforce_level: int(o.reinforce_level, `${path}.reinforce_level`, 5, 11),
    all_stats: int(o.all_stats, `${path}.all_stats`, 0, 40),
    stats: numbers(o.stats, `${path}.stats`, 340),
    position_ovr: numbers(o.position_ovr, `${path}.position_ovr`, 240),
    club: parseClub(o.club, `${path}.club`),
    enhancement: o.enhancement === null ? null : parseEnhancement(o.enhancement, `${path}.enhancement`),
    missing_stats: arr(o.missing_stats, `${path}.missing_stats`).map((k, i) =>
      str(k, `${path}.missing_stats[${i}]`, { nonEmpty: true }),
    ),
  };
}
