"""명시 합성 배치 또는 명시 관측 실행과 시작 시 모델 검증 기록.

import 중 외부 I/O는 없다. 관측 공급기를 명시하며 최신 실행을 고르지 않는다.
"""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

import httpx2
from dotenv import load_dotenv
from pydantic import AwareDatetime, Field, model_validator
from pydantic_core import PydanticCustomError
from pymongo.errors import PyMongoError

from FRS.agent.json_contract import strict_json
from FRS.agent.live_material import LiveMaterial
from FRS.agent.material import (
    SyntheticLeagueSpec,
    SyntheticMaterial,
    generate_synthetic_material,
)
from FRS.agent.mongo_material import MongoObservedMaterial
from FRS.agent.ollama_selection import selector_spec
from FRS.agent.ollama_transport import LOCAL_ORIGIN
from FRS.agent.presentation import stat_score_policy
from FRS.agent.quote_extraction import OllamaQuoteExtractor, quote_spec
from FRS.agent.real_material import RUN_ID_PATTERN, ObservedMaterial
from FRS.agent.release import is_release_id
from FRS.agent.rule_selection import RuleIDSelector
from FRS.api.agent_contract import WireModel
from FRS.api.agent_live import LIVE_BATCH, READY_WINDOW, LiveRuntime
from FRS.api.agent_projection import SelectionProvenance
from FRS.core.candidate_search.search import BatchSelection
from FRS.core.freshness import load_season_policy
from FRS.core.request_normalization.conditions import GAME_SALARY_CAP
from FRS.core.squad_recommend.multi_factor_policy import ScoringPolicy
from FRS.core.squad_recommend.objective import (
    DEFAULT_SECONDS,
    GK_EXCHANGE,
    GK_PRIORITY,
    GK_TOLERANCE,
    OUTFIELD_TOLERANCE,
    OVR_VALUE,
    MultiFactorObjective,
    OvrValueObjective,
)
from FRS.core.squad_recommend.stat_score import STAT_SCORE, StatScoreObjective
from FRS.crawl.settings import CrawlSettings
from FRS.crawl.worker import Crawler
from FRS.schema.models import DataStatus
from FRS.schema.scope import ROOT
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES
from FRS.utils.db.live_store import LiveStoreError, live_client

HEALTH_SCHEMA = "agent-health.v2"
HEALTH_SCHEMA_V3 = "agent-health.v3"
DEFAULT_SELECTOR = "rule"
OBJECTIVES_SCHEMA = "agent-objectives.v1"
OBJECTIVE_REASONS = (
    "not_configured",
    "policy_mismatch",
    "synthetic_material",
    "agent_unavailable",
    "missing_abilities",
)


@dataclass(frozen=True)
class ObjectiveSettings:
    """다요소 방식의 명시 정책 파일과 기대 해시. 둘 다 없으면 이 방식을 끈다."""

    policy_path: str | None = None
    policy_version: str | None = None

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env", override=False)
        return cls(
            os.environ.get("AGENT_SCORING_POLICY_PATH", "") or None,
            os.environ.get("AGENT_SCORING_POLICY_VERSION", "") or None,
        )


def load_objective(settings, data_mode):
    """정책 자동 선택 없이 명시 파일만 읽는다. (목적, 사용 불가 사유)를 반환한다."""
    if type(settings) is not ObjectiveSettings:
        raise ValueError("명시한 다요소 방식 설정이 필요합니다.")
    if data_mode != "observed":
        # 합성 자료는 양발 정보를 만들지 않아 다요소 점수를 계산할 수 없다.
        return None, "synthetic_material"
    if settings.policy_path is None or settings.policy_version is None:
        return None, "not_configured"
    path = Path(settings.policy_path)
    try:
        policy = ScoringPolicy.model_validate(
            strict_json(
                (path if path.is_absolute() else ROOT / path).read_text(
                    encoding="utf-8"
                )
            )
        )
        return (
            MultiFactorObjective(
                policy=policy, expected_policy_version=settings.policy_version
            ),
            None,
        )
    except (OSError, ValueError, TypeError, RecursionError):
        return None, "policy_mismatch"


