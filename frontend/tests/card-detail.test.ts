// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ProgressSteps from '../src/components/ProgressSteps.vue';
import ResultView from '../src/components/ResultView.vue';
import StatusStrip from '../src/components/StatusStrip.vue';
import {
  CARD_ERROR_MESSAGES,
  CARD_STAT_SPECS,
  parseCardDetail,
  parseCardError,
  SCHEMA_VERSION_CARD,
  type CardErrorCode,
} from '../src/contracts/agentCard';
import { ContractError } from '../src/contracts/webAgentV1';
import { finalForV2 } from '../src/mocks/fixtures';
import { createCardFetcher, type CardFetcher, type CardFetchResult } from '../src/services/cards';
import { FIXED_NOW } from './helpers';

const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount());
  vi.useRealTimers();
});

function sampleCardJson(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  const stats = Object.fromEntries(CARD_STAT_SPECS.map((s, idx) => [s.key, 90 + (idx % 15)]));
  return {
    schema_version: SCHEMA_VERSION_CARD,
    spid: '900001010',
    name: '방채운',
    season_id: 901,
    season: '26TOTS',
    reinforce_level: 8,
    positions: ['ST', 'CF'],
    position_ovr: { ST: 129, CF: 126 },
    stats,
    left_foot: 4,
    right_foot: 5,
    salary: '30',
    observed_at: '2026-10-16T12:00:00+00:00',
    ...overrides,
  };
}

describe('agent-card.v1 계약 파서와 HTTP 클라이언트', () => {
  it('18개 능력치·null season·양발을 엄격하게 검증해 파싱한다', () => {
    const parsed = parseCardDetail(sampleCardJson());
    expect(parsed.schema_version).toBe('agent-card.v1');
    expect(parsed.season).toBe('26TOTS');
    expect(Object.keys(parsed.stats)).toHaveLength(18);
    expect(parsed.left_foot).toBe(4);

    const nullSeason = parseCardDetail(
      sampleCardJson({
        season: null,
        left_foot: null,
        right_foot: null,
        salary: null,
        stats: { speed: 122, composure: 118 },
      }),
    );
    expect(nullSeason.season).toBeNull();
    expect(nullSeason.salary).toBeNull();
    expect(Object.keys(nullSeason.stats)).toEqual(['speed', 'composure']);
  });

  it('계약 외 필드나 잘못된 스키마 버전을 거절한다', () => {
    expect(() => parseCardDetail(sampleCardJson({ height: 185 }))).toThrow(ContractError);
    expect(() => parseCardDetail(sampleCardJson({ schema_version: 'agent-card.v2' }))).toThrow(ContractError);
    expect(() => parseCardError({ detail: { code: 'data_expired' } }, 404)).toThrow(ContractError);
  });

  it.each<[number, CardErrorCode]>([
    [404, 'card_not_found'],
    [404, 'level_not_observed'],
    [409, 'data_expired'],
    [422, 'unsupported_level'],
    [503, 'agent_unavailable'],
  ])('createCardFetcher는 HTTP %i %s 오류를 안내 문구로 변환한다', async (status, code) => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: { code } }), { status }));
    const fetcher = createCardFetcher('http://127.0.0.1:8001/', fetchMock);
    const res = await fetcher('900001010', 8);
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8001/cards/900001010?level=8',
      expect.objectContaining({ method: 'GET', credentials: 'omit', cache: 'no-store' }),
    );
    expect(res).toEqual({
      kind: 'error',
      status,
      code,
      message: CARD_ERROR_MESSAGES[code],
    });
  });

  it('연결 실패는 unreachable, 미계약 상태 코드는 invalid를 반환한다', async () => {
    const offline = createCardFetcher('http://127.0.0.1:8001', async () => {
      throw new TypeError('Failed to fetch');
    });
    expect(await offline('900001010', 5)).toEqual({ kind: 'unreachable' });

    const weird = createCardFetcher('http://127.0.0.1:8001', async () => new Response('bad', { status: 500 }));
    expect(await weird('900001010', 5)).toMatchObject({ kind: 'invalid' });
  });
});

