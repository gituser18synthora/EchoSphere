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
        "confirm": "confirm", "minConfidence": consent_gate.DEFAULT_MIN_CONFIDENCE,
        "confirmMinConfidence": consent_gate.DEFAULT_CONFIRM_MIN_CONFIDENCE}
    assert consent_gate.rule(
        {"consent": {"confirm": "confirm", "question": "answer", "unconfirmed": "gone", "minConfidence": 0.9}}, ids,
    ) == {"confirm": "confirm", "question": "answer", "minConfidence": 0.9,
          "confirmMinConfidence": consent_gate.DEFAULT_CONFIRM_MIN_CONFIDENCE}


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


# ── 2026-12-26: a yes beside the request, the confirming question, quiet words ──

NO_MODEL = {**HEARD, "decided": False, "confidence": None}


@pytest.mark.parametrize("text", ["yes connect me", "ok, connect me", "haan ji connect me", "ठीक है, connect me"])
def test_a_yes_beside_the_callers_own_request_is_consent_without_any_model(text):
    verdict = judge(text, hits=[REQUEST], requested_to=None, signal=None, evidence=NO_MODEL)
    assert verdict == consent_gate.Verdict(True, "yes_and_request", None)


def test_a_yes_beside_the_request_is_still_what_the_decision_must_not_contradict():
    assert judge("yes connect me", hits=[REQUEST], requested_to="polite").reason == "decision_disagrees"


@pytest.mark.parametrize("text, reason", [
    ("yes connect me to whoever it is tomorrow", "request_not_confirmed"),     # more was said
    ("yes connect me?", "request_not_confirmed"),                              # asked, not said
    ("no connect me", "mixed_answer"),
    ("connect me", "request_not_confirmed"),                                   # the request alone
])
def test_anything_else_beside_them_leaves_the_request_to_the_decision(text, reason):
    assert judge(text, hits=[REQUEST], requested_to=None, signal=None, evidence=NO_MODEL).reason == reason


def test_at_the_confirming_question_the_request_alone_need_not_be_as_sure():
    unsure = {**HEARD, "confidence": 0.58}
    assert judge("connect me", hits=[REQUEST], evidence=unsure).reason == "low_confidence"
    assert judge("connect me", hits=[REQUEST], hub="confirm", evidence=unsure) == consent_gate.Verdict(
        True, "own_request", None)
    # ... with other words around it, it is read as strictly as anywhere
    assert judge("connect me on whatsapp", hits=[REQUEST], hub="confirm", evidence=unsure).reason == "low_confidence"
    # ... and never without the decision reading it the same way
    assert judge("connect me", hits=[REQUEST], hub="confirm", requested_to="polite").reason == "request_not_confirmed"
    assert judge("connect me", hits=[REQUEST], hub="confirm", evidence={**HEARD, "confidence": 0.3}).reason == "low_confidence"


def test_the_request_alone_at_the_confirming_question_stands_when_no_decision_read_the_turn():
    """The model failed or ran out of time. The caller was asked the short
    question and answers it with the request itself."""
    unread = {**HEARD, "decided": False, "confidence": None}
    assert judge("connect me", hits=[REQUEST], hub="confirm", requested_to=None, signal=None,
                 evidence=unread) == consent_gate.Verdict(True, "request_to_confirm", None)
    # At the first question the same words are confirmed first, as before.
    assert judge("connect me", hits=[REQUEST], requested_to=None, signal=None,
                 evidence=unread) == consent_gate.Verdict(False, "request_not_confirmed", "confirm")
    # With anything beside it, with a no, as a question, or unheard: not consent.
    for text in ("connect me later maybe", "do not connect me", "connect me?"):
        assert not judge(text, hits=[REQUEST], hub="confirm", requested_to=None, signal=None, evidence=unread).clear
    assert not judge("connect me", hits=[REQUEST], hub="confirm", requested_to=None, signal=None,
                     evidence={**unread, "heard": False}).clear
    # A decision that did read the turn and disagrees still stands.
    assert judge("connect me", hits=[REQUEST], hub="confirm", requested_to="polite").reason == "request_not_confirmed"


def test_a_hello_does_not_hide_a_leaning_reply_and_a_courtesy_word_alone_is_none():
    from shared.orchestration.deterministic_answers import leans_yes, yes_beside_hello
    assert leans_yes("हलो। जी, डॉक्टर।") and leans_yes("जी, डॉक्टर।") and leans_yes("ठीक है।")
    assert not leans_yes("हेलो जी") and not leans_yes("accha ji") and not leans_yes("हलो। कौन?")
    assert yes_beside_hello("हेलो। हाँ।") == "हाँ" and yes_beside_hello("जी मैम। Hello")
    assert yes_beside_hello("हाँ, हेलो") and yes_beside_hello("hello haan ji")
    for text in ("हेलो", "हेलो हेलो", "हेलो, हाँ बोलिए", "हाँ हेलो?", "हाँ", "हेलो नहीं", "हेलो, डॉक्टर"):
        assert yes_beside_hello(text) == "", text


def test_the_words_that_bring_a_call_back_to_the_confirming_question_do_not_answer_it():
    back = {**HEARD, "reopened": True, "came_back": True}
    for text, hits in (("yes", []), ("connect me", [REQUEST])):
        assert judge(text, hits=hits, hub="confirm", evidence=back) == consent_gate.Verdict(
            False, "after_closing", "confirm")
    assert judge("yes", hub="confirm", evidence={**HEARD, "reopened": True}).clear      # the answer to it


def test_a_quiet_yes_gets_the_confirming_question_and_its_answer_is_read_like_any_other():
    quiet = {**HEARD, "quiet": True}
    assert judge("yes", evidence=quiet) == consent_gate.Verdict(False, "quiet_voice", "confirm")
    assert judge("yes", hub="confirm", evidence=quiet) == consent_gate.Verdict(True, "plain_yes", None)
    # what the words themselves say comes first
    assert judge("already done", hits=[REFUSAL], evidence=quiet) == consent_gate.Verdict(False, "other_answer", "polite")


def test_a_reply_the_flow_only_leans_on_is_never_clear():
    def leaning(text, **kw):
        return consent_gate.judge(
            text=text, hub=kw.get("hub", "offer"), target="handover", gate=GATE, hits=[], requested_to=None,
            signal=None, evidence=kw.get("evidence", NO_MODEL), ends={"polite", "later"}, leaning=True)

    assert leaning("ok") == consent_gate.Verdict(False, "leaning_yes", "confirm")
    assert leaning("hello yes") == consent_gate.Verdict(False, "leaning_yes", "confirm")
    assert leaning("ok", evidence={**NO_MODEL, "heard": False}).reason == "offer_not_heard"
    assert leaning("ok", evidence={**NO_MODEL, "voice": False}).reason == "not_the_caller"


def test_the_flow_names_its_confirming_question():
    flow = {"nodes": [{"id": "s", "kind": "start", "config": {"finalClose": True}},
                      {"id": "q", "kind": "intent", "config": {}}, {"id": "c", "kind": "intent", "config": {}},
                      {"id": "h", "kind": "handover", "config": {"consent": {"confirm": "c"}}}],
            "edges": [{"id": "e1", "from": "q", "to": "h", "label": "connect me"},
                      {"id": "e2", "from": "c", "to": "h", "label": "connect me/go ahead"}]}
    assert _consent_declarations(flow) == {
        "consentGate": True, "consentConfirm": ["c"], "consentWords": ["connect me", "go ahead"],
        # the go-ahead answers the confirming question and nothing else
        "closeFinal": {"requestWords": ["connect me"]}}
