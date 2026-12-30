"""정형 경로가 읽지 못한 문장을 모델 없이 규칙으로 읽는다(선수 조건 계약 §6).

조건을 문장 어디서든 찾아 원문 구간을 차지하고, 남은 글자 검사는 인용 경로와 같은
방식을 쓴다. 표에 없는 말이 남으면 읽었다고 하지 않는다. I/O와 추측은 없다.
"""

import hashlib
import re
from dataclasses import dataclass

from FRS.agent.candidates import (
    _AMOUNT,
    _CLUB_ALIASES,
    _FORMATION_ALIASES,
    _UNIT,
    FIELDS,
    INPUT_EXAMPLE,
    PreparationIssue,
    canonical,
    interpret,
)
from FRS.agent.quote_extraction import (
    _GENERAL,
    _LABEL_PATTERNS,
    _PARTICLE,
    _SEPARATORS,
    _SHOWN_LENGTH,
    _SUFFIXES,
    UNREADABLE_CODES,
    leftover_spans,
    needs_free_text,
)
from FRS.core.request_normalization import ExtractedConditions, SourceSpan
from FRS.core.squad_recommend.player_conditions import PlayerConditions
from FRS.core.squad_recommend.stat_score import StatScoreObjective
from FRS.schema.scope import PRIORITY_CLUBS

RULE_ISSUE_PREFIX = "rule"
_CLUBS = {
    **{name: name for name in PRIORITY_CLUBS},
    **_CLUB_ALIASES,
    "바이언": "바이에른 뮌헨",
    "리버풀FC": "리버풀",
    "liverpool": "리버풀",
}
_START = rf"(?<![^{_SEPARATORS}\x00])"
_SECOND_LINE = r"\s*\(\s*2선\s*포함\s*\)"
_END = rf"(?=[{_SEPARATORS}]|\Z)"
_WEAK_FOOT = re.compile(
    rf"{_START}공격수(?P<second>{_SECOND_LINE})?(?:은|는|의)?\s*"
    rf"약발(?:은|이)?\s*(?P<min>[1-5])(?![0-9])(?:\s*(?P<bound>이상만|이상|만))?"
    rf"(?:으로|로)?{_END}"
)
# 대상·기준이 빠지거나 다른 약발 표현은 통째로 차지하고 되묻는다.
_OTHER_WEAK_FOOT = re.compile(
    rf"(?:(?:공격수|수비수|미드필더|골키퍼)(?:은|는|의)?\s*)?"
    rf"약발[^{_SEPARATORS}]*(?:\s*[0-9]+(?:\s*(?:이상|이하|미만|초과|만))?)?"
)
_RESOURCE = r"(?:급여|비용|예산|돈)(?:을|를)?"
_FOCUS = re.compile(
    rf"{_START}(?:공격수|공격)(?P<second>{_SECOND_LINE})?"
    r"(?:에게|에|한테|쪽에)?(?:는|도)?\s*"
    rf"(?:{_RESOURCE}(?:\s*(?:과|와|랑|및|,)?\s*{_RESOURCE})*\s*)?"
    r"더\s*(?:많이\s*)?"
    r"(?:(?:사용|투자)(?:해\s*주세요|해\s*줘|했으면|할|해)?|써\s*주세요|써\s*줘|써)"
    rf"{_END}"
)
_LEVELS = re.compile(
    r"(?<![0-9.\-])(?:"
    r"[0-9]+\s*[~\-]\s*[0-9]+\s*강"
    r"|[0-9]+\s*강\s*부터\s*[0-9]+\s*강(?:\s*까지)?"
    r"|(?:[0-9]+\s*(?:강|카)|\+[0-9]+)(?:\s*(?:이상|이하))?(?:\s*,\s*[0-9]+\s*강)*"
    r")"
)
_MONEY = re.compile(rf"(?<![0-9A-Za-z.]){_AMOUNT}")
_SALARY = re.compile(
    r"급여(?:\s*(?:상한|제한))?(?:은|는|을|를)?\s*:?\s*"
    rf"(?P<value>[0-9]+(?:,[0-9]+)*)(?!\s*(?:{_UNIT}|강))"
)
_FORMATION = re.compile(
    r"(?<![0-9\-])(?:[0-9]+(?:-[0-9]+){2,4}|" + "|".join(_FORMATION_ALIASES) + r")"
    rf"(?![0-9\-]|{_UNIT})"
)
_CLUB = re.compile(_START + "(?:" + "|".join(sorted(_CLUBS, key=len)[::-1]) + ")")
_RULE_PARTICLE = rf"(?:인데|이면)?{_PARTICLE}"
_RULE_SUFFIXES = {
    **_SUFFIXES,
    # '까지'만으로는 상한인지 알 수 없어 받지 않는다.
    "price_cap": r"(?:\s*(?:이하|이내|안에서|안으로|안에|내에서|한도))?(?:\s*예산)?",
    "salary_cap": r"(?:\s*(?:이하|이내))?",
    "player": "",
}
_SUFFIX_PATTERNS = {
    field: re.compile(rf"{body}{_RULE_PARTICLE}(?=[{_SEPARATORS}]|\Z)")
    for field, body in _RULE_SUFFIXES.items()
}
_RULE_GENERAL = re.compile(
    rf"{_GENERAL.pattern}|인데|이면|짜고|싶은데|좋겠어|가능해|맞춰줘|사용할|것"
)
_WEAK_FOOT_FORM = (
    "약발 조건은 '공격수 약발 4 이상'처럼 대상과 기준을 함께 적어 주세요. "
    "대상은 공격수(또는 공격수(2선 포함))만 지원합니다."
)
_MESSAGES = dict(
    weak_foot_form=_WEAK_FOOT_FORM,
    repeated_condition="같은 선수 조건이 두 번 이상 있습니다. 하나만 남겨 주세요.",
    player_conditions_unsupported="이 요청 방식은 선수 조건을 지원하지 않습니다.",
    weak_foot_synthetic="합성 자료에는 양발 정보가 없어 약발 조건을 확인할 수 없습니다.",
    focus_requires_stat_score=(
        "공격 투자 조건은 실험 방식(능력치 점수)에서만 지원합니다. 추천 방식을 바꾸거나 "
        "조건을 빼 주세요."
    ),
)


