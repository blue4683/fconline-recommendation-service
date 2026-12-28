// @vitest-environment jsdom
/**
 * 팀컬러 표시(docs/gk-concession-team-color.md §2): 파서 대조와 기본/적용 전환.
 * 모의 가상 선수와 가상 수치만 쓴다.
 */
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ResultView from '../src/components/ResultView.vue';
import { CARD_STAT_SPECS, SCHEMA_VERSION_CARD, parseCardDetail } from '../src/contracts/agentCard';
import { parseTeamColorCard, SCHEMA_VERSION_TEAM_COLOR } from '../src/contracts/teamColor';
import { ContractError } from '../src/contracts/webAgentV1';
import { parseFinalV2, type FinalResultV2 } from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { createTeamColorFetcher, type TeamColorFetcher } from '../src/services/cards';
import { FIXED_NOW } from './helpers';

const RULES = 'a'.repeat(64);
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

const club = (name: string) => ({ name, tier: 4, members: 11, all_stats: 4, stats: { speed: 3, reaction_speed: 3 } });

/** 모의 결과에 8강 이상 카드 수에 맞는 금빛 물결을 더한다. */
function withColor(): FinalResultV2 {
  const final = clone(finalForV2('optimal', FIXED_NOW, 'stat_score')!);
  const squad = final.squad!;
  squad.rows.forEach((r, i) => (r.reinforce_level = i < 9 ? 8 : 5));
  const enhancements = [
    { name: '은빛 물결', tier: 2, min_level: 5, members: 11, all_stats: 3 },
    { name: '금빛 물결', tier: 2, min_level: 8, members: 9, all_stats: 4 },
  ];
  for (const row of squad.rows) {
    row.team_color_bonus = 4 + (row.reinforce_level >= 8 ? 4 : 3);
    row.team_color_ovr = row.raw_ovr + row.team_color_bonus;
  }
  squad.team_color = {
    rules_version: RULES,
    club: club(final.conditions!.team_color),
    enhancements,
    total_ovr: squad.rows.reduce((a, r) => a + r.team_color_ovr!, 0),
  };
  return final;
}

describe('팀컬러 파서', () => {
  it('맞는 값은 그대로 받고 없는 응답도 받는다', () => {
    expect(parseFinalV2(withColor()).squad!.team_color!.enhancements).toHaveLength(2);
    expect(parseFinalV2(finalForV2('optimal', FIXED_NOW, 'ovr')).squad!.team_color).toBeUndefined();
  });

  it.each<[string, (f: FinalResultV2) => void]>([
    ['다른 클럽', (f) => (f.squad!.team_color!.club.name = '다른 클럽')],
    ['강화 인원', (f) => (f.squad!.team_color!.enhancements[1]!.members = 8)],
    ['행 보너스', (f) => (f.squad!.rows[0]!.team_color_bonus! += 1)],
    ['적용 OVR', (f) => (f.squad!.rows[0]!.team_color_ovr! += 1)],
    ['합계', (f) => (f.squad!.team_color!.total_ovr += 1)],
    ['행 누락', (f) => delete f.squad!.rows[0]!.team_color_ovr],
    ['squad 항목 없이 행만', (f) => delete f.squad!.team_color],
  ])('%s → 거부', (_name, change) => {
    const final = withColor();
    change(final);
    expect(() => parseFinalV2(final)).toThrow(ContractError);
  });
});

function baseCard(spid: string, level: number) {
  return parseCardDetail({
    schema_version: SCHEMA_VERSION_CARD,
    spid,
    name: '가상선수',
    season_id: 901,
    season: null,
    reinforce_level: level,
    positions: ['ST'],
    position_ovr: { ST: 100 },
    stats: Object.fromEntries(CARD_STAT_SPECS.map((s) => [s.key, 90])),
    left_foot: 4,
    right_foot: 5,
    salary: '30',
    observed_at: '2026-10-20T00:00:00+00:00',
  });
}

