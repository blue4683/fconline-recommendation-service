"""순수 요청 검사와 요청별 SSE 직렬화. 서버/모델/DB 접속은 없다."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, field_validator, model_validator

from FRS.agent.candidates import canonical
from FRS.agent.json_contract import strict_json
from FRS.api.agent_contract import (
    WEB_CONTRACT,
    WEB_CONTRACT_V2,
    DataMode,
    Objective,
    WebAdjustments,
    WireModel,
)
from FRS.api.agent_projection import WebOutcome, error_outcome, projection_spec
from FRS.core.squad_recommend.snapshot import BUDGET_STRETCH

MAX_BODY_BYTES = 65536
REQUEST_DEADLINE_SECONDS = 150
ALLOWED_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
RequestId = Annotated[
    str, Field(strict=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]
COLLECT = "collect"
PROGRESS = {
    "agent": "조건 확인과 스쿼드 구성을 시작합니다.",
    "render": "결과와 응답 기한을 확인합니다.",
    COLLECT: "가격 확인 중 {done}/{expected}",
}
# 같은 수집 단계에서 뽑힌 선수의 상세를 받을 때의 문구
DETAIL_PROGRESS = "선수 정보 확인 중 {done}/{expected}"


class StreamRequest(WireModel):
    contract_version: Literal["web-agent.v1"]
    request_id: RequestId
    message: Annotated[str, Field(min_length=1, max_length=4000)]

    @field_validator("message")
    @classmethod
    def original(cls, value):
        if not value.strip():
            raise ValueError("조건 원문이 필요합니다.")
        value.encode("utf-8")
        return value


class StreamRequestV2(StreamRequest):
    """v2는 웹이 고른 추천 방식을 필수로 받는다. v1 요청 모델은 바꾸지 않는다."""

    contract_version: Literal["web-agent.v2"]
    objective: Objective
    adjustments: WebAdjustments | None = None
    # 화면의 예산 확장 버튼만 싣는다. 10 외의 값(null 포함)은 받지 않는다.
    budget_stretch: (
        Annotated[int, Field(ge=BUDGET_STRETCH, le=BUDGET_STRETCH)] | None
    ) = None

    @field_validator("budget_stretch", mode="before")
    @classmethod
    def given(cls, value):
        if value is None:
            raise ValueError("예산 확장 값이 필요합니다.")
        return value

    @model_validator(mode="after")
    def stretch_objective(self):
        if self.budget_stretch is not None and self.objective != "ovr":
            raise ValueError("예산 확장은 OVR 방식에서만 지원합니다.")
        return self


class RequestError(ValueError):
    def __init__(self, code, status_code=422):
        self.code, self.status_code = code, status_code
        super().__init__("요청 형식과 길이를 확인해 주세요.")


def parse_request(raw):
    if type(raw) is not bytes:
        raise RequestError("invalid_request")
    if len(raw) > MAX_BODY_BYTES:
        raise RequestError("body_too_large", 413)
    try:
        data = strict_json(raw.decode("utf-8"))
        model = (
            StreamRequestV2
            if isinstance(data, dict)
            and data.get("contract_version") == WEB_CONTRACT_V2
            else StreamRequest
        )
        return model.model_validate(data)
    except (ValueError, TypeError, RecursionError) as exc:
        raise RequestError("invalid_request") from exc


def event_spec():
    spec = dict(
        version=1,
        web_contract=WEB_CONTRACT,
        request=StreamRequest.model_json_schema(),
        body_bytes=MAX_BODY_BYTES,
        response_deadline_seconds=REQUEST_DEADLINE_SECONDS,
        origins=list(ALLOWED_ORIGINS),
        credentials=False,
        projection_version=projection_spec()["projection_version"],
        progress=dict(PROGRESS),
        detail_progress=DETAIL_PROGRESS,
        sequence="started_0_then_progress_then_single_final_or_error",
        retry=False,
        request_id="correlation_only_no_deduplication_or_result_cache",
    )
    return {**spec, "event_version": hashlib.sha256(canonical(spec)).hexdigest()}


class EventSequence:
    def __init__(self, request_id, data_mode="synthetic", contract=WEB_CONTRACT):
        self.request_id = TypeAdapter(RequestId).validate_python(request_id)
        self.data_mode = TypeAdapter(DataMode).validate_python(data_mode)
        if contract not in (WEB_CONTRACT, WEB_CONTRACT_V2):
            raise ValueError("지원하는 웹 계약 버전이 필요합니다.")
        self.contract = contract
        self._seq, self._started, self._terminal = 0, False, False

    def _encode(self, kind, payload):
        if self._terminal or (kind != "started" and not self._started):
            raise ValueError("SSE 실행 순서가 일치하지 않습니다.")
        encoded = canonical(
            dict(
                contract_version=self.contract,
                request_id=self.request_id,
                seq=self._seq,
                type=kind,
                payload=payload,
            )
        )
        self._seq += 1
        return b"event: " + kind.encode("ascii") + b"\ndata: " + encoded + b"\n\n"

    def started(self):
        if self._started:
            raise ValueError("중복 시작 이벤트입니다.")
        output = self._encode("started", dict(data_mode=self.data_mode))
        self._started = True
        return output

    def progress(self, stage, done=None, expected=None, *, detail=False):
        if stage not in PROGRESS:
            raise ValueError("등록된 실제 단계가 필요합니다.")
        message = DETAIL_PROGRESS if detail else PROGRESS[stage]
        if stage == COLLECT:
            if type(done) is not int or type(expected) is not int:
                raise ValueError("수집 진행에는 완료 수와 예상 수가 필요합니다.")
            message = message.format(done=done, expected=expected)
        elif done is not None or expected is not None:
            raise ValueError("진행 수는 수집 단계에만 있습니다.")
        return self._encode("progress", dict(stage=stage, message=message))

    def terminal(self, outcome, *, clock):
        if self._terminal or not self._started:
            raise ValueError("SSE 종료 순서가 일치하지 않습니다.")
        if type(outcome) is not WebOutcome or (
            outcome.kind == "final" and outcome.contract != self.contract
        ):
            outcome = error_outcome()
        try:
            payload = json.loads(outcome.encode_payload(clock=clock))
        except (ValueError, TypeError, KeyError):
            outcome = error_outcome()
            payload = json.loads(outcome.encode_payload(clock=clock))
        output = self._encode(outcome.kind, payload)
        self._terminal = True
        return output
