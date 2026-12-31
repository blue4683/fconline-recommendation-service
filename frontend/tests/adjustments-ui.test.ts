// @vitest-environment jsdom
/** 선수 제외·고정·보유 화면(docs/squad-options-contract.md §6·§7). 가상 선수만 쓴다. */
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it } from 'vitest';
import AdjustmentPanel from '../src/components/AdjustmentPanel.vue';
import ResultView from '../src/components/ResultView.vue';
import { parseCardSearch } from '../src/contracts/cardSearch';
import { ContractError } from '../src/contracts/webAgentV1';
import { parseFinalV2 } from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { buildRequestV2 } from '../src/services/agentSession';
import { createCardSearcher } from '../src/services/cardSearch';
import { addAction, toAdjustments, type AdjustAction } from '../src/utils/adjustments';
import { FIXED_NOW } from './helpers';

const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

const ITEM = {
  spid: '101000001', person_id: '1', name: '가상선수', season_id: 101, season: null,
  reinforce_level: 8, positions: ['ST'], position_ovr: { ST: 120 }, salary: '20', price: null,
};
const RESPONSE = { schema_version: 'agent-card-search.v1', items: [ITEM], truncated: true };

describe('지정 목록', () => {
  const exclude: AdjustAction = { type: 'exclude', scope: 'person', id: '1', name: '가상선수' };

  it('같은 항목은 한 번만 담고 빈 목록은 요청에 싣지 않는다', () => {
    const once = addAction([], exclude).list;
    expect(addAction(once, exclude).list).toHaveLength(1);
    expect(toAdjustments([])).toBeUndefined();
    expect(toAdjustments(once)).toEqual({ exclude: [{ scope: 'person', id: '1' }] });
    expect('adjustments' in buildRequestV2('요청', 'ovr', 'r1')).toBe(false);
    expect(buildRequestV2('요청', 'ovr', 'r1', toAdjustments(once)).adjustments).toBeDefined();
  });

  it('상한을 넘으면 담지 않고 알린다', () => {
    let list: AdjustAction[] = [];
    for (let i = 0; i < 11; i += 1) list = addAction(list, { type: 'pin', slot: `S${i}`, spid: `${i}`, reinforce_level: 8, name: 'a' }).list;
    const next = addAction(list, { type: 'pin', slot: 'S11', spid: '99', reinforce_level: 8, name: 'a' });
    expect(next.list).toHaveLength(11);
    expect(next.notice).toContain('11건');
  });
});

describe('카드 찾기 응답', () => {
  it('계약 형식을 읽고 모르는 필드는 거부한다', () => {
    expect(parseCardSearch(RESPONSE).items[0]!.price).toBeNull();
    expect(() => parseCardSearch({ ...RESPONSE, extra: 1 })).toThrow(ContractError);
    expect(() => parseCardSearch({ ...RESPONSE, items: [{ ...ITEM, position_ovr: {} }] })).toThrow(ContractError);
  });

  it('한 번만 요청하고 오류는 안내로 바꾼다', async () => {
    const urls: string[] = [];
    const searcher = createCardSearcher('http://127.0.0.1:8001', async (url) => {
      urls.push(url);
      return new Response('{}', { status: 409 });
    });
    const result = await searcher({ club: '리버풀', q: '살라', level: 8 });
    expect(result).toEqual({ kind: 'error', message: '자료가 만료되어 선수를 찾을 수 없습니다.' });
    expect(urls).toHaveLength(1);
    expect(urls[0]).toContain('/cards/search?club=');
  });
});

describe('지정 화면', () => {
  const panel = (props: Record<string, unknown>) => {
    const w = mount(AdjustmentPanel, { props: { items: [], search: null, canRerun: false, ...props } });
    mounted.push(w);
    return w;
  };

  it('칩을 하나씩 또는 전부 지우고 다시 추천을 요청한다', async () => {
    const w = panel({ items: [{ type: 'owned', spid: '1', reinforce_level: 8, name: '가상선수' }], canRerun: true });
    expect(w.get('[data-testid="adjust-chip"]').text()).toContain('보유 · 가상선수 8강');
    await w.get('[data-testid="adjust-chip"] button').trigger('click');
    await w.get('[data-testid="adjust-clear"]').trigger('click');
    await w.get('[data-testid="adjust-rerun"]').trigger('click');
    expect(w.emitted('remove')).toEqual([['owned::1:8']]);
    expect(w.emitted('clear')).toHaveLength(1);
    expect(w.emitted('rerun')).toHaveLength(1);
  });

  it('찾은 카드를 자리에 고정한다', async () => {
    const w = panel({
      search: async () => ({ kind: 'ok', ...parseCardSearch(RESPONSE) }),
      slots: ['ST', 'GK'],
    });
    await w.get('[data-testid="search-name"]').setValue('가상');
    await w.get('form').trigger('submit');
    await flushPromises();
    const item = w.get('[data-testid="search-item"]');
    await item.get('select').setValue('ST');
    await item.findAll('button').find((b) => b.text() === '고정')!.trigger('click');
    expect(w.emitted('add')).toEqual([[{ type: 'pin', slot: 'ST', spid: ITEM.spid, reinforce_level: 8, name: '가상선수' }]]);
    expect(w.text()).toContain('20건만');
  });

  it('쓸 수 없는 이유가 있으면 찾기를 막고 이유를 적는다', async () => {
    const w = panel({ blocked: '모의 응답 모드에서는 선수 지정을 쓸 수 없습니다.', search: async () => ({ kind: 'error', message: 'x' }) });
    await w.get('[data-testid="search-name"]').setValue('가상');
    expect(w.get('[data-testid="search-run"]').attributes('disabled')).toBeDefined();
    expect(w.get('[data-testid="adjust-blocked"]').text()).toContain('모의 응답');
  });

  it('선수 상세에서 지정하고 고정 선수를 배치도와 표에 표시한다', async () => {
    const final = clone(finalForV2('optimal', FIXED_NOW, 'ovr')!);
    const row = final.squad!.rows[0]!;
    final.conditions!.adjustments = { pin: [{ slot: row.slot, spid: row.spid, reinforce_level: row.reinforce_level }] };
    const w = mount(ResultView, { props: { outcome: { kind: 'final', result: parseFinalV2(final) }, expired: false } });
    mounted.push(w);
    expect(w.findAll('[data-testid="row-pinned"]')).toHaveLength(1);
    expect(w.get('[data-testid="pitch-mark"]').text()).toBe('고정');
    await w.get('[data-testid="exclude-person"]').trigger('click');
    expect(w.emitted('adjust')![0]![0]).toMatchObject({ type: 'exclude', scope: 'person' });
  });
});
