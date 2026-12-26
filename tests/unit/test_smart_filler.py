"""Smart filler (human speech ``smart_filler``, off by default): the word that
covers the wait for a reply is timed by the turn.

Production calls of 2026-12-26: the word started 1.5 s after the caller
stopped, the reply came about 1.6 s after, and 1,515 of 2,911 words were cut
by it; a turn a fixed rule answers got its reply a third of a second after
dispatch. So: no word on a fixed reply, one word on every other waiting turn
a short time after the caller stopped, never once the reply's speech has been
asked for (auto mode), never while the caller is speaking again.
"""

import random
import time

import pytest

from shared.bot_config import ResolvedBotConfig
from shared.orchestration.naturalness import (
    HUMAN_SPEECH_DEFAULTS,
    SpeechNaturalnessPlanner,
    resolve_human_speech,
    validate_human_speech,
)
from voice_runtime import smart_filler
from voice_runtime.brain import ConversationBrain
from voice_runtime.latency_filler import _SMART_DISPATCH_GAP_S

from tests.unit.test_agentic_orchestration import GRACE, _AgenticLLMStub, _RecorderStub
from tests.unit.test_latency_filler import (
    DOWN,
    _AcknowledgementCueStub,
    _ShortLibrary,
    make_filler,
    tts_audio,
    wait,
)

SMART = {"enabled": True, "smart_filler": True}


# ── the settings ─────────────────────────────────────────────────────────────

class TestTheSettings:
    def test_off_by_default_so_existing_bots_keep_their_behaviour(self):
        assert HUMAN_SPEECH_DEFAULTS["smart_filler"] is False
        planner = SpeechNaturalnessPlanner({"enabled": True})
        assert planner.smart_filler is None and not planner.smart_filler_enabled

    def test_the_defaults_of_a_bot_that_turns_it_on(self):
        assert SpeechNaturalnessPlanner(SMART).smart_filler == {
            "mode": "auto", "delay_ms": 600, "skip_fixed": True,
            "no_consecutive": True, "rotation": True,
        }

    def test_every_setting_is_read(self):
        planner = SpeechNaturalnessPlanner({
            **SMART, "smart_filler_mode": "fixed", "smart_filler_delay_ms": 900,
            "smart_filler_skip_fixed": False, "smart_filler_no_consecutive": False,
            "smart_filler_rotation": False,
        })
        assert planner.smart_filler == {
            "mode": "fixed", "delay_ms": 900, "skip_fixed": False,
            "no_consecutive": False, "rotation": False,
        }

    @pytest.mark.parametrize("off", ["enabled", "filler_words", "acknowledgements"])
    def test_it_is_a_spoken_acknowledgement_and_needs_its_switches(self, off):
        assert SpeechNaturalnessPlanner({**SMART, off: False}).smart_filler is None

    @pytest.mark.parametrize("value", [
        {"smart_filler": "yes"}, {"smart_filler_mode": "sometimes"},
        {"smart_filler_delay_ms": 200}, {"smart_filler_delay_ms": 3001},
        {"smart_filler_delay_ms": 600.5}, {"smart_filler_rotation": 1},
    ])
    def test_a_wrong_value_is_refused(self, value):
        assert validate_human_speech(value)

    def test_a_right_value_is_accepted_and_resolved_over_the_defaults(self):
        value = {"smart_filler": True, "smart_filler_mode": "fixed", "smart_filler_delay_ms": 800}
        assert validate_human_speech(value) == []
        merged = resolve_human_speech(value)
        assert merged["smart_filler_mode"] == "fixed" and merged["smart_filler_delay_ms"] == 800
        assert merged["smart_filler_skip_fixed"] is True

    def test_a_tenant_default_reaches_the_bot_and_the_bot_can_turn_it_off(self):
        assert resolve_human_speech({"smart_filler": True}, {})["smart_filler"] is True
        assert resolve_human_speech({"smart_filler": True}, {"smart_filler": False})["smart_filler"] is False


# ── the planner: which word, and on which turns ──────────────────────────────

def _planner(**settings) -> SpeechNaturalnessPlanner:
    return SpeechNaturalnessPlanner({**SMART, "acknowledgement_probability": 0.0, **settings})


def _ack(planner, turn, **kwargs):
    word = planner.plan_early_ack(language="hi-IN", turn_index=turn, **kwargs)
    return word


