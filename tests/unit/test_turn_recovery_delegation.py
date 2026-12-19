"""Pin the two legacy recovery bodies and their ConversationBrain entry points."""

import hashlib
import inspect
from textwrap import dedent
from unittest.mock import AsyncMock

import pytest

from voice_runtime import turn_recovery
from voice_runtime.brain import ConversationBrain


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "result"), [
    ("resume_missing_stt_final", False),
    ("resume_missing_stt_final", True),
    ("maybe_resume_interrupted_reply", None),
])
async def test_brain_awaits_recovery_with_itself(monkeypatch, method, result):
    brain = ConversationBrain.__new__(ConversationBrain)
    delegate = AsyncMock(return_value=result)
    monkeypatch.setattr(turn_recovery, method, delegate)

    assert await getattr(brain, "_" + method)() is result
    delegate.assert_awaited_once_with(brain)


# cefe20f8 brain.py, inclusive lines 5283–5330 and 5994–6020 respectively.
# The pins include comments and final newlines, with only the self identifier renamed.
# ``resume_missing_stt_final`` was then changed on purpose (Sarvam realtime
# repair, review round 4): a recovery waits for the reply that was already
# being produced when the speech was lost, instead of taking it for a
# replacement response. The legacy path (nothing waited for) is unchanged.
# Round 5: spending or superseding the recovery also drops the report it
# was kept with, so later evidence cannot bring it back. Round 6: a reply
# saved since the report replaces it, speech going on sets it aside, and a
# realtime recovery is spoken only after results already received are in.
# Round 7: it also waits while a final is being re-read. Round 8: words
# already in hand at the report (older speech) are answered first; they and
# the reply for them wait in front of the recovery instead of replacing it.
# Round 9: that exemption belongs to the reply their dispatch starts
# (older_reply) and ends when the words are let go unanswered.
@pytest.mark.parametrize(("function", "expected"), [
    (turn_recovery.resume_missing_stt_final, "e2a72bcb84262fad67609a43607648e987df707c470de992e9f0892d802b41d4"),
    (turn_recovery.maybe_resume_interrupted_reply, "e5a7c59a5bc2fab499e36889c5afd6f35f87a43b254c52e998e69b1c2bc610b5"),
])
def test_recovery_body_matches_original(function, expected):
    _, body = inspect.getsource(function).split("\n", 1)
    assert hashlib.sha256(dedent(body).encode("utf-8")).hexdigest() == expected
