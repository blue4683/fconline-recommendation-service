"""정형 조건문의 원문 후보와 문맥을 고정한다. 모델·I/O·조건 보충은 없다."""

import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from FRS.core.request_normalization import (
    ExtractedConditions,
    SourceSpan,
    conditions_spec,
    normalize_conditions,
)
from FRS.core.request_normalization.amounts import MAX_SOURCE_LENGTH
from FRS.core.request_normalization.conditions import validate_salary_policy
from FRS.schema.scope import (
    FORMATION_SLOTS,
    PRIORITY_CLUBS,
    SUPPORTED_REINFORCEMENTS,
)

MAX_CANDIDATES = 128
MAX_CONTEXTS = 64
FIELDS = (
    "price_cap",
    "salary_cap",
    "team_color",
    "formation",
    "allowed_reinforcements",
)
CandidateField = Literal[
    "price_cap", "salary_cap", "team_color", "formation", "allowed_reinforcements"
]
_DIGITS = "0123456789"
# 받아들이는 표현은 아래 표가 전부다. 표에 없는 표현은 추측하지 않고 되묻는다.
_CLUB_ALIASES = {"뮌헨": "바이에른 뮌헨", "바이에른": "바이에른 뮌헨"}
_FORMATION_ALIASES = {"4231": "4-2-3-1", "4123": "4-1-2-3", "4222": "4-2-2-2"}
_LOWEST, _HIGHEST = min(SUPPORTED_REINFORCEMENTS), max(SUPPORTED_REINFORCEMENTS)
_LEVEL_RULES = (
    (re.compile(r"([0-9]+)\s*강\s*이상"), "{0}~" + str(_HIGHEST) + "강"),
    (re.compile(r"([0-9]+)\s*강\s*이하"), str(_LOWEST) + "~{0}강"),
    (re.compile(r"([0-9]+)\s*강\s*부터\s*([0-9]+)\s*강"), "{0}~{1}강"),
)
_PREFIX = re.compile(r"\s*(예산은|예산|급여)\s+")
_LEVEL_START = re.compile(r"\s*[0-9]+(?:\s*~\s*[0-9]+)?\s*강")
_FORMATION_ALIAS = "|".join(_FORMATION_ALIASES)
_FORMATION_START = re.compile(
    rf"\s*(?:[0-9]+(?:-[0-9]+){{2,4}}(?![0-9-])|(?:{_FORMATION_ALIAS})(?![0-9,]))"
)
_SUFFIX = re.compile(
    r"(?:(?:(?:으로|로) |(?<!\S))스쿼드 추천해줘|(?:으로|로) (?:구성해줘|짜줘))\Z"
)
# 쉼표 앞이 숫자 값이나 강화 목록의 중간인지 확인한다.
_OPEN_AMOUNT = re.compile(
    r"(?<![^\s/])(?:예산은|예산|급여)\s+[0-9](?:[0-9,.\s십백천만억조경]|BP)*\Z"
)
_OPEN_LEVELS = re.compile(r"(?<![^\s/])[0-9]+\s*강\s*\Z")

_NUMBER = r"[0-9]+(?:[,.][0-9]+)*"
_UNIT = r"(?:BP|[십백천만억조경])"
# 단위 없이 띄어 쓴 숫자는 금액에 붙이지 않는다("1조 5강", "1조 4231").
_AMOUNT = rf"{_NUMBER}(?:\s*{_UNIT}(?:{_NUMBER})?|\s+{_NUMBER}(?=\s*{_UNIT}))*"
_BARE_BUDGET = re.compile(rf"({_AMOUNT})\s*이하")
_UPPER_BOUND = re.compile(r"(?<=\S)\s*이하\Z")
_LEVEL_CLAUSE = (
    r"[0-9]+\s*강\s*(?:이상|이하)"
    r"|[0-9]+\s*강\s*부터\s*[0-9]+\s*강"
    r"|[0-9]+\s*~\s*[0-9]+\s*강"
    r"|[0-9]+\s*강(?:\s*,\s*[0-9]+\s*강)*"
)
_CLUB_CLAUSE = "|".join(
    sorted((*PRIORITY_CLUBS, *_CLUB_ALIASES), key=len, reverse=True)
)
# 공백으로 이어 쓴 문장에서 조건 하나로 떼어 낼 수 있는 표현.
_CLAUSE = re.compile(
    rf"(?:(?:예산은|예산)\s+{_AMOUNT}(?:\s*이하)?"
    r"|급여\s+[0-9]+(?:,[0-9]+)*"
    rf"|{_AMOUNT}(?<=[P십백천만억조경])\s*이하"
    rf"|{_LEVEL_CLAUSE}"
    r"|[0-9]+(?:-[0-9]+){2,4}"
    rf"|{_FORMATION_ALIAS}"
    rf"|{_CLUB_CLAUSE})(?!\S)"
)
_TOKEN = re.compile(r"\S+")
_SHOWN_LENGTH = 60
INPUT_EXAMPLE = "예: 예산 1조, 리버풀, 4-2-3-1, 8강"


