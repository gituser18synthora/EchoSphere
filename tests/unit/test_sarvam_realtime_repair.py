"""Sarvam realtime STT under one turn owner (repair of 2026-12-19).

The live socket was probed with synthetic speech on 2026-12-19; the scripted
server below reports what the real one reports: every partial and final
carries ``utterance_idx`` and ``speech_start_s`` / ``speech_end_s`` in seconds
of audio received on the session. Each test drives the real adapter and
asserts what reaches the socket and what leaves towards the pipeline.

Manual endpointing: the adapter alone marks the utterances, attributes each
transcript to the local speech it covers, keeps the onset, and raises the
missing-final signal. Native endpointing: one audio clock, the silence window
sent when local speech ends, Sarvam's own VAD read as evidence and never
broadcast as a turn.
"""

from __future__ import annotations

import asyncio

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.transcriptions.language import Language

from voice_runtime import sarvam_realtime_stt as rt
from voice_runtime import spoken_text as rt_spoken
from voice_runtime.spoken_text import SpokenTextReference
from voice_runtime.stt_events import final_event_key
from voice_runtime.stt_recovery import STTFinalMissingFrame, STTFinalMissingRevisedFrame

RATE = 8000
BPS = RATE * 2
FRAME = BPS * 20 // 1000        # 20 ms


def tone(i: int = 1, frames: int = 1) -> bytes:
    return bytes([1 + (i % 250)]) * (FRAME * frames)


ZEROS = b"\x00" * FRAME


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(rt.time, "monotonic", c)
    return c


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def add_event(self, kind: str, **data) -> None:
        self.events.append((kind, data))

    def of(self, kind: str) -> list[dict]:
        return [d for k, d in self.events if k == kind]


class Call:
    """The real adapter on a scripted server that counts what it receives."""

    def __init__(self, monkeypatch, *, endpointing="manual", spoken=None, onset_s=None):
        self.recorder = Recorder()
        self.stt = rt.RealtimeSarvamSTTService(
            api_key="k", endpointing=endpointing, sample_rate=RATE,
            settings=rt.RealtimeSarvamSTTService.Settings(model="saaras:v4", language=Language.HI_IN),
            recorder=self.recorder, spoken_text=spoken, onset_s=onset_s,
        )
        self.stt._sample_rate = RATE
        self.native = endpointing == "vad"
        self.received = 0                       # audio bytes the server got
        self.audio: list[bytes] = []
        self.jsons: list[dict] = []
        self.open_at: int | None = None         # manual: where the open utterance began
        self.utterances: list[tuple[int, int]] = []
        self.on_speech_end = None               # a reply racing the send
        self.pushed: list = []
        self.broadcasts: list = []
        self.tasks: list[asyncio.Task] = []
        stt = self.stt

        async def send_chunk(chunk: bytes):
            self.audio.append(chunk)
            self.received += len(chunk)

        async def send_json(payload: dict) -> bool:
            self.jsons.append(payload)
            event = payload["event"]
            if event == "speech_start" and self.open_at is None:
                self.open_at = self.received
            elif event == "speech_end" and self.open_at is not None:
                self.utterances.append((self.open_at, self.received))
                self.open_at = None
                if self.on_speech_end is not None:
                    await self.on_speech_end()
            return True

        async def push(self_inner, frame, direction=FrameDirection.DOWNSTREAM):
            if isinstance(frame, (
                InterimTranscriptionFrame, TranscriptionFrame, STTFinalMissingFrame, STTFinalMissingRevisedFrame,
            )):
                self.pushed.append(frame)

        async def broadcast(frame_cls, **kwargs):
            self.broadcasts.append(frame_cls)

        async def usage():
            return None

        def create_task(coro, name=None):
            task = asyncio.get_running_loop().create_task(coro)
            self.tasks.append(task)
            return task

        monkeypatch.setattr(stt, "_is_websocket_open", lambda: True)
        monkeypatch.setattr(stt, "_send_audio_chunk", send_chunk)
        monkeypatch.setattr(stt, "_send_json", send_json)
        monkeypatch.setattr(stt, "emit_stt_usage_metrics", usage)
        monkeypatch.setattr(stt, "broadcast_frame", broadcast)
        monkeypatch.setattr(stt, "create_task", create_task)
        monkeypatch.setattr(rt.SarvamRealtimeSTTService, "push_frame", push)

    async def begin(self):
        await self.stt._handle_message({"event": "session.begin", "request_id": "r1"})
        return self

    async def feed(self, audio: bytes):
        async for _ in self.stt.run_stt(audio):
            pass

    async def frame(self, frame):
        await self.stt.process_frame(frame, FrameDirection.DOWNSTREAM)

    async def bot(self, speaking: bool):
        await self.frame(BotStartedSpeakingFrame() if speaking else BotStoppedSpeakingFrame())

    async def vad(self, speaking: bool):
        await self.frame(VADUserStartedSpeakingFrame() if speaking else VADUserStoppedSpeakingFrame())

    def message(self, text: str, utterance: int = -1, *, final: bool = True, span: tuple[int, int] | None = None):
        """What the server sends for one utterance (manual: by its number)."""
        if span is None:
            if utterance == -1 and not final and self.open_at is not None:
                idx, span = len(self.utterances), (self.open_at, self.received)
            else:
                idx = utterance % len(self.utterances)
                span = self.utterances[idx]
        else:
            idx = utterance
        return {
            "event": "transcript.final" if final else "transcript.partial", "text": text,
            "language": "hi-IN", "utterance_idx": idx,
            "speech_start_s": span[0] / BPS, "speech_end_s": span[1] / BPS,
        }

    async def say(self, text: str, utterance: int = -1, **kw):
        await self.stt._handle_message(self.message(text, utterance, **kw))

    @property
    def finals(self) -> list[str]:
        return [f.text for f in self.pushed if isinstance(f, TranscriptionFrame)]

    @property
    def interims(self) -> list[str]:
        return [f.text for f in self.pushed if isinstance(f, InterimTranscriptionFrame)]

    @property
    def missing(self) -> list[int]:
        return [f.generation for f in self.pushed if isinstance(f, STTFinalMissingFrame)]

    @property
    def revisions(self) -> list[tuple]:
        return [(f.generation, f.heard, f.answered) for f in self.pushed if isinstance(f, STTFinalMissingRevisedFrame)]

    def events(self, name: str) -> list[str]:
        return [j["event"] for j in self.jsons if j["event"] == name]

    def drops(self) -> list[str]:
        return [d["reason"] for d in self.recorder.of("stt_realtime_transcript_dropped")]

    @property
    def stats(self) -> dict:
        return self.stt._guard_stats

    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.stt.cleanup()


async def speak(call: Call, frames: int = 10, i: int = 1):
    """One local speech episode with audio."""
    await call.vad(True)
    for n in range(frames):
        await call.feed(tone(i + n))
    await call.vad(False)


# ── manual endpointing: the wire ────────────────────────────────────────────

