"""Synthetic rule-S examples. The context uses the real legacy short-word reader."""

from types import SimpleNamespace

import pytest

from shared.orchestration.deterministic_answers import directed_stop_only
from tests.unit.test_turn_decisions import MS, Script
from voice_runtime.brain import ConversationBrain
from voice_runtime.turn_context import BrainTurnContext
from voice_runtime.turn_decisions import SpeechSpan, short_word_decision


class StubBrain:
    _closing = False
    _bot_speaking = _reply_audio_started = True
    _reply_marker = 1
    _caller_level = _audio_gate = _identifier_capture = None
    _pending_hub_edges = _pending_hub_options = _reply_nodes = ()
    _open_turn = SimpleNamespace(text=None, workflow_side_effects=False)

    _short_barge_in_context = ConversationBrain._short_barge_in_context
    _attention_only_turn = staticmethod(ConversationBrain._attention_only_turn)
    _presence_check_only = staticmethod(ConversationBrain._presence_check_only)
    _bare_yes_no_turn = ConversationBrain._bare_yes_no_turn

    def __init__(self, ask="none", probe=False, heard=True):
        self.ask = SimpleNamespace(kind=ask, question="Synthetic question?" if ask != "none" else "", options=())
        self._hearing_probe_pending = {} if probe else None
        self._reply_heard = heard

    def _pending_ask(self):
        return self.ask


@pytest.mark.parametrize(("text", "ask", "probe", "expected"), [
    ("stop", "none", False, "stop"), ("rukiye", "none", False, "stop"), ("बस", "none", False, "stop"),
    ("hello", "none", False, "contact"), ("हेलो हेलो", "choice", False, "contact"),
    ("सुनिए", "none", False, "contact"), ("hello ji", "choice", False, "contact"),
    ("haan", "yes_no", False, "answer"), ("nahi", "yes_no", False, "answer"),
    ("haan", "none", False, None), ("hello", "none", True, "answer"), ("boliye", "choice", False, None),
])
def test_refined_snapshot_classes(text, ask, probe, expected):
    context = BrainTurnContext(StubBrain(ask, probe)).snapshot(text)
    assert context.short_word_class == expected
    assert not context.unknown


def test_unheard_binary_ask_does_not_grant_an_answer():
    assert BrainTurnContext(StubBrain("yes_no", heard=False)).snapshot("haan").short_word_class is None


def test_directed_stop_takes_precedence_over_probe_and_contact_predicates():
    brain = StubBrain(probe=True)

    def unexpected(_):
        raise AssertionError("lower-priority predicate called")

    brain._presence_check_only = brain._attention_only_turn = unexpected
    snapshot = BrainTurnContext(brain).snapshot("wait")
    assert snapshot.short_word_class == "stop" and not snapshot.unknown


@pytest.mark.parametrize(("text", "matches"), [
    *((w, True) for w in ("stop", "wait", "ruko", "rukiye", "rukie", "रुको", "रुकिए", "रुकिये", "बस")),
    ("  WAit…!? ", True), (" रुकिए। ", True),
    *((w, True) for w in ("wait please", "stop,", "bas")),
    *((w, False) for w in ("stopping", "nonstop", "hello", "")),
])
def test_directed_stop_pattern_matches_real_brain_branch(text, matches):
    brain = StubBrain()
    assert directed_stop_only(text) == matches
    assert (ConversationBrain._short_barge_in_context(brain, text) == "attention") == matches


def test_contact_never_claims_the_short_word_floor():
    span = SpeechSpan("vad", 1, 0)
    assert short_word_decision("contact", span, True) == "no_candidate"
    for word_class in ("stop", "answer", "attention"):
        assert short_word_decision(word_class, span, True) == "accept"
        assert short_word_decision(word_class, None, True) == "no_candidate"
        assert short_word_decision(word_class, span, False) == "no_candidate"


def overlap():
    script = Script()
    script.push("generation_open", 0)
    script.push("vad_start", MS)
    return script


@pytest.mark.parametrize(("text", "ask", "reason", "candidate", "outcome"), [
    ("hello", "none", "contextual short final (attention)", "overruled", "legacy_accept_overruled"),
    ("hello", "choice", None, "none", "agree_continue"),
    ("hello hello", "choice", "transcript (2 words >= 2)", "overruled", "legacy_accept_overruled"),
    ("rukiye", "none", "contextual short final (attention)", "accept", "agree_accept"),
    ("rukiye", "none", None, "accept", "v2_only_accept"),
])
def test_final_compared_to_legacy(text, ask, reason, candidate, outcome):
    script = overlap()
    word_class = BrainTurnContext(StubBrain(ask)).snapshot(text).short_word_class
    script.words("final", 2 * MS, text, word_class, ask_kind=ask)
    if reason:
        script.push("legacy_accept", 3 * MS, events=[{"kind": "barge_in_confirmed", "reason": reason}])
    decision, = script.end(4 * MS)
    assert (decision["candidate"], decision["outcome"]) == (candidate, outcome)
    if candidate == "overruled":
        assert decision["candidate_at_ns"] is None and decision["delay_ms"] is None


@pytest.mark.parametrize("reason", ["sustained VAD speech >= 0.8s", "bot stopped during gated speech"])
@pytest.mark.parametrize("contact_before", [False, True])
def test_vad_and_bot_stop_accepts_survive_contact(reason, contact_before):
    script = overlap()
    if contact_before:
        script.words("interim", 2 * MS, "hello", "contact")
    script.push("legacy_accept", 3 * MS, events=[{"kind": "barge_in_confirmed", "reason": reason}])
    script.words("final", 4 * MS, "hello", "contact")
    decision, = script.end(5 * MS)
    assert decision["outcome"] == "legacy_accept_no_veto"


@pytest.mark.parametrize(("at", "expected"), [
    (2 * MS, "legacy_accept_no_veto"), (4 * MS, "legacy_accept_overruled"),
])
def test_contact_interim_mixed_with_other_speech(at, expected):
    script = overlap()
    reason = "interim transcript (2 words >= 2, stable over 2 updates, VAD 0.3s)"
    script.words("interim", MS, "hello hello", "contact")
    if at < 3 * MS:
        script.words("final", at, "synthetic content", None)
    script.push("legacy_accept", 3 * MS)
    if at > 3 * MS:
        script.words("final", at, "synthetic content", None)
    # Reason can be read later. The input evidence stays pinned to the accept.
    script.push("generation_close", 5 * MS, events=[{"kind": "barge_in_confirmed", "reason": reason}])
    decision, = script.decisions
    assert decision["outcome"] == expected


def test_contact_first_seen_after_accept_at_same_timestamp_cannot_overrule():
    script = overlap()
    script.push("legacy_accept", 2 * MS, events=[{"kind": "barge_in_confirmed", "reason": "transcript (2 words >= 2)"}])
    script.words("final", 2 * MS, "hello hello", "contact")
    decision, = script.end(3 * MS)
    assert decision["outcome"] == "legacy_accept_no_veto"
