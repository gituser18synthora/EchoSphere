"""Synthetic legacy settings, critical-field and locale boundary checks."""
import pytest

from shared.orchestration import lang
from shared.orchestration.naturalness import (
    SpeechNaturalnessPlanner, resolve_human_speech, validate_human_speech,
)
from shared.orchestration.lang import lines
from voice_runtime import language_follow

KEY = "native_acknowledgements"
PACKS = tuple(lines.NATIVE_ACKS)


def filler_planner(enabled, choice=None):
    return SpeechNaturalnessPlanner({
        KEY: enabled, "latency_filler_cue_selection": choice or {},
        "tool_ack_probability": 1.0, "filler_words": True,
    })


def test_retired_option_is_discarded():
    assert not validate_human_speech({KEY: True}, tenant=True)
    assert not validate_human_speech({KEY: True})
    assert KEY not in resolve_human_speech({KEY: True}, {}, None)
    assert KEY not in resolve_human_speech({KEY: True}, {KEY: 1})


@pytest.mark.parametrize("code", PACKS)
def test_native_alternates_remain_active(code):
    choice = {code: {"primary": "confirm", "alternates": ["oh", "hmm", "positive_ack"]}}
    assert filler_planner(False, choice).cue_selection_for(code) == choice[code]
    assert filler_planner(True, choice).cue_selection_for(code) == choice[code]


@pytest.mark.parametrize("code", PACKS)
def test_punctuated_initials_and_calendar_suffixes(code):
    from shared.orchestration.visit_calendar import forms

    planner = filler_planner(True)
    pack = lang.get(code)
    weekday = next(iter(pack.weekday_words.values()))
    for text in [". - ".join(lines.FILLER_INITIALS[code][0]), "O. T. P.",
                 *forms(weekday, pack.calendar.weekday_endings)]:
        assert planner.native_filler_context(code, text) == "critical"
    assert planner.native_filler_context(code, "blue") == "ordinary"


@pytest.mark.parametrize("code", PACKS)
@pytest.mark.parametrize("kind", ["date", "time", "number"])
async def test_pending_field_suppresses_cues_and_lookup(code, kind):
    from tests.unit.test_latency_filler import make_brain, _FillerStub

    stub = _FillerStub()
    brain = make_brain(stub, languages=[code], human_speech={"filler_words": True})
    brain._conversation_language = code
    brain._pending_ask_shape = {"kind": kind}
    try:
        await brain._arm_latency_filler("blue")
        assert not stub.arms
        assert not filler_planner(True).plan_turn(
            language=code, turn_index=3, route_kind="tool", critical=True,
            critical_reason="tool_result", allow_safe_tool_preface=True,
            caller_text="blue", exact_pending=language_follow.native_field_pending(brain),
        ).has_preface
    finally:
        await brain.cleanup()


async def test_move_and_unheard_rollback_clear_before_publication():
    from tests.unit.test_language_continuity import ENGLISH, LANGUAGES, make_brain, turn
    from tests.unit.test_latency_filler import make_filler
    from voice_runtime.frames import FillerAudioOwner, FillerClearFrame

    brain = make_brain(language="hi-IN", languages=LANGUAGES)
    brain._naturalness = SpeechNaturalnessPlanner()
    filler = brain._latency_filler = make_filler()
    assert language_follow.has_filler_pack(brain._config)
    filler.active_language = lambda: brain._conversation_language
    cleared = []

    async def observe(frame):
        if isinstance(frame, FillerClearFrame):
            assert frame.owner.cancelled
            cleared.append((frame.owner.turn_id, brain._conversation_language))
            await filler.arm(turn_id=9, gender="female", language=brain._conversation_language)
            assert filler._armed is None

    filler.push_frame = observe
    first = FillerAudioOwner(1)
    filler._output_owners.append(first)
    await filler._cut("tts_audio", preserve=first)
    await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
    filler._output_owners.append(FillerAudioOwner(2))
    await language_follow.rewound(brain, ENGLISH[0], heard=False)
    assert cleared == [(1, "hi-IN"), (2, "en-IN")]
    assert brain._conversation_language == "hi-IN"


@pytest.mark.parametrize("stage", ["language", "arm"])
async def test_resuming_during_dispatch_restores_once(monkeypatch, stage):
    from tests.unit.test_latency_filler import make_brain, _FillerStub

    stub = _FillerStub()
    brain = make_brain(stub, languages=["te-IN", "kn-IN"], language="te-IN")
    brain._pending_segments.append("blue")
    brain._pending_language = language_follow.heard(None, "te-IN", "blue")
    brain._transcript_timing.include(10.0)
    target, name = (brain, "_maybe_switch_language") if stage == "language" else (stub, "arm")
    original = getattr(target, name)

    async def resume(*args, **kwargs):
        await original(*args, **kwargs)
        brain._speech_start_serial += 1
        brain._turn_active = True
        brain._pending_segments.append("paper")
        brain._pending_language = language_follow.heard(None, "kn-IN", "paper")
        brain._transcript_timing.include(12.0)

    monkeypatch.setattr(target, name, resume)
    try:
        await brain._consume_pending_turn()
        assert brain._generation is None and not brain.handled
        assert brain._pending_segments == ["blue", "paper"]
        assert brain._pending_language.segments == (("te-IN", "blue", None), ("kn-IN", "paper", None))
        assert brain._transcript_timing.take_start() == 10.0
        assert brain._transcript_timing.take_start() is None
        if stage == "arm":
            assert stub.cancels[-1] == "caller_speech"
        else:
            assert not stub.arms
    finally:
        await brain.cleanup()
