"""Read-only channel defaults and the turn settings captured at call admission."""

import json
import os.path
import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field, fields
from functools import cache
from hashlib import sha256
from types import MappingProxyType

from shared.bot_config import ResolvedBotConfig
from shared.config import Settings
from shared.turn_detection import (
    NOISE_GATE_DEFAULTS,
    TURN_DETECTION_DEFAULTS,
    TURN_DETECTION_SCHEMA_VERSION,
    resolve_tenant_turn_detection_layered,
)


@dataclass(frozen=True)
class ChannelProfile:
    id: str
    transport_kind: str
    turn_defaults: Mapping[str, float]
    gate_defaults: Mapping[str, float]

    def __post_init__(self):
        object.__setattr__(self, "turn_defaults", MappingProxyType(dict(self.turn_defaults)))
        object.__setattr__(self, "gate_defaults", MappingProxyType(dict(self.gate_defaults)))


def channel_profile_for(transport_kind: str) -> ChannelProfile | None:
    if transport_kind not in TURN_DETECTION_DEFAULTS:
        return None
    return ChannelProfile(
        id=transport_kind, transport_kind=transport_kind,
        turn_defaults=TURN_DETECTION_DEFAULTS[transport_kind],
        gate_defaults=NOISE_GATE_DEFAULTS[transport_kind],
    )


def turn_mode_for(stt_provider: str | None, realtime_endpointing_effective: str | None, use_vad: bool) -> str:
    if stt_provider == "deepgram":
        return "deepgram_flux"
    if not use_vad:
        return "unknown"
    if (stt_provider or "sarvam") != "sarvam":
        return "segmented"
    if realtime_endpointing_effective == "manual":
        return "local_sarvam_realtime_manual"
    if realtime_endpointing_effective == "vad":
        return "sarvam_realtime_native_vad"
    return "local_legacy_sarvam"


@dataclass(frozen=True)
class AdmissionSettings:
    policy: str
    turn_mode: str
    policy_requested: str
    policy_fallback_reason: str | None
    transport_kind: str
    channel_profile: str | None
    schema_version: int
    mode: str | None
    basis: str
    turn: Mapping[str, float]
    noise_gate: Mapping[str, float]
    tenant_keys: tuple[str, ...]
    process: Mapping[str, str | bool | int | float | None]
    fingerprint: str = field(init=False)

    def __post_init__(self):
        payload = {f.name: getattr(self, f.name) for f in fields(self) if f.init}
        for name in ("turn", "noise_gate", "process"):
            snapshot = deepcopy(dict(payload[name]))
            payload[name] = snapshot
            object.__setattr__(self, name, MappingProxyType(snapshot))
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        object.__setattr__(self, "fingerprint", sha256(canonical.encode("utf-8")).hexdigest())


@cache
def _speaker_model_available(path: str) -> bool:
    return os.path.isfile(path)


def resolve_admission_settings(
    config: ResolvedBotConfig, transport_kind: str, *, settings: Settings,
    legacy_turn: Mapping[str, float], legacy_gate: Mapping[str, float],
    realtime_endpointing_requested: str | None = None,
    realtime_endpointing_effective: str | None = None,
    channel_profile: ChannelProfile | None = None,
    use_vad: bool = True,
) -> AdmissionSettings:
    if channel_profile is None:
        channel_profile = channel_profile_for(transport_kind)
    elif channel_profile.transport_kind != transport_kind or transport_kind not in TURN_DETECTION_DEFAULTS:
        channel_profile = None

    turn, gate = legacy_turn, legacy_gate
    mode = None
    basis = "legacy"
    tenant_keys = ()
    reason = None
    profile = getattr(config, "turn_detection_profile", None)
    if channel_profile is not None and isinstance(profile, dict) and isinstance(profile.get("mode"), str):
        mode, layered_turn, layered_gate, tenant_keys = resolve_tenant_turn_detection_layered(
            profile, transport_kind,
            channel_turn_defaults=channel_profile.turn_defaults,
            channel_gate_defaults=channel_profile.gate_defaults,
        )
        if layered_turn == legacy_turn and layered_gate == legacy_gate:
            basis = "layered"
            turn, gate = layered_turn, layered_gate
        else:
            reason = "settings_parity_mismatch"

    requested = settings.turn_policy.strip().lower() if isinstance(settings.turn_policy, str) else ""
    if requested not in ("legacy", "shadow"):
        reason = "policy_not_available"
        requested = re.sub(r"[^a-z0-9_-]", "", requested)[:32]

    stt, tts = config.stt or {}, config.tts or {}
    process = {
        "smart_turn_enabled": settings.smart_turn_enabled,
        "sarvam_realtime_stt": settings.sarvam_realtime_stt,
        "realtime_endpointing_requested": realtime_endpointing_requested,
        "realtime_endpointing_effective": realtime_endpointing_effective,
        "sarvam_realtime_stream_type": settings.sarvam_realtime_stream_type,
        "freeswitch_send_kill_audio": settings.freeswitch_send_kill_audio,
        "silence_hold_grace_seconds": settings.silence_hold_grace_seconds,
        "speaker_model_available": _speaker_model_available(settings.speaker_model_path),
        "silence_timeout": config.silence_timeout,
        "stt_provider": stt.get("provider"),
        "stt_model": stt.get("model"),
        "tts_provider": tts.get("provider"),
        "tts_model": tts.get("model"),
    }
    return AdmissionSettings(
        policy=requested if reason is None else "legacy", policy_requested=requested, policy_fallback_reason=reason,
        turn_mode=turn_mode_for(stt.get("provider"), realtime_endpointing_effective, use_vad),
        transport_kind=transport_kind, channel_profile=channel_profile.id if channel_profile else None,
        schema_version=TURN_DETECTION_SCHEMA_VERSION, mode=mode, basis=basis,
        turn=turn, noise_gate=gate, tenant_keys=tenant_keys, process=process,
    )
