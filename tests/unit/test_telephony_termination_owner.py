"""Termination ownership on the admitted call, including a duplicate media connection."""

from unittest.mock import AsyncMock

import pytest

from shared import compliance, guardrails
from shared.bot_config import ResolvedBotConfig
from voice_runtime import app
from voice_runtime.recording import SessionRecorder


class AdmissionObserved(Exception):
    """Stop the call at the admission checkpoint before media or external I/O."""


@pytest.mark.parametrize(("provider", "expected_events"), [
    ("twilio", ["twilio"]),
    ("plivo", ["plivo"]),
    ("telnyx", ["telnyx"]),
    ("freeswitch", []),
    ("exotel", []),
    ("vaani", []),
])
async def test_termination_owner_event_on_admission(monkeypatch, provider, expected_events):
    config = ResolvedBotConfig(
        tenant_id="test", bot_id="test-bot", bot_name="Test", version="1", published=True,
    )
    session_id = f"termination-test-{provider}"
    session = {"tenant_id": config.tenant_id, "bot_id": config.bot_id, "channel": "phone"}
    retry_socket = AsyncMock()
    monkeypatch.setattr(app, "_active_sessions", {})
    monkeypatch.setattr(app.get_settings(), "voice_worker_concurrency", 2)
    monkeypatch.setattr(app, "update_voice_session", AsyncMock())
    monkeypatch.setattr(app, "resolve_bot_config", AsyncMock(return_value=config))

    async def load_policy_fixture(loader, *args):
        if loader is guardrails.load_effective_guardrails_sync:
            return guardrails.EffectiveGuardrails()
        assert loader is compliance.load_active_policies_sync
        return []

    monkeypatch.setattr(app.asyncio, "to_thread", load_policy_fixture)

    async def observe_admission(recorder, kind, data):
        if kind == "guardrails_loaded":
            await app._run_call(retry_socket, session_id, session, telephony_provider=provider)
            raise AdmissionObserved(recorder)

    monkeypatch.setattr(SessionRecorder, "_persist_event", observe_admission)
    try:
        with pytest.raises(AdmissionObserved) as observed:
            await app._run_call(AsyncMock(), session_id, session, telephony_provider=provider)
    finally:
        guardrails.release_session_engine(session_id)

    retry_socket.close.assert_awaited_once_with(code=4409, reason="session already active")
    (recorder,) = observed.value.args
    assert [
        event["provider"] for event in recorder.events
        if event["kind"] == "telephony_termination_unowned"
    ] == expected_events