def missing_abilities(policy, cards):
    """정책이 읽는 능력치 중 자료의 어느 카드에도 없는 것."""
    stored = set().union(*(card.stats.keys() for card in cards))
    return tuple(name for name in policy.required_stats() if name not in stored)


def stat_score_objective(data_mode, body_trait=False):
    """정책 파일 없이 고정 사양을 쓴다. (목적, 사용 불가 사유)를 반환한다."""
    if data_mode != "observed":
        # 합성 자료는 양발 정보를 만들지 않아 약발 보정을 계산할 수 없다.
        return None, "synthetic_material"
    return StatScoreObjective(body_trait=body_trait), None


def objectives_listing(objective, reason, data_mode=None, body_trait=False):
    multi_factor = dict(
        id=GK_PRIORITY,
        available=objective is not None,
        reason=reason,
        policy=None,
        parameters=dict(
            gk_exchange=GK_EXCHANGE,
            outfield_tolerance=OUTFIELD_TOLERANCE,
            gk_tolerance=GK_TOLERANCE,
            search_seconds=DEFAULT_SECONDS,
        ),
    )
    if objective is not None:
        multi_factor["policy"] = dict(
            policy_id=objective.policy.policy_id,
            version=objective.policy.version,
            status=objective.policy.status,
        )
    ovr_reason = "agent_unavailable" if reason == "agent_unavailable" else None
    stat, stat_reason = (
        (None, ovr_reason)
        if ovr_reason is not None
        else stat_score_objective(data_mode, body_trait)
    )
    return dict(
        schema_version=OBJECTIVES_SCHEMA,
        default="ovr",
        objectives=[
            dict(
                id="ovr",
                available=ovr_reason is None,
                reason=ovr_reason,
                policy=None,
                parameters=None,
            ),
            multi_factor,
            dict(
                id=STAT_SCORE,
                available=stat is not None,
                reason=stat_reason,
                policy=None if stat is None else stat_score_policy(body_trait),
                parameters=None,
            ),
            # OVR만 쓰므로 자료 모드와 무관하게 서버 준비 실패일 때만 막는다.
            dict(
                id=OVR_VALUE,
                available=ovr_reason is None,
                reason=ovr_reason,
                policy=None,
                parameters=None,
            ),
        ],
    )


_NOT_MATERIAL = {
    "data_mode",
    "material_source",
    "model",
    "model_digest",
    "selector",
}


class AgentSettings(WireModel):
    data_mode: Literal["synthetic", "observed"] = "synthetic"
    material_source: Literal["file", "mongodb", "live"] = "file"
    run_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,47}$")]
    observed_at: AwareDatetime | None
    model: Literal["qwen3:8b"]
    model_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    selector: Literal["rule", "ollama"] = DEFAULT_SELECTOR
    seed: Literal[123]
    members_per_family: Literal[3]

    @model_validator(mode="after")
    def mode_inputs(self):
        if self.selector == "ollama" and self.model_digest is None:
            # 시작 로그가 빠진 변수를 가리킬 수 있게 오류 종류를 구분한다.
            raise PydanticCustomError(
                "model_digest_required", "모델 선택기는 모델 digest를 명시해야 합니다."
            )
        if self.data_mode == "synthetic":
            if self.material_source != "file":
                raise ValueError("합성 모드에서는 관측 DB 공급기를 사용할 수 없습니다.")
            if self.observed_at is None:
                raise ValueError("합성 자료의 관측 시각을 명시해야 합니다.")
        elif self.material_source == "live":
            # 요청마다 frs_live의 현재 값을 읽으므로 실행 ID를 고르지 않는다.
            if self.observed_at is not None or self.run_id != LIVE_BATCH:
                raise ValueError("live 공급기는 실행 ID와 관측 시각을 받지 않습니다.")
        elif self.observed_at is not None or not (
            re.fullmatch(RUN_ID_PATTERN, self.run_id) or is_release_id(self.run_id)
        ):
            # 관측 시각은 자료에서 읽는다. 설정값으로 바꾸지 않는다.
            raise ValueError("관측 자료는 실데이터 실행 ID나 묶음 ID만 명시합니다.")
        return self

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env", override=False)
        mode = os.environ.get("AGENT_DATA_MODE", "") or "synthetic"
        observed_at = os.environ.get("AGENT_OBSERVED_AT", "")
        source = os.environ.get("AGENT_MATERIAL_SOURCE", "") or "file"
        return cls.model_validate(
            dict(
                data_mode=mode,
                material_source=source,
                run_id=os.environ.get("AGENT_RUN_ID", "")
                or (LIVE_BATCH if source == "live" else ""),
                observed_at=None
                if mode == "observed" and not observed_at
                else datetime.fromisoformat(observed_at),
                model="qwen3:8b",
                model_digest=os.environ.get("AGENT_MODEL_DIGEST", "") or None,
                selector=os.environ.get("AGENT_SELECTOR", "") or DEFAULT_SELECTOR,
                seed=123,
                members_per_family=3,
            )
        )


