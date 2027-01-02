/** 가격 확인 진행, 수집 오류 제목, 가격을 확인하지 못한 카드 안내. 가상 선수와 수치만 쓴다. */
import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import ProgressSteps from '../src/components/ProgressSteps.vue';
import ResultView from '../src/components/ResultView.vue';
import { parseFinalV2 } from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { FIXED_NOW } from './helpers';

const body = (extra: object = {}) => ({
  ...JSON.parse(JSON.stringify(finalForV2('optimal', FIXED_NOW, 'ovr'))),
  ...extra,
});

describe('가격 확인 진행', () => {
  it('같은 단계가 이어 오면 마지막 진행만 보인다', () => {
    const w = mount(ProgressSteps, {
      props: {
        started: true,
        running: true,
        steps: [
          { stage: 'agent', message: '조건을 읽었습니다' },
          { stage: 'collect', message: '가격 확인 중 1/28' },
          { stage: 'collect', message: '가격 확인 중 12/28' },
        ],
      },
    });
    const items = w.findAll('.steps li');
    expect(items).toHaveLength(2);
    expect(items[1]!.text()).toContain('가격 확인 중 12/28');
    expect(w.get('[data-stage=collect]').text()).toBe('자료 확인');
    expect(w.get('[data-testid=search-timer]').text()).toContain('몇 분');
    w.unmount();
  });
});

describe('가격을 확인하지 못한 카드', () => {
  it('안내가 없는 지금 서버의 결과도 그대로 읽는다', () => {
    const result = parseFinalV2(body());
    expect(result.data_notice).toBeUndefined();
    const w = mount(ResultView, { props: { outcome: { kind: 'final', result }, expired: false } });
    expect(w.find('[data-testid=data-notice]').exists()).toBe(false);
    w.unmount();
  });

  it('뺀 카드 수를 알린다', () => {
    const result = parseFinalV2(body({ data_notice: { unpriced_cards: 3 } }));
    const w = mount(ResultView, { props: { outcome: { kind: 'final', result }, expired: false } });
    expect(w.get('[data-testid=data-notice]').text()).toBe('가격을 확인하지 못한 카드 3장을 빼고 추천했습니다.');
    w.unmount();
  });

  it.each([{ unpriced_cards: 0 }, { unpriced_cards: '3' }, {}, { unpriced_cards: 1, extra: 1 }])(
    '약속과 다른 안내 %j는 거부한다',
    (data_notice) => {
      expect(() => parseFinalV2(body({ data_notice }))).toThrow();
    },
  );
});

describe('수집 오류', () => {
  it.each([
    ['price_unavailable', '지금 가격을 확인할 수 없어 추천을 만들지 못했습니다'],
    ['crawl_limit_reached', '오늘 확인할 수 있는 횟수를 모두 썼습니다'],
    ['crawl_timeout', '가격을 확인하는 데 시간이 걸리고 있습니다'],
  ])('%s의 제목과 서버 문구를 보인다', (code, title) => {
    const message = '마지막 가격 확인은 1월 2일 16:32입니다.';
    const w = mount(ResultView, { props: { outcome: { kind: 'server_error', code, message }, expired: false } });
    expect(w.text()).toContain(title);
    expect(w.text()).toContain(message);
    w.unmount();
  });
});
