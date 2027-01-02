<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue';
import AdjustmentPanel from './components/AdjustmentPanel.vue';
import FormationPitch from './components/FormationPitch.vue';
import ObjectivePicker from './components/ObjectivePicker.vue';
import ProgressSteps from './components/ProgressSteps.vue';
import RequestComposer from './components/RequestComposer.vue';
import ResultView from './components/ResultView.vue';
import ServerStatus from './components/ServerStatus.vue';
import StatusStrip from './components/StatusStrip.vue';
import WaitingStage from './components/WaitingStage.vue';
import { optionFor, parseObjectives } from './contracts/agentObjectives';
import type { DataMode } from './contracts/webAgentV1';
import { DEFAULT_OBJECTIVE, type ObjectiveId } from './contracts/webAgentV2';
import { OBJECTIVE_LISTINGS, mockCardFor, objectivesResponse, SCENARIOS, STRETCH_SCENARIOS, type ObjectiveListingId, type ScenarioId } from './mocks/fixtures';
import { createMockTransport } from './mocks/mockTransport';
import { createCardFetcher, createTeamColorFetcher, type CardFetcher } from './services/cards';
import { createCardSearcher, type CardSearcher } from './services/cardSearch';
import { createHealthChecker, type HealthCheck, type HealthChecker } from './services/health';
import { createObjectivesChecker, type ObjectivesCheck, type ObjectivesChecker } from './services/objectives';
import { createLiveTransport, normalizeBaseUrl } from './services/liveTransport';
import type { Transport, TransportMode } from './services/transport';
import { useRecommendation } from './services/useRecommendation';
import { actionKey, addAction, toAdjustments, type AdjustAction } from './utils/adjustments';
import { collectSubject, latestStep, parseCollectRatio } from './utils/progress';
import { useTheme, type ThemePreference } from './utils/theme';

const props = withDefaults(
  defineProps<{
    liveBaseUrl?: string;
    makeTransport?: (mode: TransportMode, scenario: () => ScenarioId) => Transport | null;
    checkHealth?: HealthChecker;
    checkObjectives?: ObjectivesChecker;
    fetchCard?: CardFetcher;
    searchCards?: CardSearcher;
    now?: () => number;
    mockDelayMs?: number;
  }>(),
  {
    liveBaseUrl: () => import.meta.env.VITE_FRS_API_BASE_URL ?? '',
    makeTransport: undefined,
    checkHealth: undefined,
    checkObjectives: undefined,
    fetchCard: undefined,
    searchCards: undefined,
    now: undefined,
    mockDelayMs: 450,
  },
);

const theme = useTheme();
const THEME_OPTIONS: readonly { id: ThemePreference; label: string }[] = [
  { id: 'system', label: '자동' },
  { id: 'light', label: '라이트' },
  { id: 'dark', label: '다크' },
];

const baseUrl = computed(() => normalizeBaseUrl(props.liveBaseUrl));
const mode = ref<TransportMode | null>(null);
const scenario = ref<ScenarioId>('optimal');
const objective = ref<ObjectiveId>(DEFAULT_OBJECTIVE);
const mockListing = ref<ObjectiveListingId>('available');

const rec = useRecommendation({ now: props.now });
const nowFn = () => (props.now ?? Date.now)();

const checker = props.checkHealth ?? createHealthChecker();
const health = shallowRef<HealthCheck | null>(null);
const checking = ref(false);
let healthGeneration = 0;

const objectivesChecker = props.checkObjectives ?? createObjectivesChecker();
const liveObjectives = shallowRef<ObjectivesCheck | null>(null);
const checkingObjectives = ref(false);

async function refreshHealth(): Promise<void> {
  const base = baseUrl.value;
  if (!base) return;
  const generation = ++healthGeneration;
  checking.value = true;
  checkingObjectives.value = true;
  const [healthResult, objectivesResult] = await Promise.all([
    checker(base).catch((): HealthCheck => ({ kind: 'unreachable' })),
    objectivesChecker(base).catch((): ObjectivesCheck => ({ kind: 'unreachable' })),
  ]);
  if (generation !== healthGeneration) return;
  health.value = healthResult;
  liveObjectives.value = objectivesResult;
  checking.value = false;
  checkingObjectives.value = false;
}

