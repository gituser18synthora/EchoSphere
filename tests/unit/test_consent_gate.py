"""The consent rule of a handover step, as a pure function (2026-12-26)."""

import pytest

from shared.orchestration import consent_gate
from shared.orchestration.workflow_engine import _consent_declarations

GATE = {"confirm": "confirm", "question": "answer", "unconfirmed": "later", "minConfidence": 0.85}
HEARD = {"heard": True, "voice": True, "reopened": False, "decided": True, "confidence": 0.95}
REQUEST = ("connect me", "handover")
REFUSAL = ("already done", "polite")
CLINIC = ("which doctor", "clinic")


def judge(text, *, hits=(), hub="offer", requested_to="handover", signal="affirm", evidence=HEARD):
    return consent_gate.judge(
        text=text, hub=hub, target="handover", gate=GATE, hits=list(hits), requested_to=requested_to,
        signal=signal, evidence=evidence, ends={"polite", "later"})


def test_a_handover_without_the_key_has_no_rule():
    ids = {"confirm", "later", "answer"}
    assert consent_gate.rule({}, ids) is None and consent_gate.rule({"consent": True}, ids) is None
    assert consent_gate.rule({"consent": {"confirm": "missing"}}, ids) is None      # asks nothing it cannot ask
    assert consent_gate.rule({"consent": {"confirm": "confirm"}}, ids) == {
        "confirm": "confirm", "minConfidence": consent_gate.DEFAULT_MIN_CONFIDENCE}
    assert consent_gate.rule(
        {"consent": {"confirm": "confirm", "question": "answer", "unconfirmed": "gone", "minConfidence": 0.9}}, ids,
    ) == {"confirm": "confirm", "question": "answer", "minConfidence": 0.9}


def test_a_flow_that_declares_nothing_adds_nothing_to_its_result():
    plain = {"nodes": [{"id": "s", "kind": "start", "config": {}}, {"id": "h", "kind": "handover", "config": {}}],
             "edges": [{"id": "e", "from": "s", "to": "h", "label": "connect me"}]}
    assert _consent_declarations(plain) == {}
    assert _consent_declarations({"nodes": [], "edges": []}) == {}


def test_a_plain_yes_to_an_offer_that_was_heard_is_consent_without_any_model():
    verdict = judge("yes", requested_to=None, signal=None, evidence={**HEARD, "decided": False, "confidence": None})
    assert verdict == consent_gate.Verdict(True, "plain_yes", None)


@pytest.mark.parametrize("evidence, reason", [
    ({**HEARD, "heard": False}, "offer_not_heard"),
    ({**HEARD, "voice": False}, "not_the_caller"),
    ({**HEARD, "reopened": True}, "after_closing"),
    ({}, "offer_not_heard"), (None, "offer_not_heard"),          # evidence that is missing counts against consent
])
def test_a_yes_the_audio_does_not_support_is_confirmed_first(evidence, reason):
    assert judge("yes", evidence=evidence) == consent_gate.Verdict(False, reason, "confirm")


def test_a_yes_the_model_reads_as_another_answer_is_confirmed_first():
    assert judge("yes", requested_to="polite").reason == "decision_disagrees"


def test_the_callers_own_request_needs_the_model_to_read_it_the_same_way():
    assert judge("please connect me now", hits=[REQUEST]) == consent_gate.Verdict(True, "own_request", None)
    assert judge("please connect me now", hits=[REQUEST], requested_to=None, signal="agent_request").clear
    for evidence, requested_to, reason in (
        ({**HEARD, "decided": False}, "handover", "request_not_confirmed"),     # no model read this turn
        (HEARD, "polite", "request_not_confirmed"),                             # it read another answer
        ({**HEARD, "confidence": 0.6}, "handover", "low_confidence"),
        ({**HEARD, "confidence": None}, "handover", "low_confidence"),
    ):
        verdict = judge("please connect me now", hits=[REQUEST], requested_to=requested_to, evidence=evidence)
        assert verdict == consent_gate.Verdict(False, reason, "confirm")


def test_the_models_word_alone_is_never_consent():
    """No yes and no request in the caller's words: confidence does not help."""
    assert judge("hmm the thing", evidence={**HEARD, "confidence": 0.99}).reason == "no_clear_words"


def test_the_words_of_another_answer_win_over_what_the_model_made_of_the_turn():
    assert judge("that is already done", hits=[REFUSAL]) == consent_gate.Verdict(False, "other_answer", "polite")
    # ... but not over the caller's own plain yes, or their own request.
    assert judge("which doctor", hits=[CLINIC]).to == "clinic"
    assert judge("connect me, which doctor is it", hits=[REQUEST, CLINIC]).clear
    assert judge("connect me, no, already done", hits=[REQUEST, REFUSAL]).reason == "mixed_answer"


def test_a_question_is_answered_before_anything_is_asked():
    assert judge("for what?") == consent_gate.Verdict(False, "question", "answer")
    assert judge("connect me, will you?", hits=[REQUEST]).clear          # a request put as a question


def test_a_no_beside_the_request_is_not_consent_unless_the_author_wrote_it_into_the_request():
    assert judge("no connect me", hits=[REQUEST]).reason == "mixed_answer"
    pressed = ("connect me no", "handover")
    assert judge("connect me no", hits=[pressed]).clear


def test_at_the_confirmation_itself_nothing_is_asked_twice():
    assert judge("hmm the thing", hub="confirm") == consent_gate.Verdict(False, "no_clear_words", "later")
    assert judge("for what?", hub="confirm").to == "later"
    assert judge("yes", hub="confirm", evidence={**HEARD, "reopened": True}).clear
