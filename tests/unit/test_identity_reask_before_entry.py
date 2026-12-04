from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from shared.bot_config import ResolvedBotConfig
from shared.turn_detection import resolve_tenant_turn_detection, tenant_turn_detection_payload
from voice_runtime import pipeline
from voice_runtime.identity_confirmation import IdentityConfirmation


SETTING = "identity_reask_before_entry_enabled"


def test_caller_identity_toggle_is_off_in_both_profiles_and_transports():
    payload = tenant_turn_detection_payload(None)
    sections = [section["id"] for section in payload["sections"]]
    assert sections[sections.index("no_response") + 1] == "caller_identity"
    field = next(field for field in payload["fields"] if field["key"] == SETTING)
    assert (field["group"], field["section"], field["input"]) == ("turn_detection", "caller_identity", "toggle")
    for mode in ("system_default", "recommended"):
        effective = resolve_tenant_turn_detection({"mode": mode})
        for transport in ("browser", "telephony"):
            assert effective[transport]["turn_detection"][SETTING] == 0.0


@pytest.mark.parametrize(("transport", "expected"), [("browser", True), ("telephony", False)])
def test_pipeline_passes_transport_identity_toggle_to_brain(monkeypatch, transport, expected):
    config = ResolvedBotConfig(
        tenant_id="test", bot_id="test", bot_name="test", version="1", published=True,
        stt={"provider": "stub"}, turn_detection=resolve_tenant_turn_detection({
            "mode": "custom", "overrides": {"browser": {"turn_detection": {SETTING: 1.0}}},
        }),
    )
    for factory in ("build_stt_service", "build_tts_service", "build_llm_provider",
                    "build_latency_filler", "build_batch_transcriber"):
        monkeypatch.setattr(pipeline, factory, Mock(return_value=None))

    class BrainConstructed(Exception):
        pass

    constructor = Mock(side_effect=BrainConstructed)
    monkeypatch.setattr(pipeline, "ConversationBrain", constructor)
    with pytest.raises(BrainConstructed):
        pipeline.build_voice_pipeline(
            config=config, transport=Mock(), transport_kind=transport, use_vad=False,
            recorder=SimpleNamespace(session_id="test"),
        )
    assert constructor.call_args.kwargs["identity_reask_before_entry"] is expected


def test_new_call_has_its_own_unspent_identity_reask():
    previous = IdentityConfirmation(mode="standard", reask_before_entry=True)
    assert previous.entry_reask_used is False
    previous.entry_reask_used = True
    current = IdentityConfirmation(mode="standard")
    assert current.reask_before_entry is False
    assert current.entry_reask_used is False
