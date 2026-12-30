/**
 * stat_score 실험 방식(web-agent-v2-contract.md §10): 방식 목록·점수 상한·화면 표시.
 * 모의 가상 자료만 쓴다.
 */
import { mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App.vue';
import { parseObjectives } from '../src/contracts/agentObjectives';
import { ContractError } from '../src/contracts/webAgentV1';
import { parseFinalV2, scoreText, SCORE_LIMITS, type ObjectiveId } from '../src/contracts/webAgentV2';
import { finalForV2, MOCK_STAT_POLICY, objectivesResponse, type ScenarioId } from '../src/mocks/fixtures';
import { createMockTransport } from '../src/mocks/mockTransport';
import type { AnyStreamRequest, Transport } from '../src/services/transport';
import { placementLabel } from '../src/utils/objective';
import { FIXED_NOW } from './helpers';

const MESSAGE = '예산 50억, 리버풀, 4-2-3-1, 5~8강으로 구성해줘';
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

type Listing = { objectives: Record<string, unknown>[] };
const listing = (id: Parameters<typeof objectivesResponse>[0] = 'available') =>
  clone(objectivesResponse(id).body) as Listing;

describe('방식 목록', () => {
  it('2개 목록과 stat_score가 있는 3개 목록을 모두 받는다', () => {
    const three = listing();
    three.objectives.splice(3);
    expect(parseObjectives(clone(three), 200).objectives.map((o) => o.id)).toEqual(['ovr', 'gk_priority_multi_factor', 'stat_score']);
    three.objectives.pop();
    expect(parseObjectives(three, 200).objectives.map((o) => o.id)).toEqual(['ovr', 'gk_priority_multi_factor']);
  });

  it.each<[string, (d: Listing) => void]>([
    ['중복', (d) => d.objectives.push(clone(d.objectives[2]!))],
    ['모르는 ID', (d) => (d.objectives[2]!.id = 'best')],
    ['OVR 누락', (d) => d.objectives.shift()],
    ['다요소 누락', (d) => d.objectives.splice(1, 1)],
    ['설정이 있음', (d) => (d.objectives[2]!.parameters = clone(d.objectives[1]!.parameters))],
    ['정책 없음', (d) => (d.objectives[2]!.policy = null)],
    ['다요소 사유', (d) => Object.assign(d.objectives[2]!, { available: false, reason: 'policy_mismatch', policy: null })],
    ['혼자만 서버 준비 실패', (d) => Object.assign(d.objectives[2]!, { available: false, reason: 'agent_unavailable', policy: null })],
  ])('stat_score 목록의 %s → 거부', (_name, change) => {
    const d = listing();
    change(d);
    expect(() => parseObjectives(d, 200)).toThrow(ContractError);
  });
});

type Final = {
  objective: { id: string; policy: unknown; stages: unknown[] };
  squad: { rows: { score_units: number; score: string }[]; total_score_units: number; total_score: string };
};
const final = (objective: ObjectiveId) => clone(finalForV2('optimal', FIXED_NOW, objective)) as unknown as Final;

/** 모든 행을 units로 바꾸고 합계를 맞춘다. 마지막 행에만 extra를 더한다. */
function withScores(d: Final, units: number, extra = 0): Final {
  d.squad.rows.forEach((r, i) => {
    r.score_units = units + (i === 0 ? extra : 0);
    r.score = scoreText(r.score_units);
  });
  d.squad.total_score_units = units * 11 + extra;
  d.squad.total_score = scoreText(d.squad.total_score_units);
  return d;
}

describe('점수 상한', () => {
  it('stat_score는 100점을 넘는 서버 점수를 그대로 받는다', () => {
    const d = final('stat_score');
    const result = parseFinalV2(clone(d));
    expect(result.squad!.rows.every((r) => r.score_units! > 10000)).toBe(true);
    expect(result.squad!.total_score).toBe(d.squad.total_score);
    expect(result.objective.stages).toEqual([]);
  });

  it('stat_score 상한은 선수 20300, 합계 223300이며 넘으면 거부한다', () => {
    expect(SCORE_LIMITS.stat_score).toEqual({ row: 20300, total: 223300 });
    expect(() => parseFinalV2(withScores(final('stat_score'), 20300))).not.toThrow();
    expect(() => parseFinalV2(withScores(final('stat_score'), 20300, 1))).toThrow(ContractError);
  });

  it('다요소 상한은 선수 10000 그대로다', () => {
    expect(() => parseFinalV2(withScores(final('gk_priority_multi_factor'), 10001))).toThrow(ContractError);
  });

  it('stat_score에 단계가 섞이면 거부한다', () => {
    const d = final('stat_score');
    d.objective.stages = final('gk_priority_multi_factor').objective.stages;
    expect(() => parseFinalV2(d)).toThrow(/단계 요약/);
  });

  it('stat_score 결과에 정책이 없으면 거부한다', () => {
    const d = final('stat_score');
    d.objective.policy = null;
    expect(() => parseFinalV2(d)).toThrow(ContractError);
  });
});

const mounted: ReturnType<typeof mount>[] = [];
afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

function mountApp() {
  const sent: AnyStreamRequest[] = [];
  const makeTransport = (_m: unknown, scenario: () => ScenarioId): Transport => {
    const inner = createMockTransport({ scenario, now: () => FIXED_NOW });
    return { mode: 'mock', open: (r, s) => (sent.push(r), inner.open(r, s)) };
  };
  const w = mount(App, { props: { liveBaseUrl: '', mockDelayMs: 0, now: () => FIXED_NOW, makeTransport }, attachTo: document.body });
  mounted.push(w);
  return { w, sent };
}

async function submit(w: ReturnType<typeof mount>) {
  await w.get('textarea').setValue(MESSAGE);
  await w.get('form').trigger('submit');
  await vi.waitFor(() => expect(w.findAll('[data-testid=squad-row]')).toHaveLength(11));
}

describe('화면 표시', () => {
  it('stat_score를 고르면 실험 표시·점수·타 포지션을 보이고 단계 요약은 없다', async () => {
    const { w, sent } = mountApp();
    await w.get('input[value=mock]').setValue(true);
    const option = w.get('[data-objective=stat_score]');
    expect(option.text()).toContain('포지션별 능력치 점수');
    expect(option.text()).toContain('실험');
    await w.get('input[value=stat_score]').setValue(true);
    await submit(w);
    expect(sent[0]).toMatchObject({ contract_version: 'web-agent.v2', objective: 'stat_score' });
    const squad = finalForV2('optimal', FIXED_NOW, 'stat_score')!.squad!;
    expect(w.findAll('[data-testid=row-score]').map((c) => c.text())).toEqual(squad.rows.map((r) => r.score));
    expect(w.get('[data-testid=summary-score]').text()).toBe(squad.total_score);
    const line = w.get('[data-testid=result-objective]').text();
    expect(line).toContain('포지션별 능력치 점수');
    expect(line).toContain('능력치 점수 합');
    expect(line).toContain('실험');
    expect(w.get('[data-testid=result-policy]').text()).toContain(`점수 사양 ${MOCK_STAT_POLICY.policy_id}`);
    const result = w.get('[data-testid=result]').text();
    expect(result).toContain('타 포지션');
    expect(result).not.toContain('off_position');
    expect(result).not.toContain('다요소');
    expect(result).not.toContain('OVR 합이 가장 높은 조합');
    expect(w.find('[data-testid=pitch-off-position]').exists()).toBe(true);
    expect(w.find('[data-testid=stages]').exists()).toBe(false);
  });

  it('stat_score가 막혀도 OVR은 그대로 보낸다', async () => {
    const { w, sent } = mountApp();
    await w.get('input[value=mock]').setValue(true);
    await w.get('#mock-listing').setValue('synthetic_material');
    expect(w.get('input[value=stat_score]').attributes('disabled')).toBeDefined();
    expect(w.get('[data-testid=objective-picker]').text()).toContain('능력치 점수 사용 불가');
    await submit(w);
    expect(sent[0]).toMatchObject({ objective: 'ovr' });
  });

  it('배치 유형 표시는 모르는 값을 그대로 둔다', () => {
    expect([placementLabel('base'), placementLabel('off_position'), placementLabel('other')]).toEqual(['기본', '타 포지션', 'other']);
  });
});