const mockObjectives = computed<ObjectivesCheck>(() => {
  const raw = objectivesResponse(mockListing.value);
  return { kind: 'listed', listing: parseObjectives(raw.body, raw.status) };
});

const objectives = computed<ObjectivesCheck | null>(() => {
  if (mode.value === 'mock') return mockObjectives.value;
  if (mode.value === 'live') return liveObjectives.value;
  return null;
});

const listing = computed(() => (objectives.value?.kind === 'listed' ? objectives.value.listing : null));

watch(mode, (m) => {
  rec.reset();
  requestStartedAt.value = null;
  if (m === 'live') {
    void refreshHealth();
  } else {
    healthGeneration += 1;
    health.value = null;
    liveObjectives.value = null;
    checking.value = false;
    checkingObjectives.value = false;
  }
});

const dataMode = computed<DataMode | null>(() => {
  if (mode.value === 'mock') return 'synthetic';
  if (mode.value !== 'live') return null;
  const result = rec.outcome.value;
  if (result?.kind === 'final') return result.result.data_mode;
  return health.value?.kind === 'ready' || health.value?.kind === 'unavailable' ? health.value.health.data_mode : null;
});

const observedAt = computed<string | null>(() => {
  if (mode.value !== 'live') return null;
  const h = health.value;
  if (h?.kind !== 'ready' && h?.kind !== 'unavailable') return null;
  return h.health.data_mode === 'observed' ? (h.health.material?.observed_at ?? null) : null;
});

function transportFor(m: TransportMode, used: () => ScenarioId = () => scenario.value): Transport | null {
  if (props.makeTransport) return props.makeTransport(m, used);
  if (m === 'mock') {
    return createMockTransport({ scenario: used, now: props.now, delayMs: props.mockDelayMs, listing: () => listing.value });
  }
  return baseUrl.value ? createLiveTransport(baseUrl.value) : null;
}

const blockedReason = computed(() => {
  if (mode.value === null) return '연결 방식을 먼저 고르세요.';
  if (mode.value === 'live') {
    if (!baseUrl.value) return '실제 연결 주소가 아직 정해지지 않았습니다.';
    const h = health.value;
    if (checking.value || h === null) return '서버 상태를 확인한 뒤 보낼 수 있습니다.';
    if (h.kind === 'unavailable') return '서버가 준비되지 않아 보낼 수 없습니다. 서버를 확인한 뒤 다시 확인을 눌러 주세요.';
    if (h.kind === 'unreachable') return '서버에 연결하지 못해 보낼 수 없습니다.';
    if (h.kind === 'invalid') return '서버 상태를 확인하지 못해 보낼 수 없습니다.';
  }
  if (checkingObjectives.value || objectives.value === null) return '추천 방식 목록을 확인한 뒤 보낼 수 있습니다.';
  if (objectives.value.kind !== 'listed') return '추천 방식 목록을 확인하지 못해 보낼 수 없습니다.';
  if (optionFor(listing.value, objective.value)?.available !== true) {
    return '고른 추천 방식을 지금 사용할 수 없습니다. 사용 가능한 방식을 골라 주세요.';
  }
  return null;
});

// 팀컬러 상세는 실서버에만 있다. 모의 자료에는 적용할 규칙이 없다.
const teamColorFetcher = computed(() =>
  mode.value === 'live' && baseUrl.value ? createTeamColorFetcher(baseUrl.value) : null,
);
const teamColorOn = ref(false);

const cardFetcher = computed<CardFetcher | null>(() => {
  if (props.fetchCard) return props.fetchCard;
  if (mode.value === 'live' && baseUrl.value) return createCardFetcher(baseUrl.value);
  if (mode.value === 'mock') {
    return (spid, level) => Promise.resolve(mockCardFor(spid, level, nowFn()));
  }
  return null;
});

// 지정 목록은 화면이 들고 있다. 클럽·포메이션이 바뀌어도 지우지 않고 서버가 되묻는다.
const adjustments = ref<AdjustAction[]>([]);
const adjustNotice = ref<string | null>(null);
const lastMessage = ref<string | null>(null);

const adjustBlocked = computed(() => {
  if (mode.value === 'mock') return '모의 응답 모드에서는 선수 지정을 쓸 수 없습니다. 실제 연결에서 지정하세요.';
  return mode.value === null ? '연결 방식을 먼저 고르세요.' : null;
});

