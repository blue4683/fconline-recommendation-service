/** agent-card-search.v1 (GET /cards/search) 파서. docs/squad-options-contract.md §7. */
import { arr, decimalString, exactKeys, fail, int, obj, str } from './webAgentV1';

export const SCHEMA_VERSION_CARD_SEARCH = 'agent-card-search.v1';
export const CARD_SEARCH_LIMIT = 20;
export const CARD_QUERY_LENGTH = 30;

export interface CardSearchItem {
  spid: string;
  person_id: string;
  name: string;
  season_id: number;
  season: string | null;
  reinforce_level: number;
  positions: string[];
  position_ovr: Readonly<Record<string, number>>;
  salary: string | null;
  price: string | null;
}

export interface CardSearchResult {
  items: CardSearchItem[];
  truncated: boolean;
}

function parseItem(value: unknown, path: string): CardSearchItem {
  const o = obj(value, path);
  exactKeys(o, path, [
    'spid', 'person_id', 'name', 'season_id', 'season', 'reinforce_level',
    'positions', 'position_ovr', 'salary', 'price',
  ]);
  const positions = arr(o.positions, `${path}.positions`).map((v, i) => str(v, `${path}.positions[${i}]`, { nonEmpty: true }));
  const ovr = obj(o.position_ovr, `${path}.position_ovr`);
  exactKeys(ovr, `${path}.position_ovr`, positions);
  return {
    spid: decimalString(o.spid, `${path}.spid`, 30),
    person_id: decimalString(o.person_id, `${path}.person_id`, 30),
    name: str(o.name, `${path}.name`, { nonEmpty: true }),
    season_id: int(o.season_id, `${path}.season_id`, 0, Number.MAX_SAFE_INTEGER),
    season: o.season === null ? null : str(o.season, `${path}.season`),
    reinforce_level: int(o.reinforce_level, `${path}.reinforce_level`, 5, 11),
    positions,
    position_ovr: Object.fromEntries(positions.map((p) => [p, int(ovr[p], `${path}.position_ovr.${p}`, 0, 200)])),
    salary: o.salary === null ? null : decimalString(o.salary, `${path}.salary`, 19),
    price: o.price === null ? null : decimalString(o.price, `${path}.price`, 34),
  };
}

export function parseCardSearch(value: unknown): CardSearchResult {
  const o = obj(value, 'search');
  exactKeys(o, 'search', ['schema_version', 'items', 'truncated']);
  if (o.schema_version !== SCHEMA_VERSION_CARD_SEARCH) fail('search.schema_version', '지원하지 않는 버전입니다');
  if (typeof o.truncated !== 'boolean') fail('search.truncated', '참/거짓이 필요합니다');
  const items = arr(o.items, 'search.items').map((v, i) => parseItem(v, `search.items[${i}]`));
  if (items.length > CARD_SEARCH_LIMIT) fail('search.items', '항목 수가 범위를 벗어났습니다');
  return { items, truncated: o.truncated as boolean };
}
