/**
 * 서버 SSE 진행 단계 도우미.
 * 확정 진행률은 서버가 보낸 가격 확인 문구("가격 확인 중 12/28")의 실측 비율에서만 계산하며,
 * 소요 시간을 알 수 없는 탐색 단계에는 가짜 퍼센트를 만들지 않는다.
 */
import type { ProgressPayload } from '../contracts/webAgentV1';

export interface DeterminateProgress {
  done: number;
  expected: number;
  percent: number;
}

/** 같은 단계가 연속으로 오면(가격 확인 중 1/28 -> 12/28) 마지막 항목만 남긴다. */
export function collapseSteps(steps: readonly ProgressPayload[]): ProgressPayload[] {
  return steps.filter((step, i) => step.stage !== steps[i + 1]?.stage);
}

/** 현재 가장 최근에 도착한 진행 단계. */
export function latestStep(steps: readonly ProgressPayload[]): ProgressPayload | null {
  return steps.length > 0 ? (steps[steps.length - 1] ?? null) : null;
}

/**
 * collect 단계의 "done/expected" 비율만 정직하게 읽는다.
 * 형식이 맞지 않거나 0/0·역전 값이면 null을 반환해 미확정 표시로 전환한다.
 */
export function parseCollectRatio(step: ProgressPayload | null | undefined): DeterminateProgress | null {
  if (!step || step.stage !== 'collect') return null;
  const match = /(\d+)\s*\/\s*(\d+)/.exec(step.message);
  if (!match || !match[1] || !match[2]) return null;
  const done = Number(match[1]);
  const expected = Number(match[2]);
  if (!Number.isSafeInteger(done) || !Number.isSafeInteger(expected) || expected <= 0 || done < 0 || done > expected) {
    return null;
  }
  return {
    done,
    expected,
    percent: Math.round((done / expected) * 100),
  };
}