class TestThePlanner:
    def test_no_roll_every_waiting_turn_may_get_its_word(self):
        assert _ack(_planner(), 3)
        plain = SpeechNaturalnessPlanner({"enabled": True, "acknowledgement_probability": 0.0})
        assert _ack(plain, 3) == "" and plain.last_early_ack_reason == "roll"

    def test_never_on_two_turns_in_a_row_by_default(self):
        planner = _planner()
        assert _ack(planner, 3)
        assert _ack(planner, 4) == "" and planner.last_early_ack_reason == "anti_repetition"
        assert _ack(planner, 5)

    def test_two_turns_in_a_row_when_the_bot_allows_it_but_never_the_same_word(self):
        planner = _planner(smart_filler_no_consecutive=False)
        words = [_ack(planner, turn) for turn in range(3, 11)]
        assert all(words)
        assert all(a != b for a, b in zip(words, words[1:]))

    def test_rotation_varies_the_word(self):
        planner = _planner(smart_filler_no_consecutive=False)
        planner._rng = random.Random(7)
        assert len({_ack(planner, turn) for turn in range(3, 15)}) > 1

    def test_without_rotation_it_is_one_word_for_the_call(self):
        planner = _planner(smart_filler_no_consecutive=False, smart_filler_rotation=False)
        assert {_ack(planner, turn) for turn in range(3, 9)} == {"जी…"}

    def test_a_question_still_needs_thinking_fillers(self):
        planner = _planner(thinking_fillers=False)
        assert _ack(planner, 3, context="question") == ""
        assert planner.last_early_ack_reason == "thinking_disabled"
        assert _ack(_planner(thinking_fillers=True), 3, context="question")

    def test_nothing_on_the_greeting_and_only_a_listening_word_on_a_sensitive_turn(self):
        planner = _planner()
        assert _ack(planner, 0) == "" and planner.last_early_ack_reason == "greeting_turn"
        assert _ack(planner, 3, serious=True) in ("जी…", "Hmm…")


# ── the processor: when the word plays ───────────────────────────────────────

def _filler(delay_ms=600, clip_ms=60):
    return make_filler(delay_ms=delay_ms, library=_ShortLibrary(clip_ms=clip_ms),
                       cue_library=_AcknowledgementCueStub(clip_ms=clip_ms))


def _played(filler):
    return filler._recorder.data("latency_filler_played")


class TestTheWordsMoment:
    async def test_it_plays_that_long_after_the_caller_stopped(self):
        filler = _filler()
        stopped = time.monotonic() - 0.05          # dispatched 50 ms after the caller stopped
        await filler.arm(turn_id=1, gender="female", speech_stopped_at=stopped,
                         dispatched_at=time.monotonic(), acknowledgement={"text": "जी…"},
                         ack_after_stop_ms=250)
        await wait(0.15)
        assert _played(filler) == []
        await wait(0.12)
        played = _played(filler)
        assert len(played) == 1 and played[0]["sound"] == "acknowledgement"
        assert 240 <= played[0]["waited_ms"] < 320
        assert filler._recorder.data("early_ack_played")[0]["smart"] is True

    async def test_a_turn_dispatched_late_gets_it_at_once_but_never_at_the_dispatch_itself(self):
        filler = _filler()
        stopped = time.monotonic() - 0.9           # the end of the turn was decided late
        dispatched = time.monotonic()
        await filler.arm(turn_id=1, gender="female", speech_stopped_at=stopped,
                         dispatched_at=dispatched, acknowledgement={"text": "जी…"},
                         ack_after_stop_ms=300)
        await wait(_SMART_DISPATCH_GAP_S - 0.06)
        assert _played(filler) == []
        await wait(0.12)
        assert len(_played(filler)) == 1

    async def test_a_reply_already_on_its_way_gets_no_word(self):
        filler = _filler()
        await filler.arm(turn_id=1, gender="female", dispatched_at=time.monotonic(),
                         acknowledgement={"text": "जी…"}, ack_after_stop_ms=200,
                         hold_word=lambda: "reply_on_its_way")
        await wait(0.3)
        assert _played(filler) == []
        skipped = filler._recorder.data("latency_filler_skipped")
        assert {"turn": 1, "rung": "breath", "reason": "reply_on_its_way"} in skipped
        await wait(0.5)                            # the old deadline may bring a breath, never the word
        assert all(sound["sound"] != "acknowledgement" for sound in _played(filler))
        assert filler._recorder.data("early_ack_played") == []

    async def test_the_caller_speaking_again_gets_no_word(self):
        filler = _filler()
        await filler.arm(turn_id=1, gender="female", dispatched_at=time.monotonic(),
                         acknowledgement={"text": "जी…"}, ack_after_stop_ms=200,
                         hold_word=lambda: "caller_speaking")
        await wait(0.3)
        assert _played(filler) == []

    async def test_reply_audio_before_the_moment_plays_nothing(self):
        filler = _filler()
        await filler.arm(turn_id=1, gender="female", dispatched_at=time.monotonic(),
                         acknowledgement={"text": "जी…"}, ack_after_stop_ms=250)
        await filler.process_frame(tts_audio(), DOWN)
        await wait(0.35)
        assert _played(filler) == []

    async def test_a_delay_longer_than_the_old_deadline_is_the_words_moment(self):
        filler = _filler(delay_ms=100)
        await filler.arm(turn_id=1, gender="female", dispatched_at=time.monotonic(),
                         acknowledgement={"text": "जी…"}, ack_after_stop_ms=350)
        await wait(0.25)
        assert _played(filler) == []
        await wait(0.2)
        assert len(_played(filler)) == 1

    async def test_no_planned_word_no_moment(self):
        filler = _filler(delay_ms=2000)
        await filler.arm(turn_id=1, gender="female", dispatched_at=time.monotonic(),
                         ack_after_stop_ms=200)
        await wait(0.3)
        assert _played(filler) == []

    async def test_a_turn_armed_without_it_is_unchanged(self):
        filler = _filler(delay_ms=150)
        await filler.arm(turn_id=1, gender="female", dispatched_at=time.monotonic(),
                         acknowledgement={"text": "जी…"})
        await wait(0.1)
        assert _played(filler) == []
        await wait(0.12)
        played = _played(filler)
        assert len(played) == 1 and 140 <= played[0]["waited_ms"] < 220
        assert "smart" not in filler._recorder.data("early_ack_played")[0]