function colorCardJson(spid: string, level: number, name: string) {
  const stats = Object.fromEntries(CARD_STAT_SPECS.map((s) => [s.key, s.key === 'speed' ? 101 : 98]));
  return {
    schema_version: SCHEMA_VERSION_TEAM_COLOR,
    rules_version: RULES,
    spid,
    reinforce_level: level,
    all_stats: 8,
    stats,
    position_ovr: { ST: 108 },
    club: club(name),
    enhancement: { name: '금빛 물결', tier: 2, min_level: 8, members: 9, all_stats: 4 },
    missing_stats: ['reaction_speed'],
  };
}

function view(fetchTeamColor: TeamColorFetcher) {
  const result = parseFinalV2(withColor());
  const w = mount(ResultView, {
    props: {
      outcome: { kind: 'final', result },
      expired: false,
      fetchCard: async (spid: string, level: number) => ({ kind: 'ok' as const, card: baseCard(spid, level) }),
      fetchTeamColor,
    },
  });
  mounted.push(w);
  return { w, result };
}

describe('전환 화면', () => {
  it('처음은 기본이고 전환하면 보드·표·상세가 함께 바뀐다', async () => {
    const fetcher = vi.fn<TeamColorFetcher>(async (q) => ({
      kind: 'ok',
      card: parseTeamColorCard(colorCardJson(q.spid, q.level, q.club)),
    }));
    const { w, result } = view(fetcher);
    await flushPromises();
    const st = result.squad!.rows.find((r) => r.slot === 'ST') ?? result.squad!.rows.at(-1)!;
    const boardOvr = () => w.get(`.pitch-node[data-slot="${st.slot}"] .ovr`).text();
    expect(fetcher).not.toHaveBeenCalled();
    expect(boardOvr()).toBe(String(st.raw_ovr));
    expect(w.get('[data-testid=total-ovr]').text()).toBe(String(result.squad!.total_ovr));

    await w.get('[data-testid=team-color-on]').trigger('click');
    await flushPromises();
    expect(fetcher).toHaveBeenCalledWith(
      { spid: st.spid, level: st.reinforce_level, club: result.conditions!.team_color, members8: 9, members11: 0 },
      expect.any(AbortSignal),
    );
    expect(boardOvr()).toBe(String(st.team_color_ovr));
    expect(w.get('[data-testid=drawer-ovr]').text()).toContain(String(st.team_color_ovr));
    expect(w.get('[data-testid=total-ovr]').text()).toBe(String(result.squad!.team_color!.total_ovr));
    expect(w.get('[data-stat=speed] .s-val').text().replace(/\s/g, '')).toBe('101+11');
    expect(w.get('[data-testid=team-color-missing]').text()).toContain('반응 속도 +3 (기본값 미수집)');
    expect(w.get('[data-testid=team-color-summary]').text()).toContain('금빛 물결 2단계(8강 이상 9명)');

    await w.get('[data-testid=team-color-off]').trigger('click');
    expect(boardOvr()).toBe(String(st.raw_ovr));
    expect(w.get('[data-stat=speed] .s-val').text()).toBe('90');
  });

  it('상세 조회가 실패하면 기본값임을 알린다', async () => {
    const { w } = view(async () => ({ kind: 'error', message: '실패' }));
    await w.get('[data-testid=team-color-on]').trigger('click');
    await flushPromises();
    expect(w.get('[data-testid=team-color-error]').text()).toContain('기본값');
  });

  it('조회 요청은 계약 경로를 한 번 부른다', async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify(colorCardJson('1', 8, '가상 클럽')), { status: 200 }));
    const fetcher = createTeamColorFetcher('http://localhost:8000/', fetchImpl);
    const res = await fetcher({ spid: '1', level: 8, club: '가상 클럽', members8: 9, members11: 0 });
    expect(res.kind).toBe('ok');
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect((fetchImpl.mock.calls[0] as unknown as [string])[0]).toBe(
      'http://localhost:8000/cards/1/team-color?level=8&club=%EA%B0%80%EC%83%81+%ED%81%B4%EB%9F%BD&members8=9&members11=0',
    );
  });
});
