import { parseCardSearch, type CardSearchResult } from '../contracts/cardSearch';

export interface CardSearchQuery {
  club: string;
  q: string;
  level: number;
}

export type CardSearchResponse = ({ kind: 'ok' } & CardSearchResult) | { kind: 'error'; message: string };

export type CardSearcher = (query: CardSearchQuery, signal?: AbortSignal) => Promise<CardSearchResponse>;

type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

const ERROR_MESSAGES: Record<number, string> = {
  404: '이 클럽의 카드 자료가 없습니다.',
  409: '자료가 만료되어 선수를 찾을 수 없습니다.',
  422: '검색 조건을 확인해 주세요.',
  503: '서버가 준비되지 않았습니다.',
};

/** GET {base}/cards/search 한 번. 재시도하지 않는다. */
export function createCardSearcher(
  baseUrl: string,
  fetchImpl: FetchLike = (i, init) => fetch(i, init),
): CardSearcher {
  const normalizedBase = baseUrl.replace(/\/+$/, '');
  return async ({ club, q, level }, signal) => {
    const query = new URLSearchParams({ club, q, level: String(level) });
    try {
      const response = await fetchImpl(`${normalizedBase}/cards/search?${query.toString()}`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        signal,
      });
      if (response.status !== 200) {
        return { kind: 'error', message: ERROR_MESSAGES[response.status] ?? `선수를 찾지 못했습니다. (HTTP ${response.status})` };
      }
      return { kind: 'ok', ...parseCardSearch(await response.json()) };
    } catch (error) {
      if (signal?.aborted) throw error;
      return { kind: 'error', message: '선수를 찾지 못했습니다.' };
    }
  };
}
