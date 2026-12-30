// @vitest-environment jsdom
/**
 * 사용 불가 판정·가성비·선수 지정·팀컬러 기준 응답(docs/squad-options-contract.md §3).
 * 모의 가상 선수와 가상 수치만 쓴다.
 */
import { mount } from '@vue/test-utils';
import { afterEach, describe, expect, it } from 'vitest';
import ObjectivePicker from '../src/components/ObjectivePicker.vue';
import ResultView from '../src/components/ResultView.vue';
import StatusStrip from '../src/components/StatusStrip.vue';
import { parseObjectives } from '../src/contracts/agentObjectives';
import { ContractError } from '../src/contracts/webAgentV1';
import { parseFinalV2, type FinalResultV2 } from '../src/contracts/webAgentV2';
import { finalForV2, objectivesResponse } from '../src/mocks/fixtures';
import { FIXED_NOW } from './helpers';

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

const view = (result: FinalResultV2) => {
  const w = mount(ResultView, { props: { outcome: { kind: 'final', result: parseFinalV2(result) }, expired: false } });
  mounted.push(w);
  return w;
};
const value = () => clone(finalForV2('optimal', FIXED_NOW, 'ovr_value')!);

/** 첫 행은 고정·보유, 마지막이 아닌 가상 인물 하나는 제외로 지정한 결과. */
function adjusted(): FinalResultV2 {
  const final = clone(finalForV2('optimal', FIXED_NOW, 'ovr')!);
  const rows = final.squad!.rows;
  const first = rows[0]!;
  const own = { spid: first.spid, reinforce_level: first.reinforce_level };
  final.conditions!.adjustments = { exclude: [{ scope: 'person', id: '999999' }], pin: [{ slot: first.slot, ...own }], owned: [own] };
  first.owned = true;
  final.squad!.purchase_price = (BigInt(final.squad!.total_price) - BigInt(first.price)).toString();
  return final;
}

function teamBasis(): FinalResultV2 {
  const final = value();
  const squad = final.squad!;
  for (const row of squad.rows) {
    row.team_color_bonus = 4;
    row.team_color_ovr = row.raw_ovr + 4;
  }
  const total = squad.total_ovr + 44;
  squad.team_color = {
    rules_version: 'a'.repeat(64),
    club: { name: final.conditions!.team_color, tier: 4, members: 11, all_stats: 4, stats: { speed: 3 } },
    enhancements: [],
    total_ovr: total,
  };
  final.objective.ovr_basis = 'team_color';
  final.objective.value = { max_ovr: total + 3, concession: 3 };
  return final;
}

describe('방식 목록', () => {
  it('가성비는 정책 없이 사용할 수 있고 부족한 능력치 사유를 받는다', () => {
    const raw = objectivesResponse('available');
    const body = clone(raw.body) as { objectives: Record<string, unknown>[] };
    body.objectives[1] = { ...body.objectives[1], available: false, reason: 'missing_abilities', policy: null };
    body.objectives.push({ id: 'ovr_value', available: true, reason: null, policy: null, parameters: null });
    const listing = parseObjectives(body, 200);
    expect(listing.objectives.map((o) => o.id)).toContain('ovr_value');

    const w = mount(ObjectivePicker, {
      props: { check: { kind: 'listed', listing }, checking: false, modelValue: 'ovr', disabled: false },
    });
    mounted.push(w);
    expect(w.text()).toContain('가성비');
    expect(w.get('[data-testid="objective-reason"]').text()).toContain('능력치가 없어');
  });

  it('지금 서버의 세 항목 목록도 읽는다', () => {
    const body = clone(objectivesResponse('available').body) as { objectives: unknown[] };
    expect(parseObjectives(body, 200).objectives).toHaveLength(3);
  });
});

