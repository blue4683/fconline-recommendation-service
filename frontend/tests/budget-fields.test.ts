/**
 * 해 없음 진단·동점 비교·예산 확장 응답 필드(docs/budget-options-contract.md §3)의 계약 검사.
 * 모의 가상 선수와 가상 수치만 쓴다.
 */
import { describe, expect, it } from 'vitest';
import { ContractError } from '../src/contracts/webAgentV1';
import {
  overPercent,
  parseFinalV2,
  stretchedCap,
  type FinalResultV2,
  type SquadV2,
} from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { FIXED_NOW } from './helpers';

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const optimal = () => clone(finalForV2('optimal', FIXED_NOW, 'ovr')!);
const infeasible = () => clone(finalForV2('infeasible', FIXED_NOW, 'ovr')!);
const rejects = (final: unknown, path: RegExp) => {
  expect(() => parseFinalV2(final)).toThrow(ContractError);
  expect(() => parseFinalV2(final)).toThrow(path);
};
type Loose = Record<string, unknown>;

/** 두 번째 선수의 가격만 delta만큼 낮춘 스쿼드. */
function cheaper(squad: SquadV2, delta = 1n): SquadV2 {
  const other = clone(squad);
  const row = other.rows[1]!;
  row.price = (BigInt(row.price) - delta).toString();
  other.total_price = (BigInt(other.total_price) - delta).toString();
  if (other.purchase_price !== undefined) other.purchase_price = (BigInt(other.purchase_price) - delta).toString();
  return other;
}

function statScores(squad: SquadV2) {
  const slots = squad.rows.map((row, i) => ({ slot: row.slot, base: '135.10', lowest_cost: i === 1 ? '134.20' : '135.10' }));
  return {
    policy: { policy_id: 'mock-stat-score', version: '7a'.repeat(32), status: 'experimental' as const },
    base: '1486.10',
    lowest_cost: '1485.20',
    slots,
  };
}

function found(): FinalResultV2 {
  const final = optimal();
  final.tie = { status: 'found', squad: cheaper(final.squad!) };
  return final;
}

/** 예산을 price_cap으로 낮춘 확장 결과. */
function stretched(priceCap: string): FinalResultV2 {
  const final = optimal();
  delete final.tie;
  final.conditions!.price_cap = priceCap;
  final.conditions!.budget_stretch = 10;
  const amount = BigInt(final.squad!.total_price) - BigInt(priceCap);
  if (amount > 0n) final.squad!.over_budget = { amount: amount.toString(), percent: overPercent(amount, BigInt(priceCap)) };
  return final;
}

describe('새 필드가 없는 기존 응답', () => {
  it('지금과 같이 읽고 새 키를 만들지 않는다', () => {
    const parsed = parseFinalV2(clone(finalForV2('feasible', FIXED_NOW, 'ovr')!));
    expect(parsed).not.toHaveProperty('tie');
    expect(parsed).not.toHaveProperty('diagnosis');
    expect(parsed.squad).not.toHaveProperty('over_budget');
    expect(parsed.conditions).not.toHaveProperty('budget_stretch');
  });
});

describe('해 없음 진단', () => {
  it('세 사유를 읽는다', () => {
    const cap = infeasible().conditions!.price_cap;
    for (const diagnosis of [
      { reason: 'budget' as const, min_price: (BigInt(cap) + 1n).toString() },
      { reason: 'position' as const, slots: ['LW'] },
      { reason: 'combination' as const },
    ]) {
      expect(parseFinalV2({ ...infeasible(), diagnosis }).diagnosis).toEqual(diagnosis);
    }
  });

  it('예산 이하의 최소 금액, 포메이션에 없는 자리, 다른 사유의 값은 거부한다', () => {
    const cap = infeasible().conditions!.price_cap;
    const with_ = (diagnosis: unknown) => ({ ...infeasible(), diagnosis });
    rejects(with_({ reason: 'budget', min_price: cap }), /min_price/);
    rejects(with_({ reason: 'budget', min_price: 1 }), /min_price/);
    rejects(with_({ reason: 'position', slots: [] }), /slots/);
    rejects(with_({ reason: 'position', slots: ['ST', 'CDM', 'XX'] }), /slots/);
    rejects(with_({ reason: 'position', slots: ['LW', 'LW'] }), /slots/);
    rejects(with_({ reason: 'combination', slots: ['LW'] }), /slots/);
    rejects(with_(null), /diagnosis/);
  });

  it('해 없음이 아닌 결과에는 없어야 한다', () => {
    rejects({ ...optimal(), diagnosis: { reason: 'combination' } }, /diagnosis/);
  });
});

