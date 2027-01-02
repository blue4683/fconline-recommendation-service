# 문서 안내

지금 지켜야 할 규칙은 [`AGENTS.md`](../AGENTS.md)에 있다. 문서가 어긋나면 `AGENTS.md`의 우선순위를 따른다. 기존 문서는 코드·테스트가 경로와 해시로 읽을 수 있으므로 옮기지 않는다.

## 현재 계약·기준

지금 코드와 작업이 따르는 문서다. 문서 안의 실행 승인은 다시 쓰지 않는다.

### 기준·범위

- [기준 설계도(§5 결정, §11 검증 로그)](FRS_2.0_설계도.md)
- [DB 우선 추천·자동 크롤링 작업 지시서(2027-01-02, 구현 중)](db-first-recommendation.md)
- [MVP 범위](mvp-scope.md)
- [Git 운영 정책](git-workflow-policy.md)
- [웹·통합 담당 공용 기록](agent-collaboration.md)
- [웹 담당 설계도](web-agent-blueprint.md)
- [개발 인수인계](development-handoff.md)
- [보완 작업 설계도(구현 병합, 일부 미충족)](improvement-blueprint.md)

### 데이터·관측

- [전체 카드 수집 파이프라인](full-collection-pipeline.md)
- [저장 스키마](stage-1-a-schema.md)
- [신선도·갱신(D8)](stage-1-f-freshness-policy.md)
- [가격·자격 근거](stage-1-f-observation-policy.md)
- [강화 파생](reinforcement-derivation-contract.md)
- [실데이터 설계·실행 기록](real-data-branch-design.md)
- [관측 DB 공급기](observed-db-provider.md)

### 모델 입력·산출물

- [학습 데이터](stage-2-0-model-data-contract.md)
- [입력](stage-2-0-input-contract.md)
- [산출물·매니페스트](stage-2-0-artifact-contract.md)

### 추천 엔진

- [요청별 스냅샷](stage-3-0-snapshot-contract.md)
- [OVR 점수](stage-3-a-performance-contract.md)
- [배치](stage-3-a-placement-contract.md)
- [탐색·검증](stage-3-b-c-engine-contract.md)
- [합성 벤치마크](stage-3-e-benchmark-contract.md)
- [동점 예산 활용](budget-tiebreak-contract.md)
- [급여 상한(현재 315)](fixed-salary-310-contract.md)
- [카드 상세 조회 agent-card.v1](agent-card-contract.md)
- [GK 우선 다요소 목적](mf3-gk-priority-objective.md)
- [능력치 점수 목적(실험)](stat-score-objective.md)
- [골키퍼 급여 배분과 팀컬러 표시](gk-concession-team-color.md)
- [선수 조건과 자연스러운 문장 입력](player-conditions-contract.md)
- [사용 불가 판정·가성비·제외/고정/보유·팀컬러 반영](squad-options-contract.md)
- [해 없음 진단·동점 비교·예산 10% 확장](budget-options-contract.md)
- [다요소 설계(초안)](multi-factor-performance-design.md)
- [선호 평가](multi-factor-preference-evaluation.md)

### Agent·API·평가

- [정규화](stage-4-a-normalization-contract.md)
- [금액](stage-4-a-amount-contract.md)
- [필수 조건](stage-4-a-conditions-contract.md)
- [build 연결](stage-4-b-build-contract.md)
- [후보 ID 선택](candidate-selection-implementation-contract.md)
- [HTTP/SSE](agent-http-sse-contract.md)
- [web-agent.v2 방식 선택](web-agent-v2-contract.md)
- [로컬 MCP](stage-w5-mcp-contract.md)
- [25문장 지표](stage-w6-evaluation-contract.md)
- [25문장 사전 정답(고정)](stage-w6-evaluation-cases.md)
- [문서 Q&A·LangSmith](rag-langsmith-contract.md)

## 구현 기록

무엇을 어떻게 만들었고 검증했는지 남긴 문서다.

### 데이터·모델

- [환경 정비](stage-1-0-foundation.md)
- [후보 검색](stage-1-e-candidate-search.md)
- [수동 갱신](stage-1-f-manual-refresh.md)
- [갱신 계획](stage-1-f-refresh-planning.md)
- [포지션 API](stage-2-c-api.md)
- [재현성](stage-2-d-reproducibility.md)
- [실데이터 통합](real-data-mainline-integration.md)
- [수집 가속](real-data-collection-speedup.md)

### 추천 엔진

- [스냅샷](stage-3-0-snapshot-implementation.md)
- [점수](stage-3-a-performance-implementation.md)
- [배치](stage-3-a-placement-implementation.md)
- [탐색·검증](stage-3-b-c-engine-implementation.md)
- [강화 파생](reinforcement-derivation-implementation.md)
- [다요소 계산기](multi-factor-performance-implementation.md)
- [다요소 연결 영향](multi-factor-integration-impact.md)
- [파생 급여 연결 수정](derived-salary-link-fix.md)

