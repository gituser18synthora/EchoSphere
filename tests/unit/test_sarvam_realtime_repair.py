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
from voice_runtime.spoken_text import SpokenTextReference
from voice_runtime.stt_events import final_event_key
from voice_runtime.stt_recovery import STTFinalMissingFrame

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

    def __init__(self, monkeypatch, *, endpointing="manual", spoken=None):
        self.recorder = Recorder()
        self.stt = rt.RealtimeSarvamSTTService(
            api_key="k", endpointing=endpointing, sample_rate=RATE,
            settings=rt.RealtimeSarvamSTTService.Settings(model="saaras:v4", language=Language.HI_IN),
            recorder=self.recorder, spoken_text=spoken,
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
            if isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame, STTFinalMissingFrame)):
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
            await call.vad(True)                                    # a repeated start
            for n in range(10):
                await call.feed(tone(n))
            await call.vad(False)
            await call.vad(False)                                   # a repeated stop
            assert [j["event"] for j in call.jsons] == ["speech_start", "speech_end", "speech_start"]
            assert call.utterances == [(0, 10 * FRAME)]             # every byte before the boundary
            assert [s.owed for s in call.stt._spans] == [True]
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
            assert call.finals == [] and call.drops() == ["no_vad_speech"]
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
            await speak(call)
            good = call.message("ठीक है")

            async def reconnect_before_second(i):
                if i == 1:
                    call.stt._epoch += 1
                    call.stt._begin_connection()

            call.stt._websocket = _Socket([{"event": "pong"}, good], reconnect_before_second)
            await call.stt._receive_messages()
            call.stt._websocket = None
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
            await asyncio.sleep(0.05)
            assert call.missing == []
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
            assert max(len(chunk) for chunk in call.audio) <= rt._MAX_AUDIO_MESSAGE_BYTES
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
            assert call.finals == ["धीमी आवाज़"] and call.drops() == ["no_vad_speech", "no_vad_speech"]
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