describe('가성비 결과', () => {
  it('실제 양보 폭을 보이고 점수는 보이지 않는다', () => {
    const final = value();
    const w = view(final);
    const total = final.squad!.total_ovr;
    expect(w.get('[data-testid="value-summary"]').text()).toBe(`OVR 합 ${total} · 최고 ${total + 3}보다 3 낮음`);
    expect(w.find('[data-testid="row-score"]').exists()).toBe(false);
    expect(w.text()).toContain('실험');
  });

  it.each<[string, (f: FinalResultV2) => void]>([
    ['값 누락', (f) => delete f.objective.value],
    ['양보 범위 밖', (f) => (f.objective.value!.max_ovr += 1)],
    ['최댓값 초과', (f) => (f.objective.value!.max_ovr -= 4)],
    ['다른 방식의 값', (f) => (f.objective.id = 'ovr')],
  ])('%s → 거부', (_name, change) => {
    const final = value();
    change(final);
    expect(() => parseFinalV2(final)).toThrow(ContractError);
  });

  it('팀컬러 기준이면 적용 합계를 먼저 보인다', () => {
    const final = teamBasis();
    const w = view(final);
    expect(w.get('[data-testid="value-summary"]').text()).toContain('팀컬러 적용 OVR 합');
    expect(w.get('[data-testid="team-color-bar"]').text()).toContain('팀컬러를 적용한 OVR로 골랐습니다');
    const strip = mount(StatusStrip, {
      props: { phase: 'idle', outcome: { kind: 'final', result: parseFinalV2(final) }, expired: false, observedAt: null },
    });
    mounted.push(strip);
    expect(strip.get('[data-testid="summary-ovr"]').text()).toBe(String(final.squad!.team_color!.total_ovr));
  });

  it('팀컬러 기준에는 팀컬러가 필요하다', () => {
    const final = teamBasis();
    delete final.squad!.team_color;
    for (const row of final.squad!.rows) {
      delete row.team_color_bonus;
      delete row.team_color_ovr;
    }
    expect(() => parseFinalV2(final)).toThrow(ContractError);
  });
});

describe('선수 지정', () => {
  it('보유 표시와 구매 비용을 나눠 보인다', () => {
    const final = adjusted();
    const w = view(final);
    expect(w.findAll('[data-testid="row-owned"]')).toHaveLength(1);
    expect(w.get('[data-testid="purchase-price"]').text()).toContain('구매 비용');
    expect(w.text()).toContain('1건');
    expect(parseFinalV2(final).squad!.purchase_price).toBe(final.squad!.purchase_price);
  });

  it('보유가 있으면 예산은 구매 비용으로 검사한다', () => {
    const final = adjusted();
    final.conditions!.price_cap = final.squad!.purchase_price!;
    expect(parseFinalV2(final).conditions!.price_cap).toBe(final.squad!.purchase_price);
    final.conditions!.price_cap = (BigInt(final.squad!.purchase_price!) - 1n).toString();
    expect(() => parseFinalV2(final)).toThrow(ContractError);
  });

  it.each<[string, (f: FinalResultV2) => void]>([
    ['구매 비용 불일치', (f) => (f.squad!.purchase_price = f.squad!.total_price)],
    ['구매 비용 누락', (f) => delete f.squad!.purchase_price],
    ['보유 표시 누락', (f) => delete f.squad!.rows[0]!.owned],
    ['지정 없는 보유 표시', (f) => (f.squad!.rows[1]!.owned = true)],
    ['제외한 카드', (f) => (f.conditions!.adjustments!.exclude = [{ scope: 'card', id: f.squad!.rows[2]!.spid }])],
    ['제외한 인물', (f) => (f.conditions!.adjustments!.exclude = [{ scope: 'person', id: f.squad!.rows[2]!.person_id }])],
    ['다른 자리의 고정', (f) => (f.conditions!.adjustments!.pin![0]!.slot = f.squad!.rows[1]!.slot)],
    ['빈 지정', (f) => (f.conditions!.adjustments = {})],
    ['빈 목록', (f) => (f.conditions!.adjustments!.exclude = [])],
  ])('%s → 거부', (_name, change) => {
    const final = adjusted();
    change(final);
    expect(() => parseFinalV2(final)).toThrow(ContractError);
  });
});