### Agent·API·웹

- [금액](stage-4-a-amount-implementation.md)
- [조건 정규화](stage-4-a-conditions-implementation.md)
- [build 연결](stage-4-b-build-implementation.md)
- [주입 그래프](injected-agent-graph.md)
- [합성 자료 공급기](synthetic-agent-material.md)
- [합성 Agent API](synthetic-agent-api.md)
- [검증된 출력](validated-agent-presentation.md)
- [후보 선택](controlled-candidate-selection.md)
- [웹 DTO·SSE](agent-web-contract-implementation.md)
- [출력 계약 보완](model-output-contract-hardening.md)
- [MCP](stage-w5-mcp-implementation.md)
- [평가 실행기](stage-w6-evaluation-implementation.md)
- [문서 Q&A](rag-langsmith-implementation.md)
- [웹 CI](frontend-ci.md)

## 평가·검증 결과

1회 측정 결과다. 각 문서에 적힌 자료·조건 범위에서만 유효하다.

### 추천·모델

- [기준선 학습](stage-2-a-baseline.md)
- [모델 평가](stage-2-b-evaluation.md)
- [합성 벤치마크](stage-3-e-benchmark-results.md)
- [GK 우선 합성 측정](gk-priority-synthetic-benchmark.md)
- [선호 평가 파일럿](multi-factor-preference-pilot.md)
- [추출 비교](ollama-extraction-comparison.md)
- [후보 선택 비교 조건](candidate-ollama-comparison-contract.md)
- [후보 선택 비교 결과](ollama-candidate-selection-results.md)
- [25문장 실모델 평가](stage-w6-model-evaluation.md)
- [문서 Q&A 실제 검증](rag-langsmith-results.md)

### E2E·적재

- [합성 브라우저 E2E](agent-browser-e2e.md)
- [관측 DB 적재](observed-db-load-validation.md)
- [급여310 브라우저 E2E](observed-salary-browser-e2e.md)
- [급여310 Edge E2E](observed-salary-edge-e2e.md)
- [web-agent.v2 관측 E2E](web-agent-v2-observed-e2e.md)
- [브라우저 상태 진단](browser-state-diagnostics.md)

## 보완 작업 결과 (2026-12-28)

[보완 작업 설계도](improvement-blueprint.md)의 작업별 결과다. 작성 당시 기준이며 후속 상태는 [R](improvement/R.md)을 따른다.

- [A. Windows 호환](improvement/A.md)
- [B. 추천 속도(16초 목표 미달)](improvement/B.md)
- [C. 조건 추출·health v3](improvement/C.md)
- [C3. 자유 문장 LLM](improvement/C3.md)
- [D. 서버 로그](improvement/D.md)
- [E. 문서 구조](improvement/E.md)
- [F. 스쿼드 선호 평가 도구](improvement/F.md)
- [G. 레거시·의존성](improvement/G.md)
- [H. Docker 시연](improvement/H.md)
- [W. 웹 반영](improvement/W.md)
- [R. 마무리·통합 검증](improvement/R.md)

## 지난 기록

당시 상태를 보존한 문서다. 현재 규칙이나 승인의 근거로 쓰지 않는다.

### 승인·계획

- [승인·결정 이력](approval-history.md)
- [과제 실행 계획](ai-mini-project-roadmap.md)
- [과제 결과 보고서](ai-mini-project-results.md)
- [발표 구성](presentation-5min.md)
- [데모 재현 안내](demo-reproduction-guide.md)
- [백엔드 재개 범위](backend-resume-plan.md)
- [후보 선택 초기 설계](candidate-selection-adapter-design.md)

### 초기 조사·수집

- [Stage 0 검증](stage-0-validation.md)
- [파서 파일럿](stage-1-b-parser-pilot.md)
- [카드 수집](stage-1-c-card-collection.md)
- [검색 가능성](stage-1-d-search-feasibility.md)
- [시장 조사](stage-1-d-market-inventory.md)
- [멤버 목록 진단](stage-1-d-membership-inspection.md)
- [재진단](stage-1-d-reinspection.md)
- [목록 파서](stage-1-d-player-list-parser.md)
- [상세·강화 보강](stage-1-d-enrichment.md)

## 그 밖의 파일

- [`examples/`](examples/): 다요소 정책·평가 예제 JSON
- [`knowledge/`](knowledge/): 문서 Q&A corpus(해시 고정)
- [`knowledge-trace-preview.json`](knowledge-trace-preview.json): 추적 payload 미리보기