# 가성비는 화면에서 고르는 방식이라 문장으로는 받지 않는다. v2에만 안내하며,
# v1 응답에 실리는 규칙 사양(rule_version)에는 넣지 않는다.
_VALUE_WORD = "가성비"
VALUE_OBJECTIVE_MESSAGE = (
    "문장에서는 추천 방식을 고르지 않습니다. '가성비' 표현을 빼고 추천 방식에서 "
    "가성비를 골라 주세요."
)


@dataclass(frozen=True)
class RuleReading:
    request: str
    evidence: ExtractedConditions
    player: PlayerConditions | None
    values: int
    player_issues: tuple[PreparationIssue, ...]
    leftovers: tuple[tuple[int, int], ...]
    mentions_player: bool

    @property
    def readable(self):
        return (
            not self.player_issues
            and not self.leftovers
            and (self.values > 0 or self.player is not None)
        )


@dataclass(frozen=True)
class RuleDecision:
    """run이면 실행하고, ask면 그대로 되묻고, fail이면 다음 경로로 넘긴다."""

    kind: str
    issues: tuple[tuple[str, PreparationIssue], ...] = ()
    request: str = ""
    evidence: ExtractedConditions | None = None
    player: PlayerConditions | None = None


def _meaning(field, text):
    if field == "team_color":
        return _CLUBS[text]
    if field == "allowed_reinforcements":
        text = re.sub(r"\+([0-9]+)|([0-9]+)\s*카", r"\1\2강", text)
        text = re.sub(r"([0-9]+)\s*-\s*([0-9]+\s*강)", r"\1~\2", text)
        text = re.sub(r"(부터\s*[0-9]+\s*강)\s*까지", r"\1", text)
    return interpret(field, text)


def _issue(code, field, message=None):
    return PreparationIssue(code=code, field=field, message=message or _MESSAGES[code])


def read_rules(original: str) -> RuleReading:
    masked, located = original, []

    def claim(field, start, end, quote_start=None):
        """quote_start~end를 값으로 남기고 start~end를 다른 규칙에서 가린다."""
        nonlocal masked
        first = start if quote_start is None else quote_start
        located.append((first, field, original[first:end]))
        masked = masked[:start] + "\x00" * (end - start) + masked[end:]

    def group(match):
        return "attackers_and_second_line" if match["second"] else "attackers"

    rules, focuses, issues = [], [], []
    mentions = False
    for match in list(_WEAK_FOOT.finditer(masked)):
        mentions = True
        if match["bound"] is None and match["min"] != "5":
            issues.append(_issue("weak_foot_form", "player_rules"))
        else:
            rules.append(
                dict(group=group(match), attribute="weak_foot", min=int(match["min"]))
            )
        claim("player", match.start(), match.end())
    for match in list(_OTHER_WEAK_FOOT.finditer(masked)):
        mentions = True
        issues.append(_issue("weak_foot_form", "player_rules"))
        claim("player", match.start(), match.end())
    for match in list(_FOCUS.finditer(masked)):
        mentions = True
        focuses.append(dict(group=group(match)))
        claim("player", match.start(), match.end())
    for name, found in (("player_rules", rules), ("focus", focuses)):
        if len(found) > 1:
            issues.append(_issue("repeated_condition", name))
    for match in list(_LEVELS.finditer(masked)):
        claim("allowed_reinforcements", match.start(), match.end())
    for match in list(_MONEY.finditer(masked)):
        if re.search(_UNIT, match[0]):
            claim("price_cap", match.start(), match.end())
    for match in list(_SALARY.finditer(masked)):
        # 이름표는 남은 글자 검사의 이름표 규칙이 처리한다.
        claim("salary_cap", match.start("value"), match.end("value"))
    for match in list(_FORMATION.finditer(masked)):
        claim("formation", match.start(), match.end())
    for match in list(_CLUB.finditer(masked)):
        claim("team_color", match.start(), match.end())

    located.sort()
    spans = leftover_spans(
        original,
        located,
        suffixes=_SUFFIX_PATTERNS,
        labels=_LABEL_PATTERNS,
        general=_RULE_GENERAL,
    )
    values = [
        (field, quote, start) for start, field, quote in located if field != "player"
    ]
    meanings = [_meaning(field, quote) for field, quote, _ in values]
    evidence = {field: [] for field in FIELDS}
    request = original
    if any(text != quote for text, (_, quote, _) in zip(meanings, values)):
        request, position = ", ".join(meanings), 0
        for (field, _quote, _start), text in zip(values, meanings, strict=True):
            end = position + len(text)
            evidence[field].append(SourceSpan(start=position, end=end, text=text))
            position = end + 2
    else:
        for field, quote, start in values:
            evidence[field].append(
                SourceSpan(start=start, end=start + len(quote), text=quote)
            )
    player = None
    if not issues and (rules or focuses):
        player = PlayerConditions(rules=rules, focus=focuses[0] if focuses else None)
    return RuleReading(
        request,
        ExtractedConditions(**{k: tuple(v) for k, v in evidence.items()}),
        player,
        len(values),
        tuple(issues),
        tuple(spans),
        mentions,
    )


