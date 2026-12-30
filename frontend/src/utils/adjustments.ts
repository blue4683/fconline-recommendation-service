/** 화면이 들고 있는 선수 지정 목록. 서버는 기억하지 않으므로 매 요청에 전체를 보낸다. */
import { ADJUSTMENT_LIMITS, type Adjustments } from '../contracts/webAgentV2';

export type AdjustAction =
  | { type: 'exclude'; scope: 'person' | 'card'; id: string; name: string }
  | { type: 'pin'; slot: string; spid: string; reinforce_level: number; name: string }
  | { type: 'owned'; spid: string; reinforce_level: number; name: string };

export function actionKey(a: AdjustAction): string {
  if (a.type === 'exclude') return `exclude:${a.scope}:${a.id}`;
  return `${a.type}:${a.type === 'pin' ? a.slot : ''}:${a.spid}:${a.reinforce_level}`;
}

export function actionLabel(a: AdjustAction): string {
  if (a.type === 'exclude') return `제외 · ${a.name} (${a.scope === 'person' ? '모든 시즌' : '이 카드만'})`;
  if (a.type === 'pin') return `고정 · ${a.slot} ${a.name} ${a.reinforce_level}강`;
  return `보유 · ${a.name} ${a.reinforce_level}강`;
}

/** 같은 항목은 두 번 담지 않는다. 모순되는 지정은 지우지 않고 서버가 되묻게 둔다. */
export function addAction(list: readonly AdjustAction[], action: AdjustAction): { list: AdjustAction[]; notice: string | null } {
  if (list.some((x) => actionKey(x) === actionKey(action))) return { list: [...list], notice: null };
  const limit = ADJUSTMENT_LIMITS[action.type];
  if (list.filter((x) => x.type === action.type).length >= limit) {
    return { list: [...list], notice: `이 지정은 ${limit}건까지 담을 수 있습니다.` };
  }
  return { list: [...list, action], notice: null };
}

export function toAdjustments(list: readonly AdjustAction[]): Adjustments | undefined {
  const out: Adjustments = {};
  for (const a of list) {
    if (a.type === 'exclude') (out.exclude ??= []).push({ scope: a.scope, id: a.id });
    else if (a.type === 'pin') (out.pin ??= []).push({ slot: a.slot, spid: a.spid, reinforce_level: a.reinforce_level });
    else (out.owned ??= []).push({ spid: a.spid, reinforce_level: a.reinforce_level });
  }
  return list.length === 0 ? undefined : out;
}
