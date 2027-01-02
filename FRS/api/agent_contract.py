"""웹 v1 응답 경계. 도메인 정수/검증기를 바꾸지 않고 엄격히 검사한다.

v1은 합성/관측 자료 모드를 구분한다. 통합된 프론트엔드와 같은 계약을 사용한다.
"""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from FRS.core.request_normalization import SupportedConditions
from FRS.core.request_normalization.conditions import GAME_REQUIRED_FIELDS
from FRS.core.squad_recommend.adjustments import (
    EXCLUDE_LIMIT,
    OWNED_LIMIT,
    PIN_LIMIT,
    Adjustments,
    ExcludeItem,
    OwnedItem,
    PinItem,
)
from FRS.core.squad_recommend.player_conditions import GROUP_SLOTS
from FRS.core.squad_recommend.snapshot import (
    BUDGET_STRETCH,
    over_budget,
    stretched_cap,
)
from FRS.core.squad_recommend.stat_score import stat_score_limits
from FRS.schema.models import Position
from FRS.schema.scope import FORMATION_SLOTS, SERVICE_CLUBS

WEB_CONTRACT = "web-agent.v1"
DataMode = Literal["synthetic", "observed"]
Text = Annotated[str, Field(min_length=1)]
BP = Annotated[str, Field(max_length=34, pattern=r"^(0|[1-9][0-9]*)$")]
Salary = Annotated[str, Field(max_length=19, pattern=r"^(0|[1-9][0-9]*)$")]
Identifier = Annotated[str, Field(max_length=30, pattern=r"^(0|[1-9][0-9]*)$")]
Grade = Annotated[int, Field(ge=5, le=11)]
Score = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Status = Literal[
    "needs_clarification",
    "optimal",
    "feasible",
    "infeasible",
    "unknown",
    "data_expired",
    "internal_error",
    "llm_unavailable",
]


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class WebConditions(WireModel):
    price_cap: BP
    salary_cap: Salary
    team_color: Text
    formation: Text
    allowed_reinforcements: list[Grade]

    @model_validator(mode="after")
    def supported(self):
        if (
            int(self.salary_cap) > 2**63 - 1
            or self.team_color not in SERVICE_CLUBS
            or self.formation not in FORMATION_SLOTS
            or not self.allowed_reinforcements
            or self.allowed_reinforcements != sorted(set(self.allowed_reinforcements))
        ):
            raise ValueError("지원하는 정확한 조건이 필요합니다.")
        return self


class WebPlayerRule(WireModel):
    group: Literal["attackers", "attackers_and_second_line"]
    attribute: Literal["weak_foot"]
    min: Annotated[int, Field(ge=1, le=5)]


class WebFocus(WireModel):
    group: Literal["attackers", "attackers_and_second_line"]


class WebExcludeItem(WireModel):
    scope: Literal["person", "card"]
    id: Identifier


class WebOwnedItem(WireModel):
    spid: Identifier
    reinforce_level: Grade


class WebPinItem(WebOwnedItem):
    slot: Text


class WebAdjustments(WireModel):
    """요청과 응답이 함께 쓰는 지정. 빈 목록은 싣지 않는다."""

    exclude: Annotated[list[WebExcludeItem], Field(max_length=EXCLUDE_LIMIT)] = []
    pin: Annotated[list[WebPinItem], Field(max_length=PIN_LIMIT)] = []
    owned: Annotated[list[WebOwnedItem], Field(max_length=OWNED_LIMIT)] = []

    @model_validator(mode="after")
    def distinct(self):
        self.to_core()
        return self

    @model_serializer(mode="wrap")
    def omit_empty(self, handler):
        return {key: value for key, value in handler(self).items() if value}

    def to_core(self):
        """식별자를 정수로 바꾼다. 지정이 하나도 없으면 None이다."""
        found = Adjustments(
            exclude=tuple(
                ExcludeItem(scope=item.scope, id=int(item.id)) for item in self.exclude
            ),
            pin=tuple(
                PinItem(
                    slot=item.slot,
                    spid=int(item.spid),
                    reinforce_level=item.reinforce_level,
                )
                for item in self.pin
            ),
            owned=tuple(
                OwnedItem(spid=int(item.spid), reinforce_level=item.reinforce_level)
                for item in self.owned
            ),
        )
        return None if found.empty else found


