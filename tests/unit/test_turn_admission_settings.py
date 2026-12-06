"""Admission parity against the storage and pipeline resolvers, without external I/O."""

from dataclasses import FrozenInstanceError, fields, replace
from hashlib import sha256
import json
import random
from unittest.mock import Mock

import pytest
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameProcessor

from shared.bot_config import ResolvedBotConfig
from shared.config import Settings, get_settings
from shared.turn_detection import (
    NOISE_GATE_RECOMMENDED,
    TURN_DETECTION_FIELDS,
    TURN_DETECTION_RECOMMENDED,
    TURN_DETECTION_SCHEMA_VERSION,
    resolve_tenant_turn_detection,
    resolve_tenant_turn_detection_layered,
    sanitize_tenant_turn_detection,
)
from voice_runtime import channel_profiles
from voice_runtime.channel_profiles import ChannelProfile, channel_profile_for, resolve_admission_settings
from voice_runtime.pipeline import build_voice_pipeline, resolve_noise_gate, resolve_turn_detection
from voice_runtime.recording import SessionRecorder


TRANSPORTS = ("browser", "telephony")
# Section 4.2's observed key names. Fixture values below are synthetic.
MANIFEST = {
    "turn_detection": set("""
        confidence start_secs stop_secs min_volume complete_endpoint short_reply_endpoint
        finalize_grace finalize_settle barge_in_vad_fallback_secs user_speech_timeout
        silence_prompt_seconds silence_retry_seconds barge_in_min_words barge_in_duck_enabled
        held_segment_guard_enabled unheard_reply_guard_enabled barge_in_commit_secs
        barge_in_require_transcript
    """.split()),
    "noise_gate": set("""
        min_speech_ms hangover_ms min_threshold_dbfs noise_margin_db echo_tail_ms preroll_ms
        echo_min_speech_ms
    """.split()),
}
ALL_KEYS = {
    "turn_detection": MANIFEST["turn_detection"] | set("""
        smart_turn smart_turn_threshold barge_in_meaningful_words transcript_playout_only
        tts_english_identifier_digits silence_max_prompts silence_hold_grace_seconds
        hold_trust_decision_enabled identity_reask_before_entry_enabled background_speech_guard
        background_start_protection background_quiet_failopen_enabled background_quiet_max_holds
        background_speech_margin_db background_bot_audio_allowance_db background_baseline_min_segments
        speaker_consistency_mode
    """.split()),
    "noise_gate": MANIFEST["noise_gate"] | {
        "enabled", "echo_margin_db", "echo_reference_mode", "echo_reference_max_lag_ms",
    },
}


def _config(value=None):
    return ResolvedBotConfig(
        tenant_id="test", bot_id="test", bot_name="Test", version="1", published=True,
        stt={"provider": "mock", "model": "test-stt", "api_key_reference": "env:TEST_STT_REF"},
        tts={"provider": "mock", "model": "test-tts", "api_key_reference": "env:TEST_TTS_REF"},
        llm={"provider": "mock"},
        turn_detection=resolve_tenant_turn_detection(value),
        turn_detection_profile=sanitize_tenant_turn_detection(value),
    )


@pytest.fixture
def settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "turn_policy", Settings.model_fields["turn_policy"].default)
    return settings


def _admit(config, transport, settings):
    return resolve_admission_settings(
        config, transport, settings=settings,
        legacy_turn=resolve_turn_detection(config, transport), legacy_gate=resolve_noise_gate(config, transport),
    )


def _check_parity(value, settings, case):
    config = _config(value)
    for transport in TRANSPORTS:
        mode, turn, gate, keys = resolve_tenant_turn_detection_layered(value, transport)
        oracle = config.turn_detection[transport]
        assert (turn, gate) == (oracle["turn_detection"], oracle["noise_gate"]), (case, transport)
        admission = _admit(config, transport, settings)
        assert (admission.basis, admission.mode, admission.tenant_keys) == ("layered", mode, keys), (case, transport)
        assert admission.policy_fallback_reason is None, (case, transport)
        assert admission.turn == resolve_turn_detection(config, transport) == turn, (case, transport)
        assert admission.noise_gate == resolve_noise_gate(config, transport) == gate, (case, transport)


