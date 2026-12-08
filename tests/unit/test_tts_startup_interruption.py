"""Queue a reply and a pickup interruption while the first TTS socket is connecting."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from pipecat.frames.frames import (
    DataFrame, EndFrame, InterruptionFrame, LLMFullResponseEndFrame, LLMFullResponseStartFrame,
    StartFrame, TextFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams

from shared.bot_config import ResolvedBotConfig
from shared.providers.tts.streaming import TTSStreamEvent
from tests.unit.test_filler_interruption_pipeline import InterruptSocket, PipelineWorker, _run_worker, until
from tests.unit.test_filler_websocket_cleanup import ObservedOutput
from tests.unit.test_latency_ack_pipeline import Recorder
from tests.unit.test_tts_router_flush_finals import FakeProvider, FakeRecorder
from tests.unit.test_turn_endpointing import transcript
from voice_runtime import tts_router
from voice_runtime.brain import ConversationBrain
from voice_runtime.closing import ClosingPlaybackObserver
from voice_runtime.telephony import FreeSwitchAudioForkSerializer


GREETING = "Welcome to the support line."
NEXT_REPLY = "Here is the next reply."
TTS_CONFIG = {"provider": "sarvam", "model": "bulbul:v3", "voice": "shubh",
              "api_key_reference": "env:L4_FAKE_TTS_KEY"}


class GatedProvider(FakeProvider):
    def __init__(self):
        super().__init__()
        self.release = asyncio.Event()
        self.connected = False

    async def connect(self):
        await super().connect()
        await self.release.wait()
        self.connected = True

    async def finish(self, generation_id):
        await super().finish(generation_id)
        await self._emit(TTSStreamEvent(kind="audio", generation_id=generation_id,
                                        audio=(12000).to_bytes(2, "little") * 3840))
        await self._emit(TTSStreamEvent(kind="final", generation_id=generation_id))

    @property
    def texts(self):
        return [call[2] for call in self.calls if call[0] == "text"]


@pytest.fixture
def startup(monkeypatch):
    monkeypatch.setenv("L4_FAKE_TTS_KEY", "test-only")
    provider, recorder = GatedProvider(), FakeRecorder()
    router = tts_router.StreamingTTSRouter(
        tts_config=TTS_CONFIG, language="en-IN", sample_rate=16000, recorder=recorder,
        provider_factory=lambda settings: provider,
    )
    return router, provider, recorder


@asynccontextmanager
async def running(processors, router, provider):
    started_at = None

    @router.event_handler("on_before_process_frame")
    async def router_starting(_, frame):
        nonlocal started_at
        if isinstance(frame, StartFrame):
            started_at = asyncio.get_running_loop().time()

    worker = PipelineWorker(Pipeline(processors), enable_rtvi=False, idle_timeout_secs=None,
                            params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000))
    runner = asyncio.create_task(_run_worker(worker))
    try:
        await until(lambda: started_at is not None and ("connect",) in provider.calls)
        yield started_at
    finally:
        provider.release.set()
        await worker.queue_frame(EndFrame())
        await asyncio.wait_for(runner, 5)


async def queue_reply(router, text):
    # The worker's external push queue waits for StartFrame at the sink. On a
    # call the greeting comes from inside the pipeline, directly to this queue.
    for frame in (LLMFullResponseStartFrame(), TextFrame(text), LLMFullResponseEndFrame()):
        await router.queue_frame(frame)


async def processed(processor, frame):
    done = asyncio.Event()

    async def mark_done(*_):
        done.set()

    await processor.queue_frame(frame, callback=mark_done)
    await until(done.is_set)


def startup_event(recorder):
    event, = [e for e in recorder.events if e["kind"] == "tts_startup_connect"]
    return event


async def test_interruption_discards_the_greeting_and_preserves_the_connect(startup):
    router, provider, recorder = startup
    async with running([router], router, provider):
        await queue_reply(router, GREETING)
        await asyncio.sleep(.10)  # The greeting is queued, the socket is still gated.
        await processed(router, InterruptionFrame())
        assert not provider.connected
        assert not any(e["kind"] == "tts_startup_connect" for e in recorder.events)
        provider.release.set()
        # A downstream data-frame fence follows all earlier greeting frames.
        await processed(router, DataFrame())
        assert provider.connected and provider.texts == []
        await queue_reply(router, NEXT_REPLY)
        await processed(router, DataFrame())
        assert provider.texts == [NEXT_REPLY]
        assert provider.calls.count(("connect",)) == 1
        event = startup_event(recorder)
        assert event["timed_out"] is False
        assert event["held_ms"] >= 75  # Includes the first, interrupted wait.


async def test_first_reply_waits_for_the_open_socket(startup):
    router, provider, recorder = startup
    async with running([router], router, provider):
        await queue_reply(router, GREETING)
        await asyncio.sleep(.15)
        assert not provider.connected and provider.texts == []
        provider.release.set()
        await processed(router, DataFrame())
        assert provider.connected and provider.texts == [GREETING]
        event = startup_event(recorder)
        assert event["timed_out"] is False and event["held_ms"] >= 110


async def test_hung_handshake_releases_first_reply_at_original_deadline(startup, monkeypatch):
    router, provider, recorder = startup
    monkeypatch.setattr(tts_router, "_STARTUP_CONNECT_WAIT_S", .30)
    async with running([router], router, provider) as started:
        await asyncio.sleep(.12)  # Part of the start budget elapsed before the first reply.
        await queue_reply(router, GREETING)
        await processed(router, DataFrame())
        assert asyncio.get_running_loop().time() - started >= .28
        assert provider.texts == [GREETING] and not provider.connected
        event = startup_event(recorder)
        assert event["timed_out"] is True and 0 <= event["held_ms"] < 255
        provider.release.set()
        await until(lambda: provider.connected)
        assert provider.calls.count(("connect",)) == 1


async def test_pickup_during_connect_plays_only_the_recovered_greeting(startup):
    router, provider, _ = startup
    recorder = Recorder()
    config = ResolvedBotConfig(
        tenant_id="test", bot_id="test", bot_name="Test", version="v1", published=True,
        language="en-IN", languages=["en-IN"], stt={"provider": "sarvam"}, tts=TTS_CONFIG,
        greeting=GREETING,
    )
    brain = ConversationBrain(config=config, llm=None, recorder=recorder, finalize_grace=.01,
                              complete_endpoint=.01, short_reply_endpoint=.01)
    client = InterruptSocket(browser=False)
    output = ObservedOutput(client, client, FastAPIWebsocketParams(
        audio_out_enabled=True, audio_out_sample_rate=8000, audio_out_10ms_chunks=4,
        audio_out_end_silence_secs=0, serializer=FreeSwitchAudioForkSerializer(),
    ))
    async with running([brain, router, output, ClosingPlaybackObserver()], router, provider):
        await brain.speak_greeting()
        await asyncio.sleep(.05)
        assert not provider.connected and provider.texts == []
        await processed(brain, UserStartedSpeakingFrame())
        await processed(brain, InterruptionFrame())
        assert recorder.event_kinds().count("opening_greeting_interrupted") == 1
        provider.release.set()
        await until(lambda: bool(client.interrupts))
        await processed(brain, transcript("hello"))
        await brain.queue_frame(UserStoppedSpeakingFrame())
        await until(lambda: "opening_greeting_heard" in recorder.event_kinds())
        assert provider.texts == [GREETING]
        assert provider.calls.count(("connect",)) == 1
        recovered, = [e for kind, e in recorder.events if kind == "opening_greeting_recovered"]
        heard, = [e for kind, e in recorder.events if kind == "opening_greeting_heard"]
        assert recovered["played_s"] == 0.0
        assert recovered["marker"] != heard["marker"] == brain._opening_greeting["marker"]
        assert client.packets