def _gate(player, data_mode, objective):
    """읽은 선수 조건을 이 요청에서 실행할 수 없는 이유."""
    if player is None:
        return []
    names = [
        name
        for name, present in (("player_rules", player.rules), ("focus", player.focus))
        if present
    ]
    if data_mode is None:
        return [_issue("player_conditions_unsupported", name) for name in names]
    issues = []
    if player.rules and data_mode == "synthetic":
        issues.append(_issue("weak_foot_synthetic", "player_rules"))
    if player.focus is not None and type(objective) is not StatScoreObjective:
        issues.append(_issue("focus_requires_stat_score", "focus"))
    return issues


def _leftover_issues(original, reading):
    issues = []
    for first, last in reading.leftovers:
        shown = original[first:last]
        if len(shown) > _SHOWN_LENGTH:
            shown = shown[:_SHOWN_LENGTH] + "…"
        issues.append(
            _issue(
                "leftover",
                "original",
                f"해석하지 못한 표현입니다: '{shown}'. "
                f"빼거나 고쳐 다시 입력해 주세요. {INPUT_EXAMPLE}",
            )
        )
    return issues


def _still_unread(issue, leftovers):
    """정형 경로의 읽지 못함 사유 중 규칙으로도 읽지 못한 것만 남긴다."""
    if issue.code not in UNREADABLE_CODES or issue.span is None:
        return True
    return any(
        first < issue.span.end and issue.span.start < last for first, last in leftovers
    )


def decide(original, preparation, *, data_mode, objective=None):
    """정형 경로가 읽지 못한 문장에만 적용한다. 그 밖은 None이다.

    data_mode는 선수 조건을 받는 요청(web-agent.v2)의 자료 모드이며, 받지 않는
    요청은 None이다. 원문과 인수만으로 다시 계산할 수 있다.
    """
    if not needs_free_text(preparation):
        return None
    reading = read_rules(original)
    if data_mode is not None and any(
        _VALUE_WORD in original[first:last] for first, last in reading.leftovers
    ):
        issue = _issue("value_objective", "original", VALUE_OBJECTIVE_MESSAGE)
        return RuleDecision("ask", ((RULE_ISSUE_PREFIX, issue),))
    if reading.readable:
        issues = _gate(reading.player, data_mode, objective)
        if issues:
            return RuleDecision(
                "ask", tuple((RULE_ISSUE_PREFIX, issue) for issue in issues)
            )
        return RuleDecision(
            "run",
            request=reading.request,
            evidence=reading.evidence,
            player=reading.player,
        )
    if reading.mentions_player:
        found = [*reading.player_issues, *_leftover_issues(original, reading)]
        return RuleDecision(
            "fail", tuple((RULE_ISSUE_PREFIX, issue) for issue in found)
        )
    kept = preparation.issues
    if reading.values:
        unread = tuple(i for i in kept if _still_unread(i, reading.leftovers))
        # 입력 예시가 담긴 안내가 남지 않으면 정형 경로의 사유를 그대로 둔다.
        if any(INPUT_EXAMPLE in issue.message for issue in unread):
            kept = unread
    return RuleDecision("fail", tuple(("prepare", issue) for issue in kept))


def rule_phrasing_spec():
    spec = dict(
        version=1,
        trigger=sorted(UNREADABLE_CODES),
        patterns={
            name: pattern.pattern
            for name, pattern in dict(
                weak_foot=_WEAK_FOOT,
                other_weak_foot=_OTHER_WEAK_FOOT,
                focus=_FOCUS,
                levels=_LEVELS,
                money=_MONEY,
                salary=_SALARY,
                formation=_FORMATION,
                club=_CLUB,
                general=_RULE_GENERAL,
            ).items()
        },
        clubs=_CLUBS,
        suffixes=_RULE_SUFFIXES,
        particle=_RULE_PARTICLE,
        messages=_MESSAGES,
        model_calls=0,
    )
    return {**spec, "rule_version": hashlib.sha256(canonical(spec)).hexdigest()}