# ── the brain: which turns ───────────────────────────────────────────────────

class _Filler:
    def __init__(self):
        self.arms = []
        self.last_cue_played = None
        self.fillers_played = 0

    async def arm(self, **kwargs):
        self.arms.append(kwargs)

    async def cancel(self, reason="cancelled"):
        pass


def _brain(*, human_speech=None, llm_settings=None) -> ConversationBrain:
    config = ResolvedBotConfig(
        tenant_id="tn-x", bot_id="bot-x", bot_name="Support", version="v1",
        published=True, language="hi-IN", languages=["hi-IN"],
        stt={"provider": "sarvam"}, system_prompt="You are Support.", greeting="",
        intents=[{"name": "support", "samples": ["help"], "route": "workflow:wf_1"}],
        llm={"provider": "openai", "model": "gpt-x", "settings": llm_settings or {}},
        human_speech=resolve_human_speech(SMART if human_speech is None else human_speech),
    )
    brain = ConversationBrain(config=config, llm=_AgenticLLMStub([]), recorder=_RecorderStub(),
                              finalize_grace=GRACE, complete_endpoint=GRACE)
    brain._latency_filler = _Filler()
    brain._active_workflow = "wf_1"
    brain._workflow_ever_routed = True
    brain._pending_workflow_question = "आपने customer को call किया था?"
    brain._last_bot_reply = "आपने customer को call किया था?"
    return brain


async def _arm(brain, text="मैंने call किया था पर उसने उठाया नहीं"):
    await brain._arm_latency_filler(text)
    return brain._latency_filler.arms[-1]


def _withheld(brain):
    return [data["reason"] for kind, data in brain._recorder.events if kind == "smart_filler_withheld"]