@pytest.mark.parametrize("value", [
    None, {}, {"mode": "system_default"}, {"mode": "recommended"}, {"mode": "custom"},
    {"mode": "unknown"}, "not a profile",
])
def test_profile_shapes_match_both_legacy_resolvers(value, settings):
    _check_parity(value, settings, value)


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_every_field_in_isolation(transport, settings):
    exercised = {"turn_detection": set(), "noise_gate": set()}
    for field in TURN_DETECTION_FIELDS:
        group, key = field["group"], field["key"]
        values = (field["min"], field["max"], field["default"][transport], "bad", field["max"] + 1)
        for value in values:
            profile = {"mode": "custom", "overrides": {transport: {group: {key: value}}}}
            _check_parity(profile, settings, (transport, group, key, value))
        exercised[group].add(key)
    assert exercised == ALL_KEYS
    assert sum(map(len, exercised.values())) == 46


@pytest.mark.parametrize("overridden", [("telephony",), TRANSPORTS])
def test_observed_override_manifest(overridden, settings):
    overrides = {}
    for transport in overridden:
        groups = {group: {} for group in MANIFEST}
        for field in TURN_DETECTION_FIELDS:
            group, key = field["group"], field["key"]
            if key in MANIFEST[group]:
                groups[group][key] = field["max"]
        overrides[transport] = groups
        assert {group: set(values) for group, values in groups.items()} == MANIFEST

    expected = sorted(f"{group}.{key}" for group, keys in MANIFEST.items() for key in keys)
    assert len(expected) == 25
    profile = {"mode": "custom", "overrides": overrides}
    _check_parity(profile, settings, overridden)
    for transport in TRANSPORTS:
        assert list(_admit(_config(profile), transport, settings).tenant_keys) == (
            expected if transport in overridden else []
        )


def test_300_seeded_sparse_profiles(settings):
    rng = random.Random(20261206)
    for case in range(300):
        overrides = {}
        for transport in TRANSPORTS:
            groups = {}
            for field in rng.sample(TURN_DETECTION_FIELDS, rng.randrange(10)):
                low, high = field["min"], field["max"]
                if field["valueType"] == "boolean":
                    value = rng.choice([True, False])
                elif field["valueType"] == "integer":
                    value = rng.randint(int(low), int(high))
                else:
                    value = rng.uniform(low, high)
                groups.setdefault(field["group"], {})[field["key"]] = value
            overrides[transport] = groups
        _check_parity({"mode": "custom", "overrides": overrides}, settings, case)


def test_explicit_default_false_and_lower_bound(settings):
    defaults = channel_profile_for("telephony")
    profile = {"mode": "custom", "overrides": {"telephony": {
        "turn_detection": {"stop_secs": defaults.turn_defaults["stop_secs"], "barge_in_min_words": 0},
        "noise_gate": {"enabled": False},
    }}}
    admission = _admit(_config(profile), "telephony", settings)
    assert admission.tenant_keys == (
        "noise_gate.enabled", "turn_detection.barge_in_min_words", "turn_detection.stop_secs",
    )
    assert admission.turn["barge_in_min_words"] == admission.noise_gate["enabled"] == 0
    assert admission.turn["stop_secs"] == defaults.turn_defaults["stop_secs"]


@pytest.mark.parametrize(("mode", "override_turn", "override_gate"), [
    ("custom", True, False), ("custom", False, True), ("recommended", True, True),
])
def test_tenant_channel_and_recommended_precedence(settings, mode, override_turn, override_gate):
    base = channel_profile_for("telephony")
    turn = {**base.turn_defaults, "stop_secs": 0.8}
    gate = {**base.gate_defaults, "preroll_ms": 270.0}
    channel = ChannelProfile("test-channel", "telephony", turn, gate)
    profile = {"mode": mode, "overrides": {"telephony": {
        "turn_detection": {"stop_secs": 1.1} if override_turn else {},
        "noise_gate": {"preroll_ms": 410.0} if override_gate else {},
    }}}
    if mode == "recommended":
        turn, gate = TURN_DETECTION_RECOMMENDED["telephony"], NOISE_GATE_RECOMMENDED["telephony"]
    else:
        if override_turn:
            turn["stop_secs"] = 1.1
        if override_gate:
            gate["preroll_ms"] = 410.0
    admission = resolve_admission_settings(
        _config(profile), "telephony", settings=settings, legacy_turn=turn, legacy_gate=gate,
        channel_profile=channel,
    )
    assert admission.basis == "layered"
    assert admission.channel_profile == "test-channel"
    assert (admission.turn, admission.noise_gate) == (turn, gate)