const cardSearcher = computed<CardSearcher | null>(() => {
  if (mode.value !== 'live') return null;
  if (props.searchCards) return props.searchCards;
  return baseUrl.value ? createCardSearcher(baseUrl.value) : null;
});

const lastResult = computed(() => (rec.outcome.value?.kind === 'final' ? rec.outcome.value.result : null));

function onAdjust(action: AdjustAction): void {
  if (adjustBlocked.value) return;
  const next = addAction(adjustments.value, action);
  adjustments.value = next.list;
  adjustNotice.value = next.notice;
}

function onRemoveAdjustment(key: string): void {
  adjustments.value = adjustments.value.filter((a) => actionKey(a) !== key);
  adjustNotice.value = null;
}

const recommending = computed(() => rec.phase.value === 'running');
/** 확장 요청도 서버를 쓰므로 끝날 때까지 입력을 잠근다. */
const running = computed(() => recommending.value || rec.stretchRunning.value);
const requestStartedAt = ref<number | null>(null);

const runningLabel = computed(() => {
  if (rec.stretchRunning.value) return '확장 탐색 중';
  const current = latestStep(rec.progress.value);
  if (current?.stage === 'collect') {
    const ratio = parseCollectRatio(current);
    const subject = collectSubject(current);
    return ratio ? `${subject} 확인 중 (${ratio.done}/${ratio.expected})` : `${subject} 확인 중`;
  }
  if (current?.stage === 'render') return '결과 검증 중';
  return '계산 중';
});

// 모의 확장은 기본 결과를 만든 시나리오를 이어 재생한다.
const sentScenario = ref<ScenarioId>('optimal');
// 확장 버튼은 실제 연결에서 쓴다. 모의 모드는 확장 비교용 시나리오에서만 보인다.
const stretchAllowed = computed(
  () => mode.value === 'live' || (mode.value === 'mock' && STRETCH_SCENARIOS.includes(sentScenario.value)),
);

watch(running, (now, before) => {
  if (before && !now) {
    requestStartedAt.value = null;
    if (mode.value === 'live') void refreshHealth();
  }
});

function onSubmit(message: string): void {
  if (mode.value === null) return;
  const transport = transportFor(mode.value);
  if (!transport) return;
  requestStartedAt.value = nowFn();
  lastMessage.value = message;
  sentScenario.value = scenario.value;
  const sent = mode.value === 'live' ? toAdjustments(adjustments.value) : undefined;
  void rec.send(message, transport, objective.value, sent);
}

function onStretch(): void {
  if (mode.value === null || blockedReason.value !== null || running.value) return;
  const transport = transportFor(mode.value, () => sentScenario.value);
  if (transport) void rec.stretch(transport);
}

function onRerun(): void {
  if (lastMessage.value !== null && blockedReason.value === null && !running.value) onSubmit(lastMessage.value);
}
</script>