def interpret(field, text):
    """허용한 줄임 표현을 기존 파서의 정식 표기로 바꾼다. 그 밖은 그대로 둔다."""
    if field == "team_color":
        return _CLUB_ALIASES.get(text, text)
    if field == "formation":
        return _FORMATION_ALIASES.get(text, text)
    if field == "allowed_reinforcements":
        for pattern, form in _LEVEL_RULES:
            match = pattern.fullmatch(text)
            if match is not None:
                return form.format(*match.groups())
    return text


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def candidate_spec(*, fixed_salary_cap=None):
    spec = dict(
        version=2,
        source_encoding="utf-8",
        max_source_length=MAX_SOURCE_LENGTH,
        max_values=MAX_CANDIDATES,
        max_contexts=MAX_CONTEXTS,
        normalization_version=conditions_spec(fixed_salary_cap=fixed_salary_cap)[
            "normalizer_version"
        ],
        fields=FIELDS,
        separator="comma_or_slash_then_whitespace_between_two_or_more_clauses",
        prefixes=["예산", "급여"],
        prefix_forms=["예산", "예산은", "급여"],
        patterns=dict(
            prefix=_PREFIX.pattern,
            levels=_LEVEL_START.pattern,
            formation=_FORMATION_START.pattern,
            suffix=_SUFFIX.pattern,
            clause=_CLAUSE.pattern,
            bare_budget=_BARE_BUDGET.pattern,
            upper_bound=_UPPER_BOUND.pattern,
            open_amount=_OPEN_AMOUNT.pattern,
            open_levels=_OPEN_LEVELS.pattern,
            levels_rules=[[p.pattern, form] for p, form in _LEVEL_RULES],
        ),
        order="any",
        aliases=dict(team_color=_CLUB_ALIASES, formation=_FORMATION_ALIASES),
        interpretation="aliases_become_canonical_values_after_selection",
        suffixes=[
            "으로 구성해줘",
            "로 구성해줘",
            "으로 짜줘",
            "로 짜줘",
            "스쿼드 추천해줘",
        ],
        final_period=True,
        unknown="whole_input_clarification_before_selector",
        invalid_value="existing_parser_reason_before_selector",
        repeated="occurrence_ids_without_last_value_selection",
        coverage="all_prepared_values_once_in_declared_fields",
        scope="controlled_internal_preparation_not_free_korean_or_http",
    )
    return {**spec, "candidate_version": hashlib.sha256(canonical(spec)).hexdigest()}


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PreparationIssue(_Frozen):
    code: str
    message: str
    field: str = "original"
    context_id: str | None = None
    span: SourceSpan | None = None


class ValueCandidate(_Frozen):
    candidate_id: Annotated[str, Field(strict=True, pattern=r"^v-[0-9]{3}$")]
    context_id: Annotated[str, Field(strict=True, pattern=r"^ctx-[0-9]{3}$")]
    field: CandidateField
    span: SourceSpan


class CandidateContext(_Frozen):
    context_id: Annotated[str, Field(strict=True, pattern=r"^ctx-[0-9]{3}$")]
    span: SourceSpan
    candidate_id: str | None
    suffix: SourceSpan | None = None


class CandidateSet(_Frozen):
    fixed_salary_cap: Literal[315] | None = None
    original: Annotated[
        str, Field(strict=True, min_length=1, max_length=MAX_SOURCE_LENGTH)
    ]
    candidate_version: Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
    candidates: Annotated[tuple[ValueCandidate, ...], Field(max_length=MAX_CANDIDATES)]
    contexts: Annotated[tuple[CandidateContext, ...], Field(max_length=MAX_CONTEXTS)]

    @property
    def source_sha256(self):
        return hashlib.sha256(self.original.encode()).hexdigest()

    @property
    def candidate_set_id(self):
        data = self.model_dump(mode="json")
        if self.fixed_salary_cap is None:
            data.pop("fixed_salary_cap")
        return hashlib.sha256(canonical(data)).hexdigest()


class CandidatePreparation(_Frozen):
    candidate_version: str
    registry: CandidateSet | None
    issues: tuple[PreparationIssue, ...]

    @property
    def status(self):
        return "needs_clarification" if self.issues else "ready"