def test_legacy_basis_for_old_snapshot_bot_stt_and_unknown_transport(settings):
    profile = {"mode": "custom", "overrides": {"telephony": {"turn_detection": {"stop_secs": 0.9}}}}
    config = _config(profile)
    old = replace(config, turn_detection_profile={})
    bot = replace(old, turn_detection={}, stt={"settings": {
        "turn_detection": {"stop_secs": 1.6}, "noise_gate": {"enabled": False},
    }})
    for candidate, transport in ((old, "telephony"), (bot, "telephony"), (config, "unknown")):
        admission = _admit(candidate, transport, settings)
        assert (admission.basis, admission.tenant_keys, admission.policy_fallback_reason) == ("legacy", (), None)
        assert admission.turn == resolve_turn_detection(candidate, transport)
        assert admission.noise_gate == resolve_noise_gate(candidate, transport)
    assert _admit(old, "telephony", settings).turn["stop_secs"] == 0.9
    assert _admit(bot, "telephony", settings).noise_gate["enabled"] == 0
    assert channel_profile_for("unknown") is None
    assert _admit(config, "unknown", settings).channel_profile is None


async def _build_call(config):
    recorder = SessionRecorder("test-admission", config)
    transport = Mock()
    transport.input.return_value = FrameProcessor()
    transport.output.return_value = FrameProcessor()
    worker, _ = build_voice_pipeline(config=config, transport=transport, recorder=recorder)
    try:
        [pipeline] = [p for p in worker.pipeline.processors if isinstance(p, Pipeline)]
        return recorder, [type(p) for p in pipeline.processors]
    finally:
        await worker.pipeline.cleanup()


def _policy_events(recorder):
    return [
        {k: v for k, v in event.items() if k != "at"}
        for event in recorder.events if event["kind"].startswith("turn_policy")
    ]


async def test_policy_selector_preserves_processor_order_and_sanitizes_events(settings, monkeypatch):
    config = _config()
    baseline, processors = await _build_call(config)
    assert baseline.turn_admission.policy == "legacy"
    assert _policy_events(baseline) == []
    for raw, expected in (
        ("shadow", "shadow"), ("enforce", "enforce"), ("A!b_-?" * 10, "ab_-" * 8),
        (" leg!acy ", "legacy"),
    ):
        monkeypatch.setattr(settings, "turn_policy", raw)
        recorder, candidate_processors = await _build_call(config)
        admission = recorder.turn_admission
        assert candidate_processors == processors
        assert admission.policy == "legacy"
        assert _policy_events(recorder) == [{
            "kind": "turn_policy_fallback", "requested": expected, "effective": "legacy",
            "reason": "policy_not_available", "fingerprint": admission.fingerprint,
        }]


async def test_parity_mismatch_is_one_event_and_keeps_legacy_maps(settings, monkeypatch):
    def mismatched(*args, **kwargs):
        mode, turn, gate, keys = resolve_tenant_turn_detection_layered(*args, **kwargs)
        turn["stop_secs"] += 0.1
        return mode, turn, gate, keys

    monkeypatch.setattr(channel_profiles, "resolve_tenant_turn_detection_layered", mismatched)
    config = _config({"mode": "custom", "overrides": {"browser": {"turn_detection": {"stop_secs": 0.7}}}})
    recorder, _ = await _build_call(config)
    admission = recorder.turn_admission
    assert admission.basis == "legacy"
    assert admission.tenant_keys == ("turn_detection.stop_secs",)
    assert admission.turn == resolve_turn_detection(config, "browser")
    assert admission.noise_gate == resolve_noise_gate(config, "browser")
    assert _policy_events(recorder) == [{
        "kind": "turn_policy_fallback", "requested": "legacy", "effective": "legacy",
        "reason": "settings_parity_mismatch", "fingerprint": admission.fingerprint,
    }]


@pytest.mark.parametrize(("provider", "enabled", "endpointing", "expected"), [
    ("sarvam", True, "vad", ("vad", "manual")),
    ("sarvam", True, "manual", ("manual", "manual")),
    ("sarvam", False, "vad", (None, None)),
    ("mock", True, "vad", (None, None)),
])
async def test_pipeline_snapshots_endpointing_for_the_actual_stt(
    settings, monkeypatch, provider, enabled, endpointing, expected,
):
    monkeypatch.setattr(settings, "sarvam_realtime_stt", enabled)
    monkeypatch.setattr(settings, "sarvam_realtime_endpointing", endpointing)
    monkeypatch.setenv("TEST_STT_REF", "offline-test")
    config = _config()
    config.stt.update(provider=provider, model="saaras:v4")
    recorder, _ = await _build_call(config)
    process = recorder.turn_admission.process
    assert (process["realtime_endpointing_requested"], process["realtime_endpointing_effective"]) == expected
    actual = [event["endpointing"] for event in recorder.events if event["kind"] == "stt_realtime"]
    assert actual == ([expected[1]] if expected[1] else [])
    assert _policy_events(recorder) == []


