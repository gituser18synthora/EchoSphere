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
def test_snapshot_drops_retired_option_and_source(source):
    config = ResolvedBotConfig("paper", "ink", "Workshop", "v1", True,
                               human_speech={KEY: True},
                               human_speech_sources={} if source is None else {KEY: source})
    legacy = asdict(config)
    if source is None:
        legacy.pop("human_speech_sources")
    restored = ResolvedBotConfig.from_json(json.dumps(legacy))
    assert KEY not in restored.human_speech and KEY not in restored.human_speech_sources
    assert KEY not in config.to_json()
    assert config.human_speech[KEY] is True


@pytest.mark.parametrize("text", ["P-I-N", "c. v. v.", "two lakhs", "five pm", "tomorrow"])
def test_critical_across_packs(text):
    planner = SpeechNaturalnessPlanner()
    for code in ("te", "kn", "ml", "ta", "gu"):
        assert planner.native_filler_context(code, text) == "critical"
        assert planner.native_filler_context(code, "spinning paper") == "ordinary"


@pytest.mark.parametrize("semantic", [True, False])
def test_paused_hub_guard_travels_with_question(monkeypatch, semantic):
    definition = {"id": "paper", "nodes": [
        {"id": "start", "kind": "start", "config": {"semanticSlots": "jeeves_address_v1"}},
        {"id": "slot", "kind": "intent", "config": {"semanticCapture": semantic, "elseIsAnswer": True,
                                   "captureVariable": "new_address"}},
    ]}
    graph = workflow_engine.build_definition_graph(definition, None)
    monkeypatch.setattr(workflow_engine, "load_workflow_definition", lambda *args: pytest.fail("late lookup"))
    hub = language_follow.pending_hub({
        **graph.hub_fields("slot", "te"),
        "source": "definition", "workflowId": "paper", "awaitingKind": "intent",
        "trace": ["slot"], "contextQuestion": True, "offScript": True,
    })
    question = language_follow.asked("Delivery?", hub=hub)
    brain = SimpleNamespace(_pending_workflow_question=question, _conversation_language="te-IN",
                            _config=SimpleNamespace(tenant_id="paper", bot_id="ink"),
                            _naturalness=SpeechNaturalnessPlanner())
    assert language_follow.native_field_pending(brain) is semantic
    assert language_follow.pending_hub({"source": "definition", "awaitingKind": "intent"})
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


def _plan_digest(module, code):
    """Fingerprint the 0a047441 switch-off catalog and complete seeded plans."""
    import hashlib
    import random

    options = module.ladder_cue_options(code, "hmm")
    rows = [options, module.ladder_cue_options(code, "wait"), module.default_cue_selection(code)]
    for saved in ({}, {code: {"primary": options[-1]["id"], "alternates": []}} if options else {}):
        planner = module.SpeechNaturalnessPlanner({
            "latency_filler_cue_selection": saved, "latency_cue_probability": 1,
            "tool_ack_probability": 1,
        }, rng=random.Random(19))
        rows.append(planner.cue_selection_for(code))
        for index, context in enumerate(sorted(module.LATENCY_CUE_CONTEXTS), 1):
            rows.append(vars(planner.plan_latency_cue(language=code, context=context, turn_index=index)))
            rows.append(planner.plan_early_ack(language=code, turn_index=index, context="answer", force=True))
            rows.append(vars(planner.plan_turn(language=code, turn_index=index, route_kind="tool",
                                               critical=True, critical_reason="tool_result",
                                               allow_safe_tool_preface=True)))
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


@pytest.mark.parametrize("code,expected", [
    ("bn", "777a8dcb4310a27ccbebc5bc1097cee04f1ba7c630da50a74c27d899d2ca2515"),
    ("en", "6d3ed07707c4abb4ba164b87ad8ae1bc78ac8107f062851e2efc1bf67fe8e386"),
    ("fr", "0c67a716fe9f3877099b507dbe1506a96f201e5cabd532d1b4ecd1d969d0ea9e"),
    ("hi", "e4a003413280d33300a585627577432df6ac128762e3a411628a5bf34516903c"),
    ("mr", "000c881cc16d964c6133a9a58b14c4f8d4ff69b7ecd731ef3d5c8dfb1a9f85fc"),
    ("or", "607772e9d5996ea112230bbf59321206c03d937d8f2ac425c5a3b27271a12631"),
    ("pa", "0bd12ae9b33706c8e809ea5c2ed9278ce7c088815d302da3eac4a170894328e7"),
    ("ur", "5bddd531adcb25396006b0f682ed78a72fec415051611a96a18eebe9e8394d2d"),
])
def test_non_pack_plans_match_switch_off_baseline(code, expected):
    from shared.orchestration import naturalness

    assert _plan_digest(naturalness, code) == expected


@pytest.mark.parametrize("languages", [["hi"], ["en"], ["hi", "en"], ["bn"], ["fr"]])
def test_non_pack_calls_keep_original_playback(languages):
    from tests.unit.test_latency_filler import make_brain, make_filler

    filler = make_filler()
    brain = make_brain(filler, languages=languages, language=languages[0])
    assert not language_follow.has_filler_pack(brain._config)
    assert filler.active_language is None


def test_legacy_bot_form_and_transfer_drop_only_retired_key():
    from backend.core.tenant_transfer import VoiceBotSetting, TenantSetting, dump_row, _coerce_values
    from backend.routers.bots import VoiceSettingsRequest

    saved = {"latency_filler_cue_selection": {"ml": {"primary": "confirm"}}}
    legacy = {KEY: "obsolete", **saved}
    assert VoiceSettingsRequest(humanSpeech=legacy).human_speech == saved
    for model in (VoiceBotSetting, TenantSetting):
        assert dump_row(model(human_speech=legacy))["human_speech"] == saved
        assert _coerce_values(model, {"human_speech": legacy})["human_speech"] == saved
    assert KEY in legacy