@dataclass(frozen=True)
class ModelVerification:
    model: str
    digest: str
    checked_at: datetime
    ollama_version: str


def utc_now():
    return datetime.now(timezone.utc)


def verify_model(settings, *, clock=utc_now, transport=None):
    """시작 시 읽기 전용 최대2요청. 재시도/다운로드/추론은 하지 않는다."""
    with httpx2.Client(
        base_url=LOCAL_ORIGIN,
        timeout=10,
        trust_env=False,
        follow_redirects=False,
        transport=transport,
    ) as client:

        def read(path):
            with client.stream("GET", path) as response:
                if response.status_code != 200:
                    raise ValueError("모델 상태 확인 실패")
                raw = bytearray()
                for chunk in response.iter_bytes():
                    if len(raw) + len(chunk) > 131072:
                        raise ValueError("모델 상태 응답 상한 초과")
                    raw.extend(chunk)
                return strict_json(raw.decode("utf-8"))

        version = read("/api/version")
        if (
            not isinstance(version, dict)
            or not isinstance(version.get("version"), str)
            or not version["version"]
        ):
            raise ValueError("모델 실행 환경 미확인")
        tags = read("/api/tags")
        matching = [m for m in tags["models"] if m["name"] == settings.model]
        if len(matching) != 1 or matching[0].get("digest") != settings.model_digest:
            raise ValueError("모델 digest 불일치")
    return ModelVerification(
        settings.model, settings.model_digest, clock(), version["version"]
    )