def test_fingerprint_and_allowlisted_process_settings(settings, monkeypatch, tmp_path):
    model = tmp_path / "speaker.onnx"
    model.touch()
    monkeypatch.setattr(settings, "speaker_model_path", str(model))
    config = _config()
    admission = _admit(config, "browser", settings)
    assert admission.schema_version == TURN_DETECTION_SCHEMA_VERSION
    assert admission.process == {
        "smart_turn_enabled": settings.smart_turn_enabled, "sarvam_realtime_stt": settings.sarvam_realtime_stt,
        "realtime_endpointing_requested": None, "realtime_endpointing_effective": None,
        "sarvam_realtime_stream_type": settings.sarvam_realtime_stream_type,
        "freeswitch_send_kill_audio": settings.freeswitch_send_kill_audio,
        "silence_hold_grace_seconds": settings.silence_hold_grace_seconds,
        "speaker_model_available": True, "silence_timeout": config.silence_timeout,
        "stt_provider": "mock", "stt_model": "test-stt", "tts_provider": "mock", "tts_model": "test-tts",
    }
    payload = {f.name: getattr(admission, f.name) for f in fields(admission) if f.name != "fingerprint"}
    for key in ("turn", "noise_gate", "process"):
        payload[key] = dict(payload[key])
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    assert sha256(canonical.encode()).hexdigest() == admission.fingerprint
    for excluded in ("api_key_reference", config.stt["api_key_reference"], config.tts["api_key_reference"]):
        assert excluded not in canonical
    model.unlink()
    assert _admit(config, "browser", settings).fingerprint == admission.fingerprint
    profile = {"mode": "custom", "overrides": {"browser": {"turn_detection": {"stop_secs": 1.4}}}}
    before_change = _admit(_config(profile), "browser", settings)
    profile["overrides"]["browser"]["turn_detection"]["stop_secs"] = 1.5
    assert _admit(_config(profile), "browser", settings).fingerprint != before_change.fingerprint
    monkeypatch.setattr(settings, "smart_turn_enabled", not settings.smart_turn_enabled)
    assert _admit(config, "browser", settings).fingerprint != admission.fingerprint
    monkeypatch.setattr(settings, "speaker_model_path", str(tmp_path / "absent.onnx"))
    assert _admit(config, "browser", settings).process["speaker_model_available"] is False


def test_cache_round_trip_and_call_isolation(settings):
    config = _config({"mode": "custom", "overrides": {"browser": {"turn_detection": {"stop_secs": 0.9}}}})
    assert ResolvedBotConfig.from_json(config.to_json()).turn_detection_profile == config.turn_detection_profile
    old = json.loads(config.to_json())
    del old["turn_detection_profile"]
    assert ResolvedBotConfig.from_json(json.dumps(old)).turn_detection_profile == {}
    admission = _admit(config, "browser", settings)
    with pytest.raises(FrozenInstanceError):
        admission.policy = "shadow"
    for values in (admission.turn, admission.noise_gate, admission.process):
        with pytest.raises(TypeError):
            values["changed"] = True
    config.turn_detection_profile["overrides"]["browser"]["turn_detection"]["stop_secs"] = 1.9
    config.turn_detection["browser"]["turn_detection"]["stop_secs"] = 1.9
    config.stt["model"] = "another-model"
    assert admission.turn["stop_secs"] == 0.9
    assert admission.process["stt_model"] == "test-stt"


async def test_admission_exception_keeps_legacy_pipeline(settings, monkeypatch):
    config = _config()
    baseline, processors = await _build_call(config)
    assert baseline.turn_admission.policy == "legacy"
    monkeypatch.setattr("voice_runtime.pipeline.resolve_admission_settings", Mock(side_effect=RuntimeError))
    recorder, actual_processors = await _build_call(config)
    assert actual_processors == processors
    assert recorder.turn_admission is None
    assert _policy_events(recorder) == [{
        "kind": "turn_policy_fallback", "effective": "legacy",
        "reason": "admission_error", "error": "RuntimeError",
    }]
