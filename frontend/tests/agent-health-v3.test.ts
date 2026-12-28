// @vitest-environment jsdom
import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import ServerStatus from '../src/components/ServerStatus.vue';
import { parseHealth } from '../src/contracts/agentHealth';
import { ContractError } from '../src/contracts/webAgentV1';
import rawV1 from './fixtures/backend-agent-app.json';

type Body = Record<string, unknown>;
const recorded = (rawV1 as unknown as { health: { name: string; body: Body }[] }).health;
const body = (name: string): Body => JSON.parse(JSON.stringify(recorded.find((r) => r.name === name)!.body));

/** 저장된 v2 응답에 v3 차이(버전·selector·규칙 선택기의 model null)만 적용한 합성 본문. */
function v3(name: string, selector: 'rule' | 'ollama' | null, patch: Body = {}): Body {
  const base = body(name);
  return { ...base, schema_version: 'agent-health.v3', selector, ...(selector === 'rule' ? { model: null } : {}), ...patch };
}

describe('agent-health.v3', () => {
  it('v2는 selector 없이 그대로 받는다', () => {
    expect(parseHealth(body('ready'), 200)).toMatchObject({ status: 'ready', selector: null });
  });

  it('규칙 선택기의 ready·자료 만료를 model null로 받는다', () => {
    expect(parseHealth(v3('ready', 'rule'), 200)).toMatchObject({ status: 'ready', selector: 'rule', model: null });
    expect(parseHealth(v3('observed_ready', 'rule'), 200)).toMatchObject({ data_mode: 'observed', model: null });
    expect(parseHealth(v3('data_expired', 'rule'), 503)).toMatchObject({ reason: 'data_expired', model: null });
  });

  it('ollama 선택기는 v2와 같은 모델 검사를 한다', () => {
    expect(parseHealth(v3('ready', 'ollama'), 200).model?.name).toBe('qwen3:8b');
    expect(() => parseHealth(v3('ready', 'ollama', { model: null }), 200)).toThrow(ContractError);
  });

  it('설정 실패는 selector·model·material·data_mode가 모두 null이다', () => {
    expect(parseHealth(v3('not_configured', null), 503)).toMatchObject({ selector: null, model: null, material: null, data_mode: null });
    expect(() => parseHealth(v3('not_configured', null, { selector: 'rule' }), 503)).toThrow(ContractError);
  });

  it.each([
    ['규칙 선택기의 모델 정보', () => parseHealth(v3('ready', 'rule', { model: body('ready').model }), 200)],
    ['설정 실패가 아닌 selector null', () => parseHealth(v3('ready', 'rule', { selector: null }), 200)],
    ['모르는 selector', () => parseHealth(v3('ready', 'rule', { selector: 'llm' }), 200)],
    ['규칙 선택기의 model_unverified', () => parseHealth(v3('data_expired', 'rule', { reason: 'model_unverified' }), 503)],
    ['모르는 필드', () => parseHealth(v3('ready', 'rule', { extra: 1 }), 200)],
    ['selector 없는 v3', () => parseHealth({ ...body('ready'), schema_version: 'agent-health.v3' }, 200)],
    ['selector 있는 v2', () => parseHealth({ ...body('ready'), selector: 'ollama' }, 200)],
    ['모르는 버전', () => parseHealth(v3('ready', 'rule', { schema_version: 'agent-health.v4' }), 200)],
  ])('%s는 거부한다', (_name, parse) => {
    expect(parse).toThrow(ContractError);
  });

  it('규칙 선택기만 "모델 없이 동작"으로 표시한다', () => {
    const show = (value: Body) =>
      mount(ServerStatus, {
        props: {
          baseUrl: 'http://127.0.0.1:8001',
          check: { kind: 'ready', health: parseHealth(value, 200) },
          checking: false,
          locked: false,
          now: () => 0,
        },
      });
    expect(show(v3('ready', 'rule')).find('[data-testid="server-model-free"]').text()).toBe('모델 없이 동작');
    for (const value of [body('ready'), v3('ready', 'ollama')]) {
      const w = show(value);
      expect(w.find('[data-testid="server-model-free"]').exists()).toBe(false);
      expect(w.text()).toContain('qwen3:8b');
    }
  });
});
