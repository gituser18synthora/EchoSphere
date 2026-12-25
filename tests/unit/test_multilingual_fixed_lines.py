"""Fixed replies, identifier restarts and listening sounds on synthetic calls."""
import asyncio
import json
import random
import unicodedata
from pathlib import Path
from string import Formatter

import pytest

from shared.bot_config import ResolvedBotConfig
from shared.orchestration.lang import lines
from shared.guardrails.engine import _GUARDRAIL_PHRASES, guardrail_reply
from shared.orchestration import lang, naturalness
from shared.orchestration.phrases import _PHRASES, canned
from tests.closing_playback import finish_playback
from tests.unit.test_agentic_orchestration import _AgenticLLMStub
from tests.unit.test_brain_collection_policy import _RecorderStub
from tests.unit.test_caller_request_runtime import assert_request, request
from tests.unit.test_closing_lifecycle import spoken
from tests.unit.test_identifier_capture_runtime import engine, executor  # noqa: F401
from tests.unit.test_workflow_closing import cleanup, short_close_grace  # noqa: F401
from voice_runtime.brain import ConversationBrain


def _draft(name):
    path = Path(__file__).resolve().parents[2] / "docs" / "multilingual"
    return json.loads((path / f"{name}_draft_2026-12-16.json").read_text(encoding="utf-8"))


FIXED = _draft("fixed_lines")
GUARDRAILS = _draft("guardrail_lines")
LISTENING = _draft("listening_tokens")
LANGUAGES = set(lang.codes())


def _fields(line):
    return sorted(field for _, field, _, _ in Formatter().parse(line) if field is not None)


def test_fixed_lines_cover_every_language_and_match_the_draft():
    assert len(LANGUAGES) == 12
    assert set(FIXED) == LANGUAGES - {"hi", "en", "ml", "ta"}
    assert len(_PHRASES) == 43
    added = {"invite_speak", "invite_ask", "closing_check", "hello_listening", "transfer_confirm"}
    for code, draft in FIXED.items():
        assert draft.keys() | added == _PHRASES.keys()
        for key, line in draft.items():
            assert _PHRASES[key][code] == line
    for key, row in _PHRASES.items():
        assert row.keys() == LANGUAGES
        for code, line in row.items():
            assert line.strip() and unicodedata.is_normalized("NFC", line), (key, code)
            assert _fields(line) == _fields(row["en"]), (key, code)
            if key in {"wf_retry_prefix", "entry_retry_prefix"}:
                assert line.endswith(" "), (key, code)
            assert canned(key, f"{code}-IN") == line


def test_canned_uses_the_locale_or_english_for_an_unknown_language():
    assert canned("hangup_ack", "te-IN") == FIXED["te"]["hangup_ack"]
    assert canned("hold_ack", "mr") == FIXED["mr"]["hold_ack"]
    assert canned("hangup_ack", "xx-IN") == _PHRASES["hangup_ack"]["en"]


def test_guardrail_replies_cover_every_language_without_placeholders():
    assert len(_GUARDRAIL_PHRASES) == 5
    assert _GUARDRAIL_PHRASES.keys() == GUARDRAILS.keys()
    for key, row in _GUARDRAIL_PHRASES.items():
        assert row.keys() == LANGUAGES
        assert GUARDRAILS[key].keys() == FIXED.keys()
        for code, line in row.items():
            assert line.strip() and unicodedata.is_normalized("NFC", line), (key, code)
            assert not _fields(line), (key, code)
            if code in FIXED:
                assert line == GUARDRAILS[key][code]
            assert guardrail_reply(key, f"{code}-IN") == line
    assert guardrail_reply("guardrail_payment", "gu-IN") == GUARDRAILS["guardrail_payment"]["gu"]


def _telugu_brain(decisions=()):
    config = ResolvedBotConfig(
        tenant_id="tn-x", bot_id="bot-x", bot_name="Kite desk", version="v1",
        published=True, language="te-IN", languages=["te-IN"], stt={"provider": "sarvam"},
        system_prompt="You are the kite club assistant.", goal_policy={"role": "Kite desk"},
    )
    recorder = _RecorderStub()
    recorder.language = config.language
    brain = ConversationBrain(config=config, recorder=recorder, llm=_AgenticLLMStub(decisions))
    brain._pushed = []

    async def push(frame, direction=None):
        brain._pushed.append(frame)

    brain.push_frame = push
    brain.create_task = asyncio.create_task
    return brain