<template>
  <div class="studio">
    <!-- 상단 플로팅 Liquid Glass 내비게이션 바 -->
    <header class="topbar">
      <div class="topbar-inner">
        <div class="brand-group">
          <span class="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2">
              <rect x="2.5" y="4.5" width="19" height="15" rx="3" />
              <line x1="12" y1="4.5" x2="12" y2="19.5" />
              <circle cx="12" cy="12" r="2.75" />
            </svg>
          </span>
          <div class="brand-copy">
            <h1>FRS 스쿼드 스튜디오</h1>
            <p class="data-note" data-testid="data-note">
              <template v-if="dataMode === 'observed'">넥슨 데이터센터 관측 자료 · 참고가격(거래 비보장)</template>
              <template v-else-if="dataMode === 'synthetic'">합성 가상 리그 자료 · 가상 선수/수치</template>
              <template v-else>자료 모드는 연결 방식을 고른 뒤 서버 확인 결과에 따라 표시합니다.</template>
            </p>
          </div>
        </div>

        <div class="topbar-controls">
          <span class="mode-pill" :data-mode="mode ?? 'none'" data-testid="mode-banner">
            <span class="pill-dot" aria-hidden="true" />
            <template v-if="mode === 'mock'">모의 응답 모드</template>
            <template v-else-if="mode === 'live'">실제 연결 · {{ baseUrl }}</template>
            <template v-else>연결 대기</template>
          </span>

          <fieldset class="seg-mode" :disabled="running">
            <legend class="visually-hidden">연결 방식</legend>
            <label class="seg-btn" :class="{ active: mode === 'mock' }">
              <input v-model="mode" type="radio" name="mode" value="mock" class="visually-hidden" />
              <span>모의 응답</span>
            </label>
            <label class="seg-btn" :class="{ active: mode === 'live', disabled: !baseUrl, unavailable: !baseUrl }">
              <input v-model="mode" type="radio" name="mode" value="live" :disabled="!baseUrl" class="visually-hidden" />
              <span>실제 연결{{ !baseUrl ? ' (미설정)' : '' }}</span>
            </label>
          </fieldset>

          <div v-if="mode === 'mock'" class="mock-selects">
            <label class="visually-hidden" for="scenario">모의 결과</label>
            <select id="scenario" v-model="scenario" :disabled="running" aria-label="모의 결과">
              <option v-for="s in SCENARIOS" :key="s.id" :value="s.id">{{ s.label }}</option>
            </select>
            <label class="visually-hidden" for="mock-listing">모의 방식 목록</label>
            <select id="mock-listing" v-model="mockListing" :disabled="running" aria-label="모의 방식 목록">
              <option v-for="l in OBJECTIVE_LISTINGS" :key="l.id" :value="l.id">{{ l.label }}</option>
            </select>
          </div>

          <div class="theme-seg" role="group" aria-label="화면 테마" data-testid="theme-switcher">
            <button
              v-for="opt in THEME_OPTIONS"
              :key="opt.id"
              type="button"
              class="theme-btn"
              :aria-pressed="theme.preference.value === opt.id"
              :data-theme-option="opt.id"
              @click="theme.setPreference(opt.id)"
            >
              {{ opt.label }}
            </button>
          </div>
        </div>
      </div>
    </header>

    <div class="shell">
      <!-- 스쿼드메이커 4단 KPI 검증 바 -->
      <StatusStrip
        :phase="rec.phase.value"
        :outcome="rec.outcome.value"
        :expired="rec.expired.value"
        :observed-at="observedAt"
        :steps="rec.progress.value"
      />

      <!-- 상단 커맨드 독 -->
      <section class="command-dock" aria-label="스쿼드 조건 입력">
        <RequestComposer
          :running="running"
          :running-label="runningLabel"
          :blocked-reason="blockedReason"
          @submit="onSubmit"
        />

        <div v-if="mode" class="dock-sub">
          <ObjectivePicker
            v-model="objective"
            :check="objectives"
            :checking="mode === 'live' && checkingObjectives"
            :disabled="running"
          />
          <ServerStatus
            v-if="mode === 'live' && baseUrl"
            :base-url="baseUrl"
            :check="health"
            :checking="checking"
            :locked="running"
            :now="nowFn"
            @refresh="refreshHealth"
          />
        </div>

        <AdjustmentPanel
          v-if="mode"
          :items="adjustments"
          :search="cardSearcher"
          :blocked="adjustBlocked"
          :notice="adjustNotice"
          :club="lastResult?.conditions?.team_color ?? null"
          :slots="lastResult?.squad?.rows.map((r) => r.slot) ?? []"
          :can-rerun="lastMessage !== null && blockedReason === null && !running && !adjustBlocked"
          @add="onAdjust"
          @remove="onRemoveAdjustment"
          @clear="adjustments = []"
          @rerun="onRerun"
        />

        <ProgressSteps
          v-if="rec.phase.value !== 'idle'"
          :started="rec.started.value"
          :steps="rec.progress.value"
          :running="recommending"
          :started-at="requestStartedAt"
          :now="props.now"
        />
      </section>

      <!-- 메인 전술 보드 + 스카우팅 무대 -->
      <main class="stage" aria-label="결과">
        <ResultView
          v-if="rec.outcome.value"
          :outcome="rec.outcome.value"
          :expired="rec.expired.value"
          :observed-at="observedAt"
          :fetch-card="cardFetcher"
          :fetch-team-color="teamColorFetcher"
          :adjust-blocked="adjustBlocked"
          :stretch-allowed="stretchAllowed"
          :stretch-outcome="rec.stretchOutcome.value"
          :stretch-running="rec.stretchRunning.value"
          :stretch-expired="rec.stretchExpired.value"
          @adjust="onAdjust"
          @stretch="onStretch"
          v-model:team-color="teamColorOn"
        />
        <WaitingStage
          v-else-if="running"
          :started="rec.started.value"
          :steps="rec.progress.value"
          :running="running"
          :started-at="requestStartedAt"
          :now="props.now"
        />
        <div v-else class="idle-pitch">
          <FormationPitch formation="4-2-3-1" :rows="[]" :empty-mode="true" />
        </div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.studio {
  min-height: 100vh;
  background: var(--bg-canvas);
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 30;
  background: var(--bg-glass);
  backdrop-filter: saturate(180%) blur(20px);
  -webkit-backdrop-filter: saturate(180%) blur(20px);
  border-bottom: 1px solid var(--border-subtle);
}

