/** 해 없음 진단의 표시 문장. 금액은 반올림하지 않는 표기라 그대로 입력해도 해가 있다. */
import type { ConditionsV2, Diagnosis } from '../contracts/webAgentV2';
import { groupDigits, koreanUnits } from './format';

export function diagnosisText(diagnosis: Diagnosis, conditions: ConditionsV2): string {
  if (diagnosis.reason === 'budget') {
    const amount = diagnosis.min_price;
    return `최소 필요 예산은 ${koreanUnits(amount)} BP(${groupDigits(amount)} BP)입니다. 입력한 예산은 ${koreanUnits(conditions.price_cap)} BP이며 참고가격 기준입니다.`;
  }
  if (diagnosis.reason === 'position') {
    return `예산과 관계없이 ${diagnosis.slots.join(', ')}에 넣을 수 있는 카드가 없습니다.`;
  }
  return `예산을 늘려도 급여 ${groupDigits(conditions.salary_cap)}와 선수 중복 조건을 함께 만족하는 11명이 없습니다.`;
}