describe('동점 비교', () => {
  it('세 상태를 읽고 점수가 없어도 받는다', () => {
    expect(parseFinalV2(found()).tie).toMatchObject({ status: 'found' });
    for (const status of ['same', 'unchecked'] as const) {
      expect(parseFinalV2({ ...optimal(), tie: { status } }).tie).toEqual({ status });
    }
  });

  it('점수의 자리 순서와 합계를 대조한다', () => {
    const final = found();
    const tie = final.tie as Loose;
    tie.stat_scores = statScores(final.squad!);
    expect(parseFinalV2(final).tie).toMatchObject({ stat_scores: { base: '1486.10', lowest_cost: '1485.20' } });
    for (const key of ['base', 'lowest_cost'] as const) {
      tie.stat_scores = { ...statScores(final.squad!), [key]: '1486.11' };
      rejects(final, /stat_scores/);
    }
    const swapped = statScores(final.squad!);
    swapped.slots.reverse();
    tie.stat_scores = swapped;
    rejects(final, /slot/);
  });

  it('위조한 OVR 합·비용·급여·선수를 거부한다', () => {
    const forged = (change: (squad: SquadV2) => void) => {
      const final = found();
      const tie = final.tie as { squad: SquadV2 };
      change(tie.squad);
      return final;
    };
    rejects(forged((s) => (s.total_ovr += 1)), /total_ovr/);
    rejects(
      forged((s) => {
        s.rows[1]!.raw_ovr += 1;
        s.rows[1]!.performance += 0.5;
        s.total_ovr += 1;
        s.performance += 0.5;
        s.outfield_ovr += 1;
      }),
      /tie\.squad/,
    );
    rejects(forged((s) => (s.total_price = (BigInt(s.total_price) + 1n).toString())), /total_price/);
    rejects(forged((s) => (s.total_salary = '1')), /total_salary/);
    rejects(forged((s) => s.rows.pop()), /rows/);
    const equal = optimal();
    equal.tie = { status: 'found', squad: clone(equal.squad!) };
    rejects(equal, /비용/);
  });

  it('보유 지정이 있으면 구매 비용으로 비교하고 지정 검사를 똑같이 적용한다', () => {
    const final = optimal();
    const first = final.squad!.rows[0]!;
    const own = { spid: first.spid, reinforce_level: first.reinforce_level };
    final.conditions!.adjustments = { owned: [own], pin: [{ slot: first.slot, ...own }] };
    first.owned = true;
    final.squad!.purchase_price = (BigInt(final.squad!.total_price) - BigInt(first.price)).toString();
    final.tie = { status: 'found', squad: cheaper(final.squad!) };
    expect(parseFinalV2(final).tie).toMatchObject({ status: 'found' });

    delete final.tie.squad.rows[0]!.owned;
    rejects(final, /owned/);
    final.tie.squad = cheaper(final.squad!);
    final.tie.squad.rows[0]!.spid = '1';
    rejects(final, /고정/);
  });

  it('확장이 아닌 OVR 방식의 optimal에 비교가 없으면 거부한다', () => {
    const final = optimal();
    delete final.tie;
    rejects(final, /비교가 필요합니다/);
  });

  it('OVR 방식의 optimal이 아닌 결과에는 없어야 한다', () => {
    rejects({ ...infeasible(), tie: { status: 'same' } }, /tie/);
    rejects({ ...clone(finalForV2('feasible', FIXED_NOW, 'ovr')!), tie: { status: 'same' } }, /tie/);
    rejects({ ...clone(finalForV2('optimal', FIXED_NOW, 'ovr_value')!), tie: { status: 'same' } }, /tie/);
    const final = stretched('4900000000');
    final.tie = { status: 'same' };
    rejects(final, /tie/);
    rejects({ ...optimal(), tie: { status: 'same', squad: optimal().squad } }, /squad/);
    rejects({ ...optimal(), tie: null }, /tie/);
  });
});

describe('예산 10% 확장', () => {
  it('초과액과 올림한 초과율을 읽는다', () => {
    const parsed = parseFinalV2(stretched('4900000000'));
    expect(parsed.conditions?.budget_stretch).toBe(10);
    expect(parsed.squad?.over_budget).toEqual({ amount: '80000000', percent: '1.7' });
    expect(parseFinalV2(stretched('4980000000')).squad).not.toHaveProperty('over_budget');
  });

  it('정수 상한까지 받고 1 BP를 넘으면 거부한다', () => {
    const total = BigInt(optimal().squad!.total_price);
    // 지불액이 floor(cap * 110 / 100)과 같은 가장 작은 예산과, 그보다 1 BP 작은 예산.
    const cap = (total * 100n + 109n) / 110n;
    expect(stretchedCap(cap.toString())).toBeGreaterThanOrEqual(total);
    expect(stretchedCap((cap - 1n).toString())).toBeLessThan(total);
    expect(parseFinalV2(stretched(cap.toString())).squad?.over_budget).toBeDefined();
    rejects(stretched((cap - 1n).toString()), /예산/);
  });

  it('2^53을 넘는 금액에서도 1 BP를 구분한다', () => {
    const huge = clone(finalForV2('huge_numbers', FIXED_NOW, 'ovr')!);
    delete huge.tie;
    const total = BigInt(huge.squad!.total_price);
    huge.conditions!.price_cap = (total - 1n).toString();
    huge.conditions!.budget_stretch = 10;
    huge.squad!.over_budget = { amount: '1', percent: '0.1' };
    expect(parseFinalV2(huge).squad?.over_budget?.amount).toBe('1');
    huge.squad!.over_budget = { amount: '2', percent: '0.1' };
    rejects(huge, /amount/);
  });

  it('초과 표시가 빠지거나 값이 다르면 거부한다', () => {
    const missing = stretched('4900000000');
    delete missing.squad!.over_budget;
    rejects(missing, /over_budget/);
    const wrong = stretched('4900000000');
    wrong.squad!.over_budget!.percent = '1.6';
    rejects(wrong, /percent/);
    const extra = stretched('4980000000');
    extra.squad!.over_budget = { amount: '0', percent: '0.0' };
    rejects(extra, /over_budget/);
    const plain = optimal();
    plain.squad!.over_budget = { amount: '1', percent: '0.1' };
    rejects(plain, /over_budget/);
  });

  it('확장이 아닌 결과는 지금처럼 예산을 넘으면 거부한다', () => {
    const final = optimal();
    final.conditions!.price_cap = '4900000000';
    rejects(final, /예산 상한/);
  });

  it('OVR 방식의 10만 받는다', () => {
    const other = stretched('4980000000');
    (other.conditions as unknown as Loose).budget_stretch = 5;
    rejects(other, /budget_stretch/);
    const value = clone(finalForV2('optimal', FIXED_NOW, 'ovr_value')!);
    value.conditions!.budget_stretch = 10;
    rejects(value, /budget_stretch/);
  });
});