class TestTheBrain:
    async def test_a_turn_that_waits_for_the_model_gets_its_word_and_its_moment(self):
        brain = _brain()
        arm = await _arm(brain)
        assert arm["ack_after_stop_ms"] == 600 and arm["acknowledgement"]["text"]
        assert callable(arm["hold_word"]) and arm["hold_word"]() is None
        assert _withheld(brain) == []

    async def test_the_configured_delay_reaches_the_filler(self):
        brain = _brain(human_speech={**SMART, "smart_filler_delay_ms": 850})
        assert (await _arm(brain))["ack_after_stop_ms"] == 850

    async def test_a_turn_a_fixed_rule_answers_gets_no_word(self):
        brain = _brain(llm_settings={"deterministic_answers": True})
        brain._pending_ask_shape = {"kind": "yes_no", "options": []}
        arm = await _arm(brain, "हाँ जी")
        assert arm["acknowledgement"] is None and "ack_after_stop_ms" not in arm
        assert _withheld(brain) == ["fixed_reply"]

    async def test_a_fixed_reply_is_not_skipped_when_the_bot_turns_that_off(self):
        brain = _brain(human_speech={**SMART, "smart_filler_skip_fixed": False},
                       llm_settings={"deterministic_answers": True})
        brain._pending_ask_shape = {"kind": "yes_no", "options": []}
        arm = await _arm(brain, "हाँ जी")
        assert arm["acknowledgement"] and arm["ack_after_stop_ms"] == 600

    async def test_an_exact_wording_line_ahead_gets_no_word(self):
        brain = _brain()
        brain._pending_exact_ahead = True
        arm = await _arm(brain)
        assert arm["acknowledgement"] is None and _withheld(brain) == ["protected_line"]

    async def test_auto_holds_the_word_once_the_replys_speech_is_asked_for(self):
        brain = _brain()
        arm = await _arm(brain)
        brain._latency.tts_request_at = time.monotonic()
        assert arm["hold_word"]() == "reply_on_its_way"

    async def test_fixed_plays_at_the_delay_all_the_same(self):
        brain = _brain(human_speech={**SMART, "smart_filler_mode": "fixed"})
        arm = await _arm(brain)
        brain._latency.tts_request_at = time.monotonic()
        assert arm["hold_word"]() is None

    @pytest.mark.parametrize("mode", ["auto", "fixed"])
    async def test_never_while_the_caller_is_speaking_again(self, mode):
        brain = _brain(human_speech={**SMART, "smart_filler_mode": mode})
        arm = await _arm(brain)
        brain._physical_speech_active = True
        assert arm["hold_word"]() == "caller_speaking"

    async def test_never_on_two_turns_in_a_row_and_the_record_says_why(self):
        brain = _brain()
        first = await _arm(brain)
        brain._on_latency_ack_played(brain._latency_filler_turn_id)   # the word was heard
        brain._turn_counter += 1
        second = await _arm(brain)
        assert first["acknowledgement"] and second["acknowledgement"] is None
        assert _withheld(brain) == ["anti_repetition"]

    async def test_two_turns_in_a_row_when_the_bot_allows_it(self):
        brain = _brain(human_speech={**SMART, "smart_filler_no_consecutive": False})
        first = await _arm(brain)
        brain._on_latency_ack_played(brain._latency_filler_turn_id)
        brain._turn_counter += 1
        second = await _arm(brain)
        assert second["acknowledgement"]
        assert second["acknowledgement"]["text"] != first["acknowledgement"]["text"]

    async def test_it_takes_the_place_of_the_early_acknowledgement_setting(self):
        brain = _brain(llm_settings={"early_ack_ms": 800})
        arm = await _arm(brain)
        assert "ack_after_ms" not in arm and arm["ack_after_stop_ms"] == 600

    async def test_off_the_turn_is_armed_exactly_as_before(self):
        brain = _brain(human_speech={"enabled": True}, llm_settings={"early_ack_ms": 800})
        arm = await _arm(brain)
        assert "ack_after_stop_ms" not in arm and "hold_word" not in arm
        assert arm["ack_after_ms"] == 800
        assert _withheld(brain) == []

    async def test_a_rearm_after_the_word_was_spoken_adds_nothing(self):
        brain = _brain()
        await _arm(brain)
        await brain._arm_latency_filler("x", resume=True)
        again = brain._latency_filler.arms[-1]
        assert again["acknowledgement"] is None and "ack_after_stop_ms" not in again


class TestWhichTurnsAreFixed:
    def test_the_two_checks_that_spare_the_speculative_decision(self):
        class _Brain:
            def _deterministic_fast_path(self, text):
                return "opening_hello" if text == "हेलो" else None

            def _deterministic_answer(self, text):
                return object() if text == "हाँ" else None

        brain = _Brain()
        assert smart_filler.answered_by_rule(brain, "हेलो")
        assert smart_filler.answered_by_rule(brain, "हाँ")
        assert not smart_filler.answered_by_rule(brain, "फीस कितनी है")