@dataclass(frozen=True)
class AgentService:
    settings: AgentSettings
    material: object
    selector: object
    verification: ModelVerification | None
    fixed_salary_cap: int = field(default=GAME_SALARY_CAP, init=False)

    _metadata: bytes = field(init=False, repr=False)
    objective: MultiFactorObjective | None = None
    objective_reason: str | None = "not_configured"
    # 규칙이 읽지 못한 문장만 받는다. None이면 모델 경로가 없다.
    quote_extractor: object | None = None
    # missing_abilities일 때 시작 로그에 남기는 능력치 이름이다.
    missing_abilities: tuple[str, ...] = ()

    def __post_init__(self):
        if self.objective is None:
            if self.objective_reason not in OBJECTIVE_REASONS:
                raise ValueError("다요소 방식의 사용 불가 사유가 필요합니다.")
        elif (
            type(self.objective) is not MultiFactorObjective
            or self.objective_reason is not None
            or self.settings.data_mode != "observed"
        ):
            raise ValueError("다요소 방식은 관측 모드의 명시 정책에서만 씁니다.")
        if type(self.settings) is not AgentSettings:
            raise ValueError("검증 가능한 자료 모드별 서비스 설정이 필요합니다.")
        expected_type = (
            SyntheticMaterial
            if self.settings.data_mode == "synthetic"
            else {
                "file": ObservedMaterial,
                "mongodb": MongoObservedMaterial,
                "live": LiveRuntime,
            }[self.settings.material_source]
        )
        if type(self.material) is not expected_type:
            raise ValueError("검증 가능한 자료 모드별 서비스 설정이 필요합니다.")
        if not callable(getattr(self.selector, "select", None)):
            raise ValueError("명시한 조건 추출기가 필요합니다.")
        if self.quote_extractor is not None and not callable(
            getattr(self.quote_extractor, "extract_quotes", None)
        ):
            raise ValueError("명시한 인용 추출기가 필요합니다.")
        if self.settings.selector == "rule" and (
            type(self.selector) is not RuleIDSelector
            or self.verification is not None
            or self.quote_extractor is not None
        ):
            raise ValueError("규칙 선택기는 모델과 검증 기록을 쓰지 않습니다.")
        if self.settings.data_mode == "synthetic":
            data = self.material.to_dict()
            expected = SyntheticLeagueSpec(
                **self.settings.model_dump(exclude=_NOT_MATERIAL)
            )
            if data["data_mode"] != "synthetic" or data[
                "inputs"
            ] != expected.model_dump(mode="json"):
                raise ValueError("시작 설정과 합성 배치가 일치하지 않습니다.")
            batches = data["batches"]
            observed_at = self.settings.observed_at
            deadline = min(
                datetime.fromisoformat(r["valid_until"])
                for rows in data["records"].values()
                for r in rows
            )
        elif self.live:
            batches = self.material.batches.model_dump()
            observed_at, deadline = self.material.started_at, None
        else:
            if self.material.run_id != self.settings.run_id:
                raise ValueError("시작 설정과 관측 실행이 일치하지 않습니다.")
            batches = self.material.batches.model_dump()
            # unknown 등 비정상 관측은 후보 검색이 제외하므로 기한 계산에서도 뺀다.
            rows = [
                row
                for group in self.material.load(self.material.batches).values()
                for row in group
                if row.status == DataStatus.OK
            ]
            if not rows or any(row.valid_until is None for row in rows):
                raise ValueError("기한이 있는 정상 관측 자료가 필요합니다.")
            # 모든 관측이 끝난 시각부터 가장 이른 기한 전까지만 준비 상태다.
            observed_at = max(row.observed_at for row in rows)
            deadline = min(row.valid_until for row in rows)
        metadata = dict(
            id=self.material.material_id,
            batches=batches,
            observed_at=observed_at.isoformat(),
            valid_until=None if deadline is None else deadline.isoformat(),
        )
        object.__setattr__(self, "_metadata", json.dumps(metadata).encode())

    @property
    def data_mode(self):
        return self.settings.data_mode

    @property
    def live(self):
        return self.settings.material_source == "live"

    @property
    def material_id(self):
        return json.loads(self._metadata)["id"]

    @property
    def batches(self):
        return BatchSelection.model_validate(json.loads(self._metadata)["batches"])

    @property
    def provenance(self):
        """모델을 쓰지 않으면 None이며 응답의 model·selector는 unused로 남는다."""
        if self.settings.selector == "rule":
            return None
        if self.verification is None:
            raise ValueError("모델 검증 기록이 없습니다.")
        return SelectionProvenance(
            self.verification.model,
            self.verification.digest,
            selector_spec()["selector_version"]
            if self.quote_extractor is None
            else quote_spec()["quote_version"],
        )

    def objectives(self):
        return objectives_listing(
            self.objective, self.objective_reason, self.data_mode, self.live
        )

    def objective_for(self, name):
        """요청한 방식의 (목적, 사용 불가 사유). OVR은 둘 다 None이다."""
        if name == OVR_VALUE:
            return OvrValueObjective(), None
        if name == GK_PRIORITY:
            return self.objective, self.objective_reason
        if name == STAT_SCORE:
            # 상세를 저장하는 live 자료에서만 신체·특성 점수를 쓴다.
            return stat_score_objective(self.data_mode, self.live)
        return None, None

    def health(self, now, *, schema=HEALTH_SCHEMA_V3):
        """기본은 v3다. v2는 모델 선택기에서 명시할 때만 만든다."""
        rule = self.settings.selector == "rule"
        if schema not in (HEALTH_SCHEMA, HEALTH_SCHEMA_V3) or (
            rule and schema != HEALTH_SCHEMA_V3
        ):
            # v2는 모델 없는 상태를 표현할 수 없다.
            raise ValueError("선택기에 맞는 상태 계약이 필요합니다.")
        metadata = json.loads(self._metadata)
        if self.live:
            # 자료의 기한은 요청마다 본다. 여기서는 요청을 받는 창만 알린다.
            metadata["valid_until"] = (now + READY_WINDOW).isoformat()
        deadline = datetime.fromisoformat(metadata["valid_until"])
        reason = None
        if now < datetime.fromisoformat(metadata["observed_at"]) or now >= deadline:
            reason = "data_expired"
        model = None
        if not rule:
            verification = self.verification
            if type(verification) is not ModelVerification:
                verification = None
                reason = reason or "model_unverified"
            elif (
                verification.model != self.settings.model
                or verification.digest != self.settings.model_digest
                or verification.checked_at.tzinfo is None
                or verification.checked_at > now
                or not verification.ollama_version
            ):
                reason = reason or "model_unverified"
            model = dict(
                name=self.settings.model,
                digest=self.settings.model_digest,
                verification="startup_snapshot",
                checked_at=None
                if verification is None
                else verification.checked_at.isoformat(),
                ollama_version=None
                if verification is None
                else verification.ollama_version,
            )
        state = dict(
            schema_version=schema,
            status="ready" if reason is None else "unavailable",
            reason=reason,
            data_mode=self.data_mode,
            model=model,
            material=metadata,
        )
        if schema == HEALTH_SCHEMA_V3:
            state["selector"] = self.settings.selector
        return state


