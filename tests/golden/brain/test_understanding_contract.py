"""Exercise extraction boundaries through real, hermetic caller turns."""

from dataclasses import FrozenInstanceError, fields
from functools import wraps

import pytest

from tests.golden.brain import harness
from tests.golden.brain.cases import CASES
from voice_runtime.recording import TurnRecord
from voice_runtime.turn_understanding import TurnUnderstanding


async def test_real_turn_passes_only_frozen_values_to_understanding(monkeypatch):
    case = next(row for row in CASES if row["name"] == "comment_quoted_not_understood")
    captured = []
    original_run = TurnUnderstanding.run

    @wraps(original_run)
    async def capture_input(self, turn, ports):
        captured.append(turn)
        return await original_run(self, turn, ports)

    monkeypatch.setattr(TurnUnderstanding, "run", capture_input)
    await harness.replay_case(case)

    assert len(captured) == 1
    turn = captured[0]
    assert turn.text == case["text"]
    assert {field.name for field in fields(turn)} == {
        "text", "turn_timestamp", "audio_started_at", "completed_followup",
        "hold_trust_decision", "time_context_enabled",
    }
    with pytest.raises(FrozenInstanceError):
        turn.text = "A different caller turn"


async def test_blocked_turn_clears_existing_merge_record_before_safe_reply(monkeypatch):
    case = next(row for row in CASES if row["name"] == "matrix_guardrail_english_decision")
    safe_reply_entries = []
    original_builder = harness.make_agentic_brain

    def with_dispatch_record(**kwargs):
        brain = original_builder(**kwargs)
        original_handle = brain._handle_turn
        original_say = brain._say

        @wraps(original_handle)
        async def handle_with_record(text):
            brain._open_turn_record = TurnRecord(role="user", text=text)
            return await original_handle(text)

        @wraps(original_say)
        async def check_safe_reply_entry(*args, **kwargs):
            assert brain._open_turn_text is None
            assert brain._open_turn_record is None
            safe_reply_entries.append(True)
            return await original_say(*args, **kwargs)

        brain._handle_turn = handle_with_record
        brain._say = check_safe_reply_entry
        return brain

    monkeypatch.setattr(harness, "make_agentic_brain", with_dispatch_record)
    observed = await harness.replay_case(case)

    assert observed["caller_route"] == "guardrail"
    assert safe_reply_entries == [True]
