"""선수 제외 문장 입력(docs/squad-options-contract.md §8). 이름은 모두 가상이다."""

import pytest
from test_observed_agent_api import SOURCE
from test_web_agent_v2 import body, final, post
from test_web_agent_v2 import processed as processed  # noqa: F401
from test_web_agent_v2 import service as service  # noqa: F401

from FRS.agent.candidates import prepare_candidates
from FRS.agent.rule_phrasing import decide, needs_names
from FRS.core.squad_recommend.adjustments import Adjustments

NAMES = {
    "리버풀": (
        (1, "가온 나루"),
        (2, "다솜"),
        (3, "마루 버들"),
        (4, "새암 버들"),
        (5, "M. 버들"),
        (6, "하람 반아토"),
    ),
    "첼시": ((7, "라온"),),
    "바이에른 뮌헨": (),
}
BASE = "50억 리버풀 4-2-3-1 8강"


def read(text, data_mode="observed", names=NAMES, adjustments=None):
    preparation = prepare_candidates(text, fixed_salary_cap=315)
    return decide(
        text,
        preparation,
        data_mode=data_mode,
        names=names,
        adjustments=adjustments,
    )


@pytest.mark.parametrize(
    ("text", "people"),
    [
        ("1000억, 리버풀, 4-1-2-3, 8강 이상, 다솜 빼고", [2]),
        ("1000억으로 리버풀 4123 8강 이상으로 짜줘. 나루는 제외하고", [1]),
        ("반아토 빼고 50억 리버풀 4-2-3-1 8강", [6]),
        (f"{BASE}, 나루 빼고 다솜 빼고", [1, 2]),
        (f"{BASE}, 가온 나루를 빼줘", [1]),
        (f"{BASE}, 다솜 제외", [2]),
        (f"{BASE}, M. 버들 빼고", [5]),
        (f"{BASE}, 다솜 빼고 다솜 빼고", [2]),
    ],
)
def test_names_of_the_requested_club_are_excluded(text, people):
    decision = read(text)

    assert decision.kind == "run"
    assert [item.id for item in decision.adjustments.exclude] == people
    assert {item.scope for item in decision.adjustments.exclude} == {"person"}


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (f"{BASE}, 버들 빼고", "마루 버들"),
        (f"{BASE}, 홍길동 빼고", "홍길동 빼고"),
        (f"{BASE}, 라온 빼고", "라온 빼고"),
        (f"{BASE}, 다솜 꼭 넣어줘", "'고정'"),
        (f"{BASE}, 반아토 11강 있어", "'보유'"),
        (f"{BASE} 빼고", "빼고"),
        ("리버풀 빼고 50억 4-2-3-1 8강", "빼고"),
        (f"{BASE}, ICON 시즌 제외", "시즌 제외"),
        (f"{BASE}, 공격수 약발 4 이상 빼고", "빼고"),
        (f"{BASE}, 다솜 말고", "다솜 말고"),
    ],
)
def test_unclear_player_phrases_are_asked_back(text, shown):
    decision = read(text)

    assert decision.kind != "run"
    assert any(shown in issue.message for _, issue in decision.issues)


def test_requests_without_v2_keep_asking():
    assert read(f"{BASE}, 다솜 빼고", data_mode=None).kind == "fail"
    assert read(f"{BASE}, 다솜 빼고", names=None).kind == "fail"


def test_sentence_exclusions_join_the_request_adjustments():
    given = Adjustments(exclude=[dict(scope="card", id=10)])

    merged = read(f"{BASE}, 다솜 빼고", adjustments=given).adjustments

    assert [(i.scope, i.id) for i in merged.exclude] == [("card", 10), ("person", 2)]


def test_too_many_exclusions_are_asked_back():
    given = Adjustments(exclude=[dict(scope="card", id=i) for i in range(100, 150)])

    decision = read(f"{BASE}, 다솜 빼고", adjustments=given)

    assert decision.kind == "ask"
    assert decision.issues[0][1].code == "too_many_exclusions"


def test_name_table_is_read_only_for_player_phrases():
    for text, expected in ((BASE, False), (f"{BASE}, 다솜 빼고", True)):
        preparation = prepare_candidates(text, fixed_salary_cap=315)
        assert needs_names(text, preparation) is expected


def _named(service, message, **extra):
    data = body("ovr", message=message)
    data.update(extra)
    return final(post(service, data))[1]


def test_api_excludes_a_player_named_in_the_sentence(service):
    before = _named(service, SOURCE)
    target = next(r for r in before["squad"]["rows"] if r["slot"] == "ST")

    shown = _named(service, f"{SOURCE}, {target['name']} 빼고")

    assert shown["status"] == "optimal", shown["issues"]
    assert shown["conditions"]["adjustments"] == dict(
        exclude=[dict(scope="person", id=target["person_id"])]
    )
    assert target["person_id"] not in {r["person_id"] for r in shown["squad"]["rows"]}


def test_api_reports_a_sentence_exclusion_that_conflicts_with_a_pin(service):
    before = _named(service, SOURCE)
    row = before["squad"]["rows"][-1]
    pin = dict(
        slot=row["slot"], spid=row["spid"], reinforce_level=row["reinforce_level"]
    )

    shown = _named(
        service,
        f"{SOURCE}, {row['name']} 빼고",
        adjustments=dict(pin=[pin]),
    )

    assert shown["status"] == "needs_clarification"
    assert [i["code"] for i in shown["issues"]] == ["adjust.conflict"]


def test_v1_still_asks_back(service):
    data = body(contract="web-agent.v1", message=f"{SOURCE}, 가나 빼고")

    assert final(post(service, data))[1]["status"] == "needs_clarification"


@pytest.mark.parametrize(
    ("tail", "code"),
    [("{name} 꼭 넣어줘", "rule.pin_button"), ("{name} 8강 있어", "rule.owned_button")],
)
def test_api_guides_pin_and_owned_phrases_to_buttons(service, tail, code):
    name = _named(service, SOURCE)["squad"]["rows"][0]["name"]

    shown = _named(service, f"{SOURCE}, {tail.format(name=name)}")

    assert shown["status"] == "needs_clarification"
    assert [issue["code"] for issue in shown["issues"]] == [code]