@pytest.mark.parametrize("kind, text, key", [
    ("end_call", "గాలిపటం వివరాలు అందాయి, ఈ కాల్ ముగించండి", "hangup_ack"),
    ("wait", "నీలి గాలిపటం రసీదు చూస్తాను, కాస్త ఆగండి", "hold_ack"),
    ("stop_calling", "గాలిపటం క్లబ్ నుంచి నాకు ఇకపై ఫోన్ చేయవద్దు", "dnc_ack"),
], ids=["hangup", "wait", "do-not-call"])
async def test_telugu_caller_request_speaks_the_matching_fixed_line(kind, text, key):
    about = "all_future_calls" if kind == "stop_calling" else "this_call"
    brain = _telugu_brain([{
        "next_action": "answer", "confidence": .98, "caller_request": request(kind, text, about=about),
    }])
    try:
        await brain._handle_turn(text)
        assert_request(brain, kind)
        assert spoken(brain) == [FIXED["te"][key]]
        if kind == "wait":
            assert brain._hold_active()
        else:
            await finish_playback(brain)
    finally:
        await cleanup(brain)


async def test_telugu_silence_ladder_uses_each_check_in_order():
    brain = _telugu_brain()
    try:
        keys = ("silence_check_1", "silence_check_2", "silence_check_3", "silence_close")
        for _ in keys:
            await brain._on_silence_timeout()
        assert spoken(brain) == [FIXED["te"][key] for key in keys]
        await finish_playback(brain)
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("code, word", [
    ("ml", "വീണ്ടും"), ("ta", "மறுபடியும்"), ("te", "మళ్ళీ"), ("mr", "पुन्हा"),
    ("gu", "ફરીથી"), ("pa", "ਦੁਬਾਰਾ"), ("kn", "ಮತ್ತೆ"), ("bn", "আবার"),
    ("ur", "پھر سے"), ("or", "ପୁଣି"),
])
async def test_advertised_restart_clears_only_the_previous_digits(engine, executor, code, word):
    locale = f"{code}-IN"
    assert lang.get(code).digits_restart == (word,)
    for key in ("wf_digits_readback", "wf_digits_readback_masked"):
        assert word in canned(key, locale)

    async def turn(text):
        return await engine.handle_turn_detailed(
            session_id=f"restart-{code}", tenant_id="t", bot_id="b",
            workflow_name="order_support_journey", user_text=text, language=locale,
        )

    await turn("Locate my kite kit")
    partial = await turn("683")
    assert partial["awaitingIdentifier"]["held_digits"] == "683"
    restart = await turn(word)
    assert restart["reply"] == canned("wf_digits_restart", locale)
    assert restart["awaitingIdentifier"]["held_digits"] == ""
    fresh = await turn("274")
    assert fresh["awaitingIdentifier"]["held_digits"] == "274"
    assert not executor.calls


@pytest.mark.parametrize("code", ["bn", "kn", "or"])
def test_listening_pools_and_cues_match_the_draft(code):
    draft = LISTENING[code]
    pools = naturalness._POOLS[code]
    assert len(pools) == 7 and pools.keys() == naturalness._POOLS["gu"].keys()
    assert pools == {kind: tuple(tokens) for kind, tokens in draft["pools"].items()}
    assert naturalness._LADDER_CUE_POOLS[code].keys() == {"hmm", "wait"}
    for kind, text in draft["ladder_cues"].items():
        assert naturalness.ladder_cue(f"{code}-IN", kind) == text
        options = naturalness.ladder_cue_options(code, kind)
        assert options[0] == {"id": kind, "text": text}
        # A pack language's native cues are offered after the pack cue.
        extras = lines.NATIVE_CUES.get(code, {}) if kind == "hmm" else {}
        assert options[1:] == [{"id": cue_id, "text": cue} for cue_id, cue in extras.items()]
    # Owner decision 2026-12-22: with no saved choice the language's whole pool
    # rotates, neutral cue first; a pack language adds its native cues.
    native = list(lines.NATIVE_CUES.get(code, {}))
    assert naturalness.default_cue_selection(f"{code}-IN") == {"primary": "hmm", "alternates": native}


def test_bengali_acknowledgement_comes_from_the_bengali_pool():
    planner = naturalness.SpeechNaturalnessPlanner(
        {"acknowledgement_probability": 1.0}, rng=random.Random(7),
    )
    token = planner.plan_early_ack(language="bn-IN", context="answer", turn_index=1)
    assert token in LISTENING["bn"]["pools"]["acknowledgement"]
