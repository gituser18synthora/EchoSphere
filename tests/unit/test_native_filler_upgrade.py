"""Synthetic old cache records and waiting questions across a rewind."""
from dataclasses import asdict
import json
from types import SimpleNamespace

import pytest

from shared.bot_config import ResolvedBotConfig
from shared.orchestration import workflow_engine
from shared.orchestration.naturalness import SpeechNaturalnessPlanner
from voice_runtime import language_follow

KEY = "native_acknowledgements"


@pytest.mark.parametrize("source", [None, "tenant", "platform", "unexpected", "bot"])
def test_snapshot_requires_bot_provenance_even_from_old_writer(source):
    config = ResolvedBotConfig("paper", "ink", "Workshop", "v1", True,
                               human_speech={KEY: True},
                               human_speech_sources={} if source is None else {KEY: source})
    legacy = asdict(config)
    if source is None:
        legacy.pop("human_speech_sources")
    assert ResolvedBotConfig.from_json(json.dumps(legacy)).human_speech[KEY] is (source == "bot")
    assert json.loads(config.to_json())["human_speech"][KEY] is (source == "bot")
    assert config.human_speech[KEY] is True


@pytest.mark.parametrize("text", ["P-I-N", "c. v. v.", "two lakhs", "five pm", "tomorrow"])
def test_critical_across_packs(text):
    planner = SpeechNaturalnessPlanner({KEY: True})
    for code in ("te", "kn", "ml", "ta", "gu"):
        assert planner.native_filler_context(code, text) == "critical"
        assert planner.native_filler_context(code, "spinning paper") == "ordinary"


@pytest.mark.parametrize("semantic", [True, False])
async def test_paused_hub_guard_travels_with_question(monkeypatch, semantic):
    definition = {"id": "paper", "nodes": [
        {"id": "start", "config": {"semanticSlots": "jeeves_address_v1"}},
        {"id": "slot", "config": {"semanticCapture": semantic, "elseIsAnswer": True,
                                   "captureVariable": "new_address"}},
    ]}
    monkeypatch.setattr(workflow_engine, "load_workflow_definition", lambda *args: definition)
    hub = language_follow.pending_hub("paper", {
        "source": "definition", "workflowId": "paper", "awaitingKind": "intent",
        "trace": ["slot"], "contextQuestion": True, "offScript": True,
    })
    question = language_follow.asked("Delivery?", hub=hub)
    brain = SimpleNamespace(_pending_workflow_question=question, _conversation_language="te-IN",
                            _config=SimpleNamespace(tenant_id="paper", bot_id="ink"),
                            _naturalness=SpeechNaturalnessPlanner({KEY: True}))
    assert await language_follow.check_native_field(brain) is semantic
    brain._pending_workflow_question = language_follow.asked("Paper?")
    assert not language_follow.native_field_pending(brain)
    brain._pending_workflow_question = question
    assert language_follow.native_field_pending(brain) is semantic


@pytest.mark.parametrize("grant", [True, False, "legacy"])
def test_old_tenant_form_strips_permission_before_validation(grant):
    from backend.routers.tenants import TenantSettingsRequest

    original = {KEY: grant, "filler_words": True}
    form = TenantSettingsRequest(displayName="Workshop", humanSpeech=original)
    assert form.human_speech == {"filler_words": True}
    assert original[KEY] == grant
    assert TenantSettingsRequest(displayName="Workshop").human_speech is None
