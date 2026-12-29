/**
 * 선수 조건 선택 항목(player-conditions-contract.md §3): 엄격 검사와 화면 표시. 모의 가상 자료만 쓴다.
 */
import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import ResultView from '../src/components/ResultView.vue';
import { ContractError } from '../src/contracts/webAgentV1';
import { groupSlots, parseFinalV2 } from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { FIXED_NOW } from './helpers';

type Json = Record<string, any>;
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const base = (objective: 'ovr' | 'stat_score' = 'stat_score') => clone(finalForV2('optimal', FIXED_NOW, objective)) as unknown as Json;

/** 조건을 더한 응답. 대상 자리의 약발은 4, 나머지는 관측 없음이다. */
function withConditions(d: Json = base()): Json {
  d.conditions.player_rules = [{ group: 'attackers', attribute: 'weak_foot', min: 4 }];
  d.conditions.focus = { group: 'attackers' };
  const slots = groupSlots(d.conditions.formation, 'attackers');
  for (const row of d.squad.rows) row.weak_foot = slots.includes(row.slot) ? 4 : null;
  return d;
}

const target = (d: Json): Json => d.squad.rows.find((r: Json) => r.slot === 'ST');

describe('선수 조건 응답', () => {
  it('항목이 없는 기존 응답은 그대로 읽는다', () => {
    const result = parseFinalV2(base());
    expect(result.conditions).not.toHaveProperty('player_rules');
    expect(result.conditions).not.toHaveProperty('focus');
    expect(result.squad!.rows[0]).not.toHaveProperty('weak_foot');
  });

  it('조건과 행의 약발을 받는다', () => {
    const result = parseFinalV2(withConditions());
    expect(result.conditions!.player_rules).toEqual([{ group: 'attackers', attribute: 'weak_foot', min: 4 }]);
    expect(result.conditions!.focus).toEqual({ group: 'attackers' });
    expect(result.squad!.rows.find((r) => r.slot === 'ST')!.weak_foot).toBe(4);
    expect(result.squad!.rows.find((r) => r.slot === 'GK')!.weak_foot).toBeNull();
  });

  it.each<[string, (d: Json) => void]>([
    ['빈 조건 목록', (d) => (d.conditions.player_rules = [])],
    ['조건 2개', (d) => d.conditions.player_rules.push(clone(d.conditions.player_rules[0]))],
    ['모르는 대상', (d) => (d.conditions.player_rules[0].group = 'defenders')],
    ['모르는 항목', (d) => (d.conditions.player_rules[0].attribute = 'speed')],
    ['범위 밖 하한', (d) => (d.conditions.player_rules[0].min = 6)],
    ['알 수 없는 필드', (d) => (d.conditions.focus.share = 60)],
    ['null 우선 조건', (d) => (d.conditions.focus = null)],
    ['약발 누락 행', (d) => delete d.squad.rows[0].weak_foot],
    ['대상 자리 약발 미달', (d) => (target(d).weak_foot = 3)],
    ['대상 자리 관측 없음', (d) => (target(d).weak_foot = null)],
    ['조건 없는 약발', (d) => delete d.conditions.player_rules],
  ])('%s → 거부', (_name, change) => {
    const d = withConditions();
    change(d);
    expect(() => parseFinalV2(d)).toThrow(ContractError);
  });

  it('OVR 방식의 공격 우선은 거부한다', () => {
    const d = base('ovr');
    d.conditions.focus = { group: 'attackers' };
    expect(() => parseFinalV2(d)).toThrow(ContractError);
  });
});

describe('선수 조건 표시', () => {
  const show = (d: Json) =>
    mount(ResultView, { props: { outcome: { kind: 'final', result: parseFinalV2(d) }, expired: false } });

  it('실제 자리와 함께 조건과 대상 자리의 급여·비용을 보인다', () => {
    const d = withConditions();
    const slots = groupSlots(d.conditions.formation, 'attackers');
    const salary = d.squad.rows
      .filter((r: Json) => slots.includes(r.slot))
      .reduce((total: bigint, r: Json) => total + BigInt(r.salary), 0n);
    const view = show(d);
    const label = `공격수(${slots.join('·')})`;
    expect(view.text()).toContain(`${label} 약발 4 이상`);
    expect(view.text()).toContain(`${label} 점수 우선`);
    expect(view.get('[data-testid="focus-summary"]').text()).toContain(`급여 ${salary} /`);
  });

  it('조건이 없으면 요약을 만들지 않는다', () => {
    expect(show(base()).find('[data-testid="focus-summary"]').exists()).toBe(false);
  });
});
