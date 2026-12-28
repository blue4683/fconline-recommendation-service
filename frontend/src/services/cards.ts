import {
  CARD_ERROR_MESSAGES,
  parseCardDetail,
  parseCardError,
  type CardDetail,
  type CardErrorCode,
} from '../contracts/agentCard';
import { ContractError } from '../contracts/webAgentV1';

export type CardFetchResult =
  | { kind: 'ok'; card: CardDetail }
  | { kind: 'error'; status: number; code: CardErrorCode; message: string }
  | { kind: 'unreachable' }
  | { kind: 'invalid'; detail: string };

export type CardFetcher = (spid: string, level: number, signal?: AbortSignal) => Promise<CardFetchResult>;

type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

const ERROR_STATUSES = new Set([404, 409, 422, 503]);

/**
 * GET {base}/cards/{spid}?level={level} 한 번. 재시도하지 않고,
 * 200과 계약된 오류 상태(404/409/422/503)만 파싱한다.
 */
export function createCardFetcher(
  baseUrl: string,
  fetchImpl: FetchLike = (i, init) => fetch(i, init),
): CardFetcher {
  const normalizedBase = baseUrl.replace(/\/+$/, '');
  return async (spid, level, signal) => {
    const query = new URLSearchParams({ level: String(level) });
    const url = `${normalizedBase}/cards/${encodeURIComponent(spid)}?${query.toString()}`;
    let response: Response;
    try {
      response = await fetchImpl(url, {
        method: 'GET',
        headers: { Accept: 'application/json' },
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        signal,
      });
    } catch (error) {
      if (signal?.aborted) throw error;
      return { kind: 'unreachable' };
    }
    if (response.status === 200) {
      try {
        return { kind: 'ok', card: parseCardDetail(await response.json()) };
      } catch (error) {
        if (error instanceof ContractError) return { kind: 'invalid', detail: error.message };
        return { kind: 'invalid', detail: '선수 상세 응답이 JSON이 아닙니다.' };
      }
    }
    if (ERROR_STATUSES.has(response.status)) {
      try {
        const code = parseCardError(await response.json(), response.status);
        return { kind: 'error', status: response.status, code, message: CARD_ERROR_MESSAGES[code] };
      } catch (error) {
        if (error instanceof ContractError) return { kind: 'invalid', detail: error.message };
        return { kind: 'invalid', detail: `HTTP ${response.status} 오류 응답이 JSON이 아닙니다.` };
      }
    }
    return { kind: 'invalid', detail: `예상하지 않은 HTTP ${response.status}` };
  };
}