class WebConditionsV2(WebConditions):
    player_rules: Annotated[list[WebPlayerRule], Field(min_length=1, max_length=1)] | (
        None
    ) = None
    focus: WebFocus | None = None
    adjustments: WebAdjustments | None = None
    # 확장 요청의 결과에만 있다. price_cap은 입력한 원래 예산이다.
    budget_stretch: (
        Annotated[int, Field(ge=BUDGET_STRETCH, le=BUDGET_STRETCH)] | None
    ) = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        return _without_absent(
            handler(self),
            ("player_rules", "focus", "adjustments", "budget_stretch"),
        )


class WebIssue(WireModel):
    field: Text
    kind: Literal["missing", "invalid", "unsupported", "ambiguous"]
    code: Text
    message: Text
    occurrence: Annotated[int, Field(ge=0, le=2**53 - 1)] | None


class WebSupported(WireModel):
    required_fields: list[Text]
    clubs: list[Text]
    formations: list[Text]
    reinforcements: list[Grade]

    @model_validator(mode="after")
    def fixed_scope(self):
        if self.model_dump() not in (
            # 급여를 고정하지 않는 옛 계약은 기본값(3개 클럽)이다.
            SupportedConditions().model_dump(mode="json"),
            SupportedConditions(
                required_fields=GAME_REQUIRED_FIELDS, clubs=SERVICE_CLUBS
            ).model_dump(mode="json"),
        ):
            raise ValueError("고정 지원 목록이 일치하지 않습니다.")
        return self


class WebRow(WireModel):
    slot: Text
    spid: Identifier
    person_id: Identifier
    name: Text
    reinforce_level: Grade
    price: BP
    salary: Salary
    raw_ovr: Annotated[int, Field(ge=0, le=200)]
    performance: Score
    placement_type: Text

    @model_validator(mode="after")
    def precise(self):
        if int(self.salary) > 2**63 - 1 or self.performance != self.raw_ovr / 2:
            raise ValueError("급여/OVR 점수 계약이 일치하지 않습니다.")
        return self


class WebSquad(WireModel):
    rows: Annotated[list[WebRow], Field(min_length=11, max_length=11)]
    total_price: Annotated[str, Field(max_length=36, pattern=r"^(0|[1-9][0-9]*)$")]
    total_salary: Annotated[str, Field(max_length=21, pattern=r"^(0|[1-9][0-9]*)$")]
    total_ovr: Annotated[int, Field(ge=0, le=2200)]
    performance: Annotated[float, Field(ge=0, le=1100, allow_inf_nan=False)]

    @model_validator(mode="after")
    def sums(self):
        if (
            len({r.spid for r in self.rows}) != 11
            or len({r.person_id for r in self.rows}) != 11
            or sum(int(r.price) for r in self.rows) != int(self.total_price)
            or sum(int(r.salary) for r in self.rows) != int(self.total_salary)
            or sum(r.raw_ovr for r in self.rows) != self.total_ovr
            or sum(r.performance for r in self.rows) != self.performance
        ):
            raise ValueError("선수 중복 또는 합계 불일치입니다.")
        return self


class WebSnapshot(WireModel):
    id: Text
    t0: str
    valid_until: str | None

    @field_validator("t0", "valid_until")
    @classmethod
    def aware_iso(cls, value):
        if value is None:
            return value
        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})", value
        ):
            raise ValueError("시간대 있는 ISO 시각이 필요합니다.")
        datetime.fromisoformat(value)
        return value


class WebFinal(WireModel):
    status: Status
    conditions: WebConditions | None
    issues: list[WebIssue]
    supported: WebSupported
    squad: WebSquad | None
    snapshot: WebSnapshot | None
    versions: dict[Text, Text]
    answer: Text
    narration_source: Literal["template"]
    data_mode: DataMode

    @model_validator(mode="after")
    def consistent(self):
        if self.versions.get("web_contract") != WEB_CONTRACT:
            raise ValueError("웹 버전이 일치하지 않습니다.")
        if self.status in ("optimal", "feasible"):
            if (
                self.conditions is None
                or self.squad is None
                or self.snapshot is None
                or self.snapshot.valid_until is None
                or self.issues
            ):
                raise ValueError("성공 결과의 필수 근거가 없습니다.")
            rows, conditions = self.squad.rows, self.conditions
            if (
                [r.slot for r in rows] != list(FORMATION_SLOTS[conditions.formation])
                or any(
                    r.reinforce_level not in conditions.allowed_reinforcements
                    for r in rows
                )
                or int(self.squad.total_price) > int(conditions.price_cap)
                or int(self.squad.total_salary) > int(conditions.salary_cap)
            ):
                raise ValueError("자리/강화/상한이 일치하지 않습니다.")
        elif self.squad is not None:
            raise ValueError("비성공 결과에는 표가 없어야 합니다.")
        if self.status == "needs_clarification" and (
            self.conditions is not None or not self.issues
        ):
            raise ValueError("명확화에는 사유만 있어야 합니다.")
        return self


