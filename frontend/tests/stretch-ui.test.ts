/** 예산 10% 확장 버튼과 기본 추천 대비 비교. 가상 선수와 수치만 쓴다. */
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App.vue';
import StretchPanel from '../src/components/StretchPanel.vue';
import { REQUEST_EXAMPLES } from '../src/contracts/requestFormat';
import { parseFinalV2, type FinalResultV2 } from '../src/contracts/webAgentV2';
import { finalForV2, type ScenarioId } from '../src/mocks/fixtures';
import { createMockTransport } from '../src/mocks/mockTransport';
import { buildRequestV2, runStream } from '../src/services/agentSession';
import type { Transport } from '../src/services/transport';
import { canStretch, compareStretch } from '../src/utils/stretch';
import { envelopeV2, FIXED_NOW, scriptedTransport, sse } from './helpers';

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const result = (id: ScenarioId, stretch = false): FinalResultV2 =>
  parseFinalV2(clone(finalForV2(id, FIXED_NOW, 'ovr', stretch)!));

describe('확장 버튼 조건과 비교', () => {
  it('OVR 방식의 optimal이나 110% 안의 해 없음에서만 보낼 수 있다', () => {
    expect(canStretch(result('stretch_up'))).toBe(true);
    expect(canStretch(result('stretch_infeasible'))).toBe(true);
    // 최소 필요 예산이 110%를 넘는 해 없음.
    expect(canStretch(result('infeasible'))).toBe(false);
    expect(canStretch(result('stretch_up', true))).toBe(false);
    expect(canStretch(result('feasible'))).toBe(false);
    expect(canStretch(parseFinalV2(clone(finalForV2('optimal', FIXED_NOW, 'ovr_value')!)))).toBe(false);
  });

  it('OVR 합의 차이와 바뀐 카드만 센다', () => {
    const up = compareStretch(result('stretch_up'), result('stretch_up', true));
    expect(up).toMatchObject({ kind: 'compared', delta: 1, confirmed: true });
    expect(up.kind === 'compared' && up.changed.size).toBe(1);
    const same = compareStretch(result('stretch_same'), result('stretch_same', true));
    expect(same).toMatchObject({ kind: 'compared', delta: 0 });
    expect(compareStretch(result('stretch_infeasible'), result('stretch_infeasible', true))).toMatchObject({ kind: 'fresh' });
  });

  it('자료 버전이 다르면 비교하지 않는다', () => {
    const stretched = result('stretch_up', true);
    const other = { ...stretched, versions: { ...stretched.versions, material: 'other' } };
    expect(compareStretch(result('stretch_up'), other)).toEqual({ kind: 'incomparable' });
  });

  it('요청과 다른 확장 표시는 받지 않는다', async () => {
    const payload = finalForV2('stretch_up', FIXED_NOW, 'ovr', true);
    const transport = scriptedTransport(
      (id) =>
        sse('started', envelopeV2(id, 0, 'started', { data_mode: 'synthetic' })) + sse('final', envelopeV2(id, 1, 'final', payload)),
    );
    const outcome = await runStream(transport, buildRequestV2('가상 요청', 'ovr'), new AbortController().signal);
    expect(outcome.kind).toBe('protocol_error');
  });
});

