"""Plan Step 8 (2026-12-21): the tenant's quality-guidance opt-out.

One toggle through the existing schema. It reaches the shadow ledger of a
shadow call on its transport; no call delivers the guidance prompt yet."""

from copy import deepcopy

import pytest

from shared.bot_config import ResolvedBotConfig
from shared.config import get_settings
from shared.turn_detection import (
    TURN_DETECTION_DEFAULTS, resolve_tenant_turn_detection, tenant_turn_detection_payload,
    validate_tenant_turn_detection,
)
from voice_runtime import pipeline
from voice_runtime.channel_profiles import resolve_admission_settings

SETTING = "quality_guidance_opt_out"


def _profile(**per_transport):
    return {"mode": "custom", "overrides": {
        transport: {"turn_detection": {SETTING: value}} for transport, value in per_transport.items()
    }}


def _admission(profile, transport):
    config = ResolvedBotConfig(
        tenant_id="test", bot_id="test", bot_name="test", version="1", published=True,
        stt={"provider": "stub"}, turn_detection=resolve_tenant_turn_detection(profile),
    )
    turn = pipeline.resolve_turn_detection(config, transport)
    gate = pipeline.resolve_noise_gate(config, transport)
    return resolve_admission_settings(config, transport, settings=get_settings(), legacy_turn=turn, legacy_gate=gate)


def test_the_toggle_is_off_in_every_profile_and_transport():
    payload = tenant_turn_detection_payload(None)
    assert [section["id"] for section in payload["sections"]][-1] == "quality_guidance"
    field = next(field for field in payload["fields"] if field["key"] == SETTING)
    assert (field["group"], field["section"], field["input"], field["valueType"]) == (
        "turn_detection", "quality_guidance", "toggle", "boolean",
    )
    for transport in ("browser", "telephony"):
        assert TURN_DETECTION_DEFAULTS[transport][SETTING] == 0.0
        for mode in ("system_default", "recommended"):
            assert resolve_tenant_turn_detection({"mode": mode})[transport]["turn_detection"][SETTING] == 0.0


@pytest.mark.parametrize("value, accepted", [
    (True, True), (False, True), (1, True), (0, True), (2, False), (0.5, False), ("yes", False),
])
def test_only_a_true_or_false_is_stored(value, accepted):
    assert (validate_tenant_turn_detection(_profile(browser=value)) == []) is accepted


@pytest.mark.parametrize("transport, opted_out", [("browser", True), ("telephony", False)])
def test_a_shadow_call_takes_the_choice_of_its_own_transport(transport, opted_out):
    ledger = pipeline.shadow_ledger_for(_admission(_profile(browser=True), transport))
    assert ledger._guidance.opted_out is opted_out
    assert pipeline.shadow_ledger_for(_admission(None, transport))._guidance.opted_out is False


def test_an_edit_reaches_new_calls_only():
    before = _admission(_profile(telephony=False), "telephony")
    ledger = pipeline.shadow_ledger_for(before)
    after = _admission(_profile(telephony=True), "telephony")          # the tenant edits mid-call
    assert ledger._guidance.opted_out is False                        # the call keeps its admission
    assert pipeline.shadow_ledger_for(after)._guidance.opted_out is True
    assert before.fingerprint != after.fingerprint
    with pytest.raises(TypeError):
        before.turn[SETTING] = 1.0                                     # admitted settings are frozen


def test_a_stored_key_the_runtime_does_not_know_changes_nothing():
    """Rollback: an earlier revision reads a profile saved with a key it does
    not know (as this one reads a later revision's key) exactly as without it."""
    base = {"mode": "custom", "overrides": {"browser": {"turn_detection": {"start_secs": 0.3}}}}
    later = deepcopy(base)
    later["overrides"]["browser"]["turn_detection"]["a_key_of_a_later_revision"] = True
    later["overrides"].setdefault("telephony", {})["turn_detection"] = {"another_later_key": 1}
    assert resolve_tenant_turn_detection(later) == resolve_tenant_turn_detection(base)
    # The admin API returns the stored profile sanitized: the Studio never
    # sees the unknown key, and saving what it got back is accepted.
    shown = tenant_turn_detection_payload(later)
    assert shown["overrides"] == tenant_turn_detection_payload(base)["overrides"]
    assert validate_tenant_turn_detection({"mode": shown["mode"], "overrides": shown["overrides"]}) == []