# web-agent.v2: 요청마다 고른 추천 방식과 다요소 점수를 더한다. v1 모델은 바꾸지 않는다.
WEB_CONTRACT_V2 = "web-agent.v2"
Objective = Literal["ovr", "gk_priority_multi_factor", "stat_score", "ovr_value"]
# 점수 정책으로 고르는 방식. 나머지는 OVR만 쓴다.
SCORED_OBJECTIVES = ("gk_priority_multi_factor", "stat_score")
# 방식별 (선수당, 11명 합) 점수 상한. 웹과 같은 값이며 넘으면 자르지 않고 거부한다.
SCORE_LIMITS = {
    "gk_priority_multi_factor": (10000, 110000),
    # 능력치 상한과 약발·신체·특성 가산점의 최댓값에서 계산한다.
    "stat_score": stat_score_limits(),
}
ScoreUnits = Annotated[int, Field(ge=0, le=SCORE_LIMITS["stat_score"][0])]
ScoreText = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)\.[0-9]{2}$")]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def _score_text(units):
    return f"{units // 100}.{units % 100:02d}"


def _without_absent(data, keys):
    """팀컬러가 없는 응답은 항목 자체를 싣지 않는다."""
    for key in keys:
        if data.get(key) is None:
            data.pop(key, None)
    return data


class WebClubColor(WireModel):
    name: Text
    tier: Annotated[int, Field(ge=1, le=4)]
    members: Annotated[int, Field(ge=11, le=11)]
    all_stats: Annotated[int, Field(ge=0, le=20)]
    stats: dict[Text, Annotated[int, Field(ge=0, le=20)]]


class WebEnhancement(WireModel):
    name: Text
    tier: Annotated[int, Field(ge=1, le=2)]
    min_level: Annotated[int, Field(ge=5, le=11)]
    members: Annotated[int, Field(ge=1, le=11)]
    all_stats: Annotated[int, Field(ge=0, le=20)]


class WebTeamColor(WireModel):
    rules_version: Hash
    club: WebClubColor
    enhancements: list[WebEnhancement]
    total_ovr: Annotated[int, Field(ge=0, le=2500)]


class WebRowV2(WebRow):
    score_units: ScoreUnits | None
    score: ScoreText | None
    team_color_bonus: Annotated[int, Field(ge=0, le=40)] | None = None
    team_color_ovr: Annotated[int, Field(ge=0, le=240)] | None = None
    # 약발 조건이 있는 응답만 싣는다. 관측이 없으면 null이므로 생략과 구분한다.
    weak_foot: Annotated[int, Field(ge=1, le=5)] | None = None
    owned: Literal[True] | None = None
    # 8강에서 고른 것으로 계산한 특성. 능력치 점수에 신체·특성을 쓴 결과만 싣는다.
    assumed_trait: Text | None = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        data = _without_absent(
            handler(self),
            ("team_color_bonus", "team_color_ovr", "owned", "assumed_trait"),
        )
        if "weak_foot" not in self.model_fields_set:
            data.pop("weak_foot", None)
        return data

    @model_validator(mode="after")
    def exact_score(self):
        if (self.score_units is None) != (self.score is None) or (
            self.score_units is not None and self.score != _score_text(self.score_units)
        ):
            raise ValueError("점수 표기가 정수 점수와 다릅니다.")
        return self


class WebOverBudget(WireModel):
    amount: BP
    # 0.1% 단위로 올림한 초과율.
    percent: Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)\.[0-9]$")]


