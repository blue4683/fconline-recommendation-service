// @vitest-environment jsdom
/**
 * 지원 클럽 14곳(docs/agent-collaboration.md INT-CLUBS-001·002).
 * 모의 가상 선수와 가상 수치만 쓴다.
 */
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AdjustmentPanel from '../src/components/AdjustmentPanel.vue';
import ResultView from '../src/components/ResultView.vue';
import { REQUEST_FORMAT } from '../src/contracts/requestFormat';
import { ContractError, parseFinal, SUPPORTED_CLUBS } from '../src/contracts/webAgentV1';
import { parseFinalV2 } from '../src/contracts/webAgentV2';
import { finalFor, finalForV2 } from '../src/mocks/fixtures';
import type { TeamColorFetcher } from '../src/services/cards';
import { FIXED_NOW } from './helpers';

const NEW_CLUBS = [
  '레알 마드리드',
  'FC 바르셀로나',
  '맨체스터 유나이티드',
  '맨체스터 시티',
  '아스널',
  '토트넘 홋스퍼',
  '파리 생제르맹',
  '유벤투스',
  'AS 로마',
  '피오렌티나',
  '코모 1907',
];
const ALL_CLUBS = ['리버풀', '첼시', '바이에른 뮌헨', ...NEW_CLUBS];

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

/** 모의 성공 결과의 클럽만 바꾼다. */
function withClub(club: string) {
  const final = clone(finalForV2('optimal', FIXED_NOW, 'ovr')!);
  final.conditions!.team_color = club;
  return final;
}

describe('지원 클럽', () => {
  it('서버 순서의 14곳이며 선택 목록과 입력 안내에 모두 있다', () => {
    expect([...SUPPORTED_CLUBS]).toEqual(ALL_CLUBS);
    const w = mount(AdjustmentPanel, { props: { items: [], search: null, canRerun: false } });
    mounted.push(w);
    expect(w.findAll('.search-form select')[0]!.findAll('option').map((o) => o.text())).toEqual(ALL_CLUBS);
    const guide = REQUEST_FORMAT.find((f) => f.label === '클럽')!.example;
    for (const club of ALL_CLUBS) expect(guide).toContain(club);
  });

  it.each(NEW_CLUBS)('%s 응답을 v1·v2 파서가 받는다', (club) => {
    const v1 = clone(finalFor('optimal', FIXED_NOW)!);
    v1.conditions!.team_color = club;
    expect(parseFinal(v1).conditions!.team_color).toBe(club);
    const parsed = parseFinalV2(withClub(club));
    expect(parsed.conditions!.team_color).toBe(club);
    expect(parsed.supported.clubs).toEqual(ALL_CLUBS);
  });

  it('급여를 고정하지 않는 옛 계약의 3곳 지원 목록도 받는다', () => {
    const final = clone(finalForV2('optimal', FIXED_NOW, 'ovr')!);
    final.supported.clubs = ALL_CLUBS.slice(0, 3);
    expect(parseFinalV2(final).supported.clubs).toHaveLength(3);
  });

  it.each(['맨시티', '바르사', '가상 클럽'])('정식 이름이 아닌 %s → 거부', (club) => {
    expect(() => parseFinalV2(withClub(club))).toThrow(ContractError);
  });
});

describe('팀컬러가 없는 클럽', () => {
  function view(club: string) {
    const fetchTeamColor = vi.fn<TeamColorFetcher>(async () => ({ kind: 'error', message: '실패' }));
    const w = mount(ResultView, {
      props: {
        outcome: { kind: 'final', result: parseFinalV2(withClub(club)) },
        expired: false,
        // 앞 추천에서 켠 전환이 남아 있어도 조회하지 않아야 한다.
        teamColor: true,
        fetchTeamColor,
      },
    });
    mounted.push(w);
    return { w, fetchTeamColor };
  }

  it('팀컬러를 조회하지 않고 오류 대신 안내를 보인다', async () => {
    const { w, fetchTeamColor } = view('레알 마드리드');
    await flushPromises();
    expect(fetchTeamColor).not.toHaveBeenCalled();
    expect(w.find('[data-testid=team-color-bar]').exists()).toBe(false);
    expect(w.find('[data-testid=team-color-error]').exists()).toBe(false);
    expect(w.get('[data-testid=team-color-none]').text()).toContain('레알 마드리드 팀컬러 보너스는 아직 지원하지 않습니다.');
  });

  it('보너스 규칙이 있는 클럽에는 안내를 붙이지 않는다', async () => {
    const { w } = view('리버풀');
    await flushPromises();
    expect(w.find('[data-testid=team-color-none]').exists()).toBe(false);
  });
});