def _span(original, start, end):
    return SourceSpan(start=start, end=end, text=original[start:end])


def _trim(original, start, end):
    while start < end and original[start].isspace():
        start += 1
    while end > start and original[end - 1].isspace():
        end -= 1
    return start, end


def _segments(original):
    """분리만 수행한다. 숫자 쉼표의 문법 검사/강화 해석은 기존 파서가 맡는다."""
    start, segments = 0, []
    numeric, level = bool(_PREFIX.match(original)), bool(_LEVEL_START.match(original))
    for index, char in enumerate(original):
        if char not in ",/":
            continue
        next_level = _LEVEL_START.match(original, index + 1)
        next_formation = _FORMATION_START.match(original, index + 1)
        head = original[start:index]
        number_comma = (
            char == ","
            and (numeric or _OPEN_AMOUNT.search(head) is not None)
            and index > start
            and index + 1 < len(original)
            and original[index - 1] in _DIGITS
            and original[index + 1] in _DIGITS
            and not next_level
            and not next_formation
        )
        level_comma = (
            char == ","
            and next_level
            and (level or _OPEN_LEVELS.search(head) is not None)
        )
        if number_comma or level_comma:
            continue
        segments.append((start, index))
        if len(segments) >= MAX_CONTEXTS:
            return None
        start = index + 1
        numeric = bool(_PREFIX.match(original, start))
        level = bool(_LEVEL_START.match(original, start))
    segments.append((start, len(original)))
    return segments


def _field(original, start, end):
    text = original[start:end]
    prefix = _PREFIX.match(original, start, end)
    if prefix is not None:
        if prefix[1] == "급여":
            return "salary_cap", prefix.end(), end
        bound = _UPPER_BOUND.search(original[prefix.end() : end])
        if bound is not None:
            end = prefix.end() + bound.start()
        return "price_cap", prefix.end(), end
    bare = _BARE_BUDGET.fullmatch(text)
    if bare is not None and re.search(_UNIT, bare[1]):
        return "price_cap", start, start + bare.end(1)
    if text in PRIORITY_CLUBS or text in _CLUB_ALIASES:
        return "team_color", start, end
    if (
        text in FORMATION_SLOTS
        or text in _FORMATION_ALIASES
        or re.fullmatch(r"[0-9]+(?:-[0-9]+){2,4}", text)
    ):
        return "formation", start, end
    if (
        text
        and text[0] in _DIGITS
        and (text.endswith("강") or interpret("allowed_reinforcements", text) != text)
    ):
        return "allowed_reinforcements", start, end
    return None, start, end


def _clauses(original, start, end):
    """조건이 둘 이상 보일 때만 공백으로 나눈다. 남는 글자는 따로 되묻는다."""
    items, position, found = [], start, 0
    while position < end:
        if original[position].isspace():
            position += 1
            continue
        match = _CLAUSE.match(original, position, end)
        if match is not None:
            items.append((True, position, match.end()))
            found += 1
        else:
            match = _TOKEN.match(original, position, end)
            if items and not items[-1][0]:
                items[-1] = (False, items[-1][1], match.end())
            else:
                items.append((False, position, match.end()))
        position = match.end()
    if found < 2:
        return [(start, end, False)]
    return [(first, last, not known) for known, first, last in items]


def _unrecognized(original, start, end):
    shown = original[start:end]
    if len(shown) > _SHOWN_LENGTH:
        shown = shown[:_SHOWN_LENGTH] + "…"
    return (
        f"지원하지 않는 조건이거나 해석할 수 없는 표현입니다: '{shown}'. "
        f"정형 조건문으로 다시 입력해 주세요. {INPUT_EXAMPLE}"
    )


def canonical_request(registry):
    """정규화에 넘길 문장과 근거. 줄임 표현이 없으면 원문과 그 구간 그대로다."""
    values = [
        (value, interpret(value.field, value.span.text))
        for value in registry.candidates
    ]
    original, spans = registry.original, {field: [] for field in FIELDS}
    if all(text == value.span.text for value, text in values):
        for value, _text in values:
            spans[value.field].append(value.span)
    else:
        original = ", ".join(text for _value, text in values)
        position = 0
        for value, text in values:
            spans[value.field].append(_span(original, position, position + len(text)))
            position += len(text) + 2
    return original, ExtractedConditions(
        **{field: tuple(found) for field, found in spans.items()}
    )


