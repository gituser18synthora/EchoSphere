"""Sarvam native endpointing is admitted when asked for, under the pipeline's own turn owner."""

from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import Mock

import pytest
from pipecat.frames.frames import TranscriptionFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies

from shared.bot_config import ResolvedBotConfig
from shared.config import get_settings
from voice_runtime.pipeline import build_stt_service, build_voice_pipeline
from voice_runtime.recording import SessionRecorder
from voice_runtime.sarvam_realtime_stt import RealtimeSarvamSTTService


@pytest.fixture
def native_vad_config(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "sarvam_realtime_stt", True)
    monkeypatch.setattr(settings, "sarvam_realtime_endpointing", "vad")
    monkeypatch.setenv("TEST_SARVAM_API_KEY", "test-key")
    return ResolvedBotConfig(
        tenant_id="test", bot_id="test", bot_name="Test", version="1", published=True,
        language="hi-IN", languages=["hi-IN"],
        stt={"provider": "sarvam", "model": "saaras:v4", "api_key_reference": "env:TEST_SARVAM_API_KEY"},
        tts={"provider": "mock"}, llm={"provider": "mock"},
    )


async def test_native_vad_final_nobody_heard_is_dropped(native_vad_config):
    """No local voice activity and no speech reported by the server: the text
    has no witness."""
    service = build_stt_service(native_vad_config)
    try:
        assert isinstance(service, RealtimeSarvamSTTService)
        assert service.endpointing == "vad"
        final = TranscriptionFrame(text="rukiye", user_id="caller", timestamp="t", finalized=True)
        assert service._transcript_drop_reason(final) == "no_vad_speech"
    finally:
        await service.cleanup()


async def test_native_vad_request_builds_native_service_under_the_local_owner(native_vad_config):
    recorder = SessionRecorder("test-admission", native_vad_config)
    transport = Mock()
    transport.input.return_value = FrameProcessor()
    transport.output.return_value = FrameProcessor()
    worker, _ = build_voice_pipeline(config=native_vad_config, transport=transport, recorder=recorder)
    try:
        [voice_pipeline] = [p for p in worker.pipeline.processors if isinstance(p, Pipeline)]
        processors = voice_pipeline.processors
        [service] = [p for p in processors if isinstance(p, RealtimeSarvamSTTService)]
        [turn_processor] = [p for p in processors if isinstance(p, UserTurnProcessor)]
        assert service.endpointing == "vad"
        # The local VAD and the pipeline's own strategies stay: Sarvam's VAD
        # segments the audio for recognition and decides no turn.
        assert any(isinstance(p, VADProcessor) for p in processors)
        strategies = turn_processor._user_turn_controller.user_turn_strategies
        assert not isinstance(strategies, ExternalUserTurnStrategies)
        assert service.service_metadata_frame().user_turn_strategies is None
        assert not [e for e in recorder.events if e["kind"] == "stt_realtime_endpointing_fallback"]
        assert recorder.turn_admission.turn_mode == "sarvam_realtime_native_vad"
    finally:
        await worker.pipeline.cleanup()


@asynccontextmanager
async def _admitted_call(config):
    recorder = SessionRecorder("test-endpointing", config)
    transport = Mock()
    transport.input.return_value = FrameProcessor()
    transport.output.return_value = FrameProcessor()
    worker, _ = build_voice_pipeline(config=config, transport=transport, recorder=recorder)
    try:
        [pipeline] = [p for p in worker.pipeline.processors if isinstance(p, Pipeline)]
        yield pipeline.processors, recorder
    finally:
        await worker.pipeline.cleanup()


@pytest.mark.parametrize(("requested", "effective", "mode"), [
    ("manual", "manual", "local_sarvam_realtime_manual"),
    ("", "manual", "local_sarvam_realtime_manual"),
    ("server", "manual", "local_sarvam_realtime_manual"),        # unknown spelling: the default
    (" VAD ", "vad", "sarvam_realtime_native_vad"),
])
async def test_sarvam_admission_gives_the_mode_asked_for(
    monkeypatch, native_vad_config, requested, effective, mode,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "sarvam_realtime_endpointing", requested)
    async with _admitted_call(native_vad_config) as (processors, recorder):
        [service] = [p for p in processors if isinstance(p, RealtimeSarvamSTTService)]
        [turn_processor] = [p for p in processors if isinstance(p, UserTurnProcessor)]
        assert service.endpointing == effective
        assert recorder.turn_admission.turn_mode == mode
        assert any(isinstance(p, VADProcessor) for p in processors)
        assert not isinstance(
            turn_processor._user_turn_controller.user_turn_strategies, ExternalUserTurnStrategies
        )
        assert not [e for e in recorder.events if e["kind"] == "stt_realtime_endpointing_fallback"]
        assert settings.sarvam_realtime_endpointing == requested


async def test_deepgram_keeps_external_turn_strategies(monkeypatch, native_vad_config):
    monkeypatch.setenv("TEST_DEEPGRAM_API_KEY", "test-key")
    config = replace(native_vad_config, stt={
        "provider": "deepgram", "model": "flux-general-multi",
        "api_key_reference": "env:TEST_DEEPGRAM_API_KEY",
    })
    async with _admitted_call(config) as (processors, recorder):
        [turn_processor] = [p for p in processors if isinstance(p, UserTurnProcessor)]
        assert isinstance(turn_processor._user_turn_controller.user_turn_strategies, ExternalUserTurnStrategies)
        assert not any(isinstance(p, VADProcessor) for p in processors)
        assert not any(event["kind"] == "stt_realtime_endpointing_fallback" for event in recorder.events)