class TestManualWire:
    async def test_one_utterance_per_speech_and_nothing_for_repeated_edges(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(False)                                   # a stop with nothing open
            await call.vad(True)
            for n in range(5):
                await call.feed(tone(n))
            await call.vad(True)                                    # a repeated start
            for n in range(5, 10):
                await call.feed(tone(n))
            await call.vad(False)
            await call.vad(False)                                   # a repeated stop
            assert [j["event"] for j in call.jsons] == ["speech_start", "speech_end", "speech_start"]
            assert call.utterances == [(0, 10 * FRAME)]             # every byte before the boundary
            assert [(s.id, s.start_pos, s.end_pos, s.owed) for s in call.stt._spans] == [(1, 0, 10 * FRAME, True)]
        finally:
            await call.close()

    async def test_speech_that_sent_nothing_does_not_close_the_utterance(self, clock, monkeypatch):
        # Probed: closing an utterance that got no audio returns ``transcriber_error``
        # and one of exact zeros returns an invented word.
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            for _ in range(10):
                await call.feed(ZEROS)
            await call.vad(False)
            assert call.events("speech_end") == [] and call.audio == []
            assert call.stats["empty_spans"] == 1
            [event] = call.recorder.of("stt_realtime_empty_span")
            assert event["span"] == 1
            await call.say("हाँ।", span=(0, 0), utterance=0)        # the server's invention
            assert call.finals == [] and call.drops() == ["invalid_positions"]     # it covers no audio at all
        finally:
            await call.close()

    async def test_a_final_that_answers_during_the_send_is_kept(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            async def answer():
                await call.say("नमस्ते जी")
            call.on_speech_end = answer
            await speak(call)
            assert call.finals == ["नमस्ते जी"] and call.drops() == []
            assert call.stt._spans[-1].finals == 1 and not call.stt._spans[-1].owed
        finally:
            await call.close()

    async def test_onset_kept_under_the_bot_goes_out_when_speech_starts(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.bot(True)
            onset = [tone(n) for n in range(25)]                    # 500 ms while the bot speaks
            for frame in onset:
                await call.feed(frame)
            assert call.audio == []
            await call.vad(True)
            # The last 400 ms are on the wire now, before any further frame.
            assert b"".join(call.audio) + bytes(call.stt._audio_buffer) == b"".join(onset[5:])
            for _ in range(10):
                await call.feed(ZEROS)                              # only the gate's silence follows
            await call.vad(False)
            assert call.events("speech_end") == ["speech_end"]
            assert call.utterances == [(0, 20 * FRAME)]
            await call.say("रुकिए।")
            assert call.finals == ["रुकिए।"]
        finally:
            await call.close()


# ── manual endpointing: which speech a transcript belongs to ────────────────

class TestAttribution:
    async def test_a_late_final_stays_with_its_own_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call, i=1)                                  # speech 1
            clock.t += 0.2
            await call.vad(True)                                    # speech 2 has begun
            for n in range(10):
                await call.feed(tone(50 + n))
            await call.say("पहली बात", utterance=0)                 # the final of speech 1, late
            first, second = call.stt._spans[0], call.stt._span
            assert call.finals == ["पहली बात"]
            assert (first.finals, first.owed) == (1, False) and second.finals == 0
            assert getattr(call.pushed[-1], "_echosphere_mid_utterance") is True   # the caller is speaking
            await call.vad(False)
            await call.say("दूसरी बात", utterance=1)
            assert call.finals == ["पहली बात", "दूसरी बात"]
            assert (second.finals, second.owed) == (1, False)
            assert getattr(call.pushed[-1], "_echosphere_mid_utterance") is False
        finally:
            await call.close()

    async def test_partials_of_the_open_utterance_need_local_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            for n in range(10):
                await call.feed(tone(n))                            # line noise, nobody speaking
            await call.say("However", final=False)
            assert call.interims == []
            await call.vad(True)
            await call.feed(tone(20))
            await call.say("हाँ", final=False)
            assert call.interims == ["हाँ"]
            assert getattr(call.pushed[-1], "_echosphere_stability_reference") is False
        finally:
            await call.close()

    async def test_a_replayed_final_is_dropped_and_a_real_repeat_is_not(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call, i=1)
            await call.say("हाँ जी", utterance=0)
            await call.say("हाँ जी", utterance=0)                    # the same message again
            assert call.finals == ["हाँ जी"] and call.drops() == ["duplicate_final"]
            clock.t += 1.0
            await speak(call, i=30)
            await call.say("हाँ जी", utterance=1)                    # the caller said it again
            assert call.finals == ["हाँ जी", "हाँ जी"]
            first, second = [f for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert first.result["turn_index"] == 0 and second.result["turn_index"] == 1
            for frame in (first, second):
                frame.result["request_id"] = "r1"
            assert final_event_key(first, "हाँ जी") != final_event_key(second, "हाँ जी")
        finally:
            await call.close()

    async def test_a_final_older_than_the_wait_is_not_fresh_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            clock.t += rt._PENDING_FINAL_S + 0.01
            await call.say("बहुत देर से")
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_without_positions_the_owed_final_passes_once(self, clock, monkeypatch):
        # A server that reports no positions: the speech that is open, else the
        # last one still awaiting its final.
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await call.stt._handle_message({"event": "transcript.final", "text": "हाँ बोलिए।"})
            await call.stt._handle_message({"event": "transcript.final", "text": "whatever"})
            assert call.finals == ["हाँ बोलिए।"] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()


# ── stale connections ───────────────────────────────────────────────────────

class _Socket:
    def __init__(self, messages, between=None):
        self.messages, self.between = list(messages), between

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        import json
        for i, message in enumerate(self.messages):
            if i and self.between is not None:
                await self.between(i)
            yield json.dumps(message)


class TestStaleConnection:
    async def test_messages_read_on_the_old_connection_are_dropped(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            await call.feed(tone(1))
            # No positions and no session id: only the reader's own
            # connection says this final is the old socket's.
            late = {"event": "transcript.final", "text": "ठीक है"}

            async def reconnect_before_second(i):
                if i == 1:
                    call.stt._epoch += 1
                    call.stt._begin_connection()
                    await call.begin()                              # the new session; speech goes on

            call.stt._websocket = _Socket([{"event": "pong"}, late], reconnect_before_second)
            await call.stt._receive_messages()
            call.stt._websocket = None
            assert call.stt._vad_open
            assert call.finals == [] and call.stats["stale_dropped"] == 1
        finally:
            await call.close()

    async def test_reconnect_owes_nothing_and_rejects_audio_it_never_sent(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            old = call.message("पुराना")

            async def reconnected(self_inner, attempt):
                return True
            monkeypatch.setattr(rt.SarvamRealtimeSTTService, "_reconnect_websocket", reconnected)
            assert await call.stt._reconnect_websocket(1) is True
            assert call.stt._epoch == 1 and call.stt._handed_bytes == 0
            assert not any(s.owed for s in call.stt._spans)
            await call.stt._handle_message(old)                     # covers bytes this session never sent
            assert call.finals == [] and call.drops() == ["stale_connection"]
        finally:
            await call.close()

    async def test_speech_across_a_reconnect_keeps_its_final(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            for n in range(5):
                await call.feed(tone(n))

            async def reconnected(self_inner, attempt):
                return True
            monkeypatch.setattr(rt.SarvamRealtimeSTTService, "_reconnect_websocket", reconnected)
            await call.stt._reconnect_websocket(1)
            call.received, call.open_at, call.utterances = 0, None, []     # a new session
            await call.begin()
            for n in range(5):
                await call.feed(tone(10 + n))
            await call.vad(False)
            assert call.utterances == [(0, 5 * FRAME)]
            await call.say("आधी बात")
            assert call.finals == ["आधी बात"]
        finally:
            await call.close()


# ── echo ────────────────────────────────────────────────────────────────────

REPLY = "आपका ऑर्डर नंबर बारह सौ चौंतीस है"


class TestEcho:
    async def _overlapping_speech(self, call):
        await call.bot(True)
        await speak(call)

    async def test_the_bots_own_words_over_its_audio_are_dropped(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await self._overlapping_speech(call)
            await call.say("ऑर्डर नंबर बारह सौ चौंतीस है")
            assert call.finals == [] and call.drops() == ["echo_text"]
            assert call.stt._spans[-1].echo == 1
        finally:
            await call.close()

    async def test_a_correction_with_a_new_word_is_kept(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await self._overlapping_speech(call)
            await call.say("नंबर बारह सौ तैंतालीस")                   # the last word is the caller's
            assert call.finals == ["नंबर बारह सौ तैंतालीस"]
        finally:
            await call.close()

    async def test_arrival_time_does_not_decide_echo(self, clock, monkeypatch):
        # Speech that overlapped the bot is judged the same whether its final
        # comes inside the tail or long after it.
        for delay in (0.1, rt._ECHO_TAIL_S + 0.5):
            spoken = SpokenTextReference()
            spoken.add(REPLY)
            call = await Call(monkeypatch, spoken=spoken).begin()
            try:
                await self._overlapping_speech(call)
                await call.bot(False)
                clock.t += delay
                await call.say("बारह सौ चौंतीस है")
                assert call.finals == [], delay
            finally:
                await call.close()

    async def test_the_same_words_said_after_the_bot_are_the_callers(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.bot(False)
            clock.t += rt._ECHO_TAIL_S + 0.1
            await speak(call)                                       # nothing was playing
            await call.say("बारह सौ चौंतीस है")
            assert call.finals == ["बारह सौ चौंतीस है"]
        finally:
            await call.close()

    async def test_an_echo_does_not_spend_the_next_speech(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await self._overlapping_speech(call)
            await call.say("बारह सौ चौंतीस है")                       # the bot's voice
            clock.t += 0.3
            await speak(call, i=40)
            await call.say("नहीं रुकिए")
            assert call.finals == ["नहीं रुकिए"] and call.drops() == ["echo_text"]
        finally:
            await call.close()

    def test_order_decides_not_shared_vocabulary(self):
        ref = SpokenTextReference()
        ref.add("move the blue kite then stop")
        assert ref.is_echo("move the blue kite") is True
        assert ref.is_echo("the blue kite then stop") is True
        assert ref.is_echo("blue kite") is True
        assert ref.is_echo("move the blue sail") is False            # a short correction
        assert ref.is_echo("kite blue the move") is False            # the bot's words, not its sentence
        assert ref.is_echo("move the blue kite then go now please") is False
        assert ref.is_echo("stop") is False                          # one word
        # One stretch of the sentence: of three words at most one may be skipped.
        assert ref.is_echo("move blue kite") is True
        assert ref.is_echo("move kite stop") is False
        assert ref.is_echo("move stop") is False

    @pytest.mark.parametrize("reference,said", [
        ("please do not stop now", "please do stop now"),            # the word left out reverses it
        ("कृपया अभी मत रुकिए", "कृपया अभी रुकिए"),
        ("pay without the late fee", "pay the late fee"),
        ("you will not be charged twice", "you will be charged twice"),
        ("आपको मत रुकना है", "आपको रुकना है"),
        ("ನೀವು ಇಲ್ಲ ಹೇಳಿದ್ದೀರಿ ಈಗ", "ನೀವು ಹೇಳಿದ್ದೀರಿ ಈಗ"),
    ])
    def test_a_word_left_out_is_not_the_bots_sentence(self, reference, said):
        ref = SpokenTextReference()
        ref.add(reference)
        assert ref.is_echo(reference) is True
        assert ref.is_echo(said) is False

    @pytest.mark.parametrize("reference,said", [
        ("please select the bronze handle from the list", "please select bronze handle from the list"),
        ("आप अपना ऑर्डर नंबर बताइए", "आप ऑर्डर नंबर बताइए"),
    ])
    def test_an_ordinary_word_dropped_from_the_return_is_still_the_return(self, reference, said):
        ref = SpokenTextReference()
        ref.add(reference)
        assert ref.is_echo(said) is True


# ── a final that never comes ────────────────────────────────────────────────

class TestMissingFinal:
    # The real clock here: a patched ``time.monotonic`` would stop the event
    # loop's own timers, and the wait under test is one of them.
    @pytest.fixture(autouse=True)
    def short_wait(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)

    async def test_an_empty_final_raises_the_signal_once(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await call.say("")                                      # the server heard no words
            await asyncio.sleep(0.05)
            assert call.missing == [1] and call.stats["finals_missing"] == 1
            [event] = call.recorder.of("stt_final_missing")
            assert event["generation"] == 1 and event["blank"] is True
        finally:
            await call.close()

    async def test_no_final_at_all_raises_it_too(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await asyncio.sleep(0.05)
            assert call.missing == [1]
            [event] = call.recorder.of("stt_final_missing")
            assert event["blank"] is False
        finally:
            await call.close()

    async def test_the_bots_own_voice_is_not_missing_speech(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await speak(call)
            await call.say("बारह सौ चौंतीस है")                       # the final of the return
            await asyncio.sleep(0.05)
            assert call.missing == [] and call.drops() == ["echo_text"]
            assert not call.stt._spans[-1].owed
        finally:
            await call.close()

    async def test_an_echo_partial_alone_settles_nothing(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            for n in range(10):
                await call.feed(tone(n))
            await call.say("बारह सौ चौंतीस", final=False)            # a partial that matches
            await call.say("नहीं नहीं रुकिए", final=False)             # then the caller's own words
            await call.vad(False)
            await asyncio.sleep(0.05)
            frame, = [f for f in call.pushed if isinstance(f, STTFinalMissingFrame)]
            assert frame.generation == 1
            # Where it happened and what was heard are separate facts; the
            # brain weighs them (heard words are owed a recovery).
            assert frame.during_reply is True
            assert frame.heard == "नहीं नहीं रुकिए"
        finally:
            await call.close()

    async def test_wordless_sound_under_a_reply_says_so(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.bot(True)
            await speak(call)
            await call.bot(False)
            await asyncio.sleep(0.05)
            frame, = [f for f in call.pushed if isinstance(f, STTFinalMissingFrame)]
            assert frame.during_reply is True
        finally:
            await call.close()

    async def test_speech_with_no_audio_awaits_nothing(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            await call.feed(ZEROS)
            await call.vad(False)
            await asyncio.sleep(0.05)
            assert call.missing == [] and call.stats["empty_spans"] == 1
        finally:
            await call.close()

    async def test_words_an_echo_or_new_speech_mean_nothing_is_missing(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await speak(call)
            await call.say("हाँ जी")                                  # words came
            await call.bot(True)
            await speak(call, i=30)
            await call.say("बारह सौ चौंतीस है")                       # the bot's own voice
            await speak(call, i=60)                                 # no final for this one ...
            await call.vad(True)                                    # ... but the caller speaks again
            await call.feed(tone(90))
            await asyncio.sleep(0.05)
            assert call.missing == []
        finally:
            await call.close()

    async def test_a_start_with_no_sound_does_not_mean_the_caller_spoke_again(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)                                       # no final for it ...
            await call.vad(True)                                    # ... and a start with only silence
            await call.feed(ZEROS)
            await asyncio.sleep(0.05)
            assert call.missing == [1]
        finally:
            await call.close()


# ── native endpointing ──────────────────────────────────────────────────────

class TestNative:
    async def test_no_boundary_events_and_the_silence_window_when_speech_ends(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await speak(call)
            assert call.jsons == []                                  # never speech_start / speech_end
            silence = (rt._NATIVE_SILENCE_DEFAULT_MS + rt._NATIVE_SILENCE_MARGIN_MS) * BPS // 1000
            assert call.received == 10 * FRAME + silence
            tail = b"".join(call.audio)[10 * FRAME:]
            assert tail == b"\x00" * silence
            assert max(len(chunk) for chunk in call.audio) <= 16000      # the server refuses above 32,000
            assert call.stats["silence_injected_ms"] == 1200.0
        finally:
            await call.close()

    async def test_silence_keeps_the_clock_and_playback_is_withheld(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            for _ in range(10):
                await call.feed(ZEROS)                               # the server needs it to end speech
            assert call.received == 10 * FRAME
            await call.bot(True)
            for n in range(10):
                await call.feed(tone(n))                             # the bot's audio on the line
            for _ in range(5):
                await call.feed(ZEROS)
            assert call.received == 10 * FRAME                       # nothing while the bot is audible
        finally:
            await call.close()

    async def test_the_servers_vad_decides_no_turn(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": 0.4})
            assert call.broadcasts == []                             # no proposed start or stop
            assert call.stt.service_metadata_frame().user_turn_strategies is None
            assert call.stats["provider_starts"] == 1
        finally:
            await call.close()

    async def test_a_final_is_attributed_to_local_speech_by_position(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            for n in range(50):
                await call.feed(tone(n))                             # 1 s of line audio, then speech
                clock.t += 0.02
            await speak(call, frames=20, i=60)
            span = call.stt._spans[-1]
            await call.say("नमस्ते", utterance=0, span=(52 * FRAME, 69 * FRAME))
            assert call.finals == ["नमस्ते"] and span.finals == 1 and not span.owed
            assert call.pushed[-1].result["turn_index"] == 0
        finally:
            await call.close()

    async def test_speech_only_the_server_heard_counts_while_the_bot_is_quiet(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            for n in range(50):
                await call.feed(tone(n))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.say("धीमी आवाज़", utterance=0, span=(10 * FRAME, 40 * FRAME))
            assert call.finals == ["धीमी आवाज़"] and call.stats["provider_only"] == 1
            assert getattr(call.pushed[-1], "_echosphere_mid_utterance") is False
            # The same while the bot is audible, or with the bot starting during it: no witness.
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 1})
            await call.bot(True)
            await call.say("गूंज", utterance=1, span=(41 * FRAME, 49 * FRAME))
            await call.bot(False)
            clock.t += rt._ECHO_TAIL_S + 0.1
            await call.say("गूंज", utterance=1, span=(41 * FRAME, 49 * FRAME))
            # One final per utterance: the second copy is a replay whatever it says.
            assert call.finals == ["धीमी आवाज़"] and call.drops() == ["no_vad_speech", "duplicate_final"]
        finally:
            await call.close()

    async def test_manual_never_takes_speech_only_the_server_heard(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            for n in range(50):
                await call.feed(tone(n))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.say("However", utterance=0, span=(10 * FRAME, 40 * FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()


# ── round 2: review findings (Codex, round 1) ───────────────────────────────

class TestOnsetAge:
    async def test_old_guarded_audio_is_not_an_onset(self, clock, monkeypatch):
        # Audio kept while the bot spoke, then seconds of the gate's silence:
        # that is the reply, not the start of what is said now.
        call = await Call(monkeypatch).begin()
        try:
            await call.bot(True)
            for n in range(10):
                await call.feed(tone(n))
            clock.t += 0.5                                           # only zeros meanwhile
            await call.vad(True)
            await call.feed(tone(40))
            await call.vad(False)
            assert b"".join(call.audio) == tone(40)
        finally:
            await call.close()

    async def test_released_onset_keeps_its_bot_overlap(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.feed(tone(1))                                 # kept under the bot
            await call.bot(False)
            clock.t += rt._ECHO_TAIL_S + 0.001                       # 601 ms: the tail is over ...
            clock.t -= 0.3                                           # ... but keep the audio fresh
            call.stt._bot_stopped_at = clock.t - rt._ECHO_TAIL_S - 0.001
            await call.feed(tone(2))                                 # quiet line: both go out
            assert b"".join(call.audio) + bytes(call.stt._audio_buffer) == tone(1) + tone(2)
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.say("बारह सौ चौंतीस है", utterance=0, span=(0, 2 * FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_idle_audio_sent_long_ago_is_no_ones_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            for n in range(10):
                await call.feed(tone(n))                             # line noise, nobody speaking
            await call.bot(True)
            clock.t += 4.0
            await call.vad(True)                                     # only the gate's silence follows
            await call.feed(ZEROS)
            await call.vad(False)
            assert call.events("speech_end") == [] and call.stats["empty_spans"] == 1
            await call.say("पुरानी आवाज़", utterance=0, span=(0, 10 * FRAME))
            assert call.finals == []
        finally:
            await call.close()


class TestStartupOrder:
    async def test_speech_before_the_session_goes_out_in_order_with_its_end(self, clock, monkeypatch):
        call = Call(monkeypatch)                                     # socket open, no session yet
        try:
            await call.bot(True)
            await call.feed(tone(1))                                 # kept under the bot
            await call.vad(True)
            await call.feed(tone(2))
            await call.vad(False)
            assert call.audio == [] and call.jsons == []
            await call.begin()                                       # no further input needed
            assert [j["event"] for j in call.jsons] == ["speech_start", "speech_end", "speech_start"]
            assert b"".join(call.audio) == tone(1) + tone(2)
            assert call.utterances == [(0, 2 * FRAME)]
            await call.say("रुकिए")
            assert call.finals == ["रुकिए"]
        finally:
            await call.close()

    async def test_a_failed_speech_end_is_retried_not_lost(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            await call.feed(tone(1))
            send = call.stt._send_json

            async def refuse(payload):
                if payload["event"] == "speech_end":
                    raise OSError("socket busy")
                return await send(payload)

            monkeypatch.setattr(call.stt, "_send_json", refuse)
            await call.vad(False)                                    # does not raise
            assert call.events("speech_end") == [] and call.stt._spans[-1].owed
            monkeypatch.setattr(call.stt, "_send_json", send)
            await call.feed(tone(2))                                 # the next write carries it
            assert call.events("speech_end") == ["speech_end"]
            assert call.utterances == [(0, FRAME)]
        finally:
            await call.close()


class TestOneFinalPerUtterance:
    async def test_a_revised_replay_starts_nothing(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await call.say("नीला पहिया दिखाओ", utterance=0)
            await call.say("नीला पहिया दिखाओ!", utterance=0)           # punctuation changed
            await call.say("नीले पहिये दिखाओ", utterance=0)           # a word changed
            await call.say("नीला", utterance=0, final=False)         # a partial after the final
            assert call.finals == ["नीला पहिया दिखाओ"] and call.interims == []
            assert call.drops() == ["duplicate_final", "duplicate_final"]
        finally:
            await call.close()

    async def test_an_identified_utterance_keeps_its_speech_without_positions(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            await call.feed(tone(1))
            await call.say("बैंगनी", final=False)                    # utterance 0, positioned
            await call.vad(False)
            await call.vad(True)                                     # the next speech has begun
            await call.feed(tone(2))
            await call.stt._handle_message(
                {"event": "transcript.final", "text": "बैंगनी स्याही", "utterance_idx": 0}
            )
            first, second = call.stt._spans[0], call.stt._span
            assert (first.finals, first.owed, second.finals) == (1, False, 0)
        finally:
            await call.close()

    async def test_a_message_of_another_session_is_dropped_by_name(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()                       # session r1
        try:
            await speak(call)
            other = {**call.message("पुराना"), "request_id": "r0"}
            await call.stt._handle_message(other)
            assert call.finals == [] and call.drops() == ["stale_connection"]
            assert call.stt._spans[-1].owed                          # the real final is still awaited
            await call.say("नया")
            assert call.finals == ["नया"]
        finally:
            await call.close()


class TestEchoReference:
    async def test_a_later_reply_cannot_add_or_remove_evidence(self, clock, monkeypatch):
        for late_text, expected in ((REPLY, ["बारह सौ चौंतीस है"]), ("कुछ और " * 31, [])):
            spoken = SpokenTextReference()
            if not expected:
                spoken.add(REPLY)                                    # reply 1 says the words
            call = await Call(monkeypatch, spoken=spoken).begin()
            try:
                await call.bot(True)
                await speak(call)
                await call.bot(False)
                clock.t += 1.0
                await call.bot(True)                                 # reply 2
                spoken.add(late_text)
                await call.say("बारह सौ चौंतीस है")                   # the late final of the first speech
                assert call.finals == expected
            finally:
                await call.close()

    async def test_an_earlier_replys_words_do_not_judge_speech_over_this_one(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.bot(False)
            clock.t += 6.0
            spoken.add("अब आपका पता बताइए")
            await call.bot(True)
            await speak(call)
            await call.say("बारह सौ चौंतीस है")                       # the caller repeats old words
            assert call.finals == ["बारह सौ चौंतीस है"]
        finally:
            await call.close()

    async def test_a_number_written_as_digits_is_still_the_bots_sentence(self, clock, monkeypatch):
        # Seen on the live socket: the bot said the number in words, the
        # final of its return writes digits, the partials keep the words.
        for partial, expected in (
            ("ऑर्डर नंबर बारह सौ चौंतीस है", []),                     # the bot's sentence, word for word
            ("ऑर्डर नंबर बारह सौ तैंतालीस है", ["ऑर्डर नंबर 1243 है"]),   # the caller's own number
            (None, ["ऑर्डर नंबर 1243 है"]),                          # no partial: nothing vouches for the digits
        ):
            spoken = SpokenTextReference()
            spoken.add(REPLY)
            call = await Call(monkeypatch, spoken=spoken).begin()
            try:
                await call.bot(True)
                await call.vad(True)
                for n in range(10):
                    await call.feed(tone(n))
                if partial:
                    await call.say(partial, final=False)
                await call.vad(False)
                await call.say("ऑर्डर नंबर 1234 है" if not expected else expected[0])
                assert call.finals == expected, partial
            finally:
                await call.close()

    def test_a_new_word_in_any_script_is_the_callers(self):
        ref = SpokenTextReference()
        ref.add("shift the copper wheel north")
        assert ref.is_echo("shift the copper wheel north") is True
        assert ref.is_echo("shift the copper wheel south") is False      # the fifth word changed
        assert ref.is_echo("shift the copper wheel north stop") is False  # a stop after the sentence
        assert ref.is_echo("copper wheel આવો") is False                   # a word in another script
        ref.add("rack 335")
        assert ref.is_echo("rack 335") is True and ref.is_echo("rack 35") is False


class TestNativeProviderEpisodes:
    async def test_unrelated_server_only_text_cannot_answer_local_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": FRAME / BPS})
            clock.t += 0.6                                           # more than a pre-roll of line silence
            for _ in range(30):
                await call.feed(ZEROS)
            await call.vad(True)
            await call.feed(tone(2))
            await call.say("पुरानी बात", utterance=0, span=(0, FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
            assert call.stt._span.finals == 0
        finally:
            await call.close()

    async def test_the_leading_part_of_the_same_speech_passes_once_on_its_own(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": FRAME / BPS})
            await call.vad(True)                                     # the local VAD joins late
            await call.feed(tone(2))
            await call.say("पहला हिस्सा", utterance=0, span=(0, FRAME))
            await call.say("दूसरा हिस्सा", utterance=1, span=(FRAME, 2 * FRAME))
            span = call.stt._span
            assert call.finals == ["पहला हिस्सा", "दूसरा हिस्सा"]
            # The span keeps the lead's audio; the lead's words answered it.
            assert (span.start_pos, span.lead_end, span.led_by, span.finals) == (0, FRAME, 0, 1)
            assert span.lead_answered and span.answered[0] == (0, FRAME)
        finally:
            await call.close()

    async def test_bot_audio_denies_an_utterance_for_good(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.bot(True)
            await call.bot(False)
            clock.t += rt._ECHO_TAIL_S + 0.1
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})   # repeated
            assert call.stt._provider_utterances == {0: False}
            await call.say("गूंज", utterance=0, span=(0, FRAME))
            assert call.finals == []
        finally:
            await call.close()

    async def test_an_old_server_only_utterance_is_not_what_is_said_now(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            clock.t += rt._PENDING_FINAL_S + 0.1
            await call.say("देर से", utterance=0, span=(0, FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_each_utterance_reports_its_own_end(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": 0.02})
            await call.say("एक", utterance=0, span=(0, FRAME))
            await call.feed(tone(2))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 1})
            await call.say("दो", utterance=1, span=(FRAME, 2 * FRAME))
            # The server ends the third before it sends the second one's words.
            await call.feed(tone(3))
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 1, "speech_end_s": 0.04})
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 2})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 2, "speech_end_s": 0.06})
            await call.say("तीन", utterance=2, span=(2 * FRAME, 3 * FRAME))
            ends = [f.result["speech_end_audio_position_s"] for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert ends == [0.02, None, 0.06]
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 3})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 3, "speech_end_s": 0.08})
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 4})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 4, "speech_end_s": 0.09})
            await call.feed(tone(4, 2))
            await call.say("चार", utterance=3, span=(3 * FRAME, 4 * FRAME))        # after the next one ended
            assert call.pushed[-1].result["speech_end_audio_position_s"] == 0.08
        finally:
            await call.close()

    async def test_padding_that_did_not_reach_the_socket_is_not_counted(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1))
            sends = 0
            send = call.stt._send_audio_chunk

            async def one_then_closed(chunk):
                nonlocal sends
                sends += 1
                if sends > 2:                                        # the speech, one padding message, then no more
                    return False
                return await send(chunk)

            monkeypatch.setattr(call.stt, "_send_audio_chunk", one_then_closed)
            await call.vad(False)
            assert call.received == call.stt._handed_bytes == FRAME + 16000
            assert call.stats["silence_injected_ms"] == 1000.0
        finally:
            await call.close()


# ── review round 2 ──────────────────────────────────────────────────────────

class TestWrittenNumbers:
    """A final writes digits where the bot (and the partial) said words."""

    @pytest.mark.parametrize("words,readings", [
        ("forty seven", {"47"}),                      # one value, never 407
        ("बारह सौ चौंतीस", {"1234"}),
        ("एक हज़ार दो सौ चौंतीस", {"1234"}),
        ("एक दो तीन चार", {"1234"}),                  # digit by digit
        ("zero zero nine eight", {"0098"}),           # zeros are digits, not values
        ("zero five", {"05"}),
        ("twelve thirty four", {"1234"}),             # two values in a row
        ("seven four", {"74"}),
        ("1 2 3 4", {"1234"}),
        ("double nine", {"99"}),                      # a repetition word says the digit again
        ("six zero double one", {"6011"}),
        ("triple two five", {"2225"}),
        ("double", set()),                            # nothing to repeat
        ("double forty", set()),                      # only a digit word is repeated
        ("double double nine", set()),
    ])
    def test_the_ways_a_spoken_number_is_written(self, words, readings):
        from shared.orchestration.spoken_numbers import spoken_number_part, spoken_number_readings
        parts = [spoken_number_part(word) for word in words.split()]
        assert (set(spoken_number_readings(parts)) if all(parts) else set()) == readings

    @pytest.mark.parametrize("text,echo", [
        ("pack 47 bolts", True),
        ("pack 49 bolts", False),                     # another value
        ("pack 407 bolts", False),
        ("pack 47 bolts 91", False),                  # a number the bot did not say
        ("pack 47", True),
        ("47", True),                                 # stands for two of the bot's words
        ("91", False),
        ("pack -47 bolts", False),                    # a sign is part of the number
        ("pack 4.7 bolts", False),
    ])
    def test_digits_stand_only_for_the_number_the_bot_said(self, text, echo):
        ref = SpokenTextReference()
        ref.add("pack forty seven bolts")
        assert ref.is_echo(text, numbers_as_spoken=True) is echo
        assert ref.is_echo(text) is False             # never without being asked

    def test_signs_and_decimal_points_are_kept(self):
        from voice_runtime.spoken_text import echo_words
        # An amount is its parts: the sign is the word "minus", the unit its name.
        assert echo_words("set it to -17, then 3.5 or 1,234. (47)") == [
            "set", "it", "to", "minus", "17", "then", "3.5", "or", "1234", "47",
        ]
        ref = SpokenTextReference()
        ref.add("set dial to 3.5")
        assert ref.is_echo("set dial to 3.5") is True and ref.is_echo("set dial to 35") is False

    async def test_the_partial_of_the_same_utterance_must_vouch(self, clock, monkeypatch):
        for case, expected in (("same", []), ("other_utterance", ["26"]), ("reconnect", ["26"])):
            spoken = SpokenTextReference()
            spoken.add("twenty six")
            call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
            try:
                await call.bot(True)
                await call.vad(True)
                for n in range(10):
                    await call.feed(tone(n))
                await call.say("twenty six", 0, final=False, span=(0, 10 * FRAME))
                if case == "reconnect":
                    call.stt._epoch += 1
                    call.stt._begin_connection()
                    await call.begin()
                    await call.feed(tone(40))
                await call.say("26", 1 if case == "other_utterance" else 0, span=(0, FRAME))
                assert call.finals == expected, case
            finally:
                await call.close()


class TestOnsetOverlap:
    @pytest.mark.parametrize("released_before_start", [False, True])
    async def test_an_onset_from_the_tail_is_still_speech_over_the_bot(self, clock, monkeypatch, released_before_start):
        # Kept in the last moments of the reply's tail; the local start comes
        # just after the tail. Its words are still judged against the reply.
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.bot(False)
            clock.t += 0.5
            await call.feed(tone(3, 5))                       # under the tail: kept, not sent
            clock.t += 0.15                                   # the tail is over
            if released_before_start:
                await call.feed(tone(4))                      # ordinary line audio sends it first
                clock.t += 0.05
            await call.vad(True)
            await call.feed(tone(5, 5))
            await call.vad(False)
            assert call.stt._spans[-1].bot_overlap
            await call.say("ऑर्डर नंबर बारह सौ चौंतीस है")
            assert call.finals == [] and call.drops() == ["echo_text"]
        finally:
            await call.close()


class TestReferenceWindow:
    async def test_a_reply_that_finished_earlier_is_not_what_is_playing(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            spoken.add("paint the lower dial")
            await call.bot(True)
            clock.t += 0.3
            await call.bot(False)
            clock.t += 0.75                                # past the tail: a new stretch follows
            spoken.add("build another desk")
            await call.bot(True)
            clock.t += 0.5
            await speak(call)
            await call.say("paint the lower dial")           # only the earlier reply's words
            assert call.finals == ["paint the lower dial"]
            await speak(call, i=30)
            await call.say("build another desk")             # what is playing now
            assert call.finals == ["paint the lower dial"] and call.drops() == ["echo_text"]
        finally:
            await call.close()

    async def test_words_recorded_after_the_audio_cannot_be_in_it(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))                      # captured before any reply existed
            clock.t += 0.03
            spoken.add("lead the parade")
            await call.bot(True)
            clock.t += 0.2
            await call.vad(False)
            await call.say("lead the parade")
            assert call.finals == ["lead the parade"] and call.drops() == []
        finally:
            await call.close()


class TestCoverage:
    """Native: a final answers the audio it covers, not the whole speech."""

    @pytest.fixture(autouse=True)
    def short_wait(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)

    @pytest.mark.parametrize("tail_frames,when,missing", [
        (50, "during", []),          # 1.0 s after the final: the pause that ended the speech
        (51, "during", [1]),         # more: another utterance that got no words
        (51, "after", [1]),          # the same when the final comes after the stop
        (50, "after", []),
    ])
    async def test_a_split_final_leaves_the_rest_owed(self, monkeypatch, tail_frames, when, missing):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            if when == "during":
                await call.say("bend the fork", 0, span=(0, 5 * FRAME))
            for n in range(tail_frames):
                await call.feed(tone(10 + n % 50))
            await call.vad(False)
            if when == "after":
                await call.say("bend the fork", 0, span=(0, 5 * FRAME))
            await asyncio.sleep(0.05)
            assert call.finals == ["bend the fork"] and call.missing == missing
            assert not call.stt._spans[-1].owed
        finally:
            await call.close()

    async def test_a_final_with_no_words_answers_nothing(self, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.say("", 0, span=(0, 5 * FRAME))        # the server heard no words in it
            await call.feed(tone(2, 5))
            await call.vad(False)
            await asyncio.sleep(0.05)
            assert call.finals == [] and call.missing == [1]
        finally:
            await call.close()

    async def test_coverage_moves_with_the_positions(self, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            stt = call.stt
            await call.vad(True)
            await call.feed(tone(1, 10))
            await call.say("bend the fork", 0, span=(0, 6 * FRAME))
            span = stt._span
            assert (span.start_pos, span.covered_to) == (0, 6 * FRAME)
            stt._remove_positions(2 * FRAME, FRAME)           # held audio dropped inside it
            assert (span.start_pos, span.covered_to, stt._handed_bytes) == (0, 5 * FRAME, 9 * FRAME)
            span.start_pos = 3 * FRAME
            stt._insert_positions(FRAME, 4 * FRAME, None)     # an earlier speech's padding went out first
            assert (span.start_pos, span.covered_to, stt._handed_bytes) == (7 * FRAME, 9 * FRAME, 13 * FRAME)
        finally:
            await call.close()

    async def test_a_delivered_lead_does_not_answer_a_long_continuation(self, monkeypatch):
        for frames, missing in ((10, []), (60, [1])):
            call = await Call(monkeypatch, endpointing="vad").begin()
            try:
                await call.feed(tone(1, 5))                                  # only the server hears it
                await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
                await call.stt._handle_message(
                    {"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": 5 * FRAME / BPS})
                await call.say("lift the cover", 0, span=(0, 5 * FRAME))
                await call.vad(True)
                for n in range(frames):
                    await call.feed(tone(10 + n % 50))
                await call.vad(False)
                await asyncio.sleep(0.05)
                assert call.finals == ["lift the cover"] and call.missing == missing, frames
            finally:
                await call.close()


class TestLead:
    async def _first_speech(self, call):
        await call.vad(True)
        await call.feed(tone(1, 5))
        await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
        await call.say("lift", 0, final=False, span=(0, 5 * FRAME))
        await call.vad(False)

    async def test_speech_that_belongs_to_earlier_local_speech_leads_nothing(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await self._first_speech(call)
            await call.stt._handle_message(
                {"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": 5 * FRAME / BPS})
            clock.t += 0.1
            await call.vad(True)                              # within the pre-roll of the first
            await call.feed(tone(20, 5))
            await call.say("lift the gate", 0, span=(0, 5 * FRAME))
            await call.vad(False)
            first, second = call.stt._spans
            assert (first.finals, second.finals) == (1, 0) and call.finals == ["lift the gate"]
            assert second.led_by is None and second.start_pos >= first.end_pos and second.owed
        finally:
            await call.close()

    async def test_words_passed_on_before_the_local_start_are_its_lead_in_any_order(self, clock, monkeypatch):
        for end_event in ("before", "after", "unnamed"):
            call = await Call(monkeypatch, endpointing="vad").begin()
            try:
                await call.feed(tone(1, 5))
                await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
                end = {"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": 5 * FRAME / BPS}
                if end_event == "unnamed":
                    end.pop("utterance_idx")
                if end_event != "after":
                    await call.stt._handle_message(end)
                await call.say("switch the latch", 0, span=(0, 5 * FRAME))
                clock.t += 0.1
                await call.vad(True)
                if end_event == "after":
                    await call.stt._handle_message(end)
                await call.feed(ZEROS)
                await call.vad(False)
                span = call.stt._spans[-1]
                assert call.finals == ["switch the latch"], end_event
                assert span.lead_answered and span.lead_end == 5 * FRAME and not span.owed, end_event
            finally:
                await call.close()

    async def test_server_only_speech_after_local_speech_cannot_answer_for_it(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await speak(call)                                 # awaiting its own words
            span = call.stt._spans[-1]
            assert span.owed
            await call.feed(tone(40, 5))                      # later, only the server hears it
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 1})
            late = (call.stt._handed_bytes - 5 * FRAME, call.stt._handed_bytes)
            await call.say("turn it off", 1, span=late)
            assert call.finals == [] and call.drops() == ["no_vad_speech"] and span.owed
        finally:
            await call.close()

    async def test_an_identified_utterance_without_positions_stays_with_its_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.say("please check", 0, final=False, span=(0, 5 * FRAME))   # identified by its audio
            await call.vad(False)
            await call.vad(True)                              # the next speech is going on
            await call.feed(tone(20, 5))
            await call.stt._handle_message(
                {"event": "transcript.final", "text": "please check it", "language": "hi-IN", "utterance_idx": 0})
            first, second = call.stt._spans[-1], call.stt._span
            assert call.finals == ["please check it"] and (first.finals, second.finals) == (1, 0)
        finally:
            await call.close()

    async def test_the_lead_without_positions_is_still_its_own_utterance(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))                       # only the server hears it
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.stt._handle_message(
                {"event": "vad.speech_end", "utterance_idx": 0, "speech_end_s": 5 * FRAME / BPS})
            clock.t += 0.1
            await call.vad(True)
            await call.feed(tone(20, 5))
            await call.stt._handle_message(
                {"event": "transcript.final", "text": "switch the latch", "language": "hi-IN", "utterance_idx": 0})
            span = call.stt._span
            assert call.finals == ["switch the latch"] and span.finals == 0
            assert span.led_by == 0 and span.lead_answered and span.lead_end == 5 * FRAME
        finally:
            await call.close()

    async def test_a_long_utterance_follows_its_audio_into_the_next_local_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.say("please check", 0, final=False, span=(0, 5 * FRAME))   # bound to the first
            await call.vad(False)
            clock.t += 3.0                                    # the first is long over
            await call.vad(True)
            for n in range(50):
                await call.feed(tone(10 + n))
            await call.vad(False)
            await call.say("please check the upper hinge", 0, span=(0, call.stt._handed_bytes))
            first, second = call.stt._spans
            assert call.finals == ["please check the upper hinge"]
            assert (first.finals, second.finals) == (0, 1)
        finally:
            await call.close()

    async def test_older_server_only_speech_stays_out_after_the_wait(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))
            await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
            await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0})
            clock.t += 0.6                                  # not a lead: too long before
            await speak(call, i=20)
            call.stt._spans[-1].owed = False                  # its wait has ended
            await call.say("check the wheel", 0, span=(0, 5 * FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_an_ended_utterance_is_not_made_newer(self, clock, monkeypatch):
        for late in ("partial", "end"):
            call = await Call(monkeypatch, endpointing="vad").begin()
            try:
                await call.feed(tone(1, 5))
                await call.stt._handle_message({"event": "vad.speech_start", "utterance_idx": 0})
                await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0})
                clock.t += 2.4
                if late == "partial":
                    await call.say("lift the", 0, final=False, span=(0, 5 * FRAME))
                else:
                    await call.stt._handle_message({"event": "vad.speech_end", "utterance_idx": 0})
                clock.t += 0.2                              # 2.6 s after it was last heard
                await call.say("lift the gate", 0, span=(0, 5 * FRAME))
                assert call.finals == [] and call.drops() == ["no_vad_speech"], late
            finally:
                await call.close()


class TestWriter:
    async def test_a_failed_speech_end_is_tried_again_when_only_silence_follows(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            send, failed = call.stt._send_json, []

            async def flaky(payload):
                if payload["event"] == "speech_end" and not failed:
                    failed.append(payload)
                    return False
                return await send(payload)

            monkeypatch.setattr(call.stt, "_send_json", flaky)
            await speak(call)
            assert call.events("speech_end") == [] and len(call.stt._ends) == 1
            await call.feed(ZEROS)                            # the gate's silence, nothing else
            assert call.events("speech_end") == ["speech_end"] and not call.stt._ends
            assert call.events("speech_start") == ["speech_start"] * 2
        finally:
            await call.close()

    async def test_native_padding_goes_on_where_a_failed_write_stopped(self, clock, monkeypatch):
        for fail_at in (0, 1):                                # 1.2 s at 8 kHz is two messages
            call = await Call(monkeypatch, endpointing="vad").begin()
            try:
                send, calls = call.stt._send_audio_chunk, []

                async def flaky(chunk, send=send, calls=calls, fail_at=fail_at):
                    silent = not any(chunk)
                    if silent:
                        calls.append(len(chunk))
                        if len(calls) == fail_at + 1:
                            raise OSError("scripted")
                    await send(chunk)

                monkeypatch.setattr(call.stt, "_send_audio_chunk", flaky)
                await call.vad(True)
                await call.feed(tone(1, 5))
                await call.vad(False)
                span = call.stt._spans[-1]
                total = int(BPS * 1.2)
                assert span.pad_sent < total and call.stt._ends
                await call.vad(True)                          # the next speech: the rest goes first
                await call.feed(tone(20, 5))
                await call.vad(False)
                assert span.pad_sent == total and not call.stt._ends
                padding = sum(len(chunk) for chunk in call.audio if not any(chunk))
                assert padding == 2 * total, fail_at
                first, second = call.stt._spans
                assert (first.start_pos, first.end_pos) == (0, 5 * FRAME)
                assert second.start_pos == 5 * FRAME + total and second.end_pos == second.start_pos + 5 * FRAME
            finally:
                await call.close()

    async def test_speech_whose_held_audio_was_dropped_ends_nothing(self, clock, monkeypatch):
        call = Call(monkeypatch)                              # the session has not begun
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.vad(False)
            await call.vad(True)
            for n in range(int(6.1 * 50)):                    # past the bound on held audio
                await call.feed(tone(2 + n % 100))
            await call.vad(False)
            await call.begin()
            assert call.events("speech_end") == ["speech_end"]            # only the speech with audio
            assert call.utterances == [(0, call.received)]
            assert call.stt._handed_bytes == call.received
        finally:
            await call.close()

    async def test_the_message_being_written_is_not_in_the_buffer(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            seen = []
            send = call.stt._send_audio_chunk

            async def watching(chunk):
                stt = call.stt
                # received + being written + waiting = everything accepted
                seen.append((call.received, bytes(stt._in_flight), len(stt._audio_buffer), stt._handed_bytes))
                await send(chunk)

            monkeypatch.setattr(call.stt, "_send_audio_chunk", watching)
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.feed(tone(2, 5))
            assert len(seen) >= 2 and call.stt._in_flight == b""
            for received, writing, waiting, handed in seen:
                assert writing and received + len(writing) + waiting == handed
        finally:
            await call.close()

    async def test_a_write_stalled_on_the_old_connection_does_not_block_the_new_one(self, monkeypatch):
        # The real clock: the wait below is one of the event loop's timers.
        call = await Call(monkeypatch).begin()
        try:
            stalled, release = asyncio.Event(), asyncio.Event()
            send = call.stt._send_audio_chunk

            async def stall(chunk):
                if not stalled.is_set():
                    stalled.set()
                    await release.wait()                      # the old socket never takes it
                    return
                await send(chunk)

            monkeypatch.setattr(call.stt, "_send_audio_chunk", stall)
            await call.vad(True)
            old = asyncio.get_running_loop().create_task(call.feed(tone(1, 5)))
            await stalled.wait()
            call.stt._epoch += 1
            call.stt._begin_connection()

            async def new_session():
                await call.begin()
                await call.feed(tone(2, 5))

            new = asyncio.get_running_loop().create_task(new_session())
            done, _ = await asyncio.wait({new}, timeout=1)
            free = bool(done) and bool(call.received) and not old.done()   # the new writer did not wait
            release.set()
            await asyncio.gather(old, new)
            assert free
            assert b"".join(call.audio) + bytes(call.stt._audio_buffer) == tone(1, 5) + tone(2, 5)
        finally:
            release.set()
            await call.close()

    async def test_upstreams_last_drain_stays_within_the_message_limit(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            call.stt._audio_buffer.extend(tone(1, 150))       # 3 s waiting
            await call.stt._flush_audio_buffer()
            assert sum(map(len, call.audio)) == 150 * FRAME
            assert max(map(len, call.audio)) <= rt._MAX_AUDIO_MESSAGE_BYTES and not call.stt._audio_buffer
        finally:
            await call.close()


class TestReconnectRound2:
    @pytest.fixture(autouse=True)
    def short_wait(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)

    async def _swap(self, call):
        call.stt._epoch += 1
        call.stt._begin_connection()
        await call.begin()

    async def test_a_fresh_onset_survives_the_swap_and_an_old_one_does_not(self, clock, monkeypatch):
        for age, kept in ((0.1, True), (0.6, False)):
            call = await Call(monkeypatch).begin()
            try:
                await call.bot(True)
                onset = tone(7, 3)
                await call.feed(onset)                        # kept under the bot, never sent
                await self._swap(call)
                clock.t += age
                await call.vad(True)
                await call.feed(tone(9))
                accepted = b"".join(call.audio) + bytes(call.stt._audio_buffer)
                assert accepted == (onset if kept else b"") + tone(9), age
            finally:
                await call.close()

    async def test_speech_the_old_connection_took_unanswered_is_reported_once(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))                       # all of it went to the old connection
            await self._swap(call)
            await call.vad(False)                             # nothing new to send or to end
            await asyncio.sleep(0.05)
            assert call.missing == [1] and call.events("speech_end") == []
            assert call.stats["empty_spans"] == 0
        finally:
            await call.close()

    async def test_closed_speech_is_owed_nothing_by_the_new_session_but_is_reported(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            span = call.stt._spans[-1]
            assert span.owed
            await self._swap(call)
            assert not span.owed and call.stt._oldest_owed() is None
            await asyncio.sleep(0.05)
            assert call.missing == [1]
        finally:
            await call.close()

    async def test_audio_a_final_already_answered_is_not_sent_again(self, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            tail = tone(9)[: FRAME // 2]
            call.stt._in_flight = tone(8)                     # a write that has not returned
            call.stt._handed_bytes += FRAME
            call.stt._audio_buffer.extend(tail)
            call.stt._handed_bytes += len(tail)
            await call.say("check the hinge", 0, span=(0, 6 * FRAME))    # the old peer had it all
            sent = len(call.audio)
            await self._swap(call)
            assert bytes(call.stt._audio_buffer) == tail and call.stt._in_flight == b""
            assert not (call.stt._span.lost or call.stt._span.lost_tail) and len(call.audio) == sent
        finally:
            await call.close()


class TestMissingContext:
    @pytest.fixture(autouse=True)
    def short_wait(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)

    @pytest.mark.parametrize("partials,heard", [
        (["आपका"], ""),                                   # one of the bot's own words: no evidence
        (["आपका", "आपका ऑर्डर नंबर"], ""),                 # ... then its sentence: still none
        (["आपका", "नहीं रुकिए"], "नहीं रुकिए"),             # the caller's words
        (["नहीं रुकिए", "आपका ऑर्डर नंबर"], ""),           # the recogniser settled on the bot's sentence
    ])
    async def test_heard_is_what_the_caller_may_have_said(self, monkeypatch, partials, heard):
        spoken = SpokenTextReference()
        spoken.add(REPLY)
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 5))
            for text in partials:
                await call.say(text, final=False)
            await call.vad(False)
            for _ in range(200):
                if call.missing:
                    break
                await asyncio.sleep(0.001)
            frame, = [f for f in call.pushed if isinstance(f, STTFinalMissingFrame)]
            assert frame.during_reply is True and frame.heard == heard
        finally:
            await call.close()

    @pytest.mark.parametrize("case,during_reply", [
        ("under", True),             # began and ended while the bot was audible
        ("began_before", False),     # the caller was already speaking
        ("began_just_before", False),   # ... even if no audio came before the reply did
        ("went_on", False),          # ... or kept speaking after the reply and its tail
    ])
    async def test_only_speech_wholly_under_the_reply_says_so(self, monkeypatch, case, during_reply):
        call = await Call(monkeypatch).begin()
        try:
            if not case.startswith("began"):
                await call.bot(True)
            await call.vad(True)
            if case == "began_just_before":
                await call.bot(True)
            await call.feed(tone(1, 5))
            if case == "began_before":
                await call.bot(True)
            if case == "went_on":
                await call.bot(False)
                call.stt._bot_stopped_at -= 0.7             # past the tail (the real clock runs here)
                await call.feed(tone(20, 5))
            await call.vad(False)
            for _ in range(200):
                if call.missing:
                    break
                await asyncio.sleep(0.001)
            frame, = [f for f in call.pushed if isinstance(f, STTFinalMissingFrame)]
            assert frame.during_reply is during_reply and frame.heard == ""
        finally:
            await call.close()



# ── review round 3 ──────────────────────────────────────────────────────────

async def provider(call: Call, speaking: bool, idx=0, end: int | None = None):
    message = {"event": "vad.speech_start" if speaking else "vad.speech_end"}
    if idx is not None:
        message["utterance_idx"] = idx
    if not speaking:
        message["speech_end_s"] = (call.stt._handed_bytes if end is None else end) / BPS
    await call.stt._handle_message(message)


async def reconnect(call: Call):
    call.stt._epoch += 1
    call.stt._begin_connection()
    await call.begin()


async def wait_for_watch(call: Call):
    for _ in range(60):
        await asyncio.sleep(0.001)


class TestWholeNumbers:
    """Digits stand for a WHOLE number of the bot's the partial vouched for."""

    @pytest.mark.parametrize("reference,partial,final,echo", [
        ("fit forty seven pins", None, "fit 47 pins", True),
        ("fit forty seven pins", None, "fit 40 pins", False),                 # the unit dropped
        ("fit forty seven pins", None, "fit 7 pins", False),                  # the tens dropped
        ("fit forty seven pins", None, "fit 40 7 pins", False),               # two numbers, not one
        ("fit forty seven pins", "fit forty pins", "fit 40 pins", False),     # the partial already said so
        ("fit forty seven pins", "fit forty", "fit 47 pins", True),           # a partial that ended inside it
        ("fit forty seven pins", "fit forty seven", "fit 47 pins", True),
        ("set twelve pins or twenty six hooks", "set twelve pins", "26", False),          # another number
        ("set twelve pins or twenty six hooks", "set twelve pins", "set 12 pins", True),
        ("कोड बारह सौ चौंतीस है", None, "कोड 1234 है", True),
        ("कोड बारह सौ चौंतीस है", None, "कोड 1200 है", False),
        ("zero zero nine eight", None, "0098", True),
        ("zero zero nine eight", None, "98", False),                          # zeros are digits
        ("tag 0098 here", None, "tag 98 here", False),                        # written digits are literal
        ("tag 100 5 here", None, "tag 105 here", False),                      # ... and never added up
        ("tag 100 5 here", None, "tag 1005 here", False),                     # ... or joined
        ("press five now", None, "5", False),                                 # one word of the bot's
        ("press twenty five now", None, "25", True),                          # two
        ("fit minus seventeen pins", None, "fit 17 pins", False),             # the sign is the number's
        ("fit minus seventeen pins", None, "fit -17 pins", True),
        ("fit minus seventeen pins", None, "fit minus 17 pins", True),
        ("mark teen here", None, "mark ten here", False),                     # one key, two numbers
        ("fit one hundred and five pins", None, "fit 105 pins", True),
        ("pin one two three four five six seven", None, "pin 1234567", True),
        ("કોડ એક બે છે", None, "કોડ ૧૨ છે", True),                             # digits of any script
        ("set ² on top", None, "set 3 on top", False),
    ])
    def test_digits_for_a_spoken_number(self, reference, partial, final, echo):
        ref = SpokenTextReference()
        ref.add(reference)
        proof = ref.echo_match(partial or reference)
        assert ref.is_echo(final) is False or reference == final
        assert bool(proof and ref.is_echo(final, numbers_as_spoken=proof)) is echo

    def test_a_number_word_is_never_the_word_skipped(self):
        ref = SpokenTextReference()
        ref.add("turn dial forty seven times then stop now")
        assert ref.is_echo("turn forty seven times then stop now") is True       # "dial" skipped
        assert ref.is_echo("turn dial forty times then stop now") is False       # 47 is not 40
        assert ref.is_echo("turn dial seven times then stop now") is False
        ref = SpokenTextReference()
        ref.add("go one hundred and five steps on then stop")
        assert ref.is_echo("go one hundred five steps on then stop") is True     # the connector has no value

    def test_keys_keep_what_changes_a_value(self):
        from voice_runtime.spoken_text import echo_words
        assert echo_words(".5 +17 1/7 4-7 3.5kg - 17 ૧૨ 17. (1,234)") == [
            ".5", "+17", "1/7", "4-7", "3.5", "kilogram", "minus", "17", "12", "17", "1234",
        ]
        assert echo_words("12\u0964 \u201c47\u201d \u22129") == ["12", "47", "minus", "9"]   # the danda, curly quotes, a minus sign
        for said, heard in (("35kg", "3.5kg"), ("5", ".5"), ("17", "- 17"), ("17", "+17"), ("17", "1/7"), ("47", "4-7")):
            ref = SpokenTextReference()
            ref.add(f"set to {said} now")
            assert ref.is_echo(f"set to {said} now") is True
            assert ref.is_echo(f"set to {heard} now", numbers_as_spoken=True) is False

    def test_written_digits_are_literal_in_the_readings(self):
        from shared.orchestration.spoken_numbers import spoken_number_part, spoken_number_readings
        for words, readings in (("0098", {"0098"}), ("100 5", {"1005"}), ("5", {"5"}), ("२०", {"20"})):
            assert set(spoken_number_readings([spoken_number_part(w) for w in words.split()])) == readings
        assert spoken_number_part("²") == ("digits", "2") and spoken_number_part("x²") is None

    async def test_a_newer_partial_takes_the_proof_away(self, clock, monkeypatch):
        for newer, finals in ((None, []), ("wait", ["pack 26 bolts"])):
            spoken = SpokenTextReference()
            spoken.add("pack twenty six bolts")
            call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
            try:
                await call.bot(True)
                await call.vad(True)
                await call.feed(tone(1, 10))
                await call.say("pack twenty six bolts", 0, final=False, span=(0, 10 * FRAME))
                if newer:
                    await call.say(newer, 0, final=False, span=(0, 10 * FRAME))     # the utterance was revised
                await call.say("pack 26 bolts", 0, span=(0, 10 * FRAME))
                assert call.finals == finals
            finally:
                await call.close()


class TestOnsetRound3:
    async def test_audio_sent_just_before_a_kept_onset_is_this_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.feed(tone(1, 2))                       # the first word, the bot still quiet
            clock.t += 0.05
            await call.bot(True)
            await call.feed(tone(3))                          # kept back under the bot
            clock.t += 0.05
            await call.vad(True)
            span = call.stt._span
            assert span.start_pos == 0 and span.left_bot and span.voiced
            assert b"".join(call.audio) + bytes(call.stt._audio_buffer) == tone(1, 2) + tone(3)
            await call.vad(False)
            await call.say("stop", 0, span=(0, 2 * FRAME))
            assert call.finals == ["stop"] and call.drops() == []
        finally:
            await call.close()


class TestEchoWindow:
    @pytest.mark.parametrize("covers,finals", [(5, ["align the blue pin"]), (8, [])])
    async def test_only_audio_that_met_the_bot_can_be_its_return(self, clock, monkeypatch, covers, finals):
        spoken = SpokenTextReference()
        spoken.add("align the blue pin")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))                       # said before the reply was audible
            clock.t += 0.3
            await call.bot(True)
            await call.feed(tone(9, 3))
            await call.vad(False)
            await call.say("align the blue pin", 0, span=(0, covers * FRAME))
            assert call.finals == finals
        finally:
            await call.close()

    async def test_the_beginning_of_speech_detected_under_the_bot_met_it(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("align the blue pin")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.bot(False)
            clock.t += 0.59
            await call.vad(True)                              # detected inside the tail
            clock.t += 0.05
            await call.feed(tone(1, 5))                       # its audio arrives just after
            await call.vad(False)
            await call.say("align the blue pin", 0)
            assert call.finals == [] and call.drops() == ["echo_text"]
        finally:
            await call.close()

    async def test_capture_marks_stay_with_audio_kept_across_a_reconnect(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        call = Call(monkeypatch, spoken=spoken)               # no session yet: audio waits
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            captured = clock.t
            clock.t += 0.05
            await reconnect(call)
            clock.t += 0.05
            spoken.add("wind the hinge")
            await call.bot(True)
            assert call.stt._capture_time(5 * FRAME) == captured
            assert not call.stt._captured_under_bot((0, 5 * FRAME))
            await call.vad(False)
            await call.say("wind the hinge", 0, span=(0, 5 * FRAME))
            assert call.finals == ["wind the hinge"]         # said before those words existed
        finally:
            await call.close()


class TestAnsweredRanges:
    async def test_a_hole_before_a_later_answer_stays_open(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 55))                      # 1.1 s
            await call.say("", 0, span=(0, 55 * FRAME))       # the server heard no words in it
            await call.feed(tone(2, 5))
            await call.vad(False)
            await call.say("release the pin", 1, span=(55 * FRAME, 60 * FRAME))
            await wait_for_watch(call)
            assert call.finals == ["release the pin"] and call.missing == [1]
        finally:
            await call.close()

    async def test_pauses_inside_speech_do_not_add_up(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 120))                     # 2.4 s: a lead-in, a pause and a tail
            await call.say("first part", 0, span=(20 * FRAME, 50 * FRAME))
            await call.say("second part", 1, span=(90 * FRAME, 110 * FRAME))
            await call.vad(False)
            span = call.stt._spans[-1]
            # 0.4 s + 0.8 s + 0.2 s unanswered: more than a second in all, no stretch of it is.
            assert call.stt._gaps(span) == [(0, 20 * FRAME), (50 * FRAME, 90 * FRAME), (110 * FRAME, 120 * FRAME)]
            assert not span.owed
            await wait_for_watch(call)
            assert call.missing == []
        finally:
            await call.close()

    @pytest.mark.parametrize("after,missing", [(20, []), (21, [1])])
    async def test_an_open_stretch_goes_on_across_a_reconnect(self, monkeypatch, after, missing):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.say("paint the lantern", 0, span=(0, 5 * FRAME))
            await call.feed(tone(2, 30))                      # 0.6 s the old connection never answers
            await reconnect(call)
            span = call.stt._span
            assert (span.lost, span.lost_tail) == (0, 30 * FRAME)
            await call.feed(tone(3, after))                   # and it goes on: 1.0 s in all, or a little more
            await call.vad(False)
            await wait_for_watch(call)
            assert call.missing == missing
        finally:
            await call.close()

    async def test_closed_speech_keeps_its_longest_unanswered_stretch(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.05)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 60))
            await call.say("paint the lantern", 0, span=(0, 5 * FRAME))
            await call.vad(False)
            span = call.stt._spans[-1]
            await reconnect(call)                             # no final can come for the rest now
            assert (span.lost, span.owed) == (55 * FRAME, False)
            for _ in range(200):
                if call.missing:
                    break
                await asyncio.sleep(0.001)
            assert call.missing == [1]
        finally:
            await call.close()


class TestSupersessionByAudio:
    async def test_server_speech_before_local_speech_is_out_however_late_its_events(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))                       # only the server will hear this
            clock.t += 0.6
            await call.vad(True)
            await call.feed(tone(9, 5))
            await call.vad(False)
            span = call.stt._spans[-1]
            assert span.start_pos >= 5 * FRAME and span.voiced
            await provider(call, True)                        # the server's events for the OLD audio, late
            await provider(call, False, end=5 * FRAME)
            clock.t += 1.4
            span.owed = False                                 # its wait is over
            await call.say("rotate the lock", 0, span=(0, 5 * FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    @pytest.mark.parametrize("sound,finals", [(False, ["turn the wheel"]), (True, [])])
    async def test_local_edges_without_sound_supersede_nothing(self, clock, monkeypatch, sound, finals):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))
            await provider(call, True)
            await provider(call, False)
            clock.t += 0.6                                    # no pre-roll left
            await call.vad(True)
            if sound:
                await call.feed(tone(9, 5))
            await call.vad(False)
            if sound:
                call.stt._spans[-1].owed = False
            await call.say("turn the wheel", 0, span=(0, 5 * FRAME))
            assert call.finals == finals
        finally:
            await call.close()

    async def test_old_audio_is_old_whenever_the_server_speaks_of_it(self, clock, monkeypatch):
        for keyed in (True, False):
            call = await Call(monkeypatch, endpointing="vad").begin()
            try:
                await call.feed(tone(1, 5))
                await provider(call, True)
                await provider(call, False, idx=0 if keyed else None)
                assert call.stt._provider_episodes[0].ended         # an unnamed end ends the open one
                clock.t += 2.7
                await call.say("spin", 0, final=False, span=(0, 5 * FRAME))
                await call.say("spin the dial", 0, span=(0, 5 * FRAME))
                assert call.finals == [] and call.interims == []
            finally:
                await call.close()

    async def test_speech_the_server_began_during_local_speech_is_not_the_next_lead(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            await call.feed(tone(1, 15))
            clock.t += 0.05
            await provider(call, True)                        # heard during the first speech
            clock.t += 0.05
            await call.vad(False)
            first = call.stt._spans[-1]
            await call.feed(tone(2, 3))
            end = call.stt._handed_bytes
            await provider(call, False, end=end)              # ... and ended only now, past the padding
            clock.t += 0.05
            await call.vad(True)
            second = call.stt._span
            assert second.led_by is None
            await call.feed(tone(3, 3))
            await call.say("hold the block", 0, span=(0, end))
            assert call.finals == ["hold the block"] and (first.finals, second.finals) == (1, 0)
        finally:
            await call.close()

    async def test_words_for_earlier_audio_do_not_answer_a_later_lead(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))
            await provider(call, True)
            await provider(call, False)
            await call.say("set the latch", 0, span=(0, 5 * FRAME))
            clock.t += 0.05
            await call.feed(tone(2, 5))
            await provider(call, True, idx=1)
            await provider(call, False, idx=1)
            clock.t += 0.05
            await call.vad(True)
            span = call.stt._span
            assert span.led_by == 1 and not span.lead_answered     # the first words are not the lead's
            await call.feed(tone(3, 3))
            await call.vad(False)
            assert call.finals == ["set the latch"] and span.owed
        finally:
            await call.close()


class TestPositionsAndBindings:
    @pytest.mark.parametrize("text", ["", "shut the door"])
    @pytest.mark.parametrize("start,end", [(-0.01, 0.05), (0.04, 0.01), ("0", 0.05)])
    async def test_impossible_positions_answer_and_claim_nothing(self, clock, monkeypatch, text, start, end):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            span = call.stt._spans[-1]
            message = call.message(text, 0)
            message.update(speech_start_s=start, speech_end_s=end)
            await call.stt._handle_message(message)
            assert call.finals == [] and span.answers == 0 and span.owed
            await call.say("move the wheel", 0)
            assert call.finals == ["move the wheel"] and call.stats["duplicate_finals"] == 0
        finally:
            await call.close()

    async def test_a_guess_for_a_partial_does_not_take_the_final_of_closed_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            first = call.stt._spans[-1]
            clock.t += 0.5
            await call.vad(True)
            await call.feed(tone(40, 5))
            second = call.stt._span
            unpositioned = {"language": "hi-IN", "utterance_idx": 0}
            await call.stt._handle_message({"event": "transcript.partial", "text": "check the", **unpositioned})
            assert second.partials == 1                       # a guess: the speech going on
            await call.stt._handle_message({"event": "transcript.final", "text": "check the clamp", **unpositioned})
            assert (first.finals, second.finals) == (1, 0)    # only one utterance had ended on the wire
        finally:
            await call.close()

    async def test_every_end_waiting_for_the_socket_keeps_its_place(self, clock, monkeypatch):
        call = Call(monkeypatch)                              # no session yet: everything waits
        try:
            for n in range(rt._SPANS_KEPT + 2):
                await call.vad(True)
                await call.feed(tone(n, 2))
                await call.vad(False)
                clock.t += 0.5
            ends = list(call.stt._ends)
            assert len(ends) == rt._SPANS_KEPT + 2 and len(call.stt._spans) == rt._SPANS_KEPT
            call.stt._remove_positions(0, 2 * FRAME)          # the oldest held audio was dropped
            assert [(s.start_pos, s.end_pos) for s in ends] == [(0, 0)] + [
                (2 * FRAME * n, 2 * FRAME * (n + 1)) for n in range(rt._SPANS_KEPT + 1)
            ]
        finally:
            await call.close()


class TestHearingEvidence:
    async def test_it_is_kept_per_utterance(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.say("sapphire", 0, final=False, span=(0, 5 * FRAME))
            span = call.stt._span
            assert span.heard == "sapphire"
            await call.say("", 0, span=(0, 5 * FRAME))                    # a blank final loses the word
            await call.feed(tone(2, 5))
            await call.say("rotate the copper dial", 1, final=False, span=(5 * FRAME, 10 * FRAME))
            assert span.heard == "sapphire"                               # the bot's sentence is utterance 1's
            await call.say("rotate the copper dial", 0, final=False, span=(0, 5 * FRAME))
            assert span.heard == "sapphire"                               # utterance 0 already had its final
        finally:
            await call.close()

    async def test_the_same_utterance_revised_to_the_bots_sentence_retracts_it(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.say("sapphire", 0, final=False, span=(0, 5 * FRAME))
            await call.say("rotate the copper dial", 0, final=False, span=(0, 5 * FRAME))
            assert call.stt._span.heard == ""
        finally:
            await call.close()

    async def test_a_final_retires_what_its_partial_had_heard_elsewhere(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.bot(True)
            await speak(call)
            first = call.stt._spans[-1]
            clock.t += 0.2
            await call.vad(True)
            await call.feed(tone(40, 5))
            second = call.stt._span
            await call.stt._handle_message(
                {"event": "transcript.partial", "text": "cobalt", "language": "hi-IN", "utterance_idx": 0})
            assert second.heard == "cobalt"                   # placed on the speech going on
            await call.say("hello", 0)                        # ... but it was the first one's utterance
            assert (first.finals, second.finals, second.heard) == (1, 0, "")
        finally:
            await call.close()


class TestWireRound3:
    async def test_a_final_may_end_inside_silence_still_being_written(self, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            stalled, release = asyncio.Event(), asyncio.Event()
            send = call.stt._send_audio_chunk

            async def stall(chunk):
                await send(chunk)                             # the server has it
                if not any(chunk) and not stalled.is_set():
                    stalled.set()
                    await release.wait()                      # ... and the send has not returned

            monkeypatch.setattr(call.stt, "_send_audio_chunk", stall)
            await call.vad(True)
            await call.feed(tone(1, 5))
            stop = asyncio.get_running_loop().create_task(call.vad(False))
            await stalled.wait()
            # The padding being written already has its place: the server has it.
            assert call.received > 5 * FRAME and call.received <= call.stt._handed_bytes
            await call.say("adjust the latch", 0, span=(0, 5 * FRAME + BPS // 5))     # 200 ms into the padding
            assert call.finals == ["adjust the latch"] and call.drops() == []
            release.set()
            await stop
            assert call.received == call.stt._handed_bytes
        finally:
            release.set()
            await call.close()

    async def test_a_write_the_socket_does_not_take_gives_the_connection_up(self, monkeypatch):
        from websockets.protocol import State

        monkeypatch.setattr(rt, "_WIRE_TIMEOUT_S", 0.02)
        call = await Call(monkeypatch).begin()

        class Transport:
            aborted = 0

            def abort(self):
                self.aborted += 1

        class Socket:
            state = State.OPEN
            transport = Transport()
            got: list = []

            async def send(self, raw):
                self.got.append(raw)
                if '"audio_input"' in raw:
                    await asyncio.Event().wait()              # received, never drained

        try:
            stt = call.stt
            for name in ("_is_websocket_open", "_send_json", "_send_audio_chunk"):
                monkeypatch.setattr(stt, name, getattr(rt.RealtimeSarvamSTTService, name).__get__(stt))
            stt._websocket = socket = Socket()
            await call.vad(True)
            await asyncio.wait_for(call.feed(tone(1, 5)), timeout=1)      # the audio path is not held for long
            assert Socket.transport.aborted == 1 and not stt._is_websocket_open()
            assert call.recorder.of("stt_realtime_write_stalled") == [{"wire_event": "audio_input", "waited_s": 0.02}]
            sent = sum('"audio_input"' in raw for raw in socket.got)
            await call.feed(tone(2, 5))                       # nothing more goes to it
            await call.vad(False)
            assert sum('"audio_input"' in raw for raw in socket.got) == sent == 1
            assert stt._audio_position_bytes == len(tone(1, 5)[:stt._chunk_size_bytes()])    # counted once, never re-sent
            stt._websocket = Socket()                         # upstream reconnected
            assert stt._is_websocket_open()
        finally:
            call.stt._websocket = None
            await call.close()


class TestRound3Survivors:
    async def test_guarded_audio_released_later_keeps_its_capture_time(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await call.bot(True)
            await call.bot(False)
            clock.t += 0.3
            await call.feed(tone(1, 3))                       # in the tail: kept back
            clock.t += 0.35                                   # the tail is over
            await call.feed(tone(2, 3))                       # the kept audio goes out with this
            assert b"".join(call.audio) + bytes(call.stt._audio_buffer) == tone(1, 3) + tone(2, 3)
            clock.t += 0.1
            await call.vad(True)                              # 0.45 s after the kept audio was captured
            assert call.stt._span.start_pos == 3 * FRAME      # it is not this speech's onset
        finally:
            await call.close()

    async def test_claimed_pre_roll_is_sound_enough(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))                       # old: only the server will hear it
            clock.t += 0.6
            await call.feed(tone(2, 5))
            clock.t += 0.1
            await call.vad(True)                              # claims the last 0.4 s, gets nothing more
            await call.vad(False)
            span = call.stt._spans[-1]
            assert (span.start_pos, span.voiced) == (5 * FRAME, True)
            span.owed = False
            await provider(call, True)
            await provider(call, False, end=5 * FRAME)
            await call.say("old words", 0, span=(0, 5 * FRAME))
            assert call.finals == []                          # older than speech the local VAD heard since
        finally:
            await call.close()

    async def test_a_final_that_covers_earlier_speech_is_not_the_next_speechs_lead(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await speak(call, frames=15)
            first = call.stt._spans[-1]
            clock.t += 0.05
            await call.feed(tone(40, 3))                      # a little more, only the server hears it
            await provider(call, True)
            await provider(call, False)
            lead_end = call.stt._handed_bytes
            clock.t += 0.05
            await call.vad(True)
            second = call.stt._span
            assert second.led_by == 0                         # by its events it looked like a lead
            await call.feed(tone(50, 3))
            await call.say("hold the block", 0, span=(0, lead_end))     # ... but it is the first speech
            assert call.finals == ["hold the block"] and (first.finals, second.finals) == (1, 0)
            assert second.led_by is None and not second.lead_answered
        finally:
            await call.close()

    @pytest.mark.parametrize("late", [None, "partial", "end"])
    async def test_an_utterance_without_positions_ages_from_the_servers_last_word_on_it(self, clock, monkeypatch, late):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            unpositioned = {"language": "hi-IN", "utterance_idx": 0}
            await call.feed(tone(1, 5))
            await provider(call, True)
            await provider(call, False)
            clock.t += 2.0
            if late == "partial":                             # nothing after its end makes it newer
                await call.stt._handle_message({"event": "transcript.partial", "text": "spin", **unpositioned})
            elif late == "end":
                await provider(call, False)
            clock.t += 0.6
            await call.stt._handle_message({"event": "transcript.final", "text": "spin the dial", **unpositioned})
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_words_recorded_after_the_audio_was_captured_are_not_held_against_it(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        monkeypatch.setattr("voice_runtime.spoken_text.time.monotonic", clock)
        spoken.add("check the first shelf")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 5))                       # said under the first reply
            clock.t += 1.0
            spoken.add("open the second drawer")              # the next reply's words exist only now
            await call.feed(tone(2, 5))
            await call.vad(False)
            await call.say("open the second drawer", 0, span=(0, 5 * FRAME))
            assert call.finals == ["open the second drawer"]
        finally:
            await call.close()


class TestNumbersRound4:
    @pytest.mark.parametrize("first,second,one_text,same,longer", [
        # "do" is also a number word (two)
        ("The lock is twenty six.", "Do you need a spare?", True, "the lock is 26", "the lock is 262"),
        ("The lock is twenty six.", "Do you need a spare?", False, "the lock is 26", "the lock is 262"),
        # a comma ends the number too
        ("the lock is twenty six,", "two keys come with it", True, "the lock is 26", "the lock is 262"),
        # the danda
        ("ताला नंबर छब्बीस\u0964", "दो चाबियाँ साथ हैं", True, "ताला नंबर 26", "ताला नंबर 262"),
        # the next text to speak, queued after the partial was judged
        ("the lock is twenty six.", "two keys come with it", False, "the lock is 26", "the lock is 262"),
    ])
    def test_a_number_stays_inside_its_clause(self, first, second, one_text, same, longer):
        ref = SpokenTextReference()
        ref.add(first + " " + second if one_text else first)
        proof = ref.echo_match(first)
        assert proof
        if not one_text:
            ref.add(second)
        assert ref.is_echo(same, numbers_as_spoken=proof) is True
        assert ref.is_echo(longer, numbers_as_spoken=proof) is False

    def test_a_text_that_did_not_end_a_sentence_goes_on_in_the_next(self, clock, monkeypatch):
        monkeypatch.setattr("voice_runtime.spoken_text.time.monotonic", clock)
        ref = SpokenTextReference()
        ref.add("the code is twelve")                      # a length flush: no full stop
        ref.add("thirty four, thanks")
        proof = ref.echo_match("the code is twelve thirty four thanks")
        assert ref.is_echo("the code is 1234 thanks", numbers_as_spoken=proof) is True
        assert ref.is_echo("the code is 12 34 thanks", numbers_as_spoken=proof) is True
        later = SpokenTextReference()
        later.add("the code is twelve")
        clock.t += 5                                       # long after: the next reply
        later.add("thirty four, thanks")
        proof = later.echo_match("the code is twelve thirty four thanks")
        assert later.is_echo("the code is 1234 thanks", numbers_as_spoken=proof) is False

    def test_proof_names_the_value_it_was_given_for(self):
        ref = SpokenTextReference()
        ref.add("the lock is twenty")
        proof = ref.echo_match("the lock is twenty")
        assert ref.is_echo("the lock is 20", numbers_as_spoken=proof) is True
        longer = SpokenTextReference()
        longer.add("the lock is twenty six")               # the same place, another number
        assert longer.is_echo("the lock is 26", numbers_as_spoken=proof) is False
        assert longer.is_echo("the lock is 26", numbers_as_spoken=longer.echo_match("the lock is twenty six"))

    @pytest.mark.parametrize("reference,partial,final,echo", [
        ("set minus twenty six", "set minus", "set -26", False),             # the sign alone vouches for nothing
        ("set minus twenty six", "set minus twenty", "set -26", True),
        ("set minus twenty six", "set minus twenty", "set 26", False),
        ("माप माइनस सत्रह है", None, "माप 17 है", False),
        ("माप माइनस सत्रह है", None, "माप -17 है", True),
        ("माप माइनस सत्रह है", None, "माप माइनस 17 है", True),
        ("অঙ্ক মাইনাস পাঁচ আছে", None, "অঙ্ক মাইনাস পাঁচ আছে", True),          # a sign word of another pack: word for word
        ("set - seventeen pins", None, "set 17 pins", False),                # a symbol before a spoken number
        ("set - seventeen pins", None, "set -17 pins", True),
        ("set - .5 pins", None, "set .5 pins", False),
        ("set - .5 pins", None, "set -.5 pins", True),
        ("choose 22mm spacers", None, "choose 22m spacers", False),          # letters in a written word are literal
        ("place the A12 label", None, "place the AA12 label", False),
        ("select double seven here", None, "select 7 here", False),
        ("select double seven here", None, "select 77 here", True),
        ("select double seven here", None, "select double 7 here", False),   # not the whole number
        ("use pin seventy-two", None, "use pin 72", True),
        ("use pin seventy-two", None, "use pin 70", False),
        ("use pin seventy-two", None, "use pin seventy two", True),
        ("use the well-known pin", None, "use the well known pin", False),   # only a number is taken apart
        ("six minus two is four", None, "6 -2 is 4", True),                  # the sign is the second number's
        ("six minus two is four", None, "62 is 4", False),                   # ... and ends the first
    ])
    def test_signs_repeats_and_compounds(self, reference, partial, final, echo):
        ref = SpokenTextReference()
        ref.add(reference)
        proof = ref.echo_match(partial or reference)
        assert bool(proof is not None and ref.is_echo(final, numbers_as_spoken=proof or False)) is echo


class TestRound4Adapter:
    async def reported(self, monkeypatch, *, heard="copper dome"):
        """Speech under the bot whose final went missing, with words heard."""
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("close the copper roof now")
        call = await Call(monkeypatch, spoken=spoken).begin()
        await call.bot(True)
        await call.vad(True)
        for n in range(10):
            await call.feed(tone(n + 1))
        await call.say(heard, 0, final=False, span=(0, 10 * FRAME))
        await call.vad(False)
        await asyncio.sleep(0.05)
        assert call.missing == [1]
        return call

    async def test_the_bots_words_after_the_report_revise_it(self, monkeypatch):
        call = await self.reported(monkeypatch)
        try:
            await call.say("close the copper roof now", 0, span=(0, 10 * FRAME))
            assert call.drops() == ["echo_text"] and call.revisions == [(1, "", True)]
        finally:
            await call.close()

    async def test_a_partial_revised_to_the_bots_words_takes_back_what_was_heard(self, monkeypatch):
        call = await self.reported(monkeypatch)
        try:
            await call.say("close the copper roof", 0, final=False, span=(0, 10 * FRAME))
            assert call.revisions == [(1, "", False)]
            await call.say("close the copper roof", 0, final=False, span=(0, 10 * FRAME))
            assert call.revisions == [(1, "", False)]         # nothing changed since: nothing told
        finally:
            await call.close()

    async def test_the_callers_own_late_words_need_no_revision(self, monkeypatch):
        call = await self.reported(monkeypatch)
        try:
            await call.say("copper dome please", 0, span=(0, 10 * FRAME))
            assert call.finals == ["copper dome please"] and call.revisions == []
            span = call.stt._spans[-1]
            assert span.reported == ("", True)                # kept up to date all the same
        finally:
            await call.close()

    async def test_what_was_heard_belongs_to_its_own_connection(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("close the copper roof now")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 10))
            await call.say("copper dome", 0, final=False, span=(0, 10 * FRAME))
            await reconnect(call)
            await call.feed(tone(2, 10))
            # The new connection numbers its utterances from 0 again.
            await call.say("close the copper roof", 0, final=False, span=(0, 10 * FRAME))
            assert call.stt._span.heard == "copper dome"
            await call.say("close the copper", 0, span=(0, 10 * FRAME))
            assert call.stt._span.heard == "copper dome"
        finally:
            await call.close()

    @pytest.mark.parametrize("between,echo", [
        (None, True),                                         # the partial vouches for the number
        ({"text": ""}, False),                                # a blank revision never reaches a frame
        ({"speech_start_s": 0.4, "speech_end_s": 0.2}, False),  # a malformed one is dropped
        ({"utterance_idx": 5}, True),                         # another utterance leaves it
    ])
    async def test_any_message_of_the_utterance_retires_what_its_partial_vouched(self, monkeypatch, between, echo):
        spoken = SpokenTextReference()
        spoken.add("use twenty six bolts")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 20))
            await call.say("use twenty six", 0, final=False, span=(0, 20 * FRAME))
            if between is not None:
                message = call.message("use twenty six", 0, final=False, span=(0, 20 * FRAME))
                message.update(between)
                await call.stt._handle_message(message)
            await call.say("use 26 bolts", 0, span=(0, 20 * FRAME))
            assert call.finals == ([] if echo else ["use 26 bolts"])
        finally:
            await call.close()

    async def test_the_lead_keeps_its_audio_until_its_words_come(self, clock, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0)        # the clock is frozen: no timed waits
        for words in (False, True):
            call = await Call(monkeypatch, endpointing="vad").begin()
            try:
                await call.feed(tone(1, 5))                   # the server hears the beginning first
                await provider(call, True)
                await provider(call, False)
                clock.t += 0.1
                await call.vad(True)
                span = call.stt._span
                assert (span.start_pos, span.lead_end, span.led_by) == (0, 5 * FRAME, 0)
                await call.vad(False)                         # no more sound: only the lead
                if words:
                    await call.say("open the hatch", 0, span=(0, 5 * FRAME))
                for _ in range(5):
                    await asyncio.sleep(0)
                assert call.finals == (["open the hatch"] if words else [])
                assert call.missing == ([] if words else [1])
            finally:
                await call.close()

    async def test_speech_with_no_sound_owes_nothing_and_stands_in_for_nothing(self, clock, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0)        # the clock is frozen: no timed waits
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1))
            await provider(call, True)
            await provider(call, False)
            clock.t += 0.6
            await call.vad(True)                              # only the gate's silence follows
            await call.feed(ZEROS)
            assert not call.stt._span.voiced
            await call.say("turn the wheel", 0, span=(0, FRAME))
            assert call.finals == ["turn the wheel"]          # not held off by a start with no sound
            await call.vad(False)
            for _ in range(5):
                await asyncio.sleep(0)
            assert call.missing == [] and not call.stt._unheard(call.stt._spans[-1])
        finally:
            await call.close()

    async def test_padding_takes_its_place_before_it_is_written_and_gives_it_back(self, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            wire = call.stt._wire_audio
            fail = {"pad": True}

            async def flaky(chunk):
                if not any(chunk) and fail["pad"]:
                    fail["pad"] = False
                    assert call.stt._handed_bytes > 5 * FRAME          # its place is taken already
                    return False                                      # ... and it never got there
                return await wire(chunk)

            monkeypatch.setattr(call.stt, "_wire_audio", flaky)
            await call.vad(True)
            await call.feed(tone(1, 5))
            await call.vad(False)
            span = call.stt._spans[-1]
            # Given back: the positions match what the server got.
            assert call.received == call.stt._handed_bytes == 5 * FRAME and span.pad_sent == 0
            await call.stt._pump()                            # written on the next turn of the writer
            assert span.pad_sent > 0 and call.received == call.stt._handed_bytes
            assert (span.start_pos, span.end_pos) == (0, 5 * FRAME)
        finally:
            await call.close()

    @pytest.mark.parametrize("second", ["heard", "silent"])
    async def test_separate_heard_stretches_with_no_words_add_up(self, monkeypatch, second):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 28))                      # 560 ms
            await call.say("try sapphire", 0, final=False, span=(0, 28 * FRAME))
            await call.say("", 0, span=(0, 28 * FRAME))       # its final: no words
            await call.feed(tone(2, 10))
            await call.say("rotate the copper dial", 1, span=(28 * FRAME, 38 * FRAME))   # the bot's return
            await call.feed(tone(3, 28))
            if second == "heard":
                await call.say("use the green lever", 2, final=False, span=(38 * FRAME, 66 * FRAME))
                await call.say("", 2, span=(38 * FRAME, 66 * FRAME))
            await call.vad(False)
            await call.bot(False)
            await asyncio.sleep(0.05)
            # Each stretch is less than the remainder that counts after an
            # answer; two of words heard and lost are more.
            assert call.missing == ([1] if second == "heard" else [])
        finally:
            await call.close()

    @pytest.mark.parametrize("value,expected", [
        (0.5, BPS // 2), (0, 0), (True, None), (-0.1, None), (float("inf"), None), (float("nan"), None),
        (1e308, None), (10 ** 400, None), ("0.5", None),
    ])
    def test_a_time_on_the_session_audio(self, monkeypatch, value, expected):
        call = Call(monkeypatch)
        assert call.stt._audio_bytes(value) == expected

    @pytest.mark.parametrize("start,end,valid", [
        (0.1, 0.2, True), (0.1, 0.1, False), (0.0, 1e-6, False), (0.2, 0.1, False), (0, 1e308, False),
    ])
    def test_a_range_must_hold_audio(self, monkeypatch, start, end, valid):
        call = Call(monkeypatch)
        positions = call.stt._positions({"speech_start_s": start, "speech_end_s": end})
        assert (positions is not rt._INVALID) is valid

    @pytest.mark.parametrize("captured", ["before_the_reply", "under_the_reply"])
    async def test_speech_detected_under_a_reply_is_not_its_return_when_captured_before_it(
        self, clock, monkeypatch, captured,
    ):
        spoken = SpokenTextReference()
        monkeypatch.setattr("voice_runtime.spoken_text.time.monotonic", clock)
        spoken.add("brass hinge")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            if captured == "before_the_reply":
                await call.feed(tone(1, 10))                  # the caller's words, before the bot
                clock.t += 0.05
                await call.bot(True)
            else:
                await call.bot(True)
                clock.t += 0.05
                await call.feed(tone(1, 10))
            clock.t += 0.03
            await call.vad(True)                              # detected late, under the reply
            await call.vad(False)
            await call.say("brass hinge", 0, span=(0, 10 * FRAME))
            assert call.finals == (["brass hinge"] if captured == "before_the_reply" else [])
        finally:
            await call.close()


class TestRound4Survivors:
    def test_padding_ahead_of_closed_speech_moves_where_the_last_speech_ended(self, monkeypatch):
        call = Call(monkeypatch, endpointing="vad")
        stt = call.stt
        first = rt._Span(id=1, epoch=stt._epoch, started_at=0.0, start_pos=0, end_pos=5 * FRAME)
        second = rt._Span(id=2, epoch=stt._epoch, started_at=0.0, start_pos=5 * FRAME, end_pos=10 * FRAME)
        stt._spans.extend([first, second])
        stt._handed_bytes = stt._last_span_end_pos = 10 * FRAME
        stt._insert_positions(5 * FRAME, 50 * FRAME, first)     # the first one's padding goes out now
        assert (second.start_pos, second.end_pos) == (55 * FRAME, 60 * FRAME)
        assert stt._last_span_end_pos == 60 * FRAME             # not the padding's end: the second's

    @pytest.mark.parametrize("closed", [True, False])
    async def test_heard_stretches_lost_with_a_connection_are_still_counted(self, monkeypatch, closed):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 28))
            await call.say("try sapphire", 0, final=False, span=(0, 28 * FRAME))
            await call.say("", 0, span=(0, 28 * FRAME))
            await call.feed(tone(2, 10))
            await call.say("rotate the copper dial", 1, span=(28 * FRAME, 38 * FRAME))
            await call.feed(tone(3, 28))
            await call.say("use the green lever", 2, final=False, span=(38 * FRAME, 66 * FRAME))
            await call.say("", 2, span=(38 * FRAME, 66 * FRAME))
            if closed:
                await call.vad(False)
                await reconnect(call)                     # before the wait for its words is over
            else:
                await reconnect(call)                     # while it goes on
                await call.vad(False)
            await call.bot(False)
            await asyncio.sleep(0.05)
            assert call.missing == [1]
        finally:
            await call.close()

    async def test_heard_stretches_a_later_final_reached_are_answered(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 28))
            await call.say("try sapphire", 0, final=False, span=(0, 28 * FRAME))
            await call.say("", 0, span=(0, 28 * FRAME))
            await call.feed(tone(3, 28))
            await call.say("use the green lever", 2, final=False, span=(28 * FRAME, 56 * FRAME))
            await call.say("", 2, span=(28 * FRAME, 56 * FRAME))
            # The server then answers all of it as one utterance.
            await call.say("try sapphire and use the green lever", 3, span=(0, 56 * FRAME))
            await call.vad(False)
            await call.bot(False)
            await asyncio.sleep(0.05)
            assert call.finals == ["try sapphire and use the green lever"] and call.missing == []
        finally:
            await call.close()


class TestNumbersRound5:
    @staticmethod
    def proof_then(texts, partial, final, *, whole=True):
        ref = SpokenTextReference()
        for text in texts:
            ref.add(text)
        proof = ref.echo_match(partial) if partial else None
        return ref.is_echo(final, numbers_as_spoken=proof or False, whole=whole)

    @pytest.mark.parametrize("final,echo", [
        ("the label is 04716", True), ("the label is 0 4 7 1 6", True), ("the label is 04717", False),
        ("the label is 4716", False),
    ])
    def test_the_apps_own_digit_readback_is_one_number(self, final, echo):
        from shared.orchestration.identifier_confirmation import spoken_readback
        text = "The label is " + spoken_readback("04716") + "."
        assert self.proof_then([text], "the label is zero four seven one six", final) is echo

    @pytest.mark.parametrize("text,partial,final,echo", [
        ("The price is one lakh, twenty thousand.", "the price is one lakh twenty thousand", "the price is 120000", True),
        ("The price is one lakh, twenty thousand.", "the price is one lakh twenty thousand", "the price is 100000", False),
        ("The price is one lakh, twenty thousand.", "the price is one lakh twenty thousand", "the price is 1,20,000", True),
        ("the lock is twenty six, two keys come with it", "the lock is twenty six", "the lock is 26", True),
        ("the lock is twenty six, two keys come with it", "the lock is twenty six two", "the lock is 262", False),
    ])
    def test_a_pause_joins_only_the_parts_of_one_number(self, text, partial, final, echo):
        assert self.proof_then([text], partial, final) is echo

    def test_hindi_grouped_amount(self):
        assert self.proof_then(
            ["कीमत एक लाख, बीस हज़ार है"], "कीमत एक लाख बीस हज़ार है", "कीमत 120000 है",
        ) is True

    @pytest.mark.parametrize("whole,echo", [(True, False), (False, True)])
    def test_a_final_that_leaves_out_the_negation_next_to_it_is_the_opposite(self, whole, echo):
        assert self.proof_then(["Do not end the call."], None, "end the call", whole=whole) is echo
        assert self.proof_then(["अभी बंद करना नहीं"], None, "अभी बंद करना", whole=whole) is echo

    def test_a_negation_in_another_sentence_governs_nothing(self):
        assert self.proof_then(["I could not hear. End the call now."], None, "end the call now") is True
        assert self.proof_then(["No, end the call now."], None, "end the call now") is True

    @pytest.mark.parametrize("line,answer", [
        ("Set –5 degrees here.", "set 5 degrees here"),
        ("Set ‒ 5 degrees here.", "set 5 degrees here"),
        ("We accept 60+ passengers.", "we accept 60 passengers"),
        ("Apply the 10% discount now.", "apply the discount now"),
        ("Use 22mm guide pins here.", "use guide pins here"),
        ("Pay within 7 working days.", "pay within working days"),
    ])
    def test_a_written_number_is_never_dropped_or_stripped(self, line, answer):
        assert self.proof_then([line], None, answer) is False
        assert self.proof_then([line], None, line) is True

    @pytest.mark.parametrize("text,partial,final,echo", [
        ("Please keep box no. twenty six open.", "please keep box no twenty six open", "please keep box 26 open", True),
        ("There are no twenty six inch covers.", None, "there are twenty six inch covers", False),
        ("The lock is twenty six. Do you need a spare?", "the lock is twenty six", "the lock is 26", True),
        ("The lock is twenty six. Do you need a spare?", "the lock is twenty six", "the lock is 262", False),
    ])
    def test_an_abbreviation_is_not_a_sentence_end_or_a_negation(self, text, partial, final, echo):
        assert self.proof_then([text], partial, final) is echo

    def test_a_sign_word_is_never_passed_over(self):
        assert self.proof_then(["turn it minus left now please"], None, "turn it left now please") is False


class TestRound5Adapter:
    async def test_silence_under_the_bot_does_not_make_earlier_sound_its_return(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        monkeypatch.setattr("voice_runtime.spoken_text.time.monotonic", clock)
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.feed(tone(1, 10))                      # the caller, before the bot
            clock.t += 0.02
            spoken.add("brass hinge")
            clock.t += 0.02
            await call.bot(True)
            clock.t += 0.03
            await call.vad(True)                              # detected late, under the reply
            await call.feed(ZEROS)                            # only the gate's silence under the bot
            await call.vad(False)
            await call.say("brass hinge", 0, span=(0, 11 * FRAME))
            assert call.finals == ["brass hinge"]
            assert not call.stt._captured_under_bot((0, 11 * FRAME))
        finally:
            await call.close()

    async def test_a_contact_check_of_one_utterance_does_not_hide_another_ones_words(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("thanks copper group")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 10))
            await call.say("sky blue", 0, final=False, span=(0, 5 * FRAME))
            await call.say("hello", 1, final=False, span=(5 * FRAME, 10 * FRAME))
            assert call.stt._span.heard == "sky blue"            # the contact check says nothing more
            await call.say("hello there", 0, final=False, span=(0, 5 * FRAME))
            assert call.stt._span.heard == "hello there"         # contact checks only: one of them, not all
        finally:
            await call.close()

    async def test_words_heard_after_the_stop_can_still_make_the_speech_owed(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 28))
            await call.say("try sapphire", 0, final=False, span=(0, 28 * FRAME))
            await call.say("", 0, span=(0, 28 * FRAME))
            await call.feed(tone(2, 10))
            await call.say("rotate the copper dial", 1, span=(28 * FRAME, 38 * FRAME))
            await call.feed(tone(3, 28))
            await call.vad(False)                             # not owed yet: 560 ms heard and lost
            assert not call.stt._unheard(call.stt._spans[-1])
            await call.say("use the green lever", 2, final=False, span=(38 * FRAME, 66 * FRAME))
            await call.say("", 2, span=(38 * FRAME, 66 * FRAME))
            await call.bot(False)
            await asyncio.sleep(0.05)
            assert call.missing == [1]
        finally:
            await call.close()

    async def test_what_changes_while_the_report_is_on_its_way_follows_it(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("close the copper roof now")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            order, release = [], asyncio.Event()
            push = rt.SarvamRealtimeSTTService.push_frame

            async def slow(self_inner, frame, direction=FrameDirection.DOWNSTREAM):
                if isinstance(frame, STTFinalMissingFrame):
                    await release.wait()                      # the report is still on its way ...
                order.append(type(frame).__name__)
                await push(self_inner, frame, direction)

            monkeypatch.setattr(rt.SarvamRealtimeSTTService, "push_frame", slow)
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 10))
            await call.say("copper dome", 0, final=False, span=(0, 10 * FRAME))
            await call.vad(False)
            await asyncio.sleep(0.05)
            await call.say("close the copper roof now", 0, span=(0, 10 * FRAME))   # ... when the echo answers it
            release.set()
            await asyncio.sleep(0.01)
            assert [name for name in order if name.startswith("STTFinalMissing")] == [
                "STTFinalMissingFrame", "STTFinalMissingRevisedFrame",
            ]
            assert call.revisions == [(1, "", True)]
        finally:
            await call.close()

    async def test_words_heard_in_audio_sent_again_are_counted_once(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        gate = asyncio.Event()
        writer = None
        try:
            await call.vad(True)
            await call.feed(tone(1, 10))                      # written
            send = call.stt._send_audio_chunk

            async def stalled(chunk):
                await gate.wait()
                return await send(chunk)

            monkeypatch.setattr(call.stt, "_send_audio_chunk", stalled)
            writer = asyncio.get_running_loop().create_task(call.feed(tone(2, 10)))
            for _ in range(5):
                await asyncio.sleep(0)
            assert call.stt._in_flight                         # the server may have it already
            await call.say("pick the silver key", 0, final=False, span=(0, 20 * FRAME))
            span = call.stt._span
            call.stt._epoch += 1
            call.stt._begin_connection()                      # the connection goes; the in-flight audio is sent again
            assert span.lost_heard == 10 * FRAME              # only what will not be heard again
        finally:
            gate.set()
            if writer is not None:
                writer.cancel()
                await asyncio.gather(writer, return_exceptions=True)
            await call.close()

    @pytest.mark.parametrize("end_ms", [100, 350])
    async def test_a_lead_is_credited_only_with_the_audio_its_words_reach(self, clock, monkeypatch, end_ms):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))                       # 100 ms the local VAD never claims
            clock.t += 0.6
            await provider(call, True)
            await call.feed(tone(2, 13))                      # 250 ms the server hears
            await provider(call, False, end=350 * BPS // 1000)
            clock.t += 0.01
            await call.vad(True)
            span = call.stt._span
            assert span.led_by == 0 and span.start_pos < 350 * BPS // 1000
            await call.feed(tone(3, 5))
            await call.say("lower the box", 0, span=(0, end_ms * BPS // 1000))
            await call.vad(False)
            for _ in range(5):
                await asyncio.sleep(0)
            assert call.finals == (["lower the box"] if end_ms == 350 else [])
            assert call.missing == ([] if end_ms == 350 else [1])
        finally:
            await call.close()

    async def test_a_lead_captured_before_the_bot_counts_after_the_bot_starts(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            await call.bot(True)                              # the bot starts after the lead ended
            await call.feed(tone(2, 5))
            await call.say("release the catch", 0, span=(0, 5 * FRAME))
            assert call.finals == ["release the catch"]
        finally:
            await call.close()

    async def test_a_silent_start_does_not_open_the_door_for_server_only_words(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await speak(call, frames=3)                       # owed its own words
            assert call.stt._spans[-1].owed
            clock.t += 0.6
            await provider(call, True, idx=1)
            await call.feed(tone(40, 5))
            await provider(call, False, idx=1)
            clock.t += 0.5                                    # too long ago to be the next speech's beginning
            await call.vad(True)                              # a start with no sound
            late = (call.stt._handed_bytes - 5 * FRAME, call.stt._handed_bytes)
            await call.say("turn it off", 1, span=late)
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_a_silent_start_hands_the_earlier_recovery_back(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await asyncio.sleep(0.05)
            assert call.missing == [1]
            await call.vad(True)
            await call.feed(ZEROS)
            await call.vad(False)
            restored = [f for f in call.pushed if isinstance(f, STTFinalMissingRevisedFrame) and f.restore]
            assert [(f.generation, f.answered) for f in restored] == [(1, False)]
            await call.vad(True)
            await call.feed(tone(5))                          # sound: nothing is handed back
            await call.vad(False)
            assert len([f for f in call.pushed if isinstance(f, STTFinalMissingRevisedFrame) and f.restore]) == 1
        finally:
            await call.close()


class TestRound5Survivors:
    def test_a_sentence_end_of_any_pack_stops_a_digit_run(self):
        ref = SpokenTextReference()
        ref.add("विकल्प एक। दो बार दबाइए")
        proof = ref.echo_match("विकल्प एक")
        assert ref.is_echo("विकल्प 1", numbers_as_spoken=proof, whole=True) is True

    def test_another_scripts_pause_separates_two_numbers(self):
        ref = SpokenTextReference()
        ref.add("the lock is twenty six، two keys come with it")
        proof = ref.echo_match("the lock is twenty six")
        assert ref.is_echo("the lock is 26", numbers_as_spoken=proof, whole=True) is True

    def test_audio_older_than_the_marks_kept_is_held_against_nobody(self, monkeypatch):
        call = Call(monkeypatch)
        stt = call.stt
        span = rt._Span(id=1, epoch=stt._epoch, started_at=0.0, start_pos=0, began_under=True)
        stt._handed_bytes = 40 * FRAME
        stt._marks.extend([(5.0, 20 * FRAME, False, True), (5.1, 30 * FRAME, False, True)])
        assert stt._last_sound((0, 10 * FRAME)) == (False, None)
        assert stt._met_the_bot(span, (0, 10 * FRAME)) is True       # unknown: as before
        assert stt._last_sound((20 * FRAME, 25 * FRAME)) == (True, 5.0)

    async def test_digits_for_words_next_to_a_negation_are_the_opposite(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("Please do not set twenty six now.")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 20))
            await call.say("set twenty six now", 0, final=False, span=(0, 20 * FRAME))   # a growing partial
            await call.say("set 26 now", 0, span=(0, 20 * FRAME))
            assert call.finals == ["set 26 now"]
        finally:
            await call.close()

    async def test_a_final_that_leaves_out_the_negation_reaches_the_brain(self, monkeypatch):
        spoken = SpokenTextReference()
        spoken.add("Do not end the call.")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 20))
            await call.say("end the call", 0, final=False, span=(0, 20 * FRAME))   # a partial may still grow
            assert call.interims == [] and call.drops() == ["echo_text"]
            await call.say("end the call", 0, span=(0, 20 * FRAME))
            assert call.finals == ["end the call"]
        finally:
            await call.close()

    async def test_a_lead_answers_only_up_to_where_its_words_end(self, clock, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))                       # 100 ms the local VAD never claims
            clock.t += 0.6
            await provider(call, True)
            await call.feed(tone(2, 13))                      # 260 ms the server hears
            await provider(call, False, end=350 * BPS // 1000)
            clock.t += 0.01
            await call.vad(True)
            span = call.stt._span
            assert (span.start_pos, span.lead_end, span.led_by) == (100 * BPS // 1000, 350 * BPS // 1000, 0)
            await call.feed(tone(3, 48))                      # the speech goes on to 1320 ms
            await call.say("lower the box", 0, span=(0, 300 * BPS // 1000))    # the lead's words end at 300
            await call.vad(False)
            for _ in range(5):
                await asyncio.sleep(0)
            # 1020 ms after its words is more than a remainder: still owed.
            assert call.finals == ["lower the box"] and call.missing == [1]
        finally:
            await call.close()

    async def test_speech_answered_after_its_report_is_not_handed_back(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("close the copper roof now")
        call = await Call(monkeypatch, spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 10))
            await call.say("copper dome", 0, final=False, span=(0, 10 * FRAME))
            await call.vad(False)
            await asyncio.sleep(0.05)
            await call.say("close the copper roof now", 0, span=(0, 10 * FRAME))   # answered after all
            await call.vad(True)
            await call.feed(ZEROS)
            await call.vad(False)
            assert [f for f in call.pushed if isinstance(f, STTFinalMissingRevisedFrame) and f.restore] == []
        finally:
            await call.close()


class TestNumbersRound6:
    @staticmethod
    def proof_then(texts, partial, final, *, whole=True):
        ref = SpokenTextReference()
        for item in texts:
            text, reply = item if isinstance(item, tuple) else (item, None)
            ref.add(text, reply=reply)
        proof = ref.echo_match(partial) if partial else None
        return ref.is_echo(final, numbers_as_spoken=proof or False, whole=whole)

    @pytest.mark.parametrize("text,partial,final,echo", [
        ("Pick one, two or three boxes.", "pick one", "pick 1", True),           # items of a list
        ("Pick one, two or three boxes.", "pick one", "pick 12", False),
        ("Choose two thousand, three thousand or eight thousand credits.", "choose two thousand", "choose 2000", True),
        ("Choose two thousand, three thousand or eight thousand credits.",
         "choose two thousand three thousand", "choose 5000", False),            # never their sum
        ("The price is one hundred, and twelve rupees.", "the price is one hundred and twelve rupees",
         "the price is 112 rupees", True),                                        # "and" after a paused scale
        ("The price is one hundred, and twelve rupees.", "the price is one hundred and twelve rupees",
         "the price is 100", False),
        ("The price is one lakh, twenty thousand.", "the price is one lakh", "the price is 120000", False),  # only whole
        ("Your code is zero, three, two, eight.", "your code is zero three two eight", "your code is 0328", True),
    ])
    def test_pauses_join_one_number_and_never_a_list(self, text, partial, final, echo):
        assert self.proof_then([text], partial, final) is echo

    @pytest.mark.parametrize("line,answer", [
        ("Use the 60 + package.", "use the 60 package"),
        ("Check if the rate is 10 %.", "check if the rate is 10"),
        ("Fit the 40 mm ring.", "fit the 40 ring"),
        ("Set ‐ 5 degrees.", "set 5 degrees"),
    ])
    def test_a_spaced_qualifier_is_part_of_the_number(self, line, answer):
        assert self.proof_then([line], None, answer) is False
        assert self.proof_then([line], None, line) is True

    @pytest.mark.parametrize("line,answer,echo", [
        ("Do not ever cancel the transfer.", "cancel the transfer", False),
        ("Never ever share the code.", "share the code", False),
        ("abhi gate kholna bilkul mana hai", "abhi gate kholna", False),
        ("We rarely offer free delivery.", "we offer free delivery", False),
        ("Use the blue box not the red one.", "use the blue box", True),      # contrast, not negation
        ("Call me back without delay.", "call me back", True),                 # manner
        ("Do not forget to send the form.", "send the form", True),           # three words away
    ])
    def test_a_negation_governs_only_what_it_turns_around(self, line, answer, echo):
        assert self.proof_then([line], None, answer) is echo

    def test_a_reply_continues_its_own_text_and_never_another_reply(self):
        assert self.proof_then([("Set twenty ", "r1"), ("six fans.", "r1")], "set twenty six fans", "set 26 fans") is True
        assert self.proof_then(
            [("Pick option one", "r1"), ("two pumps are ready.", "r2")], "pick option one", "pick option 1",
        ) is True
        assert self.proof_then(
            [("Pick option one", "r1"), ("two pumps are ready.", "r2")], "pick option one two", "pick option 12",
        ) is False

    def test_an_abbreviation_at_the_end_of_a_text_waits_for_the_next(self):
        assert self.proof_then(
            [("Please keep box no.", "r1"), ("twenty six open.", "r1")],
            "please keep box no twenty six open", "please keep box 26 open",
        ) is True


class TestRound6Adapter:
    async def test_words_given_to_the_bot_during_silence_are_not_held_against_earlier_sound(
        self, clock, monkeypatch,
    ):
        spoken = SpokenTextReference()
        monkeypatch.setattr("voice_runtime.spoken_text.time.monotonic", clock)
        spoken.add("an unrelated sentence plays")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 10))                      # the caller's sound
            clock.t += 0.02
            spoken.add("open the valve")                      # given to the bot after that sound
            await call.feed(ZEROS)
            await call.vad(False)
            await call.say("open the valve", 0, span=(0, 11 * FRAME))
            assert call.finals == ["open the valve"]
        finally:
            await call.close()

    async def test_words_heard_after_the_wait_raise_the_first_report(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        spoken = SpokenTextReference()
        spoken.add("rotate the copper dial")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await call.bot(True)
            await call.vad(True)
            await call.feed(tone(1, 28))
            await call.say("try sapphire", 0, final=False, span=(0, 28 * FRAME))
            await call.say("", 0, span=(0, 28 * FRAME))
            await call.feed(tone(2, 10))
            await call.say("rotate the copper dial", 1, span=(28 * FRAME, 38 * FRAME))
            await call.feed(tone(3, 28))
            await call.vad(False)
            await asyncio.sleep(0.05)                         # the wait is over: 560 ms lost is not enough
            assert call.missing == [] and call.stt._spans[-1].waited
            await call.say("use the green lever", 2, final=False, span=(38 * FRAME, 66 * FRAME))
            await asyncio.sleep(0.01)
            assert call.missing == [1]
        finally:
            await call.close()

    async def test_words_heard_in_audio_sent_again_stay_evidence(self, monkeypatch):
        call = await Call(monkeypatch).begin()
        gate = asyncio.Event()
        writer = None
        try:
            await call.vad(True)
            await call.feed(tone(1, 10))
            send = call.stt._send_audio_chunk

            async def stalled(chunk):
                await gate.wait()
                return await send(chunk)

            monkeypatch.setattr(call.stt, "_send_audio_chunk", stalled)
            writer = asyncio.get_running_loop().create_task(call.feed(tone(2, 10)))
            for _ in range(5):
                await asyncio.sleep(0)
            await call.say("pick the silver key", 0, final=False, span=(0, 20 * FRAME))
            span = call.stt._span
            call.stt._epoch += 1
            call.stt._begin_connection()
            assert span.lost_heard == 10 * FRAME
            assert call.stt._heard_unanswered(span) == 10 * FRAME     # the part sent again, still unanswered
            assert span.heard == "pick the silver key"
        finally:
            gate.set()
            if writer is not None:
                writer.cancel()
                await asyncio.gather(writer, return_exceptions=True)
            await call.close()

    async def test_a_lead_delivered_before_the_speech_is_credited_with_its_own_words(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 10))
            await provider(call, False)
            await call.say("open it", 0, span=(0, 5 * FRAME))   # its words reach only half of its audio
            clock.t += 0.01
            await call.vad(True)
            span = call.stt._span
            assert span.lead_answered and (0, 5 * FRAME) in span.answered
            assert all(b <= 5 * FRAME for _, b in span.answered)
        finally:
            await call.close()

    async def test_a_lead_of_speech_with_sound_is_not_held_off_by_other_owed_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await speak(call, frames=3)                       # owed its own words
            clock.t += 0.6
            await provider(call, True, idx=1)
            await call.feed(tone(40, 5))
            await provider(call, False, idx=1)
            clock.t += 0.01
            await call.vad(True)                              # the next speech, its beginning the lead
            await call.feed(tone(41, 5))
            late = (call.stt._handed_bytes - 10 * FRAME, call.stt._handed_bytes - 5 * FRAME)
            await call.say("turn it off", 1, span=late)
            assert call.finals == ["turn it off"]
        finally:
            await call.close()

    async def test_a_restore_never_crosses_speech_with_sound(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await asyncio.sleep(0.05)
            assert call.missing == [1]
            await speak(call, frames=3, i=20)                 # speech with sound, no words yet
            await call.vad(True)
            await call.feed(ZEROS)
            await call.vad(False)                             # a silent start after it
            assert [f for f in call.pushed if isinstance(f, STTFinalMissingRevisedFrame) and f.restore] == []
        finally:
            await call.close()



class TestRound6Survivors:
    def test_a_range_of_silence_has_no_words_to_return(self, monkeypatch):
        call = Call(monkeypatch)
        stt = call.stt
        spoken = SpokenTextReference()
        spoken.add("open the valve")
        stt._spoken_text = spoken
        span = rt._Span(id=1, epoch=stt._epoch, started_at=0.0, start_pos=0)
        span.ref_from = 0.0
        stt._handed_bytes = 10 * FRAME
        later = rt.time.monotonic() + 10
        stt._marks.extend([(later, 0, True, False), (later + 0.1, 5 * FRAME, True, False)])
        assert stt._reference_for(span, (0, 10 * FRAME), later + 1) == ()
        stt._marks[-1] = (later + 0.1, 5 * FRAME, True, True)          # sound in it: the words given by then
        assert [entry[0] for entry in stt._reference_for(span, (0, 10 * FRAME), later + 1)] == ["open", "the", "valve"]

    async def test_the_lead_words_answer_as_far_as_they_reach(self, clock, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0)
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.feed(tone(1, 5))                       # 100 ms the local VAD never claims
            clock.t += 0.6
            await provider(call, True)
            await call.feed(tone(2, 13))
            await provider(call, False, end=350 * BPS // 1000)
            clock.t += 0.01
            await call.vad(True)
            await call.feed(tone(3, 51))                      # the speech goes on to 1380 ms
            await call.vad(False)
            await call.say("lower the box", 0, span=(0, 370 * BPS // 1000))    # past the server's end
            for _ in range(5):
                await asyncio.sleep(0)
            # 1010 ms after 370 is a remainder; after 350 it would be 1030.
            span = call.stt._spans[-1]
            assert max(b for _, b in span.answered) == 370 * BPS // 1000
        finally:
            await call.close()

    async def test_a_lead_whose_speech_met_the_bot_gets_its_echo_check(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        monkeypatch.setattr("voice_runtime.spoken_text.time.monotonic", clock)
        spoken.add("rotate the copper dial now")
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            assert call.stt._span.led_by == 0
            await call.bot(True)                              # the speech goes on under the bot
            await call.feed(tone(2, 5))
            # Without positions, where its audio was captured is unknown:
            # the speech it leads met the bot, so its words get the echo check.
            await call.stt._handle_message(
                {"event": "transcript.final", "text": "rotate the copper dial", "language": "hi-IN", "utterance_idx": 0})
            assert call.finals == [] and call.drops() == ["echo_text"]
        finally:
            await call.close()


class TestNumbersRound7:
    @staticmethod
    def proof_then(texts, partial, final, *, whole=True):
        ref = SpokenTextReference()
        for item in texts:
            text, reply = item if isinstance(item, tuple) else (item, None)
            ref.add(text, reply=reply)
        proof = ref.echo_match(partial) if partial else None
        return ref.is_echo(final, numbers_as_spoken=proof or False, whole=whole)

    @pytest.mark.parametrize("texts,partial,final,echo", [
        # an identifier: begins with zero, or four digits and more
        (["Your code is zero, three, two, eight and two tickets remain."], "your code is zero three two eight",
         "your code is 0328", True),
        (["Your code is zero, three, two and eight."], "your code is zero three two and eight",
         "your code is 0328", True),
        (["Your code is zero, three, two and eight."], "your code is zero three two and eight",
         "your code is 0329", False),
        (["Your pin is four, seven, one, six."], "your pin is four seven one six", "your pin is 4716", True),
        # fewer digits with pauses are choices
        (["Choose one, two, three, any of those sizes."], "choose one", "choose 1", True),
        # digits of the next sentence do not make the choices an identifier
        (["Pick one, two. Three, four are sold out."], "pick one", "pick 1", True),
        (["Choose one, two, three, any of those sizes."], "choose one two three", "choose 123", False),
        # never across a reply
        ([("I counted one hundred, and ", "r1"), ("seven cards remain.", "r2")], "seven cards remain",
         "7 cards remain", True),
        ([("I counted one hundred, and ", "r1"), ("seven cards remain.", "r2")],
         "one hundred and seven cards remain", "107 cards remain", False),
        ([("Your code ends zero, three, two, eight and ", "r1"), ("two tickets remain.", "r2")],
         "your code ends zero three two eight", "your code ends 0328", True),
    ])
    def test_identifiers_choices_and_replies(self, texts, partial, final, echo):
        assert self.proof_then(texts, partial, final) is echo

    @pytest.mark.parametrize("texts,partial,final,echo", [
        (["Use the forty mm line."], "use the forty mm line", "use the 40 mm line", True),
        (["Use the forty mm line."], "use the forty mm line", "use the 40mm line", True),
        (["Use the forty mm line."], "use the forty mm line", "use the 40 line", False),
        (["Use the forty mm line."], "use the forty mm line", "use the 40 m line", False),   # mm is not m
        (["Use the 20 V line."], None, "use the 20V line", True),
        (["Save the ten kilograms bag."], "save the ten kilograms bag", "save the 10 kg bag", True),
        ([("Fit the 40 ", "r1"), ("mm ring.", "r1")], None, "fit the 40mm ring", True),
        ([("Fit the 40 ", "r1"), ("mm ring.", "r1")], None, "fit the 40 ring", False),
        ([("Set the value at - ", "r1"), ("17 degrees.", "r1")], None, "-17 degrees", True),
        ([("Set the value at - ", "r1"), ("17 degrees.", "r1")], None, "17 degrees", False),
        ([("Set the value at - ", "r1"), ("17 degrees.", "r2")], None, "17 degrees", True),
        (["माप माइनस सत्रह है"], "माप माइनस सत्रह है", "माप -17 है", True),      # a sign word in any language
    ])
    def test_an_amount_is_its_sign_digits_and_unit(self, texts, partial, final, echo):
        assert self.proof_then(texts, partial, final) is echo

    def test_an_identifier_stays_one_word(self):
        from voice_runtime.spoken_text import echo_words
        assert echo_words("A12 A1+ 2nd 4-7 +91") == ["a12", "a1+", "2nd", "4-7", "+91"]
        assert echo_words("40mm 60+ 10% -0.5 20V") == [
            "40", "milimetre", "60", "plus", "10", "percent", "minus", "0.5", "20", "volt",
        ]


class TestRound7Adapter:
    async def test_a_claimed_lead_expires_with_its_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            await call.feed(tone(2, 5))
            await call.vad(False)
            clock.t += rt._PENDING_FINAL_S + 0.01
            await call.say("open it", 0, span=(0, 5 * FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    async def test_a_claimed_lead_partial_counts_as_heard(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            await call.say("open the", 0, final=False, span=(0, 5 * FRAME))
            assert call.stt._span.heard == "open the"
        finally:
            await call.close()

    async def test_a_lead_credited_after_its_episode_left_the_cache(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            call.stt._provider_episodes.clear()               # evicted
            await call.say("open it", 0, span=(0, 5 * FRAME))
            assert call.finals == ["open it"] and call.stt._span.lead_answered
        finally:
            await call.close()


class TestNumbersRound8:
    proof_then = staticmethod(TestNumbersRound7.proof_then)

    @pytest.mark.parametrize("texts,partial,final,echo", [
        # a written amount keeps the sentence end after it: two sentences
        # never vouch for one number ...
        ([("Use slot 2.", "r1"), ("Three seats remain.", "r1")], "use slot 2", "use slot 23", False),
        ([("Use slot 2.", "r1"), ("Three seats remain.", "r1")], "use slot 2 three seats remain",
         "use slot 23", False),
        ([("Use slot 2.", "r1"), ("Three seats remain.", "r1")], "use slot 2 three seats remain",
         "3 seats remain", True),
        (["Use slot 2. Three seats remain."], "use slot 2 three seats remain", "use slot 23", False),
        ([("Use slot 2.", "r1"), ("Three seats remain.", "r1")], "use slot 2", "use slot 2", True),
        # ... and a letter starting the next sentence is not its unit
        (["Take tray 2. M is the next bin."], None, "take tray 2", True),
        (["Take tray 2. V is the next bin."], None, "take tray 2", True),
        ([("Take tray 2.", "r1"), ("W is the next bin.", "r1")], None, "take tray 2", True),
        (["Fit the 40 mm, then wait."], None, "fit the 40mm then wait", True),
        (["Fit the 40mm, then wait."], None, "fit the 40 then wait", False),
        # a unit of two words is one unit
        (["You pay forty per cent today."], "you pay forty per cent today", "you pay 40% today", True),
        (["You pay 40% today."], None, "you pay 40 per cent today", True),
        (["The limit is forty per cent."], "the limit is forty per cent", "the limit is 40 cent", False),
        (["Allow forty kilowatt hours."], "allow forty kilowatt hours", "allow 40 kWh", True),
        (["Allow forty kilowatt hours."], "allow forty kilowatt hours", "allow 40 kW", False),
        (["Allow forty kilowatts."], "allow forty kilowatts", "allow 40 kW", True),
        # a sign stays with its amount, whatever the spacing of its unit
        (["Set the bias at +40mm now."], None, "set the bias at +40 mm now", True),
        (["Set the bias at +40 mm now."], None, "set the bias at +40mm now", True),
        (["Set the bias at +40 mm now."], None, "set the bias at -40mm now", False),
        (["The tag is +91."], None, "the tag is 91", False),
        (["Set the bias at -4.5 mm now."], None, "-4.5 mm now", True),
        (["Set the bias at -4.5 mm now."], None, "4.5 mm now", False),
        (["Set the bias at -4.5 mm now."], None, "+4.5mm now", False),
    ])
    def test_sentence_ends_units_and_signs(self, texts, partial, final, echo):
        assert self.proof_then(texts, partial, final) is echo

    @pytest.mark.parametrize("texts,partial,final,echo", [
        # the digit after the last "and" counts toward the four
        (["The pin is seven, one, four and three."], "the pin is seven one four and three",
         "the pin is 7143", True),
        (["The pin is seven, one, four and three."], "the pin is seven one four and three",
         "the pin is 7142", False),
        (["The pin is six, one, four, three and two."], "the pin is six one four three and two",
         "the pin is 61432", True),
        # three digits and a separate count after "and" stay apart
        (["Pick seven, one, four and three more later."], "pick seven one four and three more later",
         "pick 7143 more later", False),
        # digits offered as alternatives are not one code
        (["Choose one, two, three, four or five."], "choose one two three four or five", "choose 12345", False),
        (["Choose one, two, three, four or five."], "choose one", "choose 1", True),
        (["Choose zero, one or two."], "choose zero one or two", "choose 012", False),
        (["Choose zero, one or two."], "choose zero", "choose 0", True),
        (["एक, दो, तीन, चार या पाँच चुनिए।"], "एक दो तीन चार या पाँच चुनिए", "12345 चुनिए", False),
    ])
    def test_the_last_digit_and_alternatives(self, texts, partial, final, echo):
        assert self.proof_then(texts, partial, final) is echo

    def test_the_parts_of_an_amount_keep_its_punctuation(self):
        from voice_runtime.spoken_text import _raw_words, echo_words
        assert _raw_words("slot 2. M is") == ["slot", "2.", "M", "is"]
        assert _raw_words("+40 mm now") == ["plus", "40", "millimetre", "now"]
        assert echo_words("forty per cent, then") == ["forty", "percent", "then"]
        assert echo_words("40mm, then") == ["40", "milimetre", "then"]


class TestRound8Adapter:
    async def test_an_expired_final_keeps_what_its_partial_heard(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            for n in range(5):
                await call.feed(tone(n))
            await call.say("open the", 0, final=False, span=(0, 5 * FRAME))
            await call.vad(False)
            [span] = list(call.stt._all_spans())
            assert span.heard_by
            clock.t += rt._PENDING_FINAL_S + 0.01
            await call.say("open the hatch", 0, span=(0, 5 * FRAME))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
            assert span.heard_by                              # it answered nothing: still heard, still owed
        finally:
            await call.close()

    async def test_a_lead_without_positions_is_credited_no_further_than_its_end(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            await call.feed(tone(2, 5))
            call.stt._provider_episodes.clear()               # evicted
            message = call.message("open it", 0, span=(0, 5 * FRAME))
            del message["speech_start_s"], message["speech_end_s"]
            await call.stt._handle_message(message)
            assert call.finals == ["open it"]
            assert call.stt._delivered_ranges[-1] == (0, 5 * FRAME)   # never the whole session
        finally:
            await call.close()

    async def test_a_lead_inherits_the_partial_heard_before_local_onset(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await call.say("open the", 0, final=False, span=(0, 5 * FRAME))   # only the server heard it
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            assert call.stt._span.led_by == 0 and call.stt._span.heard == "open the"
        finally:
            await call.close()

    async def test_a_lead_final_retires_the_inherited_partial(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await call.say("open the", 0, final=False, span=(0, 5 * FRAME))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            await call.say("open the hatch", 0, span=(0, 5 * FRAME))
            assert call.finals == ["open the hatch"] and not call.stt._span.heard_by
            assert call.stt._provider_partials == {}
        finally:
            await call.close()


class TestNumbersRound9:
    proof_then = staticmethod(TestNumbersRound7.proof_then)

    @pytest.mark.parametrize("texts,partial,final,echo", [
        # a plus amount before a unit of one or two words is a signed measure
        (["reserve +40 kilowatt hours"], "reserve +40 kilowatt hours", "reserve +40kWh", True),
        (["reserve +40 kilowatt hours"], "reserve +40 kilowatt hours", "reserve +40kW", False),
        (["raise to +40 per cent"], "raise to +40 per cent", "raise to +40%", True),
        (["raise to +40%"], "raise to +40%", "raise to +40 per cent", True),
        (["raise by +2.5 per cent"], "raise by +2.5 per cent", "raise by +2.5%", True),
        (["Set +40, mm now."], None, "set +40mm now", False),      # a pause: no unit of it
        # punctuation of any script after a unit
        (["raise to 40 per cent।"], "raise to 40 per cent", "raise to 40%", True),
        (["reserve 40 kilowatt hours।"], "reserve 40 kilowatt hours", "reserve 40kWh", True),
        (["width 40 mm।"], "width 40 mm", "width 40mm", True),
        (["width 40 mm।"], "width 40 mm", "width 40m", False),
        # one unit split over two texts of one reply
        ([("raise to 40 per", "r1"), ("cent", "r1")], "raise to 40 per cent", "raise to 40%", True),
        ([("reserve 40 kilowatt", "r1"), ("hours", "r1")], "reserve 40 kilowatt hours", "reserve 40kWh", True),
        ([("reserve 40 kilowatt", "r1"), ("hours", "r1")], "reserve 40 kilowatt hours", "reserve 40kW", False),
        ([("reserve 40 kilowatt", "r1"), ("hours", "r1")], "reserve 40 kilowatt hours", "reserve 41kWh", False),
        ([("distance +40", "r1"), ("mm", "r1")], "distance +40 mm", "distance +40mm", True),
        ([("distance +40", "r1"), ("mm", "r2")], None, "distance +40mm", False),   # never across replies
        # a second connector never lets "or" into the code
        (["The pin is seven, one, four and three, or five."], "the pin is seven one four and three or five",
         "the pin is 71435", False),
        (["Select one, two, three and four or five."], "select one two three and four or five",
         "select 12345", False),
    ])
    def test_signs_units_and_connectors(self, texts, partial, final, echo):
        assert self.proof_then(texts, partial, final) is echo

    def test_a_join_keeps_when_the_unchanged_words_were_heard(self):
        ref = SpokenTextReference()
        ref.add("distance +40", reply="r1")
        first = {key: at for key, at, *_ in ref._words}
        ref.add("mm", reply="r1")
        now = {key: at for key, at, *_ in ref._words}
        assert now["distance"] == first["distance"]            # heard with the first piece
        assert now["milimetre"] >= first["distance"]           # completed with the second


class TestRound9Adapter:
    async def test_a_partial_whose_audio_never_met_the_bot_is_heard(self, clock, monkeypatch):
        # A short server-only episode in quiet, claimed as the lead of local
        # speech over which a new reply starts: its partial shares words
        # with the previous reply, but its audio never met the bot's.
        call = await Call(monkeypatch, endpointing="vad", spoken=SpokenTextReference()).begin()
        try:
            await call.bot(True)
            clock.t += 0.2
            call.stt._spoken_text.add("the coral handle")
            clock.t += 0.58
            await call.bot(False)
            clock.t += 0.73                                    # past the reply's tail
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.01
            await call.vad(True)
            clock.t += 0.01
            await call.bot(True)                               # a new reply over the speech
            lead = call.stt._span
            assert lead.led_by == 0
            clock.t += 0.02
            await call.say("coral handle", 0, final=False, span=(0, 5 * FRAME))
            assert lead.heard_by                               # quiet audio: the caller's words
        finally:
            await call.close()


class TestReferenceVersionsRound10:
    def test_a_capture_before_a_join_keeps_the_earlier_reading(self):
        import time as real

        ref = SpokenTextReference()
        ref.add("raise to 40 per", reply="r1")
        before = real.monotonic()
        real.sleep(0.002)
        ref.add("cent", reply="r1")
        earlier = [entry[0] for entry in ref.as_of(moment=before)]
        later = [entry[0] for entry in ref.as_of()]
        assert earlier[-2:] == ["40", "per"]                       # what had played by then
        assert later[-2:] == ["40", "percent"]                     # completed by the second piece
        old = {entry[0]: entry[3] for entry in ref.as_of(moment=before)}
        new = {entry[0]: entry[3] for entry in ref.as_of()}
        assert old["40"] == new["40"]                              # the number keeps its identity

    def test_a_proof_of_the_number_survives_its_unit_being_completed(self):
        ref = SpokenTextReference()
        ref.add("set it to forty per", reply="r1")
        proof = ref.echo_match("set it to forty per")
        ref.add("cent now", reply="r1")
        assert ref.is_echo("set it to 40% now", numbers_as_spoken=proof, whole=True)

    def test_words_heard_after_a_capture_do_not_push_it_out(self):
        import time as real

        ref = SpokenTextReference()
        ref.add("open the brass gate", reply="r1")
        captured = real.monotonic()
        real.sleep(0.002)
        ref.add(" ".join(f"word{n}" for n in range(70)) + ".", reply="r1")
        window = [entry[0] for entry in ref.as_of(moment=captured)]
        assert window == ["open", "the", "bras", "gate"]
        assert ref.is_echo("open the brass gate", ref.as_of(moment=captured))

    @pytest.mark.parametrize("pieces,final,echo", [
        (["Take tray 2 -", "5 mm next."], "take tray 2 -5 mm next", True),
        (["Take tray 2 -", "5 mm next."], "take tray -2 -5 mm next", False),
        (["reserve +40", "kilowatt", "hours"], "reserve +40kWh", True),
        (["reserve +40", "kilowatt", "hours"], "reserve +40kW", False),
    ])
    def test_a_sign_is_used_once_and_a_unit_may_take_three_pieces(self, pieces, final, echo):
        ref = SpokenTextReference()
        for piece in pieces:
            ref.add(piece, reply="r1")
        assert ref.is_echo(final, whole=True) is echo


class TestRound10Adapter:
    async def test_an_admitted_final_carries_its_arrival_and_survives_interruptions(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            clock.t += 0.2
            await call.say("नमस्ते जी", 0)
            [final] = [f for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert final.arrived_at == clock.t and final.interruptible is False
        finally:
            await call.close()


class TestRound11:
    def test_an_abbreviation_decision_is_a_new_version(self):
        import time as real

        ref = SpokenTextReference()
        ref.add("Do not stop now no.", reply="r1")
        before = real.monotonic()
        real.sleep(0.002)
        ref.add("2 is next.", reply="r1")
        earlier = [entry for entry in ref.as_of(moment=before) if entry[0] == "no"]
        later = [entry for entry in ref.as_of() if entry[0] == "no"]
        assert earlier and later and earlier[-1][5] != later[-1][5]   # the old reading kept for old audio
        assert earlier[-1][3] == later[-1][3]                        # same word, same identity

    @pytest.mark.parametrize("pieces,final,echo", [
        (["set it at + forty", "now."], "set it at plus forty now", True),
        (["set it at +", "forty now."], "set it at plus forty now", True),
        (["set it at + forty", "now."], "set it at minus forty now", False),
    ])
    def test_a_plus_before_a_spelled_number_is_one_rule(self, pieces, final, echo):
        ref = SpokenTextReference()
        for piece in pieces:
            ref.add(piece, reply="r1")
        assert ref.is_echo(final, whole=True) is echo

    async def test_a_passed_final_names_its_local_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await call.say("नमस्ते जी", 0)
            [final] = [f for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert final.speech_generation == call.stt._spans[-1].id
        finally:
            await call.close()


class TestRound12Adapter:
    async def test_a_passed_final_carries_its_number_utterance_and_gap(self, clock, monkeypatch):
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await call.say("नमस्ते जी", 0)
            [final] = [f for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert final.final_seq == 1 and final.utterance_identity == (call.stt._epoch, 0)
            assert final.leaves_owed is False
        finally:
            await call.close()

    async def test_a_report_names_the_last_final_it_had_passed_on(self, monkeypatch):
        # The real clock (see TestMissingFinal): the wait under test is a timer.
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch).begin()
        try:
            await speak(call)
            await call.say("नमस्ते जी")
            await speak(call, i=20)
            await call.say("")                                      # no words for the second speech
            await asyncio.sleep(0.05)
            reports = [f for f in call.pushed if isinstance(f, STTFinalMissingFrame)]
            assert reports and reports[-1].last_final_seq == 1
        finally:
            await call.close()

    def test_a_retired_abbreviation_keeps_its_own_flag(self):
        import time as real

        ref = SpokenTextReference()
        ref.add("see ref.", reply="r1")
        before = real.monotonic()
        real.sleep(0.002)
        ref.add("2 now.", reply="r1")
        old = [entry for entry in ref.as_of(moment=before) if entry[0] == "ref"]
        assert old and old[-1][5] is False


class TestRound12Evidence:
    async def test_a_late_partial_final_of_reported_speech_leaves_its_gap_owed(self, monkeypatch):
        monkeypatch.setattr(rt, "_MISSING_FINAL_S", 0.01)
        call = await Call(monkeypatch).begin()
        try:
            await speak(call, frames=80)                            # 1.6 s of speech
            await asyncio.sleep(0.05)
            assert call.missing == [1]                              # no final came: reported
            await call.say("नमस्ते", 0, span=(0, 10 * FRAME))       # its late final covers 200 ms
            [final] = [f for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert final.leaves_owed is True
        finally:
            await call.close()

    async def test_a_provider_only_final_says_when_its_sound_was_captured(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            captured = clock.t
            await call.feed(tone(1, 5))
            await provider(call, False)
            clock.t += 0.3
            await call.say("open it", 0, span=(0, 5 * FRAME))
            [final] = [f for f in call.pushed if isinstance(f, TranscriptionFrame)]
            assert final.speech_generation is None and final.sound_at == captured
        finally:
            await call.close()


class TestRound13:
    def test_where_a_packets_sound_is(self):
        assert rt._sound_span(bytes(8)) is False
        assert rt._sound_span(bytes(4) + b"\x01\x00" * 2 + bytes(4)) == (4, 8)
        assert rt._sound_span(b"\x00\x01" + bytes(6)) == (0, 2)

    async def test_an_edge_packet_counts_only_with_sound_inside_the_range(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))                             # 5 sounding frames
            clock.t += 0.2
            mixed = bytes(FRAME) + tone(2, 1)                       # silence, then sound, in one packet
            await call.feed(mixed)
            assert call.stt._last_sound((0, 5 * FRAME))[1] < clock.t        # its range ends before the mixed packet
            assert call.stt._last_sound((0, 6 * FRAME))[1] < clock.t        # its silent half adds no sound
            assert call.stt._last_sound((0, 7 * FRAME))[1] == clock.t       # the sound inside counts
        finally:
            await call.close()

    def test_a_realtime_final_is_keyed_by_its_own_utterance(self):
        from voice_runtime.stt_events import final_event_key

        frame = TranscriptionFrame(text="7", user_id="u", timestamp="t", result={"request_id": "same", "turn_index": 0})
        frame.utterance_identity = (1, 0)
        again = TranscriptionFrame(text="7", user_id="u", timestamp="t", result={"request_id": "same", "turn_index": 0})
        again.utterance_identity = (2, 0)                           # a new connection, the same name and number
        assert final_event_key(frame, "7") != final_event_key(again, "7")
        replay = TranscriptionFrame(text="7", user_id="u", timestamp="t", result={"request_id": "same", "turn_index": 0})
        replay.utterance_identity = (1, 0)
        assert final_event_key(frame, "7") == final_event_key(replay, "7")

    async def test_a_known_provider_end_rules_out_later_local_speech(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            await call.feed(tone(1, 5))
            await provider(call, False, end=5 * FRAME)
            clock.t += 1.0
            await call.feed(bytes(FRAME * 10))                      # quiet in between
            await call.vad(True)
            await call.feed(tone(3, 5))
            message = call.message("old words", 0, span=(0, 5 * FRAME))
            del message["speech_start_s"], message["speech_end_s"]
            assert call.stt._span_for(0, None, True, clock.t) is None   # not the later local speech
            await call.stt._handle_message(message)
        finally:
            await call.close()


class TestRound14:
    @pytest.mark.parametrize("voiced,start,end,inside", [
        ((0, 16), 100, 102, True),       # sound at the front of the range
        ((16, 32), 100, 116, False),     # only silence of this packet is in the range
        ((16, 32), 100, 117, True),
        ((0, 16), 116, 140, False),      # the range starts after the packet's sound
        (True, 131, 140, True),          # where in the packet is unknown: all of it
        (False, 100, 140, False),
    ])
    def test_sound_inside_a_range(self, voiced, start, end, inside):
        assert rt._sounds_within(voiced, 100, 132, start, end) is inside

    @pytest.mark.parametrize("voiced,lo,hi,left", [
        ((0, 36), 0, 18, (0, 18)),
        ((18, 32), 0, 18, (0, 14)),
        ((0, 18), 0, 18, False),
        ((4, 8), 10, 20, (4, 8)),
        ((12, 30), 10, 20, (10, 20)),
        (True, 0, 18, True),
    ])
    def test_a_sound_span_after_bytes_are_gone(self, voiced, lo, hi, left):
        assert rt._span_without(voiced, lo, hi) == left

    @staticmethod
    def bare(marks, handed):
        from collections import deque

        stt = object.__new__(rt.RealtimeSarvamSTTService)
        stt._marks = deque(marks)
        stt._handed_bytes = handed
        stt._last_span_end_pos = 0
        stt._guarded_ranges = deque(maxlen=8)
        stt._under_ranges = deque(maxlen=8)
        stt._stops = deque(maxlen=8)
        stt._delivered_ranges = deque(maxlen=8)
        stt._spans = []
        stt._span = None
        stt._ends = []
        stt._epoch = 0
        return stt

    def test_the_bot_overlap_and_last_sound_look_only_inside_the_range(self):
        stt = self.bare([(1.0, 0, True, (0, 16)), (1.1, 32, False, (16, 32))], 64)
        assert stt._captured_under_bot((0, 16))                      # the sound under the bot
        assert not stt._captured_under_bot((16, 32))                 # only that packet's silence
        assert stt._last_sound((32, 48)) == (True, None)             # silence of the next packet only
        assert stt._last_sound((32, 49)) == (True, 1.1)

    def test_resent_audio_keeps_only_the_sound_of_what_is_resent(self):
        stt = self.bare([(1.0, 0, False, (0, 36)), (1.1, 40, False, (0, 32))], 72)
        stt._remove_positions(0, 18)                                # the first 18 bytes dropped
        assert list(stt._marks)[0] == (1.0, 0, False, (0, 18))
        assert list(stt._marks)[1] == (1.1, 22, False, (0, 32))


def test_resent_audio_keeps_only_the_sound_of_its_resent_part():
    marks = [(1.0, 0, True, (0, 32)), (1.1, 32, True, (0, 18)), (1.2, 64, False, (0, 32))]
    # The old connection took the first 50 bytes: the second packet's first
    # 18 bytes went with it, and with them all of its sound.
    assert rt._marks_from(marks, 50, 96) == [(1.1, 0, True, False), (1.2, 14, False, (0, 32))]
    assert rt._marks_from([(1.0, 0, True, (18, 32))], 18, 32) == [(1.0, 0, True, (0, 14))]
    assert rt._marks_from([(1.0, 0, True, True)], 10, 32) == [(1.0, 0, True, True)]


class TestRound15:
    @pytest.mark.parametrize("seconds,expected", [
        (4.02, 128640), (4.06, 129920), (4.0, 128000), (0.0, 0), (0.00003, 0), (0.00004, 2),
    ])
    def test_a_provider_time_is_the_nearest_whole_sample(self, seconds, expected, monkeypatch):
        call_stt = object.__new__(rt.RealtimeSarvamSTTService)
        monkeypatch.setattr(call_stt, "_bytes_per_s", lambda: 32000)
        assert call_stt._audio_bytes(seconds) == expected
        assert call_stt._audio_bytes(seconds) % 2 == 0

    def test_provider_only_admission_judges_its_own_range_under_the_bot(self):
        stt = TestRound14.bare([(1.0, 0, True, (0, 16)), (1.1, 32, False, (0, 32))], 64)
        stt._guarded_ranges.extend([(0, 32)])                  # the whole first packet was kept under the bot
        # Its own range holds only the guarded packet's silence and the quiet packet.
        assert not stt._captured_under_bot((16, 64))
        assert stt._captured_under_bot((14, 64))


class TestRound15Admission:
    async def test_a_quiet_answer_after_the_guard_is_not_held_against_its_silence(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.bot(True)
            clock.t += 0.5
            await call.bot(False)
            clock.t += rt._ECHO_TAIL_S - 0.02                      # the last moment of the reply's tail
            await call.feed(tone(1, 1)[: FRAME // 2] + bytes(FRAME // 2))   # sound, then silence
            clock.t += 0.03                                         # just past the tail
            await provider(call, True)
            for n in range(5):
                await call.feed(tone(10 + n))                       # the answer, in quiet
            await provider(call, False, end=call.stt._handed_bytes)
            when, at, under, voiced = call.stt._marks[0]
            assert (at, under, voiced) == (0, True, (0, FRAME // 2))   # the guarded packet leads the wire
            first = FRAME - FRAME // 4                              # the range begins in its silence
            await call.say("the blue one", 0, span=(first, call.stt._handed_bytes))
            assert call.finals == ["the blue one"], call.drops()
        finally:
            await call.close()


class TestRound16:
    def test_an_aged_prefix_is_judged_by_the_runs_kept_under_the_bot(self):
        # Only the quiet packet's mark is kept; the 64 bytes before it were a
        # run captured under the bot whose marks are gone.
        stt = TestRound14.bare([(30.0, 64, False, (0, 32))], 96)
        stt._under_ranges.append((0, 64, 0.0, 1.0))
        assert stt._captured_under_bot((0, 96))
        assert stt._captured_under_bot((63, 96))
        assert not stt._captured_under_bot((64, 96))             # only the kept quiet packet
        stt._under_ranges.clear()
        assert not stt._captured_under_bot((0, 96))              # nothing known to be under the bot
        # A run inside what the marks still tell is judged by them alone:
        # under the bot there, but only the gate's silence.
        stt = TestRound14.bare([(30.0, 64, True, False)], 96)
        stt._under_ranges.append((64, 96, 0.0, 30.0))
        assert not stt._captured_under_bot((0, 96))

    def test_runs_under_the_bot_join_and_move_with_the_audio(self):
        stt = TestRound14.bare([], 0)
        stt._handed_bytes = 32
        stt._note_under(0, False, 0.9, 2.0)                       # silence starts no run
        assert not stt._under_ranges
        for position, end, voiced, when, ref in (
            (32, 64, (4, 32), 1.0, 2.0),         # silence, then sound to its end
            (64, 96, False, 1.1, 2.0),           # silence inside one reply's run keeps it going ...
            (96, 128, (0, 20), 1.2, 2.0),        # ... to its last sound
            (128, 160, False, 1.3, 2.0),         # trailing silence: its edge stays at the sound
            (160, 192, (0, 32), 1.4, 5.0),       # meets it, but other words: a run of its own
        ):
            stt._handed_bytes = end
            stt._note_under(position, voiced, when, ref)
        assert list(stt._under_ranges) == [(36, 116, 160, 2.0, 1.2), (160, 192, 192, 5.0, 1.4)]
        stt._remove_positions(48, 32)
        assert [run[:3] for run in stt._under_ranges] == [(36, 84, 128), (128, 160, 160)]
        stt._remove_positions(128, 32)                            # all of a run dropped
        assert [run[:3] for run in stt._under_ranges] == [(36, 84, 128)]
        # Silence written where a run's sound ends stays out of it; its
        # later (silent) packets move after it; a run after it moves, and
        # one across it is cut around it.
        stt._insert_positions(84, 16, None)
        assert [run[:3] for run in stt._under_ranges] == [(36, 84, 144)]
        stt._insert_positions(40, 8, None)
        assert [run[:3] for run in stt._under_ranges] == [(36, 40, 40), (48, 92, 152)]

    def test_a_run_is_read_as_of_the_last_sound_the_transcript_covers(self, clock):
        spoken = SpokenTextReference()
        clock.t = 10.0
        spoken.add("open the valve")
        clock.t = 12.0
        spoken.add("close the gate")
        clock.t = 8.0
        spoken.add("shut it", reply="older")                     # before the run's words began
        # One run of two packets: sound captured at 11, and more at 13.
        stt = TestRound14.bare([(11.0, 0, True, (0, 32)), (13.0, 32, True, (16, 32))], 64)
        stt._spoken_text = spoken
        stt._under_ranges.append((0, 64, 64, 9.0, 13.0))
        span = rt._Span(id=1, epoch=0, started_at=13.0, start_pos=64)

        def words(positions):
            return [[entry[0] for entry in view] for view in stt._echo_views(span, positions, 14.0)]

        assert words((0, 40)) == [["open", "the", "valve"]]       # its last sound there: at 11
        assert words((0, 64)) == [["open", "the", "valve", "close", "the", "gate"]]
        assert words((32, 48)) == [[]]                             # only its silence there: no words
        stt._under_ranges.clear()                                  # the run no longer known: the speech's own
        assert words((0, 64)) == [["open", "the", "valve", "close", "the", "gate", "shut", "it"]]

    @pytest.mark.parametrize("sound", [False, True])
    async def test_native_words_need_sound_in_their_own_audio(self, clock, monkeypatch, sound):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            for n in range(5):
                await call.feed(tone(1 + n) if sound else ZEROS)
                clock.t += 0.02
            await provider(call, False)
            await call.say("turn the dial", 0, span=(0, call.stt._handed_bytes))
            assert call.finals == (["turn the dial"] if sound else [])
            assert call.drops() == ([] if sound else ["no_vad_speech"])
        finally:
            await call.close()

    @pytest.mark.parametrize("over", [0, FRAME])          # its end exactly at, or just past, the audio given
    @pytest.mark.parametrize("gap,passed", [(1.0, True), (rt._MARKS_KEPT_S + 1, False)])
    async def test_native_words_whose_sound_is_older_than_the_marks_are_refused(
        self, clock, monkeypatch, gap, passed, over,
    ):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            for n in range(5):
                await call.feed(tone(1 + n))
                clock.t += 0.02
            clock.t += gap                                       # nothing sent: the server's clock stood still
            await provider(call, True)
            for _ in range(5):
                await call.feed(ZEROS)
                clock.t += 0.02
            await provider(call, False)
            await call.say("turn the dial", 0, span=(0, call.stt._handed_bytes + over))
            assert call.finals == (["turn the dial"] if passed else [])
            assert call.drops() == ([] if passed else ["no_vad_speech"])
        finally:
            await call.close()

    @staticmethod
    async def return_then_later_speech(call, clock, spoken):
        """The bot's return kept back in its tail goes out ahead of one quiet
        packet; the caller speaks seconds later. The server never got the
        silence between, so its next utterance may begin with the return."""
        spoken.add("open the valve")                             # long before: no part of this reply
        clock.t += 10.0
        await call.bot(True)
        spoken.add("cancel the order")
        clock.t += 1.0
        await call.bot(False)
        clock.t += 0.5                                          # late in the reply's tail
        for n in range(4):
            await call.feed(tone(1 + n))                        # its return, kept back
            clock.t += 0.02
        clock.t += 0.03                                         # the tail is over
        await call.feed(tone(9))
        clock.t += 3.0
        await call.vad(True)
        for n in range(5):
            await call.feed(tone(20 + n))
            clock.t += 0.02
        await call.vad(False)
        span = call.stt._spans[-1]
        assert not span.bot_overlap and span.start_pos == 5 * FRAME
        return span

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("start,text,passed", [
        (0, "cancel the order", False),                        # the return alone: the bot's words
        (0, "cancel the order call me later", True),           # the caller's own words with it
        (0, "open the valve", True),                            # not this return's words
        (5 * FRAME, "cancel the order", True),                 # only the speech's own audio: the caller's
    ])
    async def test_a_return_the_server_hears_before_later_speech_is_judged_as_the_bots(
        self, clock, monkeypatch, endpointing, start, text, passed,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            span = await self.return_then_later_speech(call, clock, spoken)
            await call.say("order", 0, span=(start, call.stt._handed_bytes), final=False)
            # One word is never called the bot's sentence; still, a partial
            # of nothing but its words is evidence of the caller only in
            # audio that never met the bot.
            assert bool(span.heard_by) is (start > 0)
            await call.say(text, 0, span=(start, call.stt._handed_bytes))
            assert call.finals == ([text] if passed else []), call.drops()
            assert call.drops() == ([] if passed else ["echo_text"])
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("said,partial,final", [
        ("cancel the order", None, "cancel the order"),
        # The final writes the number its partial had as the bot's words.
        ("pack forty seven bolts", "pack forty seven bolts", "pack 47 bolts"),
    ])
    async def test_a_return_of_an_earlier_reply_is_judged_by_that_replys_words(
        self, clock, monkeypatch, endpointing, said, partial, final,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            await call.bot(True)
            spoken.add(said)
            clock.t += 1.0
            await call.bot(False)
            clock.t += 0.5
            for n in range(4):
                await call.feed(tone(1 + n))                    # its return, kept back
                clock.t += 0.02
            clock.t += 0.03
            await call.feed(tone(9))                            # ... and sent ahead of this
            clock.t += 9.0
            await call.bot(True)                                # the next reply, seconds later
            spoken.add("follow the blue ribbon")
            clock.t += 0.5
            await call.vad(True)                                # the caller speaks over it
            for n in range(5):
                await call.feed(tone(20 + n))
                clock.t += 0.02
            await call.vad(False)
            span = call.stt._spans[-1]
            assert span.bot_overlap and span.start_pos == 5 * FRAME
            # The speech's own words are the later reply's; the return in
            # the same utterance is the earlier one's.
            own = {entry[0] for entry in call.stt._reference_for(span, None, clock.t)}
            assert said.split()[0] not in own
            if partial is not None:
                await call.say(partial, 0, span=(0, call.stt._handed_bytes), final=False)
            await call.say(final, 0, span=(0, call.stt._handed_bytes))
            assert call.finals == [] and call.drops() == ["echo_text"] * (2 if partial else 1)
        finally:
            await call.close()

    async def test_runs_under_the_bot_follow_audio_sent_again_on_a_new_connection(self, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.bot(True)
            await call.vad(True)
            for n in range(10):
                await call.feed(tone(1 + n))                     # under the bot, partly sent
            sent = call.received
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: False)
            await call.feed(tone(20, 2))                         # under the bot, waiting
            assert 0 < sent <= 10 * FRAME
            assert [run[:2] for run in call.stt._under_ranges] == [(0, 12 * FRAME)]
            await TestReconnectRound2()._swap(call)
            # What goes out again is the start of the new connection's audio.
            assert [run[:2] for run in call.stt._under_ranges] == [(0, 12 * FRAME - sent)]
        finally:
            await call.close()


class TestRound17:
    def test_a_reply_of_its_own_is_told_from_one_going_on(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("copper key", reply="a")
        assert not spoken.distinct_since(2.5)                      # nothing since
        clock.t = 3.0
        spoken.add("tell me which", reply="b")
        assert spoken.distinct_since(2.5)
        assert spoken.distinct_since(0.5)                          # both replies began after it
        clock.t = 3.5
        spoken.add("or the red lid", reply="a")
        assert not spoken.distinct_since(2.5)                      # reply a goes on across it
        clock.t = 4.0
        spoken.add("and why", reply=None)
        assert not spoken.distinct_since(3.8)                      # a text of no named reply: not known

    def test_words_played_before_the_last_stop_belong_to_no_later_reply(self, clock):
        import math

        spoken = SpokenTextReference()
        clock.t = 1.5
        spoken.add("copper key", reply="a")
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        stt._bot_stretch_at, stt._prev_stretch_at = 4.0, 0.5
        stt._stops.append(3.0)
        clock.t = 3.2
        assert stt._capture_reference_from() == stt._reference_from() == 1.0   # in that stop's tail
        clock.t = 3.9
        spoken.add("tell me which", reply="b")                    # a reply of its own after the stop
        assert stt._capture_reference_from() == math.nextafter(3.0, math.inf)
        stt._stops.append(4.5)                                    # a later stop whose tail is not over ...
        clock.t = 4.8
        assert stt._capture_reference_from() == math.nextafter(3.0, math.inf)   # ... changes nothing yet
        clock.t = 5.2
        spoken.add("or the red lid", reply="a")                   # the earlier reply goes on
        assert stt._capture_reference_from() == 1.0

    def test_the_last_sound_under_the_bot_dates_what_could_return(self):
        stt = TestRound14.bare([(11.0, 0, True, (0, 32)), (15.0, 32, False, (0, 32))], 64)
        assert stt._heard_by((0, 64), 20.0) == 11.0               # the caller's later sound dates nothing
        assert stt._heard_by((32, 64), 20.0) == 15.0              # none under the bot there: the onset fallback
        assert stt._heard_by(None, 20.0) == 20.0

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("text,echo", [("switch the latch", True), ("read the middle panel", False)])
    async def test_kept_sound_is_judged_by_the_reply_playing_when_it_was_captured(
        self, clock, monkeypatch, endpointing, text, echo,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            spoken.add("switch the latch", reply="first")
            clock.t += 0.005
            await call.bot(True)
            clock.t += 0.6
            await call.bot(False)
            clock.t += 0.25
            for n in range(5):
                await call.feed(tone(1 + n))                     # its return, kept in the tail
                clock.t += 0.02
            clock.t += 0.255                                      # just past the tail
            await call.bot(True)                                  # the next reply begins ...
            spoken.add("read the middle panel", reply="next")
            clock.t += 0.01
            await call.vad(True)                                  # ... and the kept sound goes out only now
            for n in range(5):
                await call.feed(tone(20 + n))
                clock.t += 0.02
            await call.vad(False)
            await call.say(text, 0, span=(0, 5 * FRAME))          # only the kept sound
            assert call.finals == ([] if echo else [text]), call.drops()
        finally:
            await call.close()

    @staticmethod
    async def two_returns(call, clock, spoken, earlier, later):
        """The earlier reply's return goes out ahead of a quiet packet after
        its tail; the caller speaks over the next reply seconds later. One
        utterance on the server holds both returns."""
        spoken.add(earlier, reply="x")
        await call.bot(True)
        clock.t += 0.6
        await call.bot(False)
        clock.t += 0.3
        for n in range(4):
            await call.feed(tone(1 + n))
            clock.t += 0.02
        clock.t += 0.25
        await call.feed(tone(9))
        clock.t += 2.0
        await call.bot(True)
        spoken.add(later, reply="y")
        clock.t += 0.3
        await call.vad(True)
        for n in range(5):
            await call.feed(tone(20 + n))
            clock.t += 0.02
        await call.vad(False)
        span = call.stt._spans[-1]
        assert span.bot_overlap and span.start_pos == 5 * FRAME
        return span

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("partial,evidence", [
        ("silver key", True),                                     # later reply's word, then the earlier's
        ("copper lid", False),                                    # in the order they were captured
        ("lid", False),
    ])
    async def test_a_partial_of_two_returns_must_follow_their_capture_order(
        self, clock, monkeypatch, endpointing, partial, evidence,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            span = await self.two_returns(call, clock, spoken, "copper key", "silver lid")
            await call.say(partial, 0, span=(0, call.stt._handed_bytes), final=False)
            assert bool(span.heard_by) is evidence
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("earlier,partial,final,echo", [
        ("copper key", None, "copper key silver lid", True),      # both returns, in wire order
        ("copper key", None, "silver lid copper key", False),     # the opposite order
        ("copper key", None, "copper key silver tray", False),    # the caller changed one
        ("twenty six wheels", "twenty six", "26 wheels", True),   # its proof is in the earlier return
        ("twenty six wheels", "twenty six", "26 crates", True),   # ... in the later one
        ("twenty six wheels", "twenty six", "27 wheels", False),
        ("twenty six wheels", "twenty six wheels twenty six crates", "26 wheels 26 crates", True),
    ])
    async def test_two_returns_in_one_utterance_are_the_bots_words(
        self, clock, monkeypatch, endpointing, earlier, partial, final, echo,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            later = "twenty six crates" if earlier.startswith("twenty") else "silver lid"
            await self.two_returns(call, clock, spoken, earlier, later)
            bounds = (0, call.stt._handed_bytes)
            if partial is not None:
                await call.say(partial, 0, span=bounds, final=False)
            await call.say(final, 0, span=bounds)
            assert call.finals == ([] if echo else [final]), call.drops()
        finally:
            await call.close()

    @pytest.mark.parametrize("pause,passed", [(1.0, True), (3.0, False)])
    async def test_native_words_whose_last_sound_is_older_than_a_final_waits_are_refused(
        self, clock, monkeypatch, pause, passed,
    ):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            for n in range(5):
                await call.feed(tone(1 + n))
                clock.t += 0.02
            clock.t += pause                                      # nothing sent: the server's clock stood still
            await provider(call, True)
            for _ in range(3):
                await call.feed(ZEROS)                            # fresh silence ends its range
                clock.t += 0.02
            await provider(call, False)
            await call.say("turn the dial", 0, span=(0, call.stt._handed_bytes))
            assert call.finals == (["turn the dial"] if passed else [])
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("quiet,echo", [(rt._PRECONNECT_BUFFER_S * 50 - 2, True), (rt._PRECONNECT_BUFFER_S * 50, False)])
    async def test_a_dropped_onset_cannot_make_the_rest_a_return(self, clock, monkeypatch, endpointing, quiet, echo):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            spoken.add("choose the gold or silver key")
            await call.bot(True)
            clock.t += 0.5
            await call.bot(False)
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: False)
            clock.t += 0.5
            await call.vad(True)                                  # in the reply's tail
            span = call.stt._span
            for n in range(2):
                await call.feed(tone(1 + n))                      # its onset, under the bot
                clock.t += 0.02
            clock.t += 0.07                                       # the tail is over
            for n in range(int(quiet)):
                await call.feed(tone(10 + n % 5))                 # then the caller, held for the socket
                clock.t += 0.02
            assert span.began_under is echo                       # the onset is gone with the held bound
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: True)
            await call.vad(False)
            await call.say("silver key", 0, span=(0, call.stt._handed_bytes))
            assert call.finals == ([] if echo else ["silver key"]), call.drops()
        finally:
            await call.close()

    async def test_kept_pieces_carry_the_words_of_their_capture_to_the_wire(self, clock, monkeypatch):
        import math

        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing="vad", spoken=spoken).begin()
        stt = call.stt
        try:
            await call.bot(True)
            clock.t += 0.05
            spoken.add("copper key", reply="a")
            clock.t += 0.45
            await call.bot(False)
            stop = clock.t
            clock.t += 1.0
            await call.bot(True)                                  # a reply of its own
            spoken.add("red lid", reply="b")
            clock.t += 0.5
            await call.bot(False)
            clock.t += 0.1
            for _ in range(14):
                await call.feed(tone(1, 3)[:480])                 # 30 ms pieces: the oldest gets trimmed
                clock.t += 0.03
            captured = math.nextafter(stop, math.inf)
            assert len(stt._ring_stamps) == 14 and all(stamp[2] == captured for stamp in stt._ring_stamps)
            spoken.add("and the rest", reply="a")                 # the first reply goes on after all
            assert stt._capture_reference_from() != captured
            clock.t += 0.11                                       # the tail is over
            await call.feed(tone(9))                              # what was kept goes out ahead of this
            assert stt._under_ranges[-1][3] == captured
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("text,echo", [("copper key", False), ("tell me which", True)])
    async def test_a_return_of_one_reply_is_not_judged_by_the_reply_before_it(
        self, clock, monkeypatch, endpointing, text, echo,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            await call.bot(True)
            clock.t += 0.05
            spoken.add("copper key or red lid", reply="a")
            clock.t += 0.95
            await call.bot(False)
            clock.t += 0.8
            await call.bot(True)                                  # the next reply, a stretch of its own
            spoken.add("tell me which", reply="b")
            clock.t += 0.8
            await call.bot(False)
            clock.t += 0.3
            for n in range(4):
                await call.feed(tone(1 + n))                      # its return, kept in its tail
                clock.t += 0.02
            clock.t += 0.25
            await call.feed(tone(9))
            clock.t += 1.0
            await call.vad(True)
            for n in range(5):
                await call.feed(tone(20 + n))
                clock.t += 0.02
            await call.vad(False)
            assert not call.stt._spans[-1].bot_overlap
            await call.say(text, 0, span=(0, call.stt._handed_bytes))
            assert call.finals == ([] if echo else [text]), call.drops()
        finally:
            await call.close()

    @pytest.mark.parametrize("late,passed", [(0.0, True), (0.001, False)])
    async def test_native_words_at_the_age_limit_still_count(self, clock, monkeypatch, late, passed):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            clock.t = 1000.0
            await call.feed(tone(1))                              # the last sound, captured at 1000
            clock.t = 1002.0
            await provider(call, True)
            await call.feed(ZEROS)
            await provider(call, False)
            clock.t = 1002.5 + late
            await call.say("turn the dial", 0, span=(0, call.stt._handed_bytes))
            assert call.finals == (["turn the dial"] if passed else [])
        finally:
            await call.close()


class TestRound18:
    @staticmethod
    def returns(clock, *texts):
        """One view per text, each a reply of its own, in the order given."""
        spoken = SpokenTextReference()
        for n, text in enumerate(texts):
            clock.t = 10.0 * (n + 1)
            spoken.add(text, reply=f"reply-{n}")
        views = [
            spoken.as_of(spoken.entries_between(10.0 * (n + 1) - 1, 10.0 * (n + 1) + 1), 10.0 * (n + 1) + 1)
            for n in range(len(texts))
        ]
        return spoken, views

    @pytest.mark.parametrize("text,echo", [
        ("pine shelf green fern silver leaf", True),
        ("pine shelf silver leaf", True),                         # the middle return was not heard
        ("silver leaf pine shelf", False),                        # read back: not in the order they came
        ("pine shelf green fern silver lamp", False),
        ("shelf green fern", False),                              # one word is no piece of a return
        ("pine shelf green", False),                              # ... at the end either
    ])
    def test_returns_are_read_in_the_order_they_came(self, clock, text, echo):
        spoken, views = self.returns(clock, "pine shelf", "green fern", "silver leaf")
        assert (spoken.echo_match_returns(text, views, whole=True) is not None) is echo

    def test_a_join_never_drops_the_negation_of_the_return_it_reads(self, clock):
        spoken, views = self.returns(clock, "send the yellow parts", "do not send the blue parts")
        assert spoken.echo_match_returns("send the blue parts", views, whole=True) is None
        assert spoken.echo_match_returns("do not send the blue parts", views, whole=True) is not None

    def test_two_views_of_one_reply_are_never_read_backwards(self, clock):
        spoken, views = self.returns(clock, "cancel the first parcel and keep the last parcel")
        assert spoken.echo_match_returns("keep the first parcel", views * 2, whole=True) is None
        assert spoken.echo_match_returns("keep the last parcel", views * 2, whole=True) is not None
        spoken, views = self.returns(clock, "pick the red box")
        # The end of the reply, then its start: both edges fit, but nothing
        # returns the bot's words backwards.
        assert spoken.echo_match_returns("red box pick the", views * 2, whole=True) is None

    def test_a_later_piece_keeps_the_negation_before_it(self, clock):
        spoken, views = self.returns(clock, "open the gate", "do not close the door")
        assert spoken.echo_match_returns("open the gate close the door", views, whole=True) is None
        assert spoken.echo_match_returns("open the gate do not close the door", views, whole=True) is not None

    def test_returns_read_on_only_where_the_bot_said_one_after_the_other(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("add twenty six more boxes and do not stop and then send it now")
        words = spoken.as_of()
        keys = [entry[0] for entry in words]

        def view(text):
            from voice_runtime.spoken_text import echo_word

            first = keys.index(echo_word(text.split()[0]))
            return words[first:first + len(text.split())]

        # One sentence returned in two pieces reads on across them: one
        # number, and the negation before the second piece still governs it.
        proof = spoken.echo_match_returns("add twenty six more", [view("add twenty"), view("six more boxes")])
        assert spoken.echo_match_returns(
            "add 26 more", [view("add twenty"), view("six more boxes")], numbers_as_spoken=proof, whole=True,
        ) is not None
        assert spoken.echo_match_returns("stop and", [view("do not"), view("stop and")], whole=True) is None
        # With the bot's words between two returns, nothing reads across.
        assert spoken.echo_match_returns("send it now", [view("do not"), view("send it now")], whole=True) is not None

    def test_every_return_a_partial_can_go_on_in_vouches_for_its_number(self, clock):
        spoken, views = self.returns(clock, "open left", "twenty six trays", "twenty six crates")
        proof = spoken.echo_match_returns("open left twenty six", views)
        assert proof is not None and len(proof) == 2
        assert spoken.echo_match_returns("open left 26 crates", views, numbers_as_spoken=proof, whole=True)
        assert spoken.echo_match_returns("open left 26 trays", views, numbers_as_spoken=proof, whole=True)

    def test_merged_views_hold_each_word_once_in_the_order_recorded(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("copper key")
        clock.t = 2.0
        spoken.add("silver lid")
        early, late = spoken.as_of(moment=1.5), spoken.as_of(moment=2.5)
        from voice_runtime.spoken_text import echo_words

        assert [entry[0] for entry in spoken.merged(late, early)] == echo_words("copper key silver lid")

    @pytest.mark.parametrize("text,echo", [
        ("left door and close", True),                            # the end of one, the start of the next
        ("the left close the", False),                            # clipped inside both: no return reads so
    ])
    def test_returns_join_only_at_the_edge_of_one_of_them(self, clock, text, echo):
        spoken, views = self.returns(clock, "open the left door", "and close the right one")
        assert (spoken.echo_match_returns(text, views, whole=True) is not None) is echo

    @pytest.mark.parametrize("final,echo", [("26 green knob", True), ("28 green knob", False)])
    def test_a_written_number_counts_its_spoken_words_at_a_join(self, clock, final, echo):
        spoken, views = self.returns(clock, "twenty six", "green knob")
        proof = spoken.echo_match_returns("twenty six green knob", views)
        assert proof
        assert (spoken.echo_match_returns(final, views, numbers_as_spoken=proof, whole=True) is not None) is echo

    def test_every_place_a_partial_fits_vouches_for_its_number(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("ship twenty six trays then twenty six crates")
        proof = spoken.echo_match("twenty six")
        assert len(proof) == 2                                    # both values, where each was said
        assert spoken.is_echo("26 crates", numbers_as_spoken=proof, whole=True)
        assert spoken.is_echo("26 trays", numbers_as_spoken=proof, whole=True)

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_reply_that_starts_in_the_tail_of_another_owes_it_nothing(
        self, clock, monkeypatch, endpointing,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            await call.bot(True)
            clock.t += 0.05
            spoken.add("copper key or red lid", reply="a")
            clock.t += 0.95
            await call.bot(False)
            clock.t += 0.599                                      # still in its tail: one stretch
            await call.bot(True)
            spoken.add("tell me which", reply="b")
            clock.t += 0.8
            await call.bot(False)
            clock.t += 0.3
            for n in range(4):
                await call.feed(tone(1 + n))                      # the second reply's return
                clock.t += 0.02
            clock.t += 0.25
            await call.feed(tone(9))
            clock.t += 1.0
            await call.vad(True)
            for n in range(5):
                await call.feed(tone(20 + n))
                clock.t += 0.02
            await call.vad(False)
            await call.say("copper key", 0, span=(0, call.stt._handed_bytes))
            assert call.finals == ["copper key"], call.drops()
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_fragmented_sound_of_one_reply_is_one_run(self, clock, monkeypatch, endpointing):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            await call.bot(True)
            spoken.add("turn the dial", reply="a")
            await call.vad(True)
            for n in range(80):
                await call.feed(tone(1 + n) if n % 2 == 0 else ZEROS)
                clock.t += 0.02
            assert len(call.stt._under_ranges) == 1               # no eviction of the reply's first sound
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("quiet,echo", [(rt._PRECONNECT_BUFFER_S * 50 - 2, True), (rt._PRECONNECT_BUFFER_S * 50, False)])
    async def test_without_positions_a_cut_onset_is_judged_by_what_is_left(
        self, clock, monkeypatch, endpointing, quiet, echo,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            spoken.add("choose the gold or silver key")
            await call.bot(True)
            clock.t += 0.5
            await call.bot(False)
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: False)
            clock.t += 0.5
            await call.vad(True)
            for n in range(2):
                await call.feed(tone(1 + n))                      # its onset, under the bot
                clock.t += 0.02
            clock.t += 0.07
            for n in range(int(quiet)):
                await call.feed(tone(10 + n % 5))
                clock.t += 0.02
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: True)
            await call.vad(False)
            await call.stt._handle_message({                      # a final without positions
                "event": "transcript.final", "text": "silver key", "language": "hi-IN", "utterance_idx": 0,
            })
            assert call.finals == ([] if echo else ["silver key"]), call.drops()
        finally:
            await call.close()


class TestRound19:
    def test_an_earlier_stop_can_prove_the_reply_its_own_after_a_pause_inside_it(self, clock):
        import math

        spoken = SpokenTextReference()
        clock.t = 0.3
        spoken.add("choose one item", reply="menu")
        clock.t = 1.0
        spoken.add("copper key or red lid", reply="menu")
        clock.t = 2.8
        spoken.add("please tell me", reply="reminder")
        clock.t = 3.8
        spoken.add("which item", reply="reminder")                # after a pause inside the reminder
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        stt._bot_stretch_at, stt._prev_stretch_at = 2.81, 0.3
        stt._stops.extend([2.01, 3.46, 4.56])
        clock.t = 5.2
        # 4.56: its tail is over, but nothing was credited since; 3.46: the
        # reminder goes on across it; 2.01 proves the reminder its own.
        assert stt._capture_reference_from() == math.nextafter(2.01, math.inf)

    def test_a_later_view_of_the_same_text_goes_on_from_the_earlier_one(self):
        def words(*serials):
            return [("w", None, s, 0, False) for s in serials]

        assert rt_spoken._shared_words(words(1, 2, 3), words(2, 3, 4)) == 2
        assert rt_spoken._shared_words(words(1, 2), words(1, 2, 3)) == 2
        assert rt_spoken._shared_words(words(1, 2), words(3, 4)) == 0
        assert rt_spoken._shared_words(words(-1), words(-1)) == 0      # without serials nothing is known

    @pytest.mark.parametrize("final,echo", [
        ("ship 26 crates today", True),
        ("ship 20 crates today", False),                          # the earlier view's end is no number of its own
        ("ship 29 crates today", False),
    ])
    def test_an_unfinished_sentence_seen_twice_is_read_once(self, clock, final, echo):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("ship twenty", reply="r")
        early = spoken.as_of(spoken.entries_between(0.0, 1.5), 1.5)
        clock.t = 2.0
        spoken.add("six crates today", reply="r")                 # the same sentence goes on
        late = spoken.as_of(spoken.entries_between(0.0, 2.5), 2.5)
        proof = spoken.echo_match_returns("ship twenty six crates today", [early, late])
        assert proof is not None
        assert (spoken.echo_match_returns(final, [early, late], numbers_as_spoken=proof, whole=True) is not None) is echo

    @pytest.mark.parametrize("first,text,echo", [
        ("send marked boxes", "send boxes to depot", False),      # two words cannot pass one over
        ("send marked boxes", "send marked boxes to depot", True),
        ("send all marked boxes", "send all boxes to depot", True),   # three can pass one
        ("please send the boxes", "please send the boxes to depot", False),   # the last piece's own allowance
    ])
    def test_each_piece_passes_over_only_what_its_own_words_allow(self, clock, first, text, echo):
        spoken, views = TestRound18.returns(clock, first, "to the depot" if first.startswith("please") else "to depot")
        assert (spoken.echo_match_returns(text, views, whole=True) is not None) is echo

    @pytest.mark.parametrize("text,said", [
        ("show ten copies", True),
        ("show copies", True),
        ("show teen copies", False),                              # three, not ten
        ("copies show", False),
    ])
    def test_partial_words_keep_their_order_and_value(self, clock, text, said):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("show ten copies")
        assert spoken.in_order(text, spoken.as_of()) is said

    def test_many_places_of_one_value_all_keep_their_proof(self, clock):
        nouns = ["cups", "bowls", "pans", "jars", "pots", "lids", "mugs", "trays", "boxes"]
        spoken, views = TestRound18.returns(
            clock, "open left", " ".join(f"twenty six {noun}." for noun in nouns),
        )
        proof = spoken.echo_match_returns("open left twenty six", views)
        assert proof is not None and len(proof) == len(nouns)
        assert spoken.echo_match_returns("open left 26 boxes", views, numbers_as_spoken=proof, whole=True)

    @pytest.mark.parametrize("onset_s,window", [(None, 0.4), (0.2, 0.4), (0.3, 0.5), (1.0, 1.2), (5.0, 1.2)])
    def test_the_onset_covers_the_speech_confirmation(self, onset_s, window):
        assert rt._onset_window(onset_s) == pytest.approx(window)

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_long_confirmation_keeps_all_of_its_onset_under_the_bot(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing, onset_s=1.0).begin()
        try:
            await call.bot(True)
            for n in range(55):                                   # 1.1 s of speech under the bot ...
                await call.feed(tone(1 + n))
                clock.t += 0.02
            await call.vad(True)                                  # ... before it was confirmed
            assert call.stt._handed_bytes == 55 * FRAME
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_beginning_left_on_a_gone_connection_is_a_lost_onset(self, clock, monkeypatch, endpointing):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            spoken.add("choose the gold or silver key")
            await call.bot(True)
            clock.t += 0.5
            await call.bot(False)
            clock.t += 0.5
            await call.vad(True)                                  # in the reply's tail
            for n in range(10):
                await call.feed(tone(1 + n))                      # its beginning, taken by this connection
                clock.t += 0.02
            clock.t += 0.07
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: False)
            for n in range(10):
                await call.feed(tone(20 + n))                     # the caller goes on, quiet-side
                clock.t += 0.02
            await reconnect(call)
            span = call.stt._span
            assert span.onset_cut and not span.began_under
            await call.vad(False)
            await call.stt._handle_message({
                "event": "transcript.final", "text": "silver key", "language": "hi-IN", "utterance_idx": 0,
            })
            assert call.finals == ["silver key"], call.drops()
        finally:
            await call.close()


    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_long_confirmation_claims_all_of_its_quiet_onset(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing, onset_s=1.0).begin()
        try:
            for n in range(55):                                   # 1.1 s of speech in quiet before it is confirmed
                await call.feed(tone(1 + n))
                clock.t += 0.02
            await call.vad(True)
            assert call.stt._span.start_pos == 0
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_long_confirmation_keeps_the_tail_it_may_need_at_release(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing, onset_s=1.0).begin()
        try:
            await call.bot(True)
            for n in range(50):
                await call.feed(tone(1 + n))                      # kept under the bot
                clock.t += 0.02
            await call.bot(False)
            clock.t += rt._ECHO_TAIL_S + 0.01
            await call.feed(tone(60))                             # the first packet after the tail
            assert call.stt._handed_bytes > 20 * FRAME            # not just the default 0.4 s of it
        finally:
            await call.close()

    @staticmethod
    async def lost_beginning(call, clock, spoken, monkeypatch, *, keep_one_return, reminder):
        """Speech starts in a reply's tail; the connection that took its
        beginning goes; on the new one only later sound is left."""
        spoken.add("choose the gold or silver key", reply="options")
        await call.bot(True)
        clock.t += 0.5
        await call.bot(False)
        clock.t += 0.3
        await call.vad(True)                                      # in the reply's tail
        for n in range(10 - int(keep_one_return)):
            await call.feed(tone(1 + n))                          # taken by this connection
            clock.t += 0.02
        monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: False)
        if keep_one_return:
            await call.feed(tone(10))                             # one return packet waits for the socket
            clock.t += 0.02
        clock.t += 0.15                                           # the tail is over
        for n in range(10):
            await call.feed(tone(20 + n))                         # the caller goes on, quiet-side
            clock.t += 0.02
        if reminder:
            await call.bot(True)                                  # a reminder of its own, over the speech
            spoken.add("please answer now", reply="reminder")
            for n in range(4):
                await call.feed(tone(40 + n))
                clock.t += 0.02
            await call.bot(False)
        monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: True)
        await reconnect(call)
        await call.vad(False)
        await call.stt._handle_message({
            "event": "transcript.final", "text": "silver key", "language": "hi-IN", "utterance_idx": 0,
        })

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    @pytest.mark.parametrize("keep_one_return,reminder,echo", [
        (False, False, False),                                    # nothing of the old reply is left
        (True, False, True),                                      # its return is still in what is left
        (False, True, False),                                     # what met a bot there was another reply's
    ])
    async def test_without_positions_what_is_left_decides_overlap_and_words(
        self, clock, monkeypatch, endpointing, keep_one_return, reminder, echo,
    ):
        spoken = SpokenTextReference()
        call = await Call(monkeypatch, endpointing=endpointing, spoken=spoken).begin()
        try:
            await self.lost_beginning(
                call, clock, spoken, monkeypatch, keep_one_return=keep_one_return, reminder=reminder,
            )
            assert call.finals == ([] if echo else ["silver key"]), call.drops()
        finally:
            await call.close()


class TestRound20:
    @pytest.mark.parametrize("onset_s", [0.65, 0.7, 0.75, 1.0])
    async def test_the_kept_onset_is_cut_in_whole_samples(self, clock, monkeypatch, onset_s):
        call = await Call(monkeypatch, endpointing="vad", onset_s=onset_s).begin()
        try:
            await call.bot(True)
            for n in range(80):                                   # more than the ring keeps
                await call.feed(tone(1 + n))
                clock.t += 0.02
            assert len(call.stt._pre_vad_ring) % 2 == 0
            assert all(size % 2 == 0 for _, size, _ in call.stt._ring_stamps)
            await call.vad(True)
            sent = b"".join(call.audio) + bytes(call.stt._audio_buffer)
            assert len(sent) % 2 == 0 and sent.endswith(tone(80))   # the newest sample still in phase
        finally:
            await call.close()

    def test_a_new_sentence_after_shared_words_keeps_its_edge(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("seal the boxes.", reply="r")
        early = spoken.as_of(moment=1.5)
        clock.t = 2.0
        spoken.add("check the blue labels", reply="r")
        late = spoken.as_of(moment=2.5)                           # holds the first sentence too
        assert spoken.echo_match_returns("seal the boxes blue labels", [early, late], whole=True) is not None
        spoken, views = TestRound18.returns(clock, "use express.", "delivery costs extra")
        assert spoken.echo_match_returns("express delivery", views, whole=True) is None

    @pytest.mark.parametrize("first,second,final,echo", [
        ("select locker no.", "17 today", "17 today", True),          # the abbreviation read completed
        ("select locker no.", "17 today", "19 today", False),
        ("use 40 kilowatt", "hours in total", "use 40 kilowatt hours in total", True),
        ("use 40 kilowatt", "hours in total", "use 40 kilowatt in total", False),   # the unit changed
        ("shift by +40", "mm along rail", "shift by +40 along rail", False),
    ])
    def test_a_continuation_is_read_as_it_completed_the_text(self, clock, first, second, final, echo):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add(first, reply="r")
        early = (spoken.as_of(spoken.entries_between(0.5, 1.5), 1.5), 0.5, 1.5)
        clock.t = 2.0
        spoken.add(second, reply="r")
        late = (spoken.as_of(spoken.entries_between(1.9, 2.5), 2.5), 1.9, 2.5)   # its floor misses the first
        views = stt._join_continuations([early, late])
        assert len(views) == 1
        assert (spoken.echo_match_returns(final, views, whole=True) is not None) is echo

    def test_the_gates_silence_ahead_of_the_first_sound_is_no_unanswered_speech(self):
        stt = TestRound14.bare([(1.0, 0, False, False), (1.1, 32, False, False), (1.2, 64, False, (8, 32))], 96)
        assert stt._first_sound_from(0, 96) == 72
        assert stt._first_sound_from(0, 60) == 60                 # only silence before the end
        assert stt._first_sound_from(70, 96) == 72
        assert stt._first_sound_from(80, 96) == 80                # inside the sound
        stt = TestRound14.bare([(1.0, 32, False, (0, 32))], 64)
        assert stt._first_sound_from(0, 64) is None               # older than the marks: unknown
        span = rt._Span(id=1, epoch=0, started_at=1.0, start_pos=0)
        span.end_pos = 96
        span.voiced = True
        span.finals = 1
        span.answered = [(72, 96)]
        stt = TestRound14.bare([(1.0, 0, False, False), (1.1, 32, False, False), (1.2, 64, False, (8, 32))], 96)
        stt._sample_rate = RATE
        assert stt._longest_unanswered(span) == 0                 # what came before the sound was silence

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_beginning_answered_while_its_write_was_out_is_a_lost_onset(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing).begin()
        try:
            await call.bot(True)
            clock.t += 0.5
            await call.bot(False)
            clock.t += 0.3
            await call.vad(True)                                  # in the tail
            span = call.stt._span
            assert span.began_under
            call.stt._in_flight = tone(1)                         # its first write has not returned ...
            call.stt._handed_bytes += FRAME
            span.answered.append((span.start_pos, FRAME))         # ... and a final already answered it
            await reconnect(call)
            assert call.stt._handed_bytes == 0                    # nothing of it goes out again
            assert span.onset_cut and not span.began_under
        finally:
            await call.close()

    @pytest.mark.parametrize("lead", [False, True])
    async def test_native_words_over_known_silence_bind_to_no_speech(self, clock, monkeypatch, lead):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await provider(call, True)
            for _ in range(10):
                await call.feed(ZEROS)                            # the gate's silence only
                clock.t += 0.02
            silent_end = call.stt._handed_bytes
            if lead:
                await provider(call, False, end=silent_end)
            clock.t += 0.1
            await call.vad(True)                                  # later real speech
            for n in range(5):
                await call.feed(tone(1 + n))
                clock.t += 0.02
            await call.say("keep left", 0, span=(0, silent_end))
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
        finally:
            await call.close()

    def test_equal_readings_never_crowd_out_a_different_proof(self, clock):
        spoken, views = TestRound18.returns(
            clock, "read code", "a a a a a a a a a key twenty six trays", "a a a a a a a key twenty six crates",
        )
        # 84 equal ways to read six of the first label's nine letters.
        proof = spoken.echo_match_returns("read code a a a a a a key twenty six", views)
        assert proof is not None and len(proof) == 2              # both amounts, where each was said
        assert spoken.echo_match_returns("read code a a a a a a key 26 crates", views, numbers_as_spoken=proof, whole=True)

    def test_a_view_inside_the_one_before_it_cannot_keep_the_older_reading(self, clock):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add("your parcel is ready.", reply="r1")
        clock.t = 2.0
        spoken.add("select locker no.", reply="r2")
        both = (spoken.as_of(spoken.entries_between(0.5, 2.5), 2.5), 0.5, 2.5)
        second = (spoken.as_of(spoken.entries_between(1.5, 2.6), 2.6), 1.5, 2.6)    # the second reply only
        clock.t = 3.0
        spoken.add("17 today", reply="r2")
        on = (spoken.as_of(spoken.entries_between(2.9, 3.5), 3.5), 2.9, 3.5)
        views = stt._join_continuations([both, second, on])
        assert len(views) == 1
        assert spoken.echo_match_returns("parcel is ready select locker no 17 today", views, whole=True) is not None

    def test_a_stretch_that_goes_on_from_a_lost_connection_keeps_its_silence(self):
        quiet, voiced = (1.0, 0, False, False), (1.1, 3200, False, (0, 3200))
        stt = TestRound14.bare([quiet, voiced], 6400)
        stt._sample_rate = RATE
        span = rt._Span(id=1, epoch=0, started_at=1.0, start_pos=0)
        span.end_pos = 6400
        span.voiced = True
        span.lost_tail = 4800                                 # unanswered speech ran up to the old connection's end
        assert stt._longest_unanswered(span) == 4800 + 6400   # one stretch, its pause included
        span.lost_tail = 0
        assert stt._longest_unanswered(span) == 3200          # alone, the gate's silence is no speech


class TestRound21:
    def test_each_capture_keeps_the_words_its_own_window_held(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("open the blue panel near the shelf then", reply="r")
        clock.t = 2.0
        spoken.add(" ".join(["check", "level", "water", "channel"] * 15), reply="r")   # 68 words in all
        assert "open" not in [entry[0] for entry in spoken.as_of(moment=2.5)]
        view = spoken.resolve(0.5, spoken.supported(0.5, [1.5, 2.5]), 2.5)
        assert [entry[0] for entry in view][:4] == ["open", "the", "blue", "panel"] and len(view) == 68
        assert spoken.echo_match_returns("open the blue panel", [view]) is not None
        later = spoken.resolve(0.5, spoken.supported(0.5, [2.5]), 2.5)
        assert "open" not in [entry[0] for entry in later]           # a capture only after it: its own window

    def test_one_run_across_a_long_reply_keeps_its_first_words(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("open the blue panel near the shelf then", reply="r")
        clock.t = 2.0
        spoken.add(" ".join(["check", "level", "water", "channel"] * 15), reply="r")
        stt = TestRound14.bare([(1.5, 0, True, (0, 32)), (2.5, 32, True, (0, 32))], 64)
        stt._spoken_text = spoken
        stt._under_ranges.append((0, 64, 64, 0.5, 2.5))
        [view] = stt._backed_views((0, 64))
        assert [entry[0] for entry in view][:2] == ["open", "the"]
        [late] = stt._backed_views((32, 64))                         # the sound after the second text only
        assert "open" not in [entry[0] for entry in late]

    def test_a_join_takes_no_second_window(self, clock):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add("open the blue panel near the shelf then", reply="r")
        early = (spoken.as_of(spoken.entries_between(0.5, 1.5), 1.5), 0.5, 1.5)
        clock.t = 2.0
        spoken.add(" ".join(["check", "level", "water", "channel"] * 15), reply="r")
        late = (spoken.as_of(spoken.entries_between(1.9, 2.5), 2.5), 1.9, 2.5)
        [view] = stt._join_continuations([early, late])
        assert len(view) == 68 and view[0][0] == "open"

    def test_a_replaced_sentence_start_is_one_change_of_reading(self, clock):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add("check the gauge.", reply="r")
        clock.t = 2.0
        spoken.add("+40", reply="r")
        early = (spoken.as_of(spoken.entries_between(0.5, 2.5), 2.5), 0.5, 2.5)
        clock.t = 3.0
        spoken.add("mm along the rail.", reply="r")
        late = (spoken.as_of(spoken.entries_between(2.9, 3.5), 3.5), 2.9, 3.5)
        assert late[0][0][4] == rt_spoken._HARD                      # the replacement keeps the sentence start
        views = stt._join_continuations([early, late])
        assert len(views) == 1 and views[0][3][4] == rt_spoken._HARD
        assert spoken.echo_match_returns("check the gauge plus 40 mm along the rail", views, whole=True) is not None
        assert spoken.echo_match_returns("check the gauge plus 40 along the rail", views, whole=True) is None
        assert spoken.echo_match_returns("plus 40 plus 40 mm along the rail", views, whole=True) is None
        clock.t = 4.0
        spoken.add("Then stop.", reply="r")                          # a real new sentence still keeps its edge
        later = (spoken.as_of(spoken.entries_between(3.9, 4.5), 4.5), 3.9, 4.5)
        assert len(stt._join_continuations([early, late, later])) == 2

    def test_a_third_view_keeps_the_sentence_edge_the_first_two_drew(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Listen.", reply="a")
        clock.t = 2.0
        spoken.add("Use express.", reply="b")
        clock.t = 3.0
        spoken.add("Delivery costs extra.", reply="b")
        clock.t = 4.0
        spoken.add("Thanks again.", reply="b")
        everything = spoken.as_of(moment=5.0)
        cut = lambda lo, hi: tuple(entry for entry in everything if lo <= entry[3] <= hi)   # noqa: E731
        views = [cut(0, 2), cut(1, 5), cut(1, 7)]
        assert spoken.echo_match_returns("express delivery", views, whole=True) is None
        assert spoken.echo_match_returns("use express delivery costs", views, whole=True) is not None

    def test_the_silence_proven_ahead_of_the_sound_outlives_its_marks(self):
        stt = TestRound14.bare([(1.0, 0, False, False), (1.1, 3200, False, (0, 3200))], 6400)
        stt._sample_rate = RATE
        span = rt._Span(id=1, epoch=0, started_at=1.0, start_pos=0)
        span.end_pos, span.voiced, span.finals, span.answered = 6400, True, 1, [(4000, 6400)]
        assert stt._longest_unanswered(span) == 800 and span.sound_from == 3200
        stt._marks.clear()                                           # the packet detail expired
        assert stt._longest_unanswered(span) == 800
        other = rt._Span(id=2, epoch=0, started_at=1.0, start_pos=0)
        other.end_pos, other.voiced, other.answered = 6400, True, [(4000, 6400)]
        assert stt._longest_unanswered(other) == 4000                # never proven: unknown is not silence

    def test_the_proven_prefix_moves_with_the_speech(self):
        stt = TestRound14.bare([(1.0, 0, False, False), (1.1, 3200, False, (0, 3200))], 6400)
        stt._sample_rate = RATE
        span = rt._Span(id=1, epoch=0, started_at=1.0, start_pos=0)
        span.end_pos, span.voiced, span.sound_from = 6400, True, 3200
        stt._span = span
        stt._remove_positions(1000, 400)                             # silence dropped ahead of it
        assert span.sound_from == 2800
        stt._remove_positions(2800, 100)                             # its first sound dropped: found again
        assert span.sound_from is None
        span.sound_from = 2700
        stt._insert_positions(2000, 320, ending=None)
        assert span.sound_from == 3020

    def test_a_partial_reaching_into_the_silence_adds_none_of_it(self):
        stt = TestRound14.bare([(1.0, 0, False, False), (1.1, 3200, False, (0, 3200))], 6400)
        span = rt._Span(id=1, epoch=0, started_at=1.0, start_pos=0)
        span.end_pos, span.voiced = 6400, True
        span.heard_by[(0, 0)] = ("go left", (0, 6400))
        assert stt._heard_unanswered(span) == 3200                   # the sound only
        span.lost_tail = 100
        assert stt._heard_unanswered(span) == 6400                   # going on from a lost connection: all of it

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_reconnect_does_not_count_the_silence_ahead_of_the_sound(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing).begin()
        try:
            await call.vad(True)
            await call.feed(ZEROS[:FRAME // 2] + tone(1)[:FRAME // 2])   # the gate's silence, then sound
            for n in range(10):
                await call.feed(tone(2 + n))
                clock.t += 0.02
            await call.vad(False)
            span = call.stt._spans[-1]
            assert span.sound_from == FRAME // 2
            end = call.stt._handed_bytes
            await call.say("keep left", 0, span=(FRAME, end))            # all but the first packet answered
            await reconnect(call)
            assert span.lost == FRAME // 2                                # the sound before the answer, not the silence
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_words_over_known_silence_claim_nothing(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing).begin()
        try:
            await call.vad(True)
            await call.feed(ZEROS[:FRAME // 2] + tone(1)[:FRAME // 2])
            for n in range(8):
                await call.feed(tone(2 + n))
                clock.t += 0.02
            end = call.stt._handed_bytes
            await call.say("keep left", 0, final=False, span=(0, FRAME // 4))
            await call.say("keep left", 0, span=(0, FRAME // 4))         # over the silence only
            assert call.finals == call.interims == [] and set(call.drops()) == {"no_vad_speech"}
            await call.say("keep right", 0, span=(0, end))               # the same utterance, its real final
            assert call.finals == ["keep right"]
        finally:
            await call.close()

    @pytest.mark.parametrize("n", [8, 9, 12])
    def test_a_long_spelling_cannot_hide_a_later_amount(self, clock, n):
        spoken = SpokenTextReference()
        prompts = ("read code.", "A " * n, "A. A. A. key twenty six trays. A A A A key twenty six crates.")
        for k, text in enumerate(prompts):
            clock.t = 10.0 * (k + 1)
            spoken.add(text, reply=f"context-{k}")
        views = [spoken.as_of(spoken.entries_between(10.0 * k + 9, 10.0 * k + 11), 10.0 * k + 11) for k in range(3)]
        proof = spoken.echo_match_returns("read code A A A A key twenty six", views)
        assert proof is not None and len(proof) == 2

    def test_the_work_of_one_judgment_is_bounded(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("open the blue panel near the shelf", reply="r")
        assert spoken.echo_match("open the blue panel") is not None
        monkeypatch.setattr(rt_spoken, "_MATCH_WORK", 3)
        assert spoken.echo_match("open the blue panel") is None       # beyond the bound: nothing found

    async def test_the_first_sound_is_kept_as_it_is_accepted(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="vad").begin()
        try:
            await call.vad(True)
            for _ in range(5):
                await call.feed(ZEROS)                               # the gate's silence first
                clock.t += 0.02
            for n in range(1060):                                    # longer than the marks are kept
                await call.feed(tone(1 + n))
                clock.t += 0.02
            await call.vad(False)
            span = call.stt._spans[-1]
            assert call.stt._marks[0][1] > 5 * FRAME                 # its packet detail is gone
            span.answered = [(5 * FRAME, span.end_pos)]
            assert call.stt._longest_unanswered(span) == 0           # the silence ahead of it owes nothing
        finally:
            await call.close()

    @pytest.mark.parametrize("endpointing", ["manual", "vad"])
    async def test_a_prefix_found_again_after_a_drop_is_settled_before_a_reconnect(self, clock, monkeypatch, endpointing):
        call = await Call(monkeypatch, endpointing=endpointing).begin()
        try:
            await call.vad(True)
            await call.feed(ZEROS[:FRAME // 2] + tone(1)[:FRAME // 2])
            for n in range(10):
                await call.feed(tone(2 + n))
                clock.t += 0.02
            await call.vad(False)
            span = call.stt._spans[-1]
            first = span.sound_from
            await call.say("keep left", 0, span=(first + 2 * FRAME, call.stt._handed_bytes))
            call.stt._remove_positions(first, 10)                    # its first sound dropped: not known now
            assert span.sound_from is None
            await reconnect(call)
            assert span.lost == 2 * FRAME - 10                       # found again from the old marks
        finally:
            await call.close()

    async def test_the_proven_prefix_moves_to_the_new_connection(self, clock, monkeypatch):
        call = await Call(monkeypatch, endpointing="manual").begin()
        try:
            for n in range(5):
                await call.feed(tone(1 + n))                         # earlier audio, sent
                clock.t += 0.02
            clock.t += 1.0
            before = call.stt._handed_bytes
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: False)
            await call.vad(True)
            await call.feed(ZEROS[:FRAME // 2] + tone(9)[:FRAME // 2])   # waits for the socket
            for n in range(4):
                await call.feed(tone(10 + n))
                clock.t += 0.02
            span = call.stt._span
            assert span.start_pos == before and span.sound_from == before + FRAME // 2
            monkeypatch.setattr(call.stt, "_is_websocket_open", lambda: True)
            await reconnect(call)
            assert span.start_pos == 0 and span.sound_from == FRAME // 2
        finally:
            await call.close()


class TestRound22:
    """Review round 22: the text being said is held from its first word, no
    word said between two held ones is left out, one completion of two
    words joins the view that held one, a closed speech keeps its words,
    and a final's matcher keeps only ways that can stand."""

    @staticmethod
    def long_text(opening):
        return opening + " " + " ".join(["and", "keep", "it"] * 19)

    def test_the_text_being_said_is_held_from_its_first_word(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("please do", reply="r")
        clock.t = 2.0
        spoken.add(self.long_text("not remove the green tag"), reply="r")    # 62 words
        now = [entry[3] for entry in spoken.as_of(moment=2.5)]
        assert now[0] == 2 and len(now) == 62                    # past the window, from its first word
        assert [entry[3] for entry in spoken.as_of(moment=1.5)] == [0, 1]
        clock.t = 3.0
        spoken.add("then stop.", reply="r")
        later = [entry[3] for entry in spoken.as_of(moment=3.5)]
        assert len(later) == 60 and later[0] == 6               # an earlier text as far as the window reaches

    def test_a_long_text_after_a_flush_keeps_the_word_that_opens_it(self, clock):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add("when the lamp turns blue please do", reply="r")
        early = (spoken.as_of(spoken.entries_between(0.5, 1.5), 1.5), 0.5, 1.5)
        clock.t = 2.0
        spoken.add(self.long_text("not remove the green tag"), reply="r")
        late = (spoken.as_of(spoken.entries_between(1.9, 2.5), 2.5), 1.9, 2.5)
        views = stt._join_continuations([early, late])
        assert len(views) == 1
        assert spoken.echo_match_returns("please do not remove the green tag", views, whole=True) is not None
        assert spoken.echo_match_returns("please do remove the green tag", views, whole=True) is None

    def test_no_word_said_between_two_held_ones_is_left_out(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("please do", reply="r")
        clock.t = 2.0
        spoken.add("not", reply="r")
        clock.t = 3.0
        spoken.add(" ".join(["remove", "the", "green", "tag"] * 15), reply="r")   # fills the window alone
        assert 2 not in {entry[3] for entry in spoken.as_of(moment=3.5)}
        assert spoken.supported(0.5, [1.5]) == {0, 1}          # nothing said after its last capture
        view = spoken.resolve(0.5, spoken.supported(0.5, [1.5, 3.5]), 3.5)
        assert [entry[3] for entry in view][:3] == [0, 1, 2]
        assert spoken.echo_match_returns("please do remove the green tag", [view], whole=True) is None
        assert spoken.echo_match_returns("please do not remove the green tag", [view], whole=True) is not None

    def test_one_completion_of_two_words_joins_the_view_that_held_one(self, clock):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add("Set limit +40", reply="r")
        early = (spoken.as_of(spoken.entries_between(0.5, 1.5), 1.5), 0.5, 1.5)
        clock.t = 2.0
        spoken.add("per", reply="r")                              # never in the earlier view
        clock.t = 3.0
        spoken.add("cent for today", reply="r")                   # reads "+40 per" again, with its unit
        late = (spoken.as_of(spoken.entries_between(0.5, 3.5), 3.5), 0.5, 3.5)
        views = stt._join_continuations([early, late])
        assert len(views) == 1 and "per" not in [entry[0] for entry in views[0]]
        for text, echo in (
            ("set limit +40 per cent for today", True),
            ("set limit +40 +40 per cent for today", False),      # one amount, never two
            ("set limit +40 for today", False),
            ("set limit +40", False),
        ):
            assert (spoken.echo_match_returns(text, views, whole=True) is not None) is echo, text

    def test_only_a_completion_that_replaced_every_word_between_joins(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Set limit +40", reply="r")
        clock.t = 2.0
        spoken.add("per", reply="r")
        clock.t = 3.0
        spoken.add("cent for today", reply="r")
        serial = {entry[0]: entry[3] for entry in spoken.entries_between(None) if entry[6] == 3.0}
        assert serial["plus"] == 4                                                 # set, limit, +40, per: 0-3
        assert spoken.replaced_between(0.5, 1, 4)                                  # "+40" and "per": both ended then
        assert spoken.replaced_between(0.5, 2, 4)
        assert not spoken.replaced_between(0.5, 0, 4)                              # "limit" is still said
        assert not spoken.replaced_between(1.5, 1, 4)                              # "+40" is under the floor: no proof
        assert spoken.replaced_between(0.5, 4, 5)                                  # none between
        assert not spoken.replaced_between(0.5, 1, 9)                              # no such word: no proof

    def test_words_read_again_and_again_are_replaced_by_the_last_reading(self):
        from collections import deque

        inf = float("inf")
        spoken = SpokenTextReference()
        spoken._words = deque([
            ("set", 1.0, None, 0, 2, False, 1.0, inf),
            ("+40", 1.0, None, 1, 0, False, 1.0, 3.0),          # read again at 3.0 ...
            ("per", 2.0, None, 2, 0, False, 2.0, 3.0),
            ("plus", 3.0, None, 3, 0, False, 3.0, 4.0),         # ... and that reading again at 4.0
            ("40", 3.0, None, 4, 0, False, 3.0, 4.0),
            ("plus", 4.0, None, 5, 0, False, 4.0, inf),
            ("40", 4.0, None, 6, 0, False, 4.0, inf),
            ("percent", 4.0, None, 7, 0, False, 4.0, inf),
        ], maxlen=240)
        assert spoken.replaced_between(None, 0, 5)              # every word between is gone by 4.0
        assert spoken.replaced_between(None, 0, 3)              # the first reading too, when it began
        assert not spoken.replaced_between(None, 0, 2)          # "+40" was still said when "per" began
        spoken._words[4] = ("40", 3.0, None, 4, 0, False, 3.0, inf)
        assert not spoken.replaced_between(None, 0, 5)          # a word between is still said

    def test_a_word_still_said_between_two_views_keeps_them_apart(self, clock):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add("please do", reply="r")
        early = (spoken.as_of(spoken.entries_between(0.5, 1.5), 1.5), 0.5, 1.5)
        clock.t = 2.0
        spoken.add("not", reply="r")
        clock.t = 3.0
        spoken.add("remove the green tag", reply="r")
        late = (spoken.resolve(2.9, spoken.supported(2.9, [3.5]), 3.5), 2.9, 3.5)   # its floor misses "not"
        assert len(stt._join_continuations([early, late])) == 2

    def test_a_closed_speech_reads_the_words_the_store_let_go(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("bring the red card", reply="r")
        snapshot = spoken.entries_between(0.5, 1.5)
        clock.t = 2.0
        for n in range(60):
            spoken.add("one more word here", reply=f"x{n}")       # the first words are let go
        assert not spoken.entries_between(0.5, 1.5)
        serials = spoken.supported(0.5, [1.5], snapshot)
        assert [entry[3] for entry in spoken.resolve(0.5, serials, 1.5, snapshot)] == [0, 1, 2, 3]
        assert spoken.resolve(0.5, serials, 1.5) == ()
        stt = TestRound14.bare([(1.2, 0, True, (0, 32))], 32)
        stt._spoken_text = spoken
        stt._under_ranges.append((0, 32, 32, 0.5, 1.2))
        span = rt._Span(id=1, epoch=0, started_at=1.1, start_pos=0)
        span.end_pos, span.ref = 32, snapshot
        [view] = stt._echo_views(span, (0, 32), 5.0)
        assert [entry[3] for entry in view] == [0, 1, 2, 3]
        span.ref = None
        assert stt._echo_views(span, (0, 32), 5.0) == [()]

    def test_a_closed_speech_joins_its_views_from_its_own_words(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Set limit +40", reply="r")
        clock.t = 2.0
        spoken.add("per", reply="r")
        clock.t = 3.0
        spoken.add("cent for today", reply="r")
        snapshot = spoken.entries_between(0.5, 4.0)
        clock.t = 5.0
        for n in range(60):
            spoken.add("one more word here", reply=f"x{n}")       # the speech's words are let go
        stt = TestRound14.bare([(1.5, 0, True, (0, 32)), (3.5, 64, True, (0, 32))], 96)
        stt._spoken_text = spoken
        stt._under_ranges.extend([(0, 32, 32, 0.5, 1.5), (64, 96, 96, 0.5, 3.5)])
        views = stt._backed_views((0, 96), snapshot)
        assert len(views) == 1 and [entry[0] for entry in views[0]][:4] == ["set", "limit", "plus", "40"]

    def test_a_closed_speech_keeps_the_floor_and_the_order_of_its_words(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("open the box.", reply="a")
        clock.t = 1.1
        spoken.add("close the lid.", reply="b")
        snapshot = spoken.entries_between(0.5, 1.5)
        clock.t = 2.0
        spoken.add(" ".join(["word"] * 237), reply="c")         # the first text only is let go
        assert [entry[3] for entry in spoken.entries_between(0.5, 1.5)] == [3, 4, 5]
        view = spoken.resolve(0.5, spoken.supported(0.5, [1.2], snapshot), 1.2, snapshot)
        assert [entry[3] for entry in view] == [0, 1, 2, 3, 4, 5]            # in the order said
        later = spoken.resolve(1.05, spoken.supported(1.05, [1.2], snapshot), 1.2, snapshot)
        assert [entry[3] for entry in later] == [3, 4, 5]                    # under its floor: none of the first

    @pytest.mark.parametrize("copies", [8, 16, 20])
    def test_ways_the_guards_refuse_take_no_place_under_the_cap(self, clock, copies):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Read code.", reply="a")
        views = [spoken.as_of(spoken.entries_between(0.9), 1.5)]
        for n, tail in ((2, ""), (3, " Try the blue tray.")):
            clock.t = float(n)
            spoken.add(" ".join(["Blue tray mana."] * copies) + tail, reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(n - 0.1), n + 0.5))
        assert spoken.echo_match_returns("read code blue tray", views, whole=True) is not None
        assert spoken.echo_match_returns("read code blue tray", views[:2], whole=True) is None

    def test_the_places_one_judgment_weighs_are_bounded(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        views = []
        for n in range(2):
            clock.t = 1.0 + n
            spoken.add("two lights.", reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        assert len(spoken.echo_match_returns("two lights", views)) == 2     # each place it fits vouches
        monkeypatch.setattr(rt_spoken, "_MATCH_PLACES", 6)                  # the first return's reading takes 6
        assert len(spoken.echo_match_returns("two lights", views)) == 1     # what was found by the bound stands
        monkeypatch.setattr(rt_spoken, "_MATCH_PLACES", 12)
        assert len(spoken.echo_match_returns("two lights", views)) == 2
        monkeypatch.setattr(rt_spoken, "_MATCH_PLACES", 1_000_000)
        monkeypatch.setattr(rt_spoken, "_MATCH_WORK", 5)
        assert len(spoken.echo_match_returns("two lights", views)) == 1     # the state bound still applies


class TestRound23:
    """Review round 23: what sound captured at a moment is judged against
    keeps the words that give its first word its meaning; views merge by
    identity; a partial reaches every amount past the cap; and the places
    one judgment weighs are bounded."""

    TAIL = " ".join(["and", "keep", "it"] * 25)

    def flushed(self, clock, first, following):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add(first, reply="r")
        clock.t = 2.0
        spoken.add(" ".join((following + " " + self.TAIL).split()[:60]) + ".", reply="r")
        return spoken

    @pytest.mark.parametrize("first, following, held", [
        ("For now please do not", "remove the green tag", ["not", "remove"]),
        ("For now please do not ever", "remove the green tag", ["not", "ever", "remove"]),
        ("Keep the dial at minus", "twenty six degrees", ["minus", "twenty", "six"]),
        ("Keep the dial at minus twenty", "six degrees", ["minus", "twenty", "six"]),
        ("Please bring twenty", "six silver clips", ["twenty", "six", "silver"]),
        ("Please bring one hundred and", "twenty six silver clips", ["one", "hundred", "and", "twenty"]),
        ("Use 40 kilo", "watt hours", ["40", "kilogram", "wat"]),
        ("Keep the dial at minus", "4.5 degrees", ["minus", "4.5", "degres"]),       # a written amount's sign
        ("Please do not.", "remove the green tag", ["remove", "the"]),             # a sentence's start
        ("For now do not please kindly", "remove the green tag", ["remove", "the"]),   # beyond its reach
        ("For now please do not,", "remove the green tag", ["remove", "the"]),       # past a pause: not its own
    ])
    def test_a_window_keeps_the_words_that_give_its_first_word_its_meaning(self, clock, first, following, held):
        spoken = self.flushed(clock, first, following)
        public = [entry[0] for entry in spoken.as_of(moment=2.5)]
        assert public[0] == rt_spoken.echo_word(following.split()[0]) and len(public) == 60   # as it was
        words = [entry[0] for entry in spoken.held_at(moment=2.5)]
        assert words[:len(held)] == held and words[-60:] == public

    @pytest.mark.parametrize("first, following, exact, opposite", [
        ("For now please do not", "remove the green tag", "not remove the green tag", "remove the green tag"),
        ("Keep the dial at minus", "twenty six degrees", "minus twenty six degrees", "twenty six degrees"),
    ])
    def test_a_continuation_first_heard_after_its_flush_reads_with_its_governing_words(
        self, clock, first, following, exact, opposite,
    ):
        spoken = self.flushed(clock, first, following)
        view = spoken.resolve(0.5, spoken.supported(0.5, [2.5]), 2.5)
        assert spoken.echo_match_returns(exact, [view], whole=True) is not None
        assert spoken.echo_match_returns(opposite, [view], whole=True) is None
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        span = rt._Span(id=1, epoch=0, started_at=2.1, start_pos=0)
        span.ref_from = 0.5
        [own] = [stt._reference_for(span, None, 2.5)]                     # the speech's own reference too
        assert spoken.echo_match_returns(opposite, [own], whole=True) is None

    def test_a_continuation_proves_only_the_whole_amount_it_holds(self, clock):
        spoken = self.flushed(clock, "Please bring twenty", "six silver clips")
        view = spoken.resolve(0.5, spoken.supported(0.5, [2.5]), 2.5)
        whole = spoken.echo_match_returns("twenty six silver clips", [view])
        assert whole and spoken.echo_match_returns("26 silver clips", [view], numbers_as_spoken=whole, whole=True) is not None
        part = spoken.echo_match_returns("six silver clips", [view])
        assert part == frozenset()                                         # "six" of "twenty six" proves nothing
        assert spoken.echo_match_returns("6 silver clips", [view], numbers_as_spoken=part, whole=True) is None

    def test_views_merge_by_identity_in_the_order_said(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Raise the dial +40", reply="r")
        early = spoken.as_of(moment=1.5)
        clock.t = 2.0
        spoken.add("per cent today", reply="r")                           # retires "+40": a new tuple for it
        late = spoken.as_of(moment=2.5)
        merged = spoken.merged(early, late)
        # "+40" read again with its unit: replaced; "dial" reads as it did: one version.
        assert [entry[0] for entry in merged] == ["raise", "the", "dial", "+40", "plus", "40", "percent", "today"]
        again = spoken.as_of(moment=1.5)                                   # the same versions, ended since
        assert len(again) == 4 and again != early and spoken.merged(early, again) == early
        for n in range(60):
            spoken.add("one more word here", reply=f"x{n}")              # the store lets them go
        assert spoken.merged(early, late) == merged
        assert spoken.merged(early, early) == early

    def test_a_word_read_again_merges_in_both_versions(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Open box no.", reply="r")
        early = spoken.as_of(moment=1.5)
        clock.t = 2.0
        spoken.add("26 today", reply="r")                                # "no." becomes an abbreviation
        late = spoken.as_of(moment=2.5)
        merged = spoken.merged(early, late)
        assert [(entry[0], entry[3], entry[5]) for entry in merged] == [
            ("open", 0, False), ("box", 1, False), ("no", 2, True), ("no", 2, False), ("26", 3, False),
            ("today", 4, False),
        ]
        assert spoken.merged(late, early) == merged

    def test_a_partial_reaches_an_amount_only_an_inner_place_holds(self, clock):
        spoken = SpokenTextReference()
        views = []
        for n, text in enumerate([
            "Read code.",
            " ".join(["Twenty six trays."] * 16),
            " ".join(["Twenty six trays."] * 16) + " Use twenty six plates.",
        ]):
            clock.t = 1.0 + n
            spoken.add(text, reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        proofs = spoken.echo_match_returns("read code twenty six", views)
        last = [entry for entry in views[2] if entry[0] == "twenty"][-1]
        assert (last[3], "26") in proofs
        assert spoken.echo_match_returns("read code 26 plates", views, numbers_as_spoken=proofs, whole=True) is not None

    def test_a_prompt_said_four_times_is_still_read_past_the_state_bound(self, clock):
        spoken = SpokenTextReference()
        views = []
        for n in range(4):
            clock.t = 1.0 + n
            spoken.add("Please hold. Please hold. Please hold the line. Please hold the line while we connect you.", reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        heard = "please hold please hold please hold the line please hold the line while we connect you please hold"
        # Past the state bound no new state is evaluated, but what is cached
        # is still read on: the return is found.
        assert spoken.echo_match_returns(heard, views, whole=True) is not None

    def test_the_places_bound_stops_all_weighing(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        views = []
        for n in range(2):
            clock.t = 1.0 + n
            spoken.add("two lights.", reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        assert len(spoken.echo_match_returns("two lights", views)) == 2
        monkeypatch.setattr(rt_spoken, "_MATCH_PLACES", 0)
        assert spoken.echo_match_returns("two lights", views) is None             # nothing weighed: no match


class TestRound24:
    """Review round 24: a positive sign stays with the amount at a window's
    edge; words of the same reply still said between two views finish the
    earlier one; past the cap every start the next word matches is tried."""

    TAIL = " ".join(["and", "keep", "it"] * 25)

    @pytest.mark.parametrize("first, following, size, held", [
        ("Set the dial to plus", "forty millimetres on the large scale", 60, ["plus", "forty"]),
        ("Set the dial to +40 mm", "on the large scale", 58, ["plus", "40", "milimetre"]),
        ("Set the dial to +40 mm", "on the large scale", 59, ["plus", "40", "milimetre"]),
        ("Set the dial to -40 mm", "on the large scale", 58, ["minus", "40", "milimetre"]),
        ("Watch it on Disney plus", "after the news on the large screen", 60, ["after", "the"]),   # no amount after it
    ])
    def test_the_sign_of_an_amount_at_the_edge_stays_with_it(self, clock, first, following, size, held):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add(first, reply="r")
        clock.t = 2.0
        spoken.add(" ".join((following + " " + self.TAIL).split()[:size]) + ".", reply="r")
        words = [entry[0] for entry in spoken.held_at(moment=2.5)]
        assert words[:len(held)] == held

    @staticmethod
    def three(clock, first, middle, last, replies=("r", "r", "r")):
        spoken = SpokenTextReference()
        stt = TestRound14.bare([], 0)
        stt._spoken_text = spoken
        clock.t = 1.0
        spoken.add(first, reply=replies[0])
        early = (spoken.held_at(spoken.entries_between(0.5, 1.5), 1.5), 0.5, 1.5)
        clock.t = 2.0
        spoken.add(middle, reply=replies[1])
        clock.t = 3.0
        spoken.add(" ".join((last + " " + TestRound24.TAIL).split()[:60]) + ".", reply=replies[2])
        late = (spoken.held_at(spoken.entries_between(0.9, 3.5), 3.5), 0.9, 3.5)
        return spoken, stt, early, late

    def test_the_rest_of_a_sentence_still_said_joins_the_view_it_finishes(self, clock):
        spoken, stt, early, late = self.three(clock, "Open box twenty", "six,", "please check the tape")
        assert early[0][-1][0] == "twenty" and late[0][0][0] == "please"
        views = stt._join_continuations([early, late])
        assert len(views) == 1 and [entry[0] for entry in views[0]][:5] == ["open", "box", "twenty", "six", "please"]
        proofs = spoken.echo_match_returns("open box twenty", views)
        assert proofs == {(2, "26")}                                       # the amount as said, not 20
        assert spoken.echo_match_returns("open box 26", views, numbers_as_spoken=proofs, whole=True) is not None
        assert spoken.echo_match_returns("open box 20", views, numbers_as_spoken=proofs, whole=True) is None

    def test_a_new_sentence_after_the_rest_stays_apart(self, clock):
        spoken, stt, early, late = self.three(clock, "Seal hatana", "mana hai.", "Please leave the strip in place")
        views = stt._join_continuations([early, late])
        assert len(views) == 2 and [entry[0] for entry in views[0]][-2:] == ["mana", "hai"]
        assert views[1][0][4] == rt_spoken._HARD                          # the edge between them stays
        assert spoken.echo_match_returns("seal hatana", views, whole=True) is None

    @pytest.mark.parametrize("replies, middle", [
        (("r", "other", "r"), "six,"),                                    # another reply between
        (("r", "r", "other"), "six,"),                                    # the later view of another reply
        ((None, None, None), "six,"),                                     # replies not known
    ])
    def test_only_a_known_reply_finishing_its_own_sentence_joins(self, clock, replies, middle):
        spoken, stt, early, late = self.three(clock, "Open box twenty", middle, "please check the tape", replies)
        assert stt._join_continuations([early, late]) == [early[0], late[0]]      # both as they were

    def test_a_sentence_starting_between_ends_the_earlier_one_there(self, clock):
        spoken, stt, early, late = self.three(clock, "Open box twenty", "six. Then", "please check the tape")
        views = stt._join_continuations([early, late])
        assert len(views) == 2 and views[1] == late[0]
        assert [entry[0] for entry in views[0]][-2:] == ["twenty", "six"]   # finished before "Then", not with it

    def test_what_a_completion_needs_of_each_word_between(self):
        from collections import deque

        inf = float("inf")
        hard = rt_spoken._HARD
        spoken = SpokenTextReference()

        def store(*between, end=("twenty", 1.0, ("value", "20"), 1, 0, False, 1.0, inf), credits=None):
            words = [("open", 1.0, None, 0, hard, False, 1.0, inf), end, *between]
            words.append(("please", 3.0, None, 2 + len(between), 1, False, 3.0, inf))
            spoken._words = deque(words, maxlen=240)
            spoken._credits = deque(credits or ((1.0, "r"), (2.0, "r"), (3.0, "r")), maxlen=64)
            spoken._let_go_at = -inf
            return spoken.completion_between(None, 1, 2 + len(between), 3.5)

        six = ("six", 2.0, None, 2, 0, False, 2.0, inf)
        more = ("more", 2.0, None, 3, 0, False, 2.0, inf)
        assert store(six) == ({2}, True)
        assert store(six, more) == ({2, 3}, True)
        assert store(six[:4] + (hard,) + six[5:]) is None                                # starts a sentence at once
        assert store(six, more[:4] + (hard,) + more[5:]) == ({2}, False)                 # ... later: up to it
        assert store(six, credits=((1.0, "r"), (2.0, "other"), (3.0, "r"))) is None      # of another reply
        assert store(six, credits=((1.0, "other"), (2.0, "r"), (3.0, "r"))) is None      # an end of another reply
        assert store(six[:7] + (3.2,), more) is None                                     # gone, never read again
        assert store(six[:7] + (3.0,), more) == ({3}, True)                              # read again by then
        assert store(more[:3] + (2,) + more[4:]) == ({2}, True)
        assert store() is None                                                           # nothing between
        spoken._words = deque([("open", 1.0, None, 0, hard, False, 1.0, inf), ("twenty", 1.0, None, 1, 0, False, 1.0, inf),
                               ("please", 3.0, None, 3, 1, False, 3.0, inf)], maxlen=240)
        assert spoken.completion_between(None, 1, 3, 3.5) is None                        # a word between not known
        assert store(six, credits=((1.0, None), (2.0, None), (3.0, None))) is None       # replies not known

    def test_an_end_read_again_is_finished_by_its_reading(self):
        from collections import deque

        inf = float("inf")
        hard = rt_spoken._HARD
        spoken = SpokenTextReference()

        def store(boundary=0, born=2.0, ended=2.0, first=0):
            spoken._words = deque([
                ("choose", 1.0, None, 0, hard, False, 1.0, inf),
                ("+40", 1.0, None, 1, boundary, False, 1.0, ended),                     # read again with "mm"
                ("plus", born, None, 2, first, False, born, inf),
                ("40", born, ("digits", "40"), 3, 0, False, born, inf),
                ("milimetre", born, None, 4, 0, False, born, inf),
                ("please", 3.0, None, 5, 1, False, 3.0, inf),
            ], maxlen=240)
            spoken._credits = deque(((1.0, "r"), (2.0, "r"), (2.5, "r"), (3.0, "r"), (3.2, "r")), maxlen=64)
            spoken._let_go_at = -inf
            return spoken.completion_between(None, 1, 5, 3.5)

        assert store() == ({2, 3, 4}, True)
        assert store(born=2.5) is None                                   # not what it was read as
        assert store(ended=3.2) is None                                  # not read again by then
        assert store(ended=3.2, born=3.2) is None                        # ... even with its reading then
        assert store(boundary=hard, first=hard) == ({2, 3, 4}, True)     # its reading keeps its sentence start
        assert store(first=hard) is None                                 # a sentence of its own

    def test_a_credit_tied_with_one_let_go_of_has_no_known_reply(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("open", reply="a")
        spoken.add("close", reply="b")                                    # the same moment
        for n in range(62):
            clock.t = 2.0 + n
            spoken.add("more", reply="c")
        tied = [entry for entry in spoken.entries_between(None) if entry[6] == 1.0]
        assert len(tied) == 2 and all(spoken.reply_of(entry) is None for entry in tied)
        clock.t = 100.0
        spoken.add("now", reply="c")                                      # lets the first credit at 1.0 go
        assert all(spoken.reply_of(entry) is None for entry in tied)      # not "b", whose credit is still kept
        assert spoken.reply_of(spoken.as_of()[-1]) == "c"

    def test_a_start_the_next_word_cannot_take_costs_nothing(self, clock, monkeypatch):
        spoken = SpokenTextReference()
        views = []
        for n, text in enumerate(["Read code.", " ".join(["and", "keep", "it"] * 10) + " twenty six plates."]):
            clock.t = 1.0 + n
            spoken.add(text, reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        monkeypatch.setattr(rt_spoken, "_MATCH_WORK", 20)                  # far fewer than the 31 places there
        assert spoken.echo_match_returns("read code twenty six plates", views) is not None

    def test_a_piece_can_start_on_a_sign_said_another_way(self, clock):
        spoken = SpokenTextReference()
        views = []
        for n, text in enumerate(["Read code.", "Use minus twenty six plates."]):
            clock.t = 1.0 + n
            spoken.add(text, reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        assert spoken.echo_match_returns("read code negative twenty six plates", views, whole=True) is not None

    def test_past_the_cap_a_start_before_the_amount_is_tried(self, clock):
        spoken = SpokenTextReference()
        views = []
        for n, text in enumerate([
            "Read code.",
            " ".join(["Take twenty six crates."] * 16),
            " ".join(["Take twenty six crates."] * 16) + " Now take twenty six plates.",
        ]):
            clock.t = 1.0 + n
            spoken.add(text, reply=f"r{n}")
            views.append(spoken.as_of(spoken.entries_between(clock.t - 0.1), clock.t + 0.5))
        proofs = spoken.echo_match_returns("read code take twenty six", views)
        assert spoken.echo_match_returns("read code take 26 plates", views, numbers_as_spoken=proofs, whole=True) is not None
        assert spoken.echo_match_returns("read code take 28 plates", views, numbers_as_spoken=proofs, whole=True) is None


class TestRound25:
    """Review round 25: a lone sign before an identifier reads the same
    wherever the flush falls."""

    @pytest.mark.parametrize("first, second", [
        ("Press Shift + F2 for details", None),
        ("Press Shift +", "F2 for details"),
        ("Press Shift", "+ F2 for details"),
    ])
    def test_a_lone_sign_before_an_identifier_reads_the_same_whatever_the_flush(self, clock, first, second):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add(first, reply="r")
        if second is not None:
            clock.t = 2.0
            spoken.add(second, reply="r")
        keys = [entry[0] for entry in spoken.as_of()]
        assert keys == [rt_spoken.echo_word(word) for word in "Press Shift plus F2 for details".split()]
        assert spoken.is_echo("shift plus f2 for details") and not spoken.is_echo("shift plus f3 for details")

    def test_the_sign_stays_where_it_was_elsewhere(self):
        words = rt_spoken._raw_words_and_sign
        assert words("Call +91 98")[0] == ["Call", "+91", "98"]                 # an attached prefix: literal
        assert words("Over 60+ here")[0] == ["Over", "60", "plus", "here"]      # a trailing plus, as before
        assert words("Press Shift + Tab")[0] == ["Press", "Shift", "Tab"]       # no digit in it: as before
        assert words("Code - A12 now")[0] == ["Code", "minus", "A12", "now"]


class TestRound26:
    """Review round 26: a two-word reading keeps the sentence start of its
    first word; a sign on a code, a written prefix, operators and signs of
    another width read the same however they are spaced or split; and a
    pending sign never changes how an abbreviation reads."""

    @pytest.mark.parametrize("given, heard, same", [
        ("+ F2", "+F2", True),
        ("+F2", "plus F2", True),
        ("+F2", "-F2", False),
        ("(+A12)", "(-A12)", False),
        ("+A12-7", "-A12-7", False),
        ("− F२", "-F2", True),
        ("+ F₂", "+F2", True),
        ("A+12", "A-12", False),
        ("+91 987", "+ 91 987", True),
        ("+ 91 987", "+92 987", False),
        ("+91 987", "91 987", False),
        ("5 × 4", "5 ÷ 4", False),
        ("5 × 4", "5 4", False),
        ("＋ A12", "+ A12", True),
        ("＋ A12", "－ A12", False),
        ("2 － 4", "2 ＋ 4", False),
        ("−F२", "-F2", True),                    # a minus of another kind, written on
        ("+Tab", "+ Tab", True),                 # no digit: the sign stays off, attached or not
        ("+ 40 mm", "+40 mm", True),             # a unit next: a signed measure, not a prefix
        ("M × L", "M L", True),                  # not between amounts: no operator
    ])
    def test_signs_codes_prefixes_and_operators_keep_their_meaning(self, given, heard, same):
        assert (rt_spoken.echo_words(given) == rt_spoken.echo_words(heard)) is same

    @pytest.mark.parametrize("script", [
        "Press Shift + F2 now", "Press Shift +F2 now", "Choose slot − A७ today", "Connect +91 987 today",
        "Dial + 91 987 today", "Use 5 × 4 now", "Use ＋ A12 now", "Use box no. + F2 now", "Allow 60 + today",
    ])
    def test_every_split_of_a_script_reads_the_same(self, clock, script):
        tokens = script.split()
        expected = rt_spoken.echo_words(script)
        for cut in range(1, len(tokens)):
            spoken = SpokenTextReference()
            clock.t += 1
            spoken.add(" ".join(tokens[:cut]), reply="r")
            clock.t += 1
            spoken.add(" ".join(tokens[cut:]), reply="r")
            assert spoken.words == expected, cut
            assert spoken.echo_match(script, whole=True) is not None, cut

    @pytest.mark.parametrize("label, sign, key", [
        ("Box no.", "+", "F2"), ("Box no.", "-", "A12"), ("Contact no.", "+", "44 20"), ("Box no.", "−", "5"), ("Box no.", "＋", "5"),
    ])
    def test_a_pending_sign_reads_an_abbreviation_as_an_inline_one_does(self, clock, label, sign, key):
        readings = []
        for first, second in ((label, f"{sign} {key} for details"), (f"{label} {sign}", f"{key} for details")):
            spoken = SpokenTextReference()
            clock.t += 1
            spoken.add(first, reply="r")
            clock.t += 1
            spoken.add(second, reply="r")
            readings.append([(entry[0], entry[4], entry[5]) for entry in spoken.as_of()])
        assert readings[0] == readings[1]
        spoken = SpokenTextReference()                                     # ... and as an attached sign does
        clock.t += 1
        spoken.add(label, reply="r")
        clock.t += 1
        spoken.add(f"{sign}{key} for details", reply="r")
        assert [(entry[0], entry[4], entry[5]) for entry in spoken.as_of()][:2] == readings[0][:2]

    def test_a_reading_of_two_words_keeps_the_sentence_start_of_the_first(self):
        from collections import deque

        inf = float("inf")
        hard = rt_spoken._HARD
        spoken = SpokenTextReference()

        def store(first_boundary=hard, first_ended=2.0):
            spoken._words = deque([
                ("+40", 1.0, None, 0, first_boundary, False, 1.0, first_ended),   # "+40 per" read again
                ("per", 1.0, None, 1, 0, False, 1.0, 2.0),
                ("plus", 2.0, None, 2, hard, False, 2.0, inf),                    # ... with its sentence start
                ("40", 2.0, ("digits", "40"), 3, 0, False, 2.0, inf),
                ("percent", 2.0, None, 4, 0, False, 2.0, inf),
                ("please", 3.0, None, 5, 1, False, 3.0, inf),
            ], maxlen=240)
            spoken._credits = deque(((1.0, "r"), (2.0, "r"), (3.0, "r")), maxlen=64)
            spoken._let_go_at = -inf
            return spoken.completion_between(None, 1, 5, 3.5)

        assert store() == ({2, 3, 4}, True)
        assert store(first_boundary=0) is None                   # its start is a sentence of its own
        assert store(first_ended=1.5) is None                    # not read again with it
        spoken._words[0] = ("+40", 0.5, None, 0, hard, False, 0.5, 2.0)    # recorded for another reply
        spoken._credits = deque(((0.5, "other"), (1.0, "r"), (2.0, "r"), (3.0, "r")), maxlen=64)
        assert spoken.completion_between(None, 1, 5, 3.5) is None


class TestRound27:
    """Review round 27: a text that goes on with a sentence is read with the
    end of it that could still read differently (back to its last plain
    word or end of a sentence), so every flush gives the reading of the
    whole; units need an amount right before them, operators and comparisons
    are words next to amounts, signs keep their meaning inside marks and in
    other widths, and an abbreviation names only a number with no sign."""

    SCRIPTS = [
        "Set + 40 per cent on the dial",
        "Box no. + 40 mm on the dial",
        "Contact no. + 44 20 for details",
        "Check no. 26 here",
        "Select + 40, + 20 for the tag",
        "Set 5, × 4 units now",
        "Set 4 mm ÷ 5 mm now",
        "Use 4×5 and <5 today",
        "Select a level ≤ 5 today",
        "Enter “+F2” or (+ A12) now",
        "Set ＋４０ mm today",
        "Dial + 1-800-555-0100 for details",
        "Score + 4-7 today",
        "Use ref. + 5 per cent now",
        "Then mana. +40 mm here",
        "Set 2. Then + 4 now",
        "Read 40, then mm",
        "Set 4 mm × now",
        "Set 4 volt × now",
        "Set forty mm today",
        "Set six. Then go",
        "Set 40 per cent. Then go",
    ]

    @pytest.mark.parametrize("script", SCRIPTS)
    def test_every_flush_reads_as_the_whole(self, clock, script):
        from itertools import product

        def reading(spoken):
            return [(entry[0], entry[2], entry[4], entry[5]) for entry in spoken.as_of()]

        clock.t = 1.0
        whole = SpokenTextReference()
        whole.add(script, reply="r")
        expected = reading(whole)
        tokens = script.split()
        for ends in product([False, True], repeat=len(tokens) - 1):
            spoken = SpokenTextReference()
            start = 0
            for stop, end in enumerate((*ends, True), 1):
                if end:
                    clock.t += 1
                    earlier = [(entry[0], entry[3:7]) for entry in spoken.held_at(moment=clock.t - 0.5)]
                    spoken.add(" ".join(tokens[start:stop]), reply="r")
                    # what audio captured before this text is judged against stays as it was
                    assert [(entry[0], entry[3:7]) for entry in spoken.held_at(moment=clock.t - 0.5)] == earlier
                    start = stop
            assert reading(spoken) == expected, ends
            serials = [entry[3] for entry in spoken.as_of()]
            assert serials == sorted(set(serials)), ends

    @pytest.mark.parametrize("given, same", [
        ("Use 4×5 today", "Use 4 × 5 today"),
        ("Use <5 today", "Use < 5 today"),
        ("Use 5≠4 today", "Use 5 ≠ 4 today"),
        ("Set ＋４０ mm today", "Set +40 mm today"),
        ("Set + 40 ％ today", "Set +40% today"),
        ("Dial + 1-800-555-0100 now", "Dial +1-800-555-0100 now"),
        ("Enter “+F2” now", "Enter + F2 now"),
        ("Enter (+ A12) now", "Enter +A12 now"),
        ("Enter ‘- F2’ now", "Enter - F2 now"),
        ("Select a level ≤ - 5", "Select a level ≤ -5"),
    ])
    def test_the_same_writing_reads_the_same(self, given, same):
        assert rt_spoken.echo_words(given) == rt_spoken.echo_words(same)

    @pytest.mark.parametrize("given, other", [
        ("Use 4×5 today", "Use 4÷5 today"),
        ("Use 5 < 4 today", "Use 5 > 4 today"),
        ("Use a level ≤ 5", "Use a level ≥ 5"),
        ("Use 5 = 4 now", "Use 5 ≠ 4 now"),
        ("Set 4 mm × 5 mm", "Set 4 mm ÷ 5 mm"),
        ("Enter “+F2” now", "Enter “-F2” now"),
        ("Enter (+ A12) now", "Enter (- A12) now"),
        ("Call (+ 44) 123", "Call (- 44) 123"),
        ("Dial + 1-800-555-0100 now", "Dial 1-800-555-0100 now"),
    ])
    def test_a_different_sign_or_operation_reads_differently(self, given, other):
        assert rt_spoken.echo_words(given) != rt_spoken.echo_words(other)

    def test_what_stays_as_it_was(self):
        words = rt_spoken.echo_words
        assert words("Choose M × L now") == words("Choose M L now")                    # letters: no operation
        assert words("Score + 4-7 today") == words("Score plus 4-7 today")             # a range is no dial string
        assert rt_spoken._raw_words("Read 40, mm now")[2] == "mm"                       # a pause: not its unit
        assert rt_spoken._raw_words("Read 40 mm now")[2] == "millimetre"
        assert rt_spoken._raw_words("Set + 40, then mm") == ["Set", "+40,", "then", "mm"]   # not next to it
        assert rt_spoken._raw_words("Apply 60 + today") == ["Apply", "60", "plus", "today"]  # a trailing qualifier
        assert rt_spoken._raw_words("Choose 40, + 20 today") == ["Choose", "40,", "+20", "today"]   # not across a pause
        assert rt_spoken._raw_words("Set + 40, mm here") == ["Set", "+40,", "mm", "here"]        # nor looked for past it
        assert rt_spoken._raw_words("Set 4 mm × now")[3] == "times"                               # a measure is an operand

    def test_a_sign_on_a_code_keeps_the_mark_written_after_it(self):
        entries = rt_spoken._entries
        attached = rt_spoken._raw_words_and_sign("Enter +F2． now")[0]
        spaced = rt_spoken._raw_words_and_sign("Enter + F2． now")[0]
        assert [entry[0] for entry in entries(attached, 1.0, 2)[0]] == ["enter", "plus", "f2", "now"]
        assert entries(attached, 1.0, 2)[0] == entries(spaced, 1.0, 2)[0]

    @pytest.mark.parametrize("item, label", [
        ("26", True), ("nine", True), ("F2", True), ("+44", False), ("+ 44", False), ("(+44)", False),
        ("＋４４", False), ("+2.5", False), ("- 44", False), ("+ F2", False), ("+ 40 mm", False),
    ])
    def test_an_abbreviation_names_a_number_with_no_sign(self, item, label):
        spoken = SpokenTextReference()
        spoken.add(f"Check no. {item} here", reply="r")
        no = spoken.as_of()[1]
        assert no[0] == "no" and no[5] is (not label)      # a label is no negation
        assert (spoken.as_of()[2][4] == 0) is label        # ... and ends no sentence

    def test_only_the_open_end_is_read_again(self, clock):
        spoken = SpokenTextReference()
        clock.t = 1.0
        spoken.add("Please read the first line on the dial", reply="r")
        assert spoken._open == []                                   # it ends in a plain word
        clock.t = 2.0
        spoken.add("and then + 40 per", reply="r")
        assert spoken._open == ["+", "40", "per"]                   # the rest may still read differently
        clock.t = 3.0
        spoken.add("cent today. Box no.", reply="r")
        assert spoken._open == ["no."]                              # an abbreviation, perhaps
        assert spoken._open_before == 0                             # ... after "Box"
        whole = "Please read the first line on the dial and then + 40 per cent today. Box no."
        assert spoken.words == rt_spoken.echo_words(whole)

    def test_a_long_open_end_is_let_go_of(self, clock):
        spoken = SpokenTextReference(window_words=400)
        clock.t = 1.0
        spoken.add(" ".join(["40"] * 70), reply="r")               # no plain word, no full stop
        assert spoken._open == [] and spoken._open_keys == ()
        clock.t = 2.0
        spoken.add("mm here", reply="r")                            # read on its own
        assert spoken.words[-3:] == ["40", rt_spoken.echo_word("mm"), "here"]

    def test_what_was_kept_of_the_open_end_may_be_gone(self, clock):
        spoken = SpokenTextReference(window_words=10)
        clock.t = 1.0
        spoken.add("Set + 40 per", reply="r")
        assert spoken._open_keys == ("+40", "per")
        spoken._words.extend([("x", 1.0, None, 99, 0, False, 1.0, float("inf"))])   # not what was kept
        clock.t = 2.0
        spoken.add("cent now", reply="r")                           # read on its own, nothing changed
        assert spoken.words == ["set", "+40", "per", "x", "cent", "now"]
        assert all(entry[7] == float("inf") for entry in spoken._words)


class TestRound28:
    """Review round 28: one tokenizer step reads an operator, a comparison or
    a sign written onto an amount, a unit, a bracket or another symbol as
    when written apart; marks are judged in their folded form but kept as
    written; the lookahead reads through a sign word or currency mark to a
    spelled number; and the open end never cuts inside a written word, after
    a sign word, or at a letter with no key."""

    @pytest.mark.parametrize("given, same", [
        ("Use (4×5) now", "Use 4 × 5 now"),
        ("Use 4 mm× 5 mm", "Use 4 mm × 5 mm"),
        ("Use ≤- 5 now", "Use ≤ -5 now"),
        ("Use ≤−5 now", "Use ≤ - 5 now"),
        ("Use (≤ 5) now", "Use ≤ 5 now"),
        ("Use ≤５％ now", "Use ≤ 5% now"),
        ("Use ＜＋４０％ now", "Use < +40% now"),
        ("Dial +(91) 000 now", "Dial + (91) 000 now"),
        ("Dial + 01‑000‑002 now", "Dial +01-000-002 now"),
        ("Dial + 01–000–002 now", "Dial +01-000-002 now"),
        ("Try ❝+ F2❞ now", "Try + F2 now"),
    ])
    def test_the_same_expression_reads_the_same(self, given, same):
        assert rt_spoken.echo_words(given) == rt_spoken.echo_words(same)

    @pytest.mark.parametrize("given, other", [
        ("Use (4×5) now", "Use (4÷5) now"),
        ("Use 4 mm× 5 mm", "Use 4 mm÷ 5 mm"),
        ("Use ≤- 5 now", "Use ≤ 5 now"),
        ("Dial +(91) 000 now", "Dial -(91) 000 now"),
        ("Use ≤ twenty-six", "Use ≥ twenty-six"),
        ("Use ≤ minus five", "Use ≥ minus five"),
        ("Use ≤ ₹ 300", "Use ≥ ₹ 300"),
        ("Try ❝+ F2❞ now", "Try ❝- F2❞ now"),
    ])
    def test_a_different_operation_or_sign_reads_differently(self, given, other):
        assert rt_spoken.echo_words(given) != rt_spoken.echo_words(other)

    def test_letters_and_identifiers_stay_as_written(self):
        assert rt_spoken._raw_words("Try M×L a=b https://a.invalid/?id=5 A+12") == [
            "Try", "M×L", "a=b", "https://a.invalid/?id=5", "A+12"]
        assert rt_spoken._raw_words("Use 5％ now")[2] == "percent"        # the mark is no pause
        assert rt_spoken._entries(rt_spoken._raw_words("Use 5％ now"), 1.0, 2)[0][2][3] == 0

    @pytest.mark.parametrize("script", [
        "Mark the plus ≤ minus 91 kg now",
        "Set ÷ negative 5 here",
        "Mark not ॐ remove the cap",
        "Use 5․×4 mm now",
        "Use (4×5) mm now",
    ])
    def test_every_flush_reads_as_the_whole(self, clock, script):
        TestRound27.test_every_flush_reads_as_the_whole(TestRound27(), clock, script)