class WebSquadV2(WebSquad):
    rows: Annotated[list[WebRowV2], Field(min_length=11, max_length=11)]
    outfield_ovr: Annotated[int, Field(ge=0, le=2000)]
    gk_ovr: Annotated[int, Field(ge=0, le=200)]
    total_score_units: (
        Annotated[int, Field(ge=0, le=SCORE_LIMITS["stat_score"][1])] | None
    )
    total_score: ScoreText | None
    team_color: WebTeamColor | None = None
    purchase_price: (
        Annotated[str, Field(max_length=36, pattern=r"^(0|[1-9][0-9]*)$")] | None
    ) = None
    # 확장 결과가 실제로 예산을 넘었을 때만 있다.
    over_budget: WebOverBudget | None = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        return _without_absent(
            handler(self), ("team_color", "purchase_price", "over_budget")
        )

    @model_validator(mode="after")
    def team_color_sums(self):
        color = self.team_color
        pairs = [(r.team_color_bonus, r.team_color_ovr) for r in self.rows]
        if color is None:
            if any(pair != (None, None) for pair in pairs):
                raise ValueError("팀컬러 없이 행 보너스가 있습니다.")
            return self
        if any(
            item.members != sum(r.reinforce_level >= item.min_level for r in self.rows)
            for item in color.enhancements
        ):
            raise ValueError("강화 팀컬러 인원이 일치하지 않습니다.")
        for row, (bonus, ovr) in zip(self.rows, pairs):
            best = max(
                (
                    e.all_stats
                    for e in color.enhancements
                    if row.reinforce_level >= e.min_level
                ),
                default=0,
            )
            if bonus != color.club.all_stats + best or ovr != row.raw_ovr + bonus:
                raise ValueError("선수 팀컬러 보너스가 일치하지 않습니다.")
        if color.total_ovr != sum(ovr for _, ovr in pairs):
            raise ValueError("팀컬러 OVR 합이 일치하지 않습니다.")
        return self

    @model_validator(mode="after")
    def score_sums(self):
        scored = [r.score_units for r in self.rows]
        keepers = [r.raw_ovr for r in self.rows if r.slot == "GK"]
        if (
            len(keepers) != 1
            or self.gk_ovr != keepers[0]
            or self.outfield_ovr + self.gk_ovr != self.total_ovr
        ):
            raise ValueError("필드/GK OVR 합이 일치하지 않습니다.")
        if self.total_score_units is None:
            if any(s is not None for s in scored) or self.total_score is not None:
                raise ValueError("OVR 방식에는 점수가 없어야 합니다.")
        elif (
            None in scored
            or sum(scored) != self.total_score_units
            or self.total_score != _score_text(self.total_score_units)
        ):
            raise ValueError("점수 합계가 일치하지 않습니다.")
        return self


class WebPolicy(WireModel):
    policy_id: Text
    version: Hash
    status: Literal["experimental"]


class WebStage(WireModel):
    name: Literal["outfield_ovr", "gk_ovr", "multi_factor"]
    status: Literal["optimal", "incomplete", "not_run"]
    value: Annotated[int, Field(ge=0, le=110000)] | None


class WebValue(WireModel):
    # 팀컬러를 적용한 합이면 11명 × 240까지다.
    max_ovr: Annotated[int, Field(ge=0, le=2640)]
    concession: Literal[3]


class WebObjective(WireModel):
    id: Objective
    policy: WebPolicy | None
    stages: list[WebStage]
    value: WebValue | None = None
    ovr_basis: Literal["team_color"] | None = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        return _without_absent(handler(self), ("value", "ovr_basis"))

    @model_validator(mode="after")
    def by_objective(self):
        scored = self.id in SCORED_OBJECTIVES
        if not scored and (self.policy is not None or self.stages):
            raise ValueError("OVR 방식에는 정책·단계가 없어야 합니다.")
        if scored and self.ovr_basis is not None:
            raise ValueError("팀컬러 기준은 OVR 방식에만 있습니다.")
        if self.id != "ovr_value" and self.value is not None:
            raise ValueError("가성비가 아닌 방식에 OVR 양보 요약이 있습니다.")
        if scored and self.policy is None:
            raise ValueError("점수 방식에는 정책 출처가 필요합니다.")
        if self.id == "stat_score" and self.stages:
            raise ValueError("능력치 점수 방식에는 단계가 없어야 합니다.")
        return self


