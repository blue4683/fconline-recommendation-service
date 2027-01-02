// @vitest-environment jsdom
/**
 * Apple HIG 리디자인: 테마 자동 추종/수동 전환, 크롤링(확정)·추천(미확정) 대기 상태 시각화.
 * 가상 자료만 사용하며 가짜 진행률이나 검증 전 결과를 만들지 않음을 확인한다.
 */
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import App from '../src/App.vue';
import ProgressSteps from '../src/components/ProgressSteps.vue';
import WaitingStage from '../src/components/WaitingStage.vue';
import { parseCollectRatio } from '../src/utils/progress';
import { THEME_STORAGE_KEY } from '../src/utils/theme';
import { controlledTransport, envelopeV2 as envelope, FIXED_NOW, sse } from './helpers';

const mounted: ReturnType<typeof mount>[] = [];

beforeEach(() => {
  window.localStorage.removeItem(THEME_STORAGE_KEY);
  document.documentElement.removeAttribute('data-theme');
});

afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount());
  window.localStorage.removeItem(THEME_STORAGE_KEY);
  document.documentElement.removeAttribute('data-theme');
});

describe('가격 확인 진행률 파싱(정직성 경계)', () => {
  it('collect 단계의 유효한 done/expected 비율만 확정 진행률로 계산한다', () => {
    expect(parseCollectRatio({ stage: 'collect', message: '가격 확인 중 14/28' })).toEqual({
      done: 14,
      expected: 28,
      percent: 50,
    });
    expect(parseCollectRatio({ stage: 'collect', message: '가격 확인 중 0/10' })).toEqual({
      done: 0,
      expected: 10,
      percent: 0,
    });
    expect(parseCollectRatio({ stage: 'collect', message: '가격 확인 중 28/28' })).toEqual({
      done: 28,
      expected: 28,
      percent: 100,
    });
  });

  it('다른 단계나 범위 밖·비율 누락 문구에서는 가짜 퍼센트를 만들지 않는다', () => {
    expect(parseCollectRatio({ stage: 'agent', message: '조건 확인 14/28' })).toBeNull();
    expect(parseCollectRatio({ stage: 'render', message: '검증 1/2' })).toBeNull();
    expect(parseCollectRatio({ stage: 'collect', message: '가격 확인 준비 중' })).toBeNull();
    expect(parseCollectRatio({ stage: 'collect', message: '가격 확인 중 0/0' })).toBeNull();
    expect(parseCollectRatio({ stage: 'collect', message: '가격 확인 중 29/28' })).toBeNull();
  });
});

