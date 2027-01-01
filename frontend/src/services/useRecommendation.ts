import { onBeforeUnmount, ref, shallowRef } from 'vue';
import { MAX_MESSAGE_CODE_POINTS, type ProgressPayload } from '../contracts/webAgentV1';
import { codePointLength, isBlank } from '../utils/format';
import { BUDGET_STRETCH, type Adjustments, type ObjectiveId, type StreamRequestV2 } from '../contracts/webAgentV2';
import { buildRequestV2, newRequestId, runStream, type Outcome } from './agentSession';
import type { Transport } from './transport';

export type Phase = 'idle' | 'running' | 'done';

export interface RecommendationOptions {
  now?: () => number;
  /** 만료 감지 주기(ms). */
  expiryPollMs?: number;
}

/**
 * 단일 화면의 요청 상태.
 * - 진행 중에는 새 전송을 막는다(중복 실행 방지·자동 재전송 없음).
 * - 새 전송 즉시 이전 결과를 지운다. 이전 요청의 늦은 이벤트는 세대 번호로 무시한다.
 * - 성공 결과의 valid_until이 지나면 만료로 바꾸고 되돌리지 않는다. 브라우저 시계로 유효성을
 *   확정하거나 기한을 연장하지 않는다.
 * - 예산 확장 결과는 따로 담아 기본 결과를 남긴다. 새 일반 요청은 둘 다 지운다.
 */
export function useRecommendation(options: RecommendationOptions = {}) {
  const now = options.now ?? (() => Date.now());
  const phase = ref<Phase>('idle');
  const started = ref(false);
  const progress = ref<ProgressPayload[]>([]);
  const outcome = shallowRef<Outcome | null>(null);
  const expired = ref(false);
  const lastRequestId = ref<string | null>(null);
  const stretchRunning = ref(false);
  const stretchOutcome = shallowRef<Outcome | null>(null);
  const stretchExpired = ref(false);

  let generation = 0;
  let controller: AbortController | null = null;
  let stretchController: AbortController | null = null;
  /** 지금 보이는 기본 결과를 만든 요청. 확장은 이 요청을 그대로 다시 쓴다. */
  let sent: StreamRequestV2 | null = null;
  let timer: ReturnType<typeof setInterval> | null = null;

  const untilOf = (o: Outcome | null): string | null =>
    o?.kind === 'final' && o.result.squad ? (o.result.snapshot?.valid_until ?? null) : null;
  const passed = (until: string | null): boolean => until !== null && now() >= Date.parse(until);
  /** 아직 지켜볼 기한이 남았는지. */
  const watched = (): boolean =>
    (untilOf(outcome.value) !== null && !expired.value) ||
    (untilOf(stretchOutcome.value) !== null && !stretchExpired.value);

  function checkExpiry(): void {
    if (!expired.value && passed(untilOf(outcome.value))) expired.value = true;
    if (!stretchExpired.value && passed(untilOf(stretchOutcome.value))) stretchExpired.value = true;
    if (!watched()) stopTimer();
  }

  function watchExpiry(): void {
    checkExpiry();
    if (timer === null && watched()) timer = setInterval(checkExpiry, options.expiryPollMs ?? 1000);
  }

  function clearStretch(): void {
    stretchController?.abort();
    stretchController = null;
    stretchRunning.value = false;
    stretchOutcome.value = null;
    stretchExpired.value = false;
  }

  function stopTimer(): void {
    if (timer !== null) clearInterval(timer);
    timer = null;
  }

  function onVisibility(): void {
    if (typeof document !== 'undefined' && document.visibilityState === 'visible') checkExpiry();
  }
  if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisibility);

  function canSend(message: string): boolean {
    return phase.value !== 'running' && !stretchRunning.value && !isBlank(message) && codePointLength(message) <= MAX_MESSAGE_CODE_POINTS;
  }

  /** web-agent.v2로 보낸다. 방식은 화면에서 사용자가 고른 값이며 실패해도 다른 방식으로 바꿔 보내지 않는다. */
  async function send(
    message: string,
    transport: Transport,
    objective: ObjectiveId,
    adjustments?: Adjustments,
  ): Promise<void> {
    if (!canSend(message)) return;
    const mine = ++generation;
    controller?.abort();
    controller = new AbortController();
    stopTimer();
    clearStretch();
    phase.value = 'running';
    started.value = false;
    progress.value = [];
    outcome.value = null;
    expired.value = false;

    const request = buildRequestV2(message, objective, newRequestId(), adjustments);
    lastRequestId.value = request.request_id;
    sent = request;
    const result = await runStream(transport, request, controller.signal, {
      onStarted: () => {
        if (mine === generation) started.value = true;
      },
      onProgress: (p) => {
        if (mine === generation) progress.value = [...progress.value, p];
      },
    });
    if (mine !== generation) return;
    outcome.value = result;
    phase.value = 'done';
    controller = null;
    watchExpiry();
  }

  /** 기본 결과를 만든 요청에 예산 확장만 더해 보낸다. 실패해도 자동으로 다시 보내지 않는다. */
  async function stretch(transport: Transport): Promise<void> {
    const base = sent;
    if (base === null || phase.value !== 'done' || stretchRunning.value || stretchOutcome.value?.kind === 'final') return;
    const mine = generation;
    stretchController = new AbortController();
    stretchRunning.value = true;
    stretchOutcome.value = null;
    const request: StreamRequestV2 = { ...base, request_id: newRequestId(), budget_stretch: BUDGET_STRETCH };
    const result = await runStream(transport, request, stretchController.signal);
    if (mine !== generation) return;
    stretchRunning.value = false;
    stretchController = null;
    stretchOutcome.value = result;
    watchExpiry();
  }

  function reset(): void {
    generation += 1;
    controller?.abort();
    controller = null;
    stopTimer();
    clearStretch();
    sent = null;
    phase.value = 'idle';
    started.value = false;
    progress.value = [];
    outcome.value = null;
    expired.value = false;
    lastRequestId.value = null;
  }

  function dispose(): void {
    reset();
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibility);
  }

  onBeforeUnmount(dispose);

  return {
    phase,
    started,
    progress,
    outcome,
    expired,
    lastRequestId,
    stretchRunning,
    stretchOutcome,
    stretchExpired,
    canSend,
    send,
    stretch,
    checkExpiry,
    reset,
    dispose,
  };
}