class WebBudgetDiagnosis(WireModel):
    reason: Literal["budget"]
    # 증명한 최소 구매 비용. 참고가격 기준이며 반올림하지 않는다.
    min_price: BP


class WebPositionDiagnosis(WireModel):
    reason: Literal["position"]
    slots: Annotated[list[Text], Field(min_length=1, max_length=11)]


class WebCombinationDiagnosis(WireModel):
    reason: Literal["combination"]


WebDiagnosis = Annotated[
    WebBudgetDiagnosis | WebPositionDiagnosis | WebCombinationDiagnosis,
    Field(discriminator="reason"),
]


class WebTieSlot(WireModel):
    slot: Text
    base: ScoreText
    lowest_cost: ScoreText


def _units(text):
    return int(text.replace(".", ""))


class WebTieStatScores(WireModel):
    """두 스쿼드를 같은 실험 정책으로 계산한 능력치 점수."""

    policy: WebPolicy
    base: ScoreText
    lowest_cost: ScoreText
    slots: Annotated[list[WebTieSlot], Field(min_length=11, max_length=11)]

    @model_validator(mode="after")
    def sums(self):
        row_limit = SCORE_LIMITS["stat_score"][0]
        for name in ("base", "lowest_cost"):
            rows = [_units(getattr(row, name)) for row in self.slots]
            if max(rows) > row_limit or sum(rows) != _units(getattr(self, name)):
                raise ValueError("능력치 점수 합계가 일치하지 않습니다.")
        return self


class WebTie(WireModel):
    """같은 OVR 합의 최저 비용 비교. found가 아니면 스쿼드가 없다."""

    status: Literal["found", "same", "unchecked"]
    squad: WebSquadV2 | None = None
    stat_scores: WebTieStatScores | None = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        return _without_absent(handler(self), ("squad", "stat_scores"))

    @model_validator(mode="after")
    def by_status(self):
        found = self.status == "found"
        if (self.squad is not None) != found or (
            self.stat_scores is not None and not found
        ):
            raise ValueError("found에만 비교 스쿼드가 있습니다.")
        return self


class WebDataNotice(WireModel):
    """일부 카드를 뺀 추천의 안내. 하나 이상 있어야 한다."""

    # 가격을 확인하지 못해 뺀 카드 수
    unpriced_cards: Annotated[int, Field(strict=True, ge=1)] | None = None
    # 상세를 확인하지 못해 뺀 카드 수
    unchecked_cards: Annotated[int, Field(strict=True, ge=1)] | None = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        return _without_absent(handler(self), ("unpriced_cards", "unchecked_cards"))

    @model_validator(mode="after")
    def given(self):
        if self.unpriced_cards is None and self.unchecked_cards is None:
            raise ValueError("안내할 카드 수가 없습니다.")
        return self


