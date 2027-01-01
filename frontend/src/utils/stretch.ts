/** 예산 10% 확장 버튼을 보일지와, 확장 결과를 기본 결과와 어떻게 비교할지 정한다. */
import {
  DEFAULT_OBJECTIVE,
  stretchedCap,
  type FinalResultV2,
  type SquadRowV2,
  type SquadV2,
} from '../contracts/webAgentV2';

/** 확장 요청을 보낼 수 있는 결과인지. 해 없음은 최소 필요 예산이 110% 안일 때만이다. */
export function canStretch(result: FinalResultV2): boolean {
  const conditions = result.conditions;
  if (!conditions || conditions.budget_stretch || result.objective.id !== DEFAULT_OBJECTIVE) return false;
  if (result.status === 'optimal') return true;
  const diagnosis = result.diagnosis;
  return diagnosis?.reason === 'budget' && BigInt(diagnosis.min_price) <= stretchedCap(conditions.price_cap);
}

export type Comparison =
  /** 자료나 OVR 기준이 달라 두 합을 뺄 수 없다. */
  | { kind: 'incomparable' }
  | { kind: 'no_squad' }
  /** 기본 추천이 해 없음이라 차이가 없다. */
  | { kind: 'fresh'; squad: SquadV2; total: number; confirmed: boolean }
  | {
      kind: 'compared';
      squad: SquadV2;
      delta: number;
      total: number;
      /** 기본 "예산 활용" 스쿼드에 없던 카드·강화의 자리. */
      changed: ReadonlySet<string>;
      confirmed: boolean;
    };

function reached(result: FinalResultV2, squad: SquadV2): number {
  return result.objective.ovr_basis ? squad.team_color!.total_ovr : squad.total_ovr;
}

const card = (row: SquadRowV2): string => `${row.spid}:${row.reinforce_level}`;

export function compareStretch(base: FinalResultV2, stretched: FinalResultV2): Comparison {
  if (base.versions.material !== stretched.versions.material) return { kind: 'incomparable' };
  const squad = stretched.squad;
  if (!squad) return { kind: 'no_squad' };
  const total = reached(stretched, squad);
  const confirmed = stretched.status === 'optimal';
  if (!base.squad) return { kind: 'fresh', squad, total, confirmed };
  if (base.objective.ovr_basis !== stretched.objective.ovr_basis) return { kind: 'incomparable' };
  const delta = total - reached(base, base.squad);
  // 상한을 넓힌 증명된 최댓값이 기본보다 낮으면 같은 자료가 아니다.
  if (confirmed && delta < 0) return { kind: 'incomparable' };
  const kept = new Set(base.squad.rows.map(card));
  const changed = new Set(squad.rows.filter((row) => !kept.has(card(row))).map((row) => row.slot));
  return { kind: 'compared', squad, delta, total, changed, confirmed };
}