describe('ResultView 선수 상세 표시와 경쟁 상태 차단', () => {
  it('선수 선택 시 시즌·포지션별 OVR·18개 능력치·양발·급여를 표시하고 없는 값은 만들지 않는다', async () => {
    const result = finalForV2('optimal', FIXED_NOW, 'ovr')!;
    const st = result.squad!.rows.find((r) => r.slot === 'ST')!;
    const gk = result.squad!.rows.find((r) => r.slot === 'GK')!;

    const fetcher = vi.fn<CardFetcher>(async (spid, level) => {
      if (spid === st.spid) {
        return {
          kind: 'ok',
          card: parseCardDetail(sampleCardJson({ spid, name: st.name, reinforce_level: level })),
        };
      }
      return {
        kind: 'ok',
        card: parseCardDetail(
          sampleCardJson({
            spid: gk.spid,
            name: gk.name,
            reinforce_level: level,
            season: null,
            positions: ['GK'],
            position_ovr: { GK: gk.raw_ovr },
            stats: { gk_diving: 121, gk_reaction_speed: 119 },
            left_foot: 3,
            right_foot: 5,
            salary: gk.salary,
          }),
        ),
      };
    });

    const w = mount(ResultView, {
      props: { outcome: { kind: 'final', result }, expired: false, fetchCard: fetcher },
      attachTo: document.body,
    });
    mounted.push(w);
    await flushPromises();

    expect(fetcher).toHaveBeenCalledWith(st.spid, st.reinforce_level, expect.any(AbortSignal));
    const drawer = w.get('[data-testid=scouting-drawer]');
    expect(drawer.get('[data-testid=card-season]').text()).toBe('26TOTS');
    expect(drawer.get('[data-testid=card-feet]').text()).toBe('L4 / R5');
    expect(drawer.text()).toContain('골 결정력');
    expect(drawer.text()).toContain('GK 위치 선정');
    expect(drawer.findAll('.stat-item')).toHaveLength(18);
    expect(drawer.text()).not.toMatch(/cm|kg|체형/);

    // GK 클릭: season=null, 증분 누락 스탯만 정직하게 표시
    await w.get('.pitch-node[data-slot="GK"]').trigger('click');
    await flushPromises();
    expect(drawer.find('[data-testid=card-season]').exists()).toBe(false);
    expect(drawer.get('[data-testid=card-season-meta]').text()).toBe('시즌 미상');
    expect(drawer.get('[data-testid=card-feet]').text()).toBe('L3 / R5');
    expect(drawer.findAll('.stat-item')).toHaveLength(2);
    expect(drawer.text()).toContain('증분이 관측되지 않은 일부 능력치는 제외');
  });

  it('연속 클릭 시 이전 응답(늦게 도착한 응답)을 무시하고 오류도 명확히 노출한다', async () => {
    const result = finalForV2('optimal', FIXED_NOW, 'ovr')!;
    const st = result.squad!.rows.find((r) => r.slot === 'ST')!;
    const gk = result.squad!.rows.find((r) => r.slot === 'GK')!;

    let resolveSt!: (v: CardFetchResult) => void;
    const signals: AbortSignal[] = [];

    const fetcher = vi.fn<CardFetcher>((spid, level, signal) => {
      if (signal) signals.push(signal);
      if (spid === st.spid) {
        return new Promise<CardFetchResult>((resolve) => {
          resolveSt = resolve;
        });
      }
      if (spid === gk.spid) {
        return Promise.resolve({
          kind: 'error',
          status: 409,
          code: 'data_expired',
          message: CARD_ERROR_MESSAGES.data_expired,
        });
      }
      return Promise.resolve({
        kind: 'ok',
        card: parseCardDetail(sampleCardJson({ spid, reinforce_level: level })),
      });
    });

    const w = mount(ResultView, {
      props: { outcome: { kind: 'final', result }, expired: false, fetchCard: fetcher },
      attachTo: document.body,
    });
    mounted.push(w);

    await w.get('.pitch-node[data-slot="GK"]').trigger('click');
    expect(signals[0]?.aborted).toBe(true);
    await flushPromises();

    // 늦게 도착한 ST 응답이 GK 오류 화면을 덮어쓰지 않아야 한다.
    resolveSt({
      kind: 'ok',
      card: parseCardDetail(sampleCardJson({ spid: st.spid, name: st.name, reinforce_level: st.reinforce_level })),
    });
    await flushPromises();

    expect(w.get('[data-testid=card-error]').text()).toBe(CARD_ERROR_MESSAGES.data_expired);
  });
});

describe('90초 탐색 진행 타이머와 급여 상한 315 상태 바', () => {
  it('StatusStrip 초기 안내 문구에 급여 상한 315를 표시한다', () => {
    const w = mount(StatusStrip, {
      props: { phase: 'idle', outcome: null, expired: false, observedAt: null },
    });
    mounted.push(w);
    expect(w.get('[data-testid=status-strip]').text()).toContain('급여 상한 315 · 24h TTL');
  });

  it('ProgressSteps는 탐색 중 경과 시간(최대 90초 안내)을 가짜 퍼센트 없이 표시한다', async () => {
    vi.useFakeTimers();
    let nowMs = 1_000_000;
    vi.setSystemTime(nowMs);

    const w = mount(ProgressSteps, {
      props: {
        started: true,
        steps: [{ stage: 'agent', message: '조건 확인과 스쿼드 탐색을 시작합니다.' }],
        running: true,
        startedAt: nowMs,
        now: () => nowMs,
      },
    });
    mounted.push(w);

    expect(w.get('[data-testid=search-timer]').text()).toBe('경과 00:00 / 탐색 최대 90초');
    expect(w.find('[role=progressbar]').exists()).toBe(false);

    nowMs += 90_000;
    vi.advanceTimersByTime(90_000);
    await flushPromises();

    expect(w.get('[data-testid=search-timer]').text()).toBe('경과 01:30 / 탐색 최대 90초');
  });
});
