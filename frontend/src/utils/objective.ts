import type { ObjectiveId } from '../contracts/webAgentV2';

/** 방식별 화면 문구. 방식 ID는 서버 계약이 정하고 여기서는 표시 이름만 고른다. */
export const OBJECTIVE_COPY: Record<
  ObjectiveId,
  { name: string; short: string; scoreName: string; totalName: string; policyName: string }
> = {
  ovr: { name: '기존 OVR', short: 'OVR', scoreName: '', totalName: '', policyName: '' },
  gk_priority_multi_factor: {
    name: '필드 우선·GK 단계·다요소 보조',
    short: '다요소',
    scoreName: '다요소 (실험)',
    totalName: '다요소 합',
    policyName: '정책',
  },
  stat_score: {
    name: '포지션별 능력치 점수',
    short: '능력치 점수',
    scoreName: '능력치 점수 (실험)',
    totalName: '능력치 점수 합',
    policyName: '점수 사양',
  },
  ovr_value: { name: '가성비', short: '가성비', scoreName: '', totalName: '', policyName: '' },
};

/** 배치 유형 표시. 모르는 값은 서버 문자열을 그대로 보인다. */
export function placementLabel(value: string, base = '기본'): string {
  if (value === 'base') return base;
  return value === 'off_position' ? '타 포지션' : value;
}