describe('크롤링·추천 대기 상태 시각화', () => {
  it('collect 단계에 실측 비율이 있으면 확정 진행 바를 보이고, 비율이 없으면 미확정 트랙을 보인다', () => {
    const withRatio = mount(ProgressSteps, {
      props: {
        started: true,
        running: true,
        steps: [
          { stage: 'agent', message: '조건을 읽었습니다' },
          { stage: 'collect', message: '가격 확인 중 14/28' },
        ],
      },
    });
    mounted.push(withRatio);
    const bar = withRatio.get('[data-testid=collect-progress-bar]');
    expect(bar.attributes('role')).toBe('progressbar');
    expect(bar.attributes('aria-valuenow')).toBe('14');
    expect(bar.attributes('aria-valuemax')).toBe('28');
    expect(withRatio.get('[data-testid=collect-ratio]').text()).toBe('14 / 28 (50%)');

    const withoutRatio = mount(ProgressSteps, {
      props: {
        started: true,
        running: true,
        steps: [{ stage: 'collect', message: '가격 확인을 준비 중입니다' }],
      },
    });
    mounted.push(withoutRatio);
    expect(withoutRatio.find('[role=progressbar]').exists()).toBe(false);
    expect(withoutRatio.find('[data-testid=indeterminate-track]').exists()).toBe(true);
  });

  it('WaitingStage는 크롤링과 탐색 단계를 구분해 표시하며 검증 전 표를 공개하지 않는다', () => {
    const crawling = mount(WaitingStage, {
      props: {
        started: true,
        running: true,
        steps: [{ stage: 'collect', message: '가격 확인 중 14/28' }],
      },
    });
    mounted.push(crawling);
    expect(crawling.attributes('data-stage-mode')).toBe('collect');
    expect(crawling.get('[data-testid=waiting-ring]').text()).toContain('50%');
    expect(crawling.text()).toContain('최신 카드 시세를 확인하고 있습니다');
    expect(crawling.findAll('[data-testid=squad-row]')).toHaveLength(0);

    const solving = mount(WaitingStage, {
      props: {
        started: true,
        running: true,
        steps: [{ stage: 'agent', message: '조건 확인과 스쿼드 구성을 시작합니다.' }],
      },
    });
    mounted.push(solving);
    expect(solving.attributes('data-stage-mode')).toBe('solve');
    expect(solving.find('[data-testid=waiting-ring]').exists()).toBe(false);
    expect(solving.text()).toContain('최적의 11명 스쿼드를 탐색하고 있습니다');
  });

  it('App에서 크롤링 진행 이벤트가 오면 제출 버튼·상태 바·대기 무대가 모두 실시간 진행을 반영한다', async () => {
    const { transport, opened } = controlledTransport();
    const w = mount(App, {
      props: { liveBaseUrl: '', mockDelayMs: 0, now: () => FIXED_NOW, makeTransport: () => transport },
      attachTo: document.body,
    });
    mounted.push(w);

    await w.get('input[value=mock]').setValue(true);
    await w.get('textarea').setValue('예산 50억, 리버풀, 4-2-3-1, 5~8강으로 구성해줘');
    await w.get('form').trigger('submit');
    await flushPromises();

    const s = opened[0]!;
    s.push(sse('started', envelope(s.requestId, 0, 'started', { data_mode: 'synthetic' })));
    s.push(sse('progress', envelope(s.requestId, 1, 'progress', { stage: 'collect', message: '가격 확인 중 7/28' })));
    await flushPromises();

    expect(w.get('button.send').text()).toContain('가격 확인 중 (7/28)');
    expect(w.get('[data-testid=status-strip]').attributes('data-tone')).toBe('collecting');
    expect(w.get('[data-testid=pending]').get('[data-testid=waiting-ring]').text()).toContain('25%');
    expect(w.findAll('[data-testid=squad-row]')).toHaveLength(0);
  });
});

describe('화면 테마 자동 추종과 수동 전환', () => {
  it('기본은 OS 자동 추종이며, 수동 전환 버튼으로 다크·라이트·자동을 오간다', async () => {
    const w = mount(App, {
      props: { liveBaseUrl: '', mockDelayMs: 0, now: () => FIXED_NOW },
      attachTo: document.body,
    });
    mounted.push(w);

    const switcher = w.get('[data-testid=theme-switcher]');
    expect(switcher.get('[data-theme-option=system]').attributes('aria-pressed')).toBe('true');
    expect(document.documentElement.getAttribute('data-theme')).toBeNull();

    await switcher.get('[data-theme-option=dark]').trigger('click');
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');

    await switcher.get('[data-theme-option=light]').trigger('click');
    expect(document.documentElement.getAttribute('data-theme')).toBe('light');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light');

    await switcher.get('[data-theme-option=system]').trigger('click');
    expect(document.documentElement.getAttribute('data-theme')).toBeNull();
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
  });
});

describe('선수 정보 확인', () => {
  const rounds = [
    { stage: 'collect', message: '가격 확인 중 28/28' },
    { stage: 'agent', message: '조건을 읽었습니다' },
    { stage: 'collect', message: '선수 정보 확인 중 11/11' },
    { stage: 'agent', message: '조건을 읽었습니다' },
    { stage: 'collect', message: '선수 정보 확인 중 2/4' },
  ];

  it('확인과 계산이 번갈아 와도 단계마다 한 번만 보인다', () => {
    const w = mount(ProgressSteps, { props: { started: true, running: true, steps: rounds } });
    mounted.push(w);
    const items = w.findAll('.steps li');
    expect(items).toHaveLength(2);
    expect(items[1]!.text()).toContain('선수 정보 확인 중 2/4');
  });

  it('받는 대상에 맞는 문구를 쓴다', () => {
    const w = mount(WaitingStage, { props: { started: true, running: true, steps: rounds } });
    mounted.push(w);
    expect(w.text()).toContain('뽑힌 선수의 정보를 확인하고 있습니다');
    expect(w.text()).toContain('실시간 선수 정보 확인 중 · 2 / 4');
    expect(w.text()).not.toContain('가격 확인 중');
  });
});
