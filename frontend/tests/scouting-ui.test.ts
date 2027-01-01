// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App.vue';
import ResultView from '../src/components/ResultView.vue';
import StatusStrip from '../src/components/StatusStrip.vue';
import { finalForV2 } from '../src/mocks/fixtures';
import { FIXED_NOW } from './helpers';

const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

describe('전술 보드 · 스카우팅 리포트 UI', () => {
  it('optimal 결과는 StatusStrip을 verified 상태로 표시하고 급여/예산 한도를 노출한다', async () => {
    const w = mount(App, { props: { liveBaseUrl: '', mockDelayMs: 0, now: () => FIXED_NOW }, attachTo: document.body });
    mounted.push(w);
    await w.get('input[value=mock]').setValue(true);
    await w.get('textarea').setValue('예산 50억, 리버풀, 4-2-3-1, 5~8강으로 구성해줘');
    await w.get('form').trigger('submit');
    await flushPromises();
    await vi.waitFor(() => expect(w.findAll('[data-testid=squad-row]')).toHaveLength(11));

    const strip = w.get('[data-testid=status-strip]');
    expect(strip.attributes('data-tone')).toBe('verified');
    expect(strip.text()).toContain('VERIFIED · CP-SAT OPTIMAL');
    expect(strip.text()).toContain('리버풀');
    expect(strip.text()).toContain('4-2-3-1');
  });

  it('전술 보드 노드와 스카우팅 표 행을 클릭하면 상세 패널(Tier B)이 해당 선수로 전환된다', async () => {
    const result = finalForV2('optimal', FIXED_NOW, 'ovr')!;
    const w = mount(ResultView, {
      props: { outcome: { kind: 'final', result }, expired: false },
      attachTo: document.body,
    });
    mounted.push(w);

    const drawer = () => w.get('[data-testid=scouting-drawer]');
    expect(drawer().text()).toContain('ST');

    const gkNode = w.get('.pitch-node[data-slot="GK"]');
    await gkNode.trigger('click');
    expect(drawer().text()).toContain('GK');
    expect(drawer().text()).toContain(result.squad!.rows[0]!.name);

    const rows = w.findAll('[data-testid=squad-row]');
    await rows[3]!.trigger('click');
    expect(drawer().text()).toContain(result.squad!.rows[3]!.slot);
    expect(drawer().text()).toContain(result.squad!.rows[3]!.name);
  });

  it('강화 등급 배지는 5~7강(gold)과 8강 이상(platinum)을 구분해 표시한다', () => {
    const result = finalForV2('optimal', FIXED_NOW, 'ovr')!;
    const w = mount(ResultView, {
      props: { outcome: { kind: 'final', result }, expired: false },
      attachTo: document.body,
    });
    mounted.push(w);

    const goldTags = w.findAll('.pitch-node .grade-tag[data-tier="gold"]');
    const platinumTags = w.findAll('.pitch-node .grade-tag[data-tier="platinum"]');
    expect(goldTags.length).toBeGreaterThan(0);
    expect(platinumTags.length).toBeGreaterThan(0);
  });

  it('infeasible 및 만료 상태에서 StatusStrip은 alert 톤으로 원인 안내를 표시한다', () => {
    const infeasible = finalForV2('infeasible', FIXED_NOW, 'ovr')!;
    const wAlert = mount(StatusStrip, {
      props: {
        phase: 'done',
        outcome: { kind: 'final', result: infeasible },
        expired: false,
        observedAt: null,
      },
    });
    mounted.push(wAlert);
    expect(wAlert.get('[data-testid=status-strip]').attributes('data-tone')).toBe('alert');
    expect(wAlert.text()).toContain('INFEASIBLE · NO SOLUTION');
    // 진단이 있으면 확인한 사유와 최소 필요 예산을, 없으면 기존 안내를 보인다.
    expect(wAlert.text()).toContain('최소 필요 예산은 1,705억 BP(170,500,000,000 BP)입니다');
    const plain = { ...infeasible };
    delete plain.diagnosis;
    const wPlain = mount(StatusStrip, {
      props: { phase: 'done', outcome: { kind: 'final', result: plain }, expired: false, observedAt: null },
    });
    mounted.push(wPlain);
    expect(wPlain.text()).toContain('11인 조합이 현재 자료에 없습니다');

    const optimal = finalForV2('optimal', FIXED_NOW, 'ovr')!;
    const wExpired = mount(StatusStrip, {
      props: {
        phase: 'done',
        outcome: { kind: 'final', result: optimal },
        expired: true,
        observedAt: null,
      },
    });
    mounted.push(wExpired);
    expect(wExpired.get('[data-testid=status-strip]').attributes('data-tone')).toBe('alert');
    expect(wExpired.text()).toContain('EXPIRED · TTL OVER');
  });
});
