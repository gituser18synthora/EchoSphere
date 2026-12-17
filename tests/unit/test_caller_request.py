"""Decision contract and current-turn evidence for caller-initiated call control."""
from hashlib import sha256

import pytest

from shared.orchestration.caller_request import read_caller_request
from shared.orchestration.decision_schema import CallerRequest, ConversationDecision, parse_decision
from shared.orchestration.goal_engine import GoalEngine
from shared.orchestration.router import (
    detect_do_not_call, detect_hangup, hangup_negated, not_now_call_request,
)


KINDS = ("end_call", "wait", "stop_calling")
QUOTE = "Please end this phone call"


def decision(kind, *, evidence=QUOTE, about="this_call", explicit=True, **fields):
    return ConversationDecision(
        caller_request=dict(kind=kind, evidence=evidence, about=about, explicit=explicit),
        **{"confidence": 0.6, **fields},
    )


def test_ordinary_decision_has_no_serialized_request():
    ordinary = parse_decision({"signal": "question", "confidence": 0.98})
    assert ordinary.caller_request is None
    assert "caller_request" not in ordinary.model_dump()
    assert "caller_request" not in ordinary.as_event()
    assert read_caller_request(ordinary, QUOTE) == ("", False, "none")
    assert read_caller_request(None, QUOTE) == ("", False, "none")


def test_request_can_be_the_only_named_decision_field():
    text = "ਕਿਰਪਾ ਕਰਕੇ ਥੋੜ੍ਹਾ ਰੁਕੋ"
    parsed = parse_decision({
        "confidence": .92, "caller_request": {"kind": "wait", "about": "this_call", "evidence": text},
    })
    assert read_caller_request(parsed, text) == ("wait", True, "accepted")


@pytest.mark.parametrize("value", ["end_call", None, 1, True, [{"kind": "wait"}]])
def test_only_an_object_can_name_a_request(value):
    assert parse_decision({"caller_request": value}) is None
    parsed = parse_decision({"signal": "affirm", "caller_request": value})
    assert parsed.signal == "affirm" and parsed.caller_request is None
    assert parsed.as_event()["caller_request"] is None
    assert read_caller_request(parsed, QUOTE) == ("", False, "none")


@pytest.mark.parametrize("unknown", ["stop", ["end_call"], {}, False, None])
def test_unknown_kind_and_target_are_empty(unknown):
    assert parse_decision({"caller_request": {"kind": unknown}}) is None
    parsed = decision(unknown, about=unknown)
    assert parsed.caller_request.kind == parsed.caller_request.about == ""
    assert parsed.as_event()["caller_request"] is None
    assert read_caller_request(parsed, QUOTE) == ("", False, "none")


@pytest.mark.parametrize("value,expected", [
    (True, True), ("true", True), ("false", False), (False, False), (1, False),
    ("TRUE", False), ("yes", False), (None, False), ([], False), ({}, False),
])
def test_explicit_is_strict(value, expected):
    parsed = decision("stop_calling", explicit=value)
    assert parsed.caller_request.explicit is expected
    assert read_caller_request(parsed, QUOTE).accepted is expected


def test_request_evidence_is_bounded_and_only_the_kind_reaches_the_event():
    raw = dict(kind="wait", about="this_call", evidence="  " + "x" * 185 + "  ", extra=42)
    parsed = parse_decision({"next_action": "answer", "confidence": .8, "caller_request": raw})
    assert parsed.caller_request == CallerRequest(kind="wait", about="this_call", evidence="x" * 180)
    assert parsed.as_event()["caller_request"] == "wait"
    assert "xxxx" not in str(parsed.as_event())
    assert CallerRequest(evidence="  text \n").evidence == "text"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fields,reason", [
    ({}, "accepted"),
    ({"evidence": "wrong turn"}, "evidence_not_in_turn"),
    ({"evidence": ""}, "evidence_not_in_turn"),
    ({"evidence": " ।…?! "}, "evidence_not_in_turn"),
    ({"evidence": ["bad shape"]}, "evidence_not_in_turn"),
    ({"about": "other"}, "about_other"),
    ({"about": "unrecognised"}, "about_empty"),
    ({"scope": "injection_attempt"}, "injection_attempt"),
    ({"needs_clarification": True}, "needs_clarification"),
    ({"confidence": .5999}, "low_confidence"),
    ({"scope": "out_of_scope"}, "accepted"),
])
def test_shared_checks_and_confidence_boundary(kind, fields, reason):
    assert read_caller_request(decision(kind, **fields), QUOTE) == (kind, reason == "accepted", reason)


@pytest.mark.parametrize("kind", ["end_call", "wait"])
@pytest.mark.parametrize("fields,reason", [
    ({"about": "all_future_calls"}, "about_all_future_calls"),
    ({"about": "your_question"}, "about_your_question"),
    ({"signal": "callback"}, "callback_signal"),
])
def test_current_call_requests(kind, fields, reason):
    assert read_caller_request(decision(kind, **fields), QUOTE) == (kind, False, reason)