def prepare_candidates(original, *, fixed_salary_cap=None) -> CandidatePreparation:
    validate_salary_policy(fixed_salary_cap)
    version = candidate_spec(fixed_salary_cap=fixed_salary_cap)["candidate_version"]

    def early(code, message):
        return CandidatePreparation(
            candidate_version=version,
            registry=None,
            issues=(PreparationIssue(code=code, message=message),),
        )

    if not isinstance(original, str):
        return early("invalid_text", "문자열 원문이 필요합니다.")
    if len(original) > MAX_SOURCE_LENGTH:
        return early("source_too_long", "원문 길이 한도를 초과했습니다.")
    try:
        original.encode("utf-8")
    except UnicodeError:
        return early("invalid_unicode", "원문 문자 인코딩을 확인해 주세요.")
    if not original.strip():
        return early("empty_source", "조건을 원문에 명시해야 합니다.")
    segments = _segments(original)
    if segments is None:
        return early(
            "context_limit", "문맥 수 한도를 초과해 입력 전체를 처리하지 않습니다."
        )
    values, contexts, issues = [], [], []
    units = []  # (문맥 시작, 문맥 끝, 본문 시작, 본문 끝, 남는 글자 여부)
    for index, (start, end) in enumerate(segments):
        start, end = _trim(original, start, end)
        if start == end:
            units.append((start, end, start, end, False))
            continue
        body_end, suffix = end, None
        if index == len(segments) - 1:
            if original[body_end - 1] == ".":
                body_end -= 1
            _, body_end = _trim(original, start, body_end)
            suffix = _SUFFIX.search(original[start:body_end])
            if suffix is not None:
                body_end = start + suffix.start()
        body_start, body_end = _trim(original, start, body_end)
        # 요청 어미만 따로 적은 마지막 절은 조건이 아니다.
        if (
            body_start == body_end
            and units
            and suffix is not None
            and suffix[0].startswith("스쿼드")
        ):
            continue
        parts = _clauses(original, body_start, body_end)
        for number, (first, last, leftover) in enumerate(parts):
            final = number == len(parts) - 1
            units.append(
                (
                    start if number == 0 else first,
                    end if final else last,
                    first,
                    last,
                    leftover,
                )
            )
    if len(units) > MAX_CONTEXTS:
        return early(
            "context_limit", "문맥 수 한도를 초과해 입력 전체를 처리하지 않습니다."
        )
    for index, (start, end, body_start, body_end, leftover) in enumerate(units):
        context_id = f"ctx-{index + 1:03d}"
        if start == end:
            issues.append(
                PreparationIssue(
                    code="empty_context",
                    context_id=context_id,
                    message="비어 있는 조건 절을 확인해 주세요.",
                )
            )
            continue
        context_span = _span(original, start, end)
        suffix_span = _span(original, body_end, end) if body_end < end else None
        if leftover:
            field, value_start, value_end = None, body_start, body_end
        else:
            field, value_start, value_end = _field(original, body_start, body_end)
        value_start, value_end = _trim(original, value_start, value_end)
        candidate_id = None
        if field is None or value_start == value_end:
            issues.append(
                PreparationIssue(
                    code="unrecognized_context",
                    field=field or "original",
                    context_id=context_id,
                    span=context_span,
                    # 어미만 남은 절은 절 전체를 보여 준다.
                    message=_unrecognized(
                        original,
                        *(
                            (body_start, body_end)
                            if body_start < body_end
                            else (start, end)
                        ),
                    ),
                )
            )
        else:
            candidate_id = f"v-{len(values) + 1:03d}"
            span = _span(original, value_start, value_end)
            values.append(
                ValueCandidate(
                    candidate_id=candidate_id,
                    context_id=context_id,
                    field=field,
                    span=span,
                )
            )
            text = interpret(field, span.text)
            parsed = normalize_conditions(
                text,
                ExtractedConditions(**{field: (_span(text, 0, len(text)),)}),
                fixed_salary_cap=fixed_salary_cap,
            )
            issues.extend(
                PreparationIssue(
                    code=issue.code,
                    message=issue.message,
                    field=field,
                    context_id=context_id,
                    span=span,
                )
                for issue in parsed.issues
                if issue.field == field
            )
        contexts.append(
            CandidateContext(
                context_id=context_id,
                span=context_span,
                candidate_id=candidate_id,
                suffix=suffix_span,
            )
        )
        if len(values) > MAX_CANDIDATES:
            return early(
                "candidate_limit",
                "후보 수 한도를 초과해 입력 전체를 처리하지 않습니다.",
            )
    registry = CandidateSet(
        fixed_salary_cap=fixed_salary_cap,
        original=original,
        candidate_version=version,
        candidates=tuple(values),
        contexts=tuple(contexts),
    )
    return CandidatePreparation(
        candidate_version=version, registry=registry, issues=tuple(issues)
    )
