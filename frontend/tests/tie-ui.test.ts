/** 해 없음 진단과 같은 OVR 합의 비용 비교 화면. 가상 선수와 수치만 쓴다. */
import { mount } from '@vue/test-utils';
import { afterEach, describe, expect, it } from 'vitest';
import ResultView from '../src/components/ResultView.vue';
import { parseFinalV2, type FinalResultV2, type Tie } from '../src/contracts/webAgentV2';
import { finalForV2 } from '../src/mocks/fixtures';
import { diagnosisText } from '../src/utils/diagnosis';
import { FIXED_NOW } from './helpers';

const NOTE = 'OVR 합은 같습니다. 가격 차이에는 능력치뿐 아니라 키·체형·개인기·특성처럼 아직 수집하지 않은 정보가 반영됐을 수 있습니다.';
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const result = (id: 'optimal' | 'tie_found' | 'infeasible') => parseFinalV2(clone(finalForV2(id, FIXED_NOW, 'ovr')!));

describe('동점 비교와 해 없음 진단 화면', () => {
  const mounted: ReturnType<typeof mount>[] = [];
  afterEach(() => mounted.splice(0).forEach((w) => w.unmount()));

  function show(final: FinalResultV2, expired = false) {
    const w = mount(ResultView, {
      props: { outcome: { kind: 'final', result: final }, expired, adjustable: true },
      attachTo: document.body,
    });
    mounted.push(w);
    return w;
  }

  const names = (w: ReturnType<typeof mount>) => w.findAll('[data-testid=squad-row]').map((row) => row.text());

  it('더 싼 조합이 있으면 두 선택지와 바뀐 자리를 보이고 기본은 예산 활용이다', async () => {
    const final = result('tie_found');
    const tie = final.tie as Extract<Tie, { status: 'found' }>;
    const w = show(final);
    const compare = w.get('[data-testid=tie-compare]');

    expect(compare.get('[data-testid=tie-view-base]').attributes('aria-pressed')).toBe('true');
    expect(compare.get('[data-testid=tie-ovr]').findAll('td').map((cell) => cell.text())).toEqual([
      String(final.squad!.total_ovr),
      String(tie.squad.total_ovr),
    ]);
    expect(compare.get('[data-testid=tie-score]').text()).toContain(tie.stat_scores!.lowest_cost);
    expect(compare.get('[data-testid=tie-price]').findAll('td')[1]!.attributes('title')).toBe(
      `${BigInt(tie.squad.total_price).toLocaleString('en-US')} BP`,
    );
    const changed = compare.get('[data-testid=tie-changed]').findAll('tbody tr');
    const differing = final.squad!.rows.filter((row, i) => tie.squad.rows[i]!.spid !== row.spid);
    expect(changed.map((row) => row.get('th').text())).toEqual(differing.map((row) => row.slot));
    expect(compare.text()).toContain(NOTE);
    expect(w.find('[data-testid=tie-line]').exists()).toBe(false);

    const before = names(w);
    await compare.get('[data-testid=tie-view-lowest]').trigger('click');
    expect(compare.get('[data-testid=tie-view-lowest]').attributes('aria-pressed')).toBe('true');
    expect(names(w)).not.toEqual(before);
    expect(names(w).join()).toContain(tie.squad.rows[3]!.name);
    expect(w.get('[data-testid=total-price]').text().replaceAll(',', '')).toBe(tie.squad.total_price);
  });

  it.each([
    ['same', '같은 OVR 합에서 더 싼 조합이 없습니다.'],
    ['unchecked', '최저 비용 조합은 확인하지 못했습니다.'],
  ] as const)('%s이면 한 줄만 적는다', (status, line) => {
    const w = show({ ...result('optimal'), tie: { status } });
    expect(w.get('[data-testid=tie-line]').text()).toBe(line);
    expect(w.find('[data-testid=tie-compare]').exists()).toBe(false);
  });

  it('해 없음이면 사유와 최소 필요 예산을 적고 만료되면 거둔다', () => {
    const final = result('infeasible');
    expect(show(final).get('[data-testid=diagnosis]').text()).toContain('최소 필요 예산은 1,705억 BP');
    expect(show(final, true).find('[data-testid=diagnosis]').exists()).toBe(false);
  });

  it('만료된 결과에는 비교를 보이지 않는다', () => {
    const w = show(result('tie_found'), true);
    expect(w.find('[data-testid=tie-compare]').exists()).toBe(false);
    expect(w.find('[data-testid=tie-line]').exists()).toBe(false);
  });

  it('금액은 반올림하지 않고 자리·조합 사유는 조건을 그대로 쓴다', () => {
    const conditions = result('infeasible').conditions!;
    expect(diagnosisText({ reason: 'budget', min_price: '150000080970' }, conditions)).toContain('1,500억 8만 970 BP');
    expect(diagnosisText({ reason: 'position', slots: ['LW', 'ST'] }, conditions)).toBe('예산과 관계없이 LW, ST에 넣을 수 있는 카드가 없습니다.');
    expect(diagnosisText({ reason: 'combination' }, conditions)).toContain(`급여 ${conditions.salary_cap}`);
  });
});
