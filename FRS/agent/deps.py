"""한 그래프에 명시적으로 주입하는 추출기·자료·배치·응답 시계."""

from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from FRS.agent.extraction import ConditionExtractor
from FRS.agent.material import MaterialProvider
from FRS.core.candidate_search.search import BatchSelection
from FRS.core.squad_recommend.adjustments import Adjustments
from FRS.core.squad_recommend.objective import (
    MultiFactorObjective,
    OvrValueObjective,
)
from FRS.core.squad_recommend.player_conditions import PlayerConditions
from FRS.core.squad_recommend.stat_score import StatScoreObjective


@dataclass(frozen=True)
class AgentDependencies:
    extractor: ConditionExtractor
    material: MaterialProvider
    batches: BatchSelection
    clock: Callable[[], datetime]
    fixed_salary_cap: int | None = None
    # 웹 v2가 명시한 목적. None이면 기존 OVR 목적이다.
    objective: MultiFactorObjective | StatScoreObjective | OvrValueObjective | None = (
        None
    )
    # 규칙 경로가 원문에서 읽은 선수 조건. 모델 응답에서는 받지 않는다.
    player: PlayerConditions | None = None
    # 웹 v2 요청이 명시한 제외·고정·보유. 원문이나 모델에서 받지 않는다.
    adjustments: Adjustments | None = None
    # 웹 v2만 켠다. 조건에 해당하면 팀컬러를 적용한 OVR로 고른다.
    team_color_basis: bool = False
    # 웹 v2만 켠다. 추천 뒤의 추가 계산(해 없음 진단, 최저 비용 비교)을 한다.
    extra_checks: bool = False
    # 웹 v2의 확장 버튼 요청만 10이다. 원문이나 모델에서 받지 않는다.
    budget_stretch: int | None = None
