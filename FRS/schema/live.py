"""`frs_live` DB의 문서 계약. I/O는 없다.

지금 값 한 벌만 담는 DB다(docs/db-first-recommendation.md PR 1). 배치별 관측 기록인
`FRS.schema.models`와 컬렉션 이름은 겹치지만 형식이 달라 DB를 따로 쓴다. 모르는 값은
`null`이며 0이나 다른 카드 값으로 채우지 않는다.
"""

from datetime import datetime, timezone
from typing import Annotated, Literal

from bson.decimal128 import Decimal128
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from FRS.schema.models import (
    BP,
    CardId,
    NonNegative,
    Position,
    Positive,
    StatName,
    Text,
)
from FRS.schema.scope import SUPPORTED_REINFORCEMENTS

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
PersonId = Annotated[int, Field(strict=True, ge=0, le=999_999)]
SeasonId = Annotated[int, Field(strict=True, ge=1, le=999)]
PRICE_LEVELS = tuple(str(level) for level in SUPPORTED_REINFORCEMENTS)
TeamColorKind = Literal["affiliation", "feature", "enhancement", "single_club"]
AffiliationType = Literal["club", "nation", "class"]


def bson_time(value: datetime | None) -> datetime | None:
    """UTC, 밀리초 정밀도. BSON을 거쳐도 같은 값이 되게 한다."""
    if value is None:
        return None
    value = value.astimezone(timezone.utc)
    return value.replace(microsecond=(value.microsecond // 1000) * 1000)


def _plain(value):
    """MongoDB가 돌려주는 형태(튜플 대신 목록)로 바꾼다."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


class LiveDocument(BaseModel):
    model_config = ConfigDict(
        extra="forbid", validate_default=True, populate_by_name=True, frozen=True
    )

    @field_validator("*")
    @classmethod
    def normalize_times(cls, value):
        return bson_time(value) if isinstance(value, datetime) else value

    def to_document(self):
        return _plain(self.model_dump(mode="python", by_alias=True))

    @classmethod
    def from_document(cls, document):
        return cls.model_validate(document)


class TeamColorTier(LiveDocument):
    tier: Positive
    members: Positive
    all_stats: NonNegative
    stats: dict[StatName, Positive] = Field(default_factory=dict)


class TeamColorDoc(LiveDocument):
    id: Text = Field(alias="_id")
    kind: TeamColorKind
    # 소속의 하위 종류다. 아직 나누지 않았으면 null이다.
    type: AffiliationType | None = None
    name: Text
    # 확인하지 못한 단계는 넣지 않는다.
    tiers: tuple[TeamColorTier, ...] = ()
    # 이 팀컬러의 명단을 받을 때 검색 폼에 넣는 값
    search_filter: dict[Text, Text] | None = None
    rule_observed_at: AwareDatetime | None = None
    members_observed_at: AwareDatetime | None = None
    members_valid_until: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_id(self):
        if self.id.partition(":")[0] != self.kind:
            raise ValueError("팀컬러 ID는 종류를 접두사로 써야 합니다.")
        return self


class TeamColorMember(LiveDocument):
    """`_id`는 MongoDB가 만든다. (팀컬러, 기준, 대상)이 고유하다."""

    team_color_id: Text
    basis: Literal["person", "season", "card"]
    ref_id: NonNegative
    effect: Literal["include", "exclude"]
    observed_at: AwareDatetime
    source_sha256: Sha256

    @classmethod
    def from_document(cls, document):
        return cls.model_validate({k: v for k, v in document.items() if k != "_id"})


class PlayerDoc(LiveDocument):
    id: PersonId = Field(alias="_id")
    name: Text
    aliases: tuple[Text, ...] = ()


class SeasonDoc(LiveDocument):
    id: SeasonId = Field(alias="_id")
    code: Text | None = None
    name: Text | None = None
    volatile: bool
    usable: bool


class SourceStamp(LiveDocument):
    observed_at: AwareDatetime
    # 기한을 확인하지 못했으면 null이며 만료로 본다.
    valid_until: AwareDatetime | None
    source_sha256: Sha256


class PlayerCardDoc(LiveDocument):
    id: CardId = Field(alias="_id")
    person_id: PersonId
    season_id: SeasonId
    name: Text
    positions: tuple[Position, ...]
    position_ovr: dict[Position, Positive]
    salary: Positive | None
    stats: dict[StatName, NonNegative]
    left_foot: Positive | None = None
    right_foot: Positive | None = None
    height: Positive | None = None
    weight: Positive | None = None
    physical: Text | None = None
    dribble_skill: Positive | None = None
    skills: tuple[Text, ...] | None = None
    nation_id: Positive | None = None
    list_observation: SourceStamp
    detail_observation: SourceStamp | None = None

    @model_validator(mode="after")
    def validate_identity(self):
        if (self.season_id, self.person_id) != divmod(self.id, 1_000_000):
            raise ValueError("spid와 시즌·인물 ID가 일치하지 않습니다.")
        return self


class CardPriceDoc(LiveDocument):
    """카드 한 장의 5~11강 참고가격. 한 번의 관측에서 온다."""

    id: CardId = Field(alias="_id")
    prices: dict[Literal[PRICE_LEVELS], BP | None]
    observed_at: AwareDatetime
    valid_until: AwareDatetime
    source_sha256: Sha256

    @field_validator("prices", mode="before")
    @classmethod
    def decode_prices(cls, value):
        return {
            key: int(price.to_decimal()) if isinstance(price, Decimal128) else price
            for key, price in value.items()
        }

    def to_document(self):
        document = super().to_document()
        document["prices"] = {
            key: None if price is None else Decimal128(str(price))
            for key, price in document["prices"].items()
        }
        return document


LIVE_MODELS = {
    "team_color": TeamColorDoc,
    "team_color_member": TeamColorMember,
    "player": PlayerDoc,
    "season": SeasonDoc,
    "player_card": PlayerCardDoc,
    "card_price": CardPriceDoc,
}