def open_live(clock):
    """frs_live에 접속하고 수집기를 만든다. 수집기는 앱이 시작할 때 켠다."""
    try:
        client = live_client()
        try:
            client.ping()
            crawler = Crawler(client.db, settings=CrawlSettings.from_env(), clock=clock)
            source = LiveMaterial(client.db)
            return LiveRuntime(source, crawler, clock=clock, client=client)
        except BaseException:
            client.close()
            raise
    except (PyMongoError, LiveStoreError) as error:
        # 서버는 켜지고 준비되지 않음으로 남는다.
        raise OSError("frs_live를 열지 못했습니다.") from error


def build_service(
    settings,
    *,
    clock=utc_now,
    verifier=verify_model,
    processed_root=None,
    mongo_client_factory=None,
    objective_settings=None,
    live_factory=None,
):
    if type(settings) is not AgentSettings:
        raise ValueError("명시한 Agent 시작 설정이 필요합니다.")
    settings = AgentSettings.model_validate(settings.model_dump())
    if settings.data_mode == "synthetic":
        material = generate_synthetic_material(
            SyntheticLeagueSpec(**settings.model_dump(exclude=_NOT_MATERIAL))
        )
    elif settings.material_source == "live":
        material = (live_factory or open_live)(clock)
    else:
        root = processed_root or ROOT / "data" / "processed"
        if settings.material_source == "mongodb":
            options = (
                {}
                if mongo_client_factory is None
                else {"client_factory": mongo_client_factory}
            )
            material = MongoObservedMaterial(
                root,
                settings.run_id,
                season_policy=load_season_policy(),
                **options,
            )
        else:
            material = ObservedMaterial(
                root, settings.run_id, season_policy=load_season_policy()
            )
    objective, reason = load_objective(
        ObjectiveSettings.from_env()
        if objective_settings is None
        else objective_settings,
        settings.data_mode,
    )
    missing = ()
    if objective is not None:
        # 없는 능력치를 OVR이나 기본값으로 대신하지 않고 방식을 끈다.
        if settings.material_source == "live":
            # 목록 검색이 항상 주는 능력치만 있다고 본다.
            missing = tuple(
                name
                for name in objective.policy.required_stats()
                if name not in LIST_STAT_NAMES
            )
        else:
            missing = missing_abilities(
                objective.policy, material.load(material.batches)["cards"]
            )
        if missing:
            objective, reason = None, "missing_abilities"
    rule = settings.selector == "rule"
    # 정형 문장은 ollama 설정에서도 규칙이 처리한다. 모델은 인용 추출에만 쓴다.
    extractor = None if rule else OllamaQuoteExtractor(settings.model)
    service = AgentService(
        settings,
        material,
        RuleIDSelector(),
        None,
        objective=objective,
        objective_reason=reason,
        quote_extractor=extractor,
        missing_abilities=missing,
    )
    # 규칙 선택기는 시작할 때 모델 상태를 묻지 않는다.
    if rule or service.health(clock())["reason"] == "data_expired":
        return service
    try:
        verified = verifier(settings, clock=clock)
    except (
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        RecursionError,
        httpx2.HTTPError,
    ):
        verified = None
    return AgentService(
        settings,
        material,
        service.selector,
        verified,
        objective=objective,
        objective_reason=reason,
        quote_extractor=extractor,
        missing_abilities=missing,
    )