.topbar-inner {
  max-width: 82rem;
  margin: 0 auto;
  padding: 0.75rem clamp(1rem, 3vw, 2rem);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem 1.25rem;
}

.brand-group {
  display: flex;
  align-items: center;
  gap: 0.75rem;
}

.brand-mark {
  width: 2.25rem;
  height: 2.25rem;
  border-radius: 10px;
  background: linear-gradient(145deg, var(--accent-emerald-bright), var(--accent-emerald));
  color: #ffffff;
  box-shadow: 0 3px 10px var(--accent-emerald-ring);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.brand-copy {
  display: grid;
  gap: 0.0625rem;
}

h1 {
  font-family: var(--font-sans);
  font-size: 1.0625rem;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink-primary);
}

.data-note {
  font-size: 0.75rem;
  color: var(--ink-muted);
}

.topbar-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.625rem;
}

.mode-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0.3125rem 0.6875rem;
  border-radius: var(--radius-pill);
  font-size: 0.75rem;
  font-weight: 600;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--ink-muted);
}

.pill-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-pill);
  background: var(--ink-muted);
}

.mode-pill[data-mode='mock'] {
  color: var(--status-warn);
  border-color: transparent;
  background: var(--status-warn-bg);
}

.mode-pill[data-mode='mock'] .pill-dot {
  background: var(--status-warn-bright);
}

.mode-pill[data-mode='live'] {
  color: var(--status-verified);
  border-color: transparent;
  background: var(--status-verified-bg);
}

.mode-pill[data-mode='live'] .pill-dot {
  background: var(--accent-emerald-bright);
}

.seg-mode,
.theme-seg {
  display: inline-flex;
  padding: 3px;
  margin: 0;
  border: 0;
  border-radius: 11px;
  background: var(--seg-bg);
  gap: 2px;
}

.seg-btn,
.theme-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0.3125rem 0.75rem;
  min-height: 2rem;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  font-size: 0.8125rem;
  font-weight: 500;
  color: var(--ink-secondary);
  cursor: pointer;
  transition: background-color 160ms ease, color 160ms ease, box-shadow 160ms ease;
}

.theme-btn {
  padding: 0.25rem 0.5625rem;
  font-size: 0.75rem;
}

.seg-btn:hover:not(.disabled),
.theme-btn:hover {
  color: var(--ink-primary);
}

.seg-btn.active,
.theme-btn[aria-pressed='true'] {
  background: var(--seg-thumb);
  color: var(--ink-primary);
  font-weight: 600;
  box-shadow: var(--seg-shadow);
}

.seg-btn.disabled {
  color: var(--ink-muted);
  opacity: 0.6;
  cursor: not-allowed;
}

.mock-selects {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}

.mock-selects select {
  padding: 0.375rem 0.75rem;
  min-height: 2.25rem;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--bg-shell);
  font-size: 0.8125rem;
  color: var(--ink-primary);
  cursor: pointer;
}

.shell {
  max-width: 82rem;
  margin: 0 auto;
  padding: 1.25rem clamp(1rem, 3vw, 2rem) 3.5rem;
  display: grid;
  gap: 1rem;
}

.command-dock {
  background: var(--bg-shell);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  padding: 1.125rem 1.25rem;
  display: grid;
  gap: 0.9375rem;
}

.dock-sub {
  display: grid;
  gap: 0.75rem;
  padding-top: 0.875rem;
  border-top: 1px solid var(--border-subtle);
}

.stage {
  min-width: 0;
}

.idle-pitch {
  display: grid;
}

@media (max-width: 52rem) {
  .seg-btn,
  .theme-btn {
    min-height: 2.375rem;
  }
  .mock-selects select {
    min-height: 2.5rem;
    font-size: 1rem;
  }
}
</style>
