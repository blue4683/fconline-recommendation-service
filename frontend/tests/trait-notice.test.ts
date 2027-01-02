/** 8강 특성 가정과 상세를 확인하지 못한 카드 안내. 가상 선수와 수치만 쓴다. */
import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import ResultView from '../src/components/ResultView.vue';
import SquadTable from '../src/components/SquadTable.vue';
import { ContractError } from '../src/contracts/webAgentV1';
import { parseFinalV2, type ObjectiveId } from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { FIXED_NOW } from './helpers';

type Row = { reinforce_level: number; assumed_trait?: unknown };
type Body = { squad: { rows: Row[] }; data_notice?: unknown };
const body = (objective: ObjectiveId) =>
  JSON.parse(JSON.stringify(finalForV2('optimal', FIXED_NOW, objective))) as Body;

const shown = (value: Body) =>
  mount(ResultView, { props: { outcome: { kind: 'final', result: parseFinalV2(value) }, expired: false } });

/** 첫 8강 이상 행. 모의 자료에는 8강 이상이 있어야 한다. */
const graded = (value: Body) => value.squad.rows.findIndex((r) => r.reinforce_level >= 8);

describe('8강 특성 가정', () => {
  it('8강 이상 행의 특성 이름을 표에 보인다', () => {
    const value = body('stat_score');
    const index = graded(value);
    expect(index).toBeGreaterThanOrEqual(0);
    value.squad.rows[index]!.assumed_trait = '가상 특성';
    const result = parseFinalV2(value);
    expect(result.squad!.rows[index]!.assumed_trait).toBe('가상 특성');
    const w = mount(SquadTable, { props: { squad: result.squad!, scores: true } });
    expect(w.get('[data-testid=row-assumed-trait]').text()).toBe('특성 가정: 가상 특성');
    w.unmount();
  });

  it('특성이 없으면 표시하지 않는다', () => {
    const w = shown(body('stat_score'));
    expect(w.find('[data-testid=row-assumed-trait]').exists()).toBe(false);
    w.unmount();
  });

  it.each<[string, unknown]>([
    ['빈 이름', ' '],
    ['문자열이 아님', 3],
    ['null', null],
  ])('%s은 거부한다', (_name, trait) => {
    const value = body('stat_score');
    value.squad.rows[graded(value)]!.assumed_trait = trait;
    expect(() => parseFinalV2(value)).toThrow(ContractError);
  });

  it('8강 미만과 OVR 결과에는 둘 수 없다', () => {
    const low = body('stat_score');
    const index = low.squad.rows.findIndex((r) => r.reinforce_level < 8);
    expect(index).toBeGreaterThanOrEqual(0);
    low.squad.rows[index]!.assumed_trait = '가상 특성';
    expect(() => parseFinalV2(low)).toThrow(ContractError);
    const ovr = body('ovr');
    ovr.squad.rows[graded(ovr)]!.assumed_trait = '가상 특성';
    expect(() => parseFinalV2(ovr)).toThrow(ContractError);
  });
});

describe('상세를 확인하지 못한 카드', () => {
  it('뺀 카드 수를 알린다', () => {
    const w = shown({ ...body('stat_score'), data_notice: { unchecked_cards: 4 } });
    expect(w.get('[data-testid=data-notice]').text()).toBe('상세를 확인하지 못한 카드 4장을 빼고 추천했습니다.');
    w.unmount();
  });

  it('가격과 상세 안내를 함께 보인다', () => {
    const w = shown({ ...body('stat_score'), data_notice: { unpriced_cards: 2, unchecked_cards: 4 } });
    const text = w.get('[data-testid=data-notice]').text();
    expect(text).toContain('가격을 확인하지 못한 카드 2장');
    expect(text).toContain('상세를 확인하지 못한 카드 4장');
    w.unmount();
  });

  it('OVR 결과에는 둘 수 없다', () => {
    expect(() => parseFinalV2({ ...body('ovr'), data_notice: { unchecked_cards: 4 } })).toThrow(ContractError);
  });
});
