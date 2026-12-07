"""Identity answers during a re-ask and deferred answers across a caller's wait."""

import pytest

from shared.orchestration.identity_confirmation import STRICT
from tests.unit.test_midday_call_review_runtime import GOODBYE, SMS_STEPS, _cut, _events, _said, _sms_call
from tests.unit.test_workflow_identity_coherence import CONTACT, QUESTION, brain_with_engine, engine
from voice_runtime.frames import ReplyTTSCompleteFrame
from voice_runtime.identity_confirmation import identity_reask


@pytest.mark.parametrize(("previous_ask", "reason", "text", "signal", "repeat"), [
    (True, "early_cut", "हाँ बोल रहा हूँ।", "affirm", False),
    (True, "early_cut", "हाँ", "affirm", False),
    (True, "early_cut", "नहीं", "refusal", False),
    (True, "early_cut", "हेलो।", None, True),
    (False, "early_cut", "हाँ", "affirm", True),
    (False, "early_cut", "हाँ बोल रहा हूँ।", "affirm", True),
    (True, "question_not_started", "हाँ", "affirm", True),
])
async def test_guard_on_cut_identity_question(engine, previous_ask, reason, text, signal, repeat):
    workflow, source = engine
    brain, _ = brain_with_engine(workflow)
    try:
        brain._active_workflow = source["id"]
        brain._unheard_reply_guard = True
        if previous_ask:
            brain._identity.observe_bot("Welcome. " + QUESTION)
        rung = brain._identity.next_reask("hi-IN")
        brain._identity.observe_bot(rung)
        brain._note_unheard_reply(["identity"], 1.32, reason, rung)
        record = brain._unheard_reply
        assert record is not None
        brain._turn_counter += 1
        expected = record if repeat else None
        assert brain._take_unheard_reply(text, signal) is expected
        assert brain._unheard_reply is None
    finally:
        await brain.cleanup()


async def test_answer_at_start_of_workflow_identity_reask_confirms_once(engine):
    workflow, source = engine
    # The greeting and the authored workflow gate ask the same question in different words.
    rung = identity_reask(0, "hi-IN", "Gaurav")
    source["nodes"][1]["config"]["question"] = rung
    brain, _ = brain_with_engine(workflow, mode=STRICT)
    try:
        brain._active_workflow = source["id"]
        brain._unheard_reply_guard = True
        await brain._say(QUESTION)
        await brain._handle_turn("हाँ बोलो।")
        assert not brain._identity.confirmed
        assert _said(brain) == [QUESTION, rung]
        _cut(brain, 0.05)
        record = brain._unheard_reply
        assert record["reason"] == "early_cut" and record["text"] == rung
        assert record["nodes"] == ("identity",)
        assert record["played"] == pytest.approx(0.05, abs=0.01)

        await brain._handle_turn("हाँ बोल रहा हूँ।")
        assert brain._identity.confirmed
        assert brain._recorder.workflow_slots["identity_answer"] == "yes"
        assert "contact_answer" not in brain._recorder.workflow_slots
        assert _said(brain) == [QUESTION, rung, "This is the call introduction. " + CONTACT]
        assert not _events(brain, "unheard_reply_not_answered")
    finally:
        await brain.cleanup()


@pytest.mark.parametrize("extend_wait", [False, True], ids=["hold", "hold-ack-and-second-hold"])
async def test_wait_preserves_the_unheard_reply_until_the_go_ahead(monkeypatch, extend_wait):
    brain = await _sms_call(monkeypatch, guard=True)
    try:
        _cut(brain, 0.9)
        record = brain._unheard_reply
        assert record["reason"] == "early_cut" and record["text"] == SMS_STEPS
        await brain._handle_turn("एक मिनट रुकिए।")
        assert len(_events(brain, "hold_acknowledged")) == 1
        assert brain._unheard_reply == dict(record, turn=brain._turn_counter)
        if extend_wait:
            await brain._handle_turn("हाँ।")
            assert len(_events(brain, "hold_ack_reply_ignored")) == 1
            assert brain._unheard_reply == dict(record, turn=brain._turn_counter)
            await brain._handle_turn("एक मिनट रुकिए।")
            assert len(_events(brain, "hold_extended")) == 1
            assert len(_events(brain, "hold_acknowledged")) == 1
            assert brain._unheard_reply == dict(record, turn=brain._turn_counter)
        assert not _events(brain, "unheard_reply_not_answered")
        before = _said(brain)
        assert before.count(SMS_STEPS) == 1
        await brain._handle_turn("हाँ बोलो।")
        assert _said(brain) == [*before, SMS_STEPS]
        event, = _events(brain, "unheard_reply_not_answered")
        assert event["nodes"] == ["n_sms"] and event["reason"] == "early_cut"
        assert brain._unheard_reply is None
    finally:
        await brain.cleanup()


async def test_answer_after_playout_advances_the_workflow(monkeypatch):
    brain = await _sms_call(monkeypatch, guard=True)
    try:
        brain._on_reply_tts_complete(ReplyTTSCompleteFrame(marker=brain._reply_marker))
        assert brain._reply_heard and brain._unheard_reply is None
        before = _said(brain)
        await brain._handle_turn("नहीं")
        assert _said(brain) == [*before, GOODBYE]
        assert not _events(brain, "unheard_reply_not_answered")
    finally:
        await brain.cleanup()