describe('확장 결과 표시', () => {
  const mounted: ReturnType<typeof mount>[] = [];
  afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

  function panel(id: ScenarioId, changes: Partial<FinalResultV2> = {}, base: Partial<FinalResultV2> = {}) {
    const w = mount(StretchPanel, {
      props: {
        base: { ...result(id), ...base },
        outcome: { kind: 'final', result: { ...result(id, true), ...changes } },
        running: false,
        expired: false,
      },
    });
    mounted.push(w);
    return w;
  }

  it('OVR이 오르면 초과액·바뀌는 선수 수·확장 스쿼드를 보인다', () => {
    const w = panel('stretch_up');
    expect(w.get('[data-testid=stretch-headline]').text()).toContain('예산보다 5,000만 BP(+1.0%) 더 쓰면 OVR 합 +1');
    expect(w.get('[data-testid=stretch-badge]').text()).toBe('예산 +1.0%');
    expect(w.get('[data-testid=stretch-changed]').text()).toBe('바뀌는 선수 1명');
    expect(w.findAll('[data-testid=stretch-row]')).toHaveLength(11);
    expect(w.findAll('[data-testid=stretch-row][data-changed=true]')).toHaveLength(1);
  });

  it('OVR이 그대로면 한 줄만 적는다', () => {
    const w = panel('stretch_same');
    const total = result('stretch_same').squad!.total_ovr;
    expect(w.text()).toBe(`예산을 10% 넘겨도 OVR 합은 ${total} 그대로입니다.`);
  });

  it('최저 비용을 확인하지 못했던 결과는 그대로여도 확장 조합을 보인다', () => {
    const w = panel('stretch_same', {}, { tie: { status: 'unchecked' } });
    expect(w.findAll('[data-testid=stretch-row]')).toHaveLength(11);
    expect(w.get('[data-testid=stretch-cost]').text()).toContain('비용');
  });

  it('해 없음에서는 차이 없이 조합과 초과 배지를 보인다', () => {
    const w = panel('stretch_infeasible');
    expect(w.get('[data-testid=stretch-badge]').text()).toBe('예산 +6.0%');
    expect(w.find('[data-testid=stretch-changed]').exists()).toBe(false);
    expect(w.findAll('[data-testid=stretch-row]')).toHaveLength(11);
  });

  it('최적성을 확인하지 못하면 그대로라고 단정하지 않는다', () => {
    const w = panel('stretch_same', { status: 'feasible' });
    expect(w.get('[data-testid=stretch-unconfirmed]').text()).toContain('확인하지 못했습니다');
    expect(w.text()).not.toContain('그대로');
  });

  it('화면에서 누르면 같은 요청에 확장만 더해 보내고 기본 결과를 남긴다', async () => {
    const sent: unknown[] = [];
    const makeTransport = (_mode: unknown, scenario: () => ScenarioId): Transport => {
      const inner = createMockTransport({ scenario, now: () => FIXED_NOW });
      return {
        mode: 'mock',
        open: (request, signal) => {
          sent.push(request);
          return inner.open(request, signal);
        },
      };
    };
    const w = mount(App, {
      props: { liveBaseUrl: '', mockDelayMs: 0, now: () => FIXED_NOW, makeTransport },
      attachTo: document.body,
    });
    mounted.push(w);
    await w.get('input[value=mock]').setValue(true);
    await w.get('#scenario').setValue('stretch_up');
    await w.get('textarea').setValue(REQUEST_EXAMPLES[0]!);
    await w.get('form').trigger('submit');
    await vi.waitFor(() => expect(w.find('[data-testid=stretch-ask]').exists()).toBe(true));
    // 누르기 전에 입력을 바꿔도 기본 결과를 만든 요청을 쓴다.
    await w.get('textarea').setValue('바꾼 입력');
    await w.get('#scenario').setValue('optimal');
    await w.get('[data-testid=stretch-ask]').trigger('click');
    await flushPromises();
    await vi.waitFor(() => expect(w.find('[data-testid=stretch-headline]').exists()).toBe(true));

    const [base, wide] = sent as Record<string, unknown>[];
    expect(wide).toEqual({ ...base, request_id: wide!.request_id, budget_stretch: 10 });
    expect(wide!.request_id).not.toBe(base!.request_id);
    expect(w.findAll('[data-testid=squad-row]')).toHaveLength(11);
    expect(w.find('[data-testid=stretch-ask]').exists()).toBe(false);

    // 새 일반 요청은 둘 다 지운다.
    await w.get('form').trigger('submit');
    await vi.waitFor(() => expect(w.findAll('[data-testid=squad-row]')).toHaveLength(11));
    expect(w.find('[data-testid=stretch]').exists()).toBe(false);
  });
});