@pytest.mark.parametrize("kind", ["end_call", "stop_calling"])
def test_ending_needs_explicit_words(kind):
    assert read_caller_request(decision(kind, explicit=False), QUOTE) == (kind, False, "bare_request")


@pytest.mark.parametrize("about", ["this_call", "all_future_calls", "your_question"])
def test_explicit_revocation_can_answer_a_callback_offer(about):
    text = "No more calls today or ever"
    assert not not_now_call_request(text)
    result = read_caller_request(decision("stop_calling", evidence=text, about=about, signal="callback"), text)
    assert result == ("stop_calling", True, "accepted")


@pytest.mark.parametrize("quote,text", [
    ("end THIS call", "Please END this CALL, thanks."),
    ("આ કૉલ બંધ કરો", "હવે આ કૉલ—બંધ,  કરો।"),
    ("फोन काट दो", "जी।फोन\tकाट—दो!"),
    ("CAFÉ calls", "No more cafe\u0301 calls."),
    ("Straße", "STRASSE"),
])
def test_verbatim_quote_after_nfc_casefold_and_punctuation(quote, text):
    assert read_caller_request(decision("end_call", evidence=quote), text).accepted


@pytest.mark.parametrize("quote,text", [("કરો", "કરી"), ("ab", "ａｂ"), ("hang up", "hang it up")])
def test_vowel_marks_compatibility_characters_and_extra_words_are_distinct(quote, text):
    assert read_caller_request(decision("end_call", evidence=quote), text).reason == "evidence_not_in_turn"


@pytest.mark.parametrize("text", ["फोन मत काटो", "Please don't hang up now"])
def test_negation_in_the_whole_turn_beats_an_affirmative_quote(text):
    assert hangup_negated(text) and not detect_hangup(text)
    proposal = decision("end_call", evidence=text.split()[-1])
    assert read_caller_request(proposal, text) == ("end_call", False, "negated")
    proposal.signal = "hold"
    assert read_caller_request(proposal, text) == ("end_call", False, "hold_signal")


def test_report_guard_stays_on_the_fast_path_only():
    text = "मैं बोल रहा हूँ फोन काट दो"
    assert not detect_hangup(text) and not hangup_negated(text)
    assert read_caller_request(decision("end_call", evidence="फोन काट दो"), text).accepted


@pytest.mark.parametrize("suffix,reason", [
    ("", "accepted"), ("I cannot wait.", "counter_negated"),
    ("Number 5647", "counter_answer_digits"), ("I'm back!", "counter_caller_back"),
])
def test_wait_uses_counter_evidence_from_the_whole_turn(suffix, reason):
    proposal = decision("wait", evidence="One moment", explicit=False)
    assert read_caller_request(proposal, "One moment. " + suffix) == ("wait", reason == "accepted", reason)


def test_temporary_restriction_is_not_revocation():
    text = "Do not call me today"
    assert not_now_call_request(text) and not detect_do_not_call(text)
    proposal = decision("stop_calling", evidence="Do not call me")
    assert read_caller_request(proposal, text) == ("stop_calling", False, "not_now")


def test_first_refusal_wins_even_with_multiple_conflicts():
    proposal = decision("end_call", evidence="other turn", about="your_question", explicit=False,
                        scope="injection_attempt", needs_clarification=True, confidence=.4, signal="callback")
    request = proposal.caller_request
    assert read_caller_request(proposal, QUOTE).reason == "evidence_not_in_turn"
    request.evidence = QUOTE
    assert read_caller_request(proposal, QUOTE).reason == "about_your_question"
    request.about = "this_call"
    assert read_caller_request(proposal, QUOTE).reason == "bare_request"
    request.explicit = True
    assert read_caller_request(proposal, QUOTE).reason == "injection_attempt"
    proposal.scope = "in_scope"
    assert read_caller_request(proposal, QUOTE).reason == "needs_clarification"
    proposal.needs_clarification = False
    assert read_caller_request(proposal, QUOTE).reason == "low_confidence"
    proposal.confidence = .6
    assert read_caller_request(proposal, QUOTE).reason == "callback_signal"


@pytest.mark.parametrize("fast", [True, False])
@pytest.mark.parametrize("response", [True, False])
def test_measured_request_lines_and_placement_in_both_layouts(fast, response):
    # The two measured lines in Step L23 are wording-sensitive.
    lines = GoalEngine(fast_output=fast, include_response_text=response)._build_system().splitlines()
    output, = [line for line in lines if line.startswith("Only when the caller explicitly asks")]
    rule, = [line for line in lines if line.startswith("- caller_request:")]
    assert lines[lines.index(output) - 1].startswith("Only for an explicit correction,")
    assert lines[lines.index(rule) + 1].startswith("- floor_request:")
    assert lines[lines.index(rule) + 2].startswith("- scope: classify against")
    assert sha256(output.encode()).hexdigest() == "f7fe2529cee42dbc365136e0cffe51ad2ffcad2cb7274047bf245b7fa8fa5bc7"
    assert sha256(rule.encode()).hexdigest() == "3dffd84a31d4f77d2b221b20875ce1b33d59e2ebd3541ecdc66c1aa849e9ff16"
