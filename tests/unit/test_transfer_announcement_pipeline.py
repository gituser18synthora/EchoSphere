"""The transfer and its announcement through real TTS, the real output
transport with its paced audio queue, and the real serializers.

Only the speech provider and the remote socket are faked. What is checked is
the order on the wire: the transfer message is written after the last audio
of the announcement, and a caller who talks over the announcement gets no
transfer message at all until their words have been read.
"""

import asyncio
import json
import time
from collections import defaultdict
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import EndFrame, InterruptionFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams

from shared.bot_config import ResolvedBotConfig
from shared.orchestration.decision_schema import ConversationDecision
from shared.orchestration.router import RouteDecision, RouteKind
from tests.unit.test_brain_workflow_routing import _LLMStub, _WorkflowStub
from tests.unit.test_filler_interruption_pipeline import InterruptSocket, until
from tests.unit.test_filler_websocket_cleanup import ObservedOutput
from tests.unit.test_latency_ack_pipeline import Provider, Recorder, Router, _run_worker
from tests.unit.test_turn_endpointing import transcript
from voice_runtime import transfer_lifecycle
from voice_runtime.brain import ConversationBrain
from voice_runtime.closing import ClosingPlaybackObserver
from voice_runtime.serializer import RawPCMSerializer
from voice_runtime.services import EchoTTSService
from voice_runtime.telephony import FreeSwitchAudioForkSerializer, VaaniFrameSerializer

ANNOUNCEMENT = "Aapko desk se jod rahi hoon, kripya line par bane rahiye."


def _transfers(client):
    """(time written, message) of every transfer message the far end received."""
    found = []
    for at, payload, _ in client.wire:
        if isinstance(payload, str) and "transfer" in payload:
            message = json.loads(payload)
            if "transfer" in (message.get("type"), message.get("event")):
                found.append((at, message))
    return found


@pytest.mark.parametrize("kind", ["fork", "vaani", "browser"])
@pytest.mark.parametrize("tts_kind", ["streaming", "segmented"])
@pytest.mark.parametrize("phase", [None, "playback", "playback_then_refusal"])
async def test_transfer_follows_its_announcement_on_the_wire(kind, tts_kind, phase, monkeypatch):
    monkeypatch.setattr(transfer_lifecycle, "_QUIET_AFTER_CUT_S", 0.3)
    client = InterruptSocket(browser=kind == "browser")
    serializer = {
        "browser": RawPCMSerializer,
        "fork": FreeSwitchAudioForkSerializer,
        "vaani": lambda: VaaniFrameSerializer(stream_sid="transfer-test"),
    }[kind]()

    class Output(ObservedOutput):
        last_audio_at = 0.0

        async def write_audio_frame(self, frame):
            sent = await super().write_audio_frame(frame)
            if sent:
                self.last_audio_at = time.monotonic()
            return sent

    output = Output(client, client, FastAPIWebsocketParams(
        audio_out_enabled=True, audio_out_sample_rate=8000,
        audio_out_10ms_chunks=4, audio_out_end_silence_secs=0, serializer=serializer,
    ))
    config = ResolvedBotConfig(
        tenant_id="test", bot_id="test", bot_name="Test", version="v1", published=True,
        language="hi-IN", languages=["hi-IN"], stt={"provider": "sarvam"},
        system_prompt="Answer briefly.", tts={"provider": "sarvam", "voice": "anushka"},
    )
    workflow = _WorkflowStub({
        "reply": ANNOUNCEMENT, "done": True, "status": "handoff", "source": "definition",
        "workflowId": "wf_1", "trace": ["h"], "slots": {}, "handoffQueue": "desk",
        "offScript": False, "nodePrompt": None, "signal": None,
    })
    recorder = Recorder()
    recorder.usage = defaultdict(int)
    brain = ConversationBrain(
        config=config, llm=_LLMStub(reply="Theek hai."), recorder=recorder, workflow_engine=workflow,
        finalize_grace=0.01, complete_endpoint=0.01, short_reply_endpoint=0.01,
    )
    brain._take_decision = AsyncMock(return_value=ConversationDecision(
        next_action="answer", signal="question", confidence=1,
    ))
    if tts_kind == "streaming":
        provider = Provider({"tts": 0.12})
        tts = Router(
            tts_config=config.tts, language=config.language, sample_rate=16000,
            provider_factory=lambda settings: provider, recorder=recorder,
        )
    else:
        class SegmentedProvider:
            name = "mock"
            output_sample_rate = 16000

            def __init__(self):
                self.requested = []

            async def stream_synthesize(self, text, **kwargs):
                self.requested.append(time.monotonic())
                await asyncio.sleep(0.12)
                yield (12000).to_bytes(2, "little") * 4000

        provider = SegmentedProvider()
        tts = EchoTTSService(provider, language=config.language, sample_rate=16000, recorder=recorder)
    worker = PipelineWorker(
        Pipeline([brain, tts, output, ClosingPlaybackObserver()]),
        params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000),
        enable_rtvi=False, idle_timeout_secs=None,
    )

    async def feed():
        await until(lambda: bool(output._media_senders))
        await brain._handle_workflow(
            RouteDecision(kind=RouteKind.WORKFLOW, action="wf_desk"), "yes", 0,
        )
        assert brain._transfer_requested and not _transfers(client)
        if phase is None:
            await until(lambda: bool(_transfers(client)), timeout=5)
            sent_at, _message = _transfers(client)[0]
            # Audio reached the far end first, and none of it after the transfer.
            assert client.packets and output.last_audio_at <= sent_at
            assert brain._transfer is None and len(_transfers(client)) == 1
        else:
            await until(lambda: bool(client.packets))
            await worker.queue_frame(UserStartedSpeakingFrame())
            await worker.queue_frame(InterruptionFrame())
            await until(lambda: bool(client.interrupts))
            # The caller's speech cut the announcement: no transfer follows it.
            await asyncio.sleep(0.15)
            assert not _transfers(client) and brain._transfer is not None and brain._transfer.held
            if phase == "playback":
                # No words came of the speech: the announcement is spoken
                # again in full, and only then does the transfer leave.
                await worker.queue_frame(UserStoppedSpeakingFrame())
                cut_at = time.monotonic()
                await until(lambda: bool(_transfers(client)), timeout=6)
                assert "transfer_announcement_repeated" in recorder.event_kinds()
                assert output.last_audio_at > cut_at and output.last_audio_at <= _transfers(client)[0][0]
                assert len(_transfers(client)) == 1
            else:
                await worker.queue_frame(transcript("नहीं नहीं"))
                await worker.queue_frame(UserStoppedSpeakingFrame())
                await until(lambda: "transfer_withdrawn" in recorder.event_kinds(), timeout=4)
                await asyncio.sleep(0.6)
                assert not _transfers(client)
                assert brain._transfer is None and not brain._transfer_requested
        await worker.queue_frame(EndFrame())

    runner = asyncio.create_task(_run_worker(worker))
    feeder = asyncio.create_task(feed())
    try:
        await asyncio.wait_for(asyncio.gather(feeder, runner), timeout=15)
    finally:
        for task in (feeder, runner):
            if not task.done():
                task.cancel()
        await asyncio.gather(feeder, runner, return_exceptions=True)
    assert len(_transfers(client)) == (1 if phase in (None, "playback") else 0)