class WebFinalV2(WebFinal):
    conditions: WebConditionsV2 | None
    squad: WebSquadV2 | None
    objective: WebObjective
    # 해 없음 결과에서 증명한 경우에만 싣는다.
    diagnosis: WebDiagnosis | None = None
    # OVR 방식 optimal 결과에는 항상 있고 다른 결과에는 없다.
    tie: WebTie | None = None
    # 가격을 확인하지 못한 카드를 빼고 추천했을 때만 싣는다.
    data_notice: WebDataNotice | None = None

    @model_serializer(mode="wrap")
    def omit_absent(self, handler):
        return _without_absent(handler(self), ("diagnosis", "tie", "data_notice"))

    @model_validator(mode="after")
    def consistent(self):
        if self.versions.get("web_contract") != WEB_CONTRACT_V2:
            raise ValueError("웹 버전이 일치하지 않습니다.")
        # v1 검사를 v2 버전 표시로 그대로 재사용한다.
        conditions = (
            None
            if self.conditions is None
            else self.conditions.model_dump(
                mode="json",
                exclude={"player_rules", "focus", "adjustments", "budget_stretch"},
            )
        )
        if (
            self.squad is not None
            and conditions is not None
            and (
                self.squad.purchase_price is not None
                or self.conditions.budget_stretch is not None
            )
        ):
            # 보유와 확장의 상한은 아래에서 지불액으로 본다. v1 검사에는 합계를 허용한다.
            conditions["price_cap"] = str(
                max(int(conditions["price_cap"]), int(self.squad.total_price))
            )
        WebFinal.model_validate(
            {
                **self.model_dump(
                    mode="json",
                    exclude={"objective", "diagnosis", "tie", "data_notice"},
                ),
                "conditions": conditions,
                "squad": None
                if self.squad is None
                else self.squad.model_dump(
                    mode="json",
                    exclude={
                        "outfield_ovr": True,
                        "gk_ovr": True,
                        "total_score_units": True,
                        "total_score": True,
                        "team_color": True,
                        "purchase_price": True,
                        "over_budget": True,
                        "rows": {
                            "__all__": {
                                "score_units",
                                "score",
                                "team_color_bonus",
                                "team_color_ovr",
                                "weak_foot",
                                "owned",
                                "assumed_trait",
                            }
                        },
                    },
                ),
                "versions": {**self.versions, "web_contract": WEB_CONTRACT},
            }
        )
        if (
            self.squad is not None
            and self.squad.team_color is not None
            and self.squad.team_color.club.name != self.conditions.team_color
        ):
            raise ValueError("팀컬러 클럽이 요청과 다릅니다.")
        self._player_conditions()
        self._adjusted()
        self._stretched()
        self._diagnosed()
        self._tied()
        success = self.status in ("optimal", "feasible")
        scored = self.objective.id in SCORED_OBJECTIVES
        value = self.objective.value
        basis = self.objective.ovr_basis
        if basis and self.squad is not None and self.squad.team_color is None:
            raise ValueError("팀컬러 기준 결과에 팀컬러 합계가 없습니다.")
        if self.objective.id == "ovr_value" and (value is not None) != success:
            raise ValueError("가성비 성공 결과에만 OVR 양보 요약이 있어야 합니다.")
        if value is not None and self.squad is not None:
            reached = self.squad.team_color.total_ovr if basis else self.squad.total_ovr
            if not value.max_ovr - value.concession <= reached <= value.max_ovr:
                raise ValueError("OVR 합이 양보 폭을 벗어났습니다.")
        multi_factor = self.objective.id == "gk_priority_multi_factor"
        if self.squad is not None and scored != (
            self.squad.total_score_units is not None
        ):
            raise ValueError("방식과 점수 유무가 일치하지 않습니다.")
        if self.squad is not None and scored:
            row_limit, total_limit = SCORE_LIMITS[self.objective.id]
            if (
                any(row.score_units > row_limit for row in self.squad.rows)
                or self.squad.total_score_units > total_limit
            ):
                raise ValueError("방식의 점수 상한을 넘었습니다.")
        if self.objective.stages and not (success and multi_factor):
            raise ValueError("단계 요약은 다요소 성공 결과에만 있습니다.")
        if (
            success
            and multi_factor
            and [s.name for s in self.objective.stages]
            != [
                "outfield_ovr",
                "gk_ovr",
                "multi_factor",
            ]
        ):
            # 웹 파서와 같게 세 단계를 엔진 순서대로 한 번씩만 받는다.
            raise ValueError("다요소 성공 결과에는 세 단계 요약이 순서대로 필요합니다.")
        return self

    def _spend_limit(self):
        """지불할 수 있는 상한. 확장 요청만 입력한 예산보다 크다."""
        price_cap = int(self.conditions.price_cap)
        stretch = self.conditions.budget_stretch
        return price_cap if stretch is None else stretched_cap(price_cap, stretch)

    def _stretched(self):
        stretch = None if self.conditions is None else self.conditions.budget_stretch
        if stretch is not None and self.objective.id != "ovr":
            raise ValueError("예산 확장은 OVR 방식에만 있습니다.")
        if self.squad is None:
            return
        shown = self.squad.over_budget
        if stretch is None:
            if shown is not None:
                raise ValueError("확장이 아닌 결과에 초과 표시가 있습니다.")
            return
        paid = int(
            self.squad.total_price
            if self.squad.purchase_price is None
            else self.squad.purchase_price
        )
        if paid > self._spend_limit():
            raise ValueError("확장한 예산 상한을 넘었습니다.")
        expected = over_budget(paid, int(self.conditions.price_cap))
        if (None if shown is None else shown.model_dump()) != expected:
            raise ValueError("초과액이 지불액과 다릅니다.")

    def _tied(self):
        found = self.tie
        if (found is not None) != (
            self.objective.id == "ovr"
            and self.status == "optimal"
            and self.conditions.budget_stretch is None
        ):
            raise ValueError(
                "최저 비용 비교는 확장이 아닌 OVR 방식 optimal 결과에만 있습니다."
            )
        if found is None or found.status != "found":
            return
        # 비교 스쿼드도 자리·강화·급여·예산·지정·약발·팀컬러 검사를 모두 통과해야 한다.
        WebFinalV2.model_validate(
            {
                **self.model_dump(mode="json"),
                "squad": found.squad.model_dump(mode="json"),
                "tie": dict(status="same"),
            }
        )
        basis = self.objective.ovr_basis

        def reached(squad):
            return squad.team_color.total_ovr if basis else squad.total_ovr

        def paid(squad):
            return int(
                squad.total_price
                if squad.purchase_price is None
                else squad.purchase_price
            )

        if reached(found.squad) != reached(self.squad) or paid(found.squad) >= paid(
            self.squad
        ):
            raise ValueError("비교 스쿼드는 같은 OVR 합에서 더 싸야 합니다.")
        scores = found.stat_scores
        if scores is not None and [row.slot for row in scores.slots] != list(
            FORMATION_SLOTS[self.conditions.formation]
        ):
            raise ValueError("능력치 점수의 자리 순서가 포메이션과 다릅니다.")

    def _diagnosed(self):
        found = self.diagnosis
        if found is None:
            return
        if self.status != "infeasible" or self.conditions is None:
            raise ValueError("진단은 해 없음 결과에만 있습니다.")
        if found.reason == "budget" and int(found.min_price) <= self._spend_limit():
            raise ValueError("최소 예산이 요청 예산보다 커야 합니다.")
        if found.reason == "position":
            slots = FORMATION_SLOTS[self.conditions.formation]
            if len(set(found.slots)) != len(found.slots) or not set(
                found.slots
            ).issubset(slots):
                raise ValueError("진단한 자리가 포메이션에 없습니다.")

    def _adjusted(self):
        """지정과 결과 행, 보유 표시, 구매 비용을 대조한다."""
        if self.squad is None:
            return
        adjustments = self.conditions.adjustments
        found = None if adjustments is None else adjustments.to_core()
        rows = self.squad.rows
        owned = found is not None and bool(found.owned)
        for row in rows:
            if found is not None and found.excluded(
                spid=int(row.spid), person_id=int(row.person_id)
            ):
                raise ValueError("제외한 선수가 있습니다.")
            is_owned = found is not None and found.is_owned(
                int(row.spid), row.reinforce_level
            )
            if (row.owned is True) != is_owned:
                raise ValueError("보유 표시가 지정과 다릅니다.")
        for pin in () if found is None else found.pin:
            if not any(
                (row.slot, int(row.spid), row.reinforce_level)
                == (pin.slot, pin.spid, pin.reinforce_level)
                for row in rows
            ):
                raise ValueError("고정한 선수가 그 자리에 없습니다.")
        if (self.squad.purchase_price is not None) != owned:
            raise ValueError("구매 비용은 보유 지정이 있을 때만 싣습니다.")
        if owned:
            paid = sum(int(row.price) for row in rows if not row.owned)
            if paid != int(self.squad.purchase_price) or paid > self._spend_limit():
                raise ValueError("구매 비용이 일치하지 않습니다.")

    def _player_conditions(self):
        conditions = self.conditions
        rules = None if conditions is None else conditions.player_rules
        if (
            conditions is not None
            and conditions.focus is not None
            and self.objective.id != "stat_score"
        ):
            raise ValueError("공격 투자는 능력치 점수 방식에만 있습니다.")
        for row in () if self.squad is None else self.squad.rows:
            if ("weak_foot" in row.model_fields_set) != (rules is not None):
                raise ValueError("약발 조건과 행의 약발 유무가 일치하지 않습니다.")
            for rule in rules or ():
                if Position(row.slot) in GROUP_SLOTS[rule.group] and (
                    row.weak_foot is None or row.weak_foot < rule.min
                ):
                    raise ValueError("약발 조건을 채우지 못한 선수가 있습니다.")
