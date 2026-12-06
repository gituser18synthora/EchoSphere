"""Media stream handshakes through the production serializer factory."""

import json
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import CancelFrame, EndFrame, InterruptionFrame
from pipecat.serializers.exotel import ExotelFrameSerializer
from pipecat.serializers.plivo import PlivoFrameSerializer
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.serializers.twilio import TwilioFrameSerializer

from shared.errors import ApiError
from voice_runtime.telephony import (
    FillerSafeSerializer,
    FreeSwitchAudioForkSerializer,
    FreeSwitchAudioStreamSerializer,
    VaaniFrameSerializer,
    build_media_serializer,
)


def test_exotel_wraps_the_sdk_serializer():
    serializer = build_media_serializer(
        "exotel", start_message={"start": {"stream_sid": "test-stream"}},
    )
    assert isinstance(serializer, FillerSafeSerializer)
    assert isinstance(serializer.delegate, ExotelFrameSerializer)


def test_vaani_accepts_mono_8khz_stream():
    start = {"streamSid": "test-stream", "mediaFormat": {"sampleRate": 8000, "channels": 1}}
    assert isinstance(build_media_serializer("vaani", start_message={"start": start}), VaaniFrameSerializer)


def test_freeswitch_defaults_to_audio_stream():
    assert isinstance(build_media_serializer("freeswitch"), FreeSwitchAudioStreamSerializer)


def test_freeswitch_audio_fork_selects_fork_serializer():
    serializer = build_media_serializer("freeswitch", transport="audio_fork")
    assert isinstance(serializer, FreeSwitchAudioForkSerializer)


@pytest.mark.parametrize(("provider", "missing_field"), [
    ("twilio", "streamSid"),
    ("plivo", "streamId"),
    ("telnyx", "stream_id"),
    ("exotel", "stream_sid"),
    ("vaani", "streamSid"),
])
def test_stream_start_requires_provider_identifier(provider, missing_field):
    with pytest.raises(ApiError, match=f"missing {missing_field}") as exc:
        build_media_serializer(provider, start_message={"start": {}})
    assert exc.value.status_code == 400


def test_twilio_constructs_media_only_serializer():
    serializer = build_media_serializer(
        "twilio", start_message={"start": {"streamSid": "test-stream", "callSid": "test-call"}},
    )
    assert isinstance(serializer, FillerSafeSerializer)
    assert isinstance(serializer.delegate, TwilioFrameSerializer)
    assert serializer.delegate._params.auto_hang_up is False


def test_plivo_constructs_media_only_serializer():
    serializer = build_media_serializer(
        "plivo", start_message={"start": {"streamId": "test-stream", "callId": "test-call"}},
    )
    assert isinstance(serializer, FillerSafeSerializer)
    assert isinstance(serializer.delegate, PlivoFrameSerializer)
    assert serializer.delegate._params.auto_hang_up is False


def test_telnyx_constructs_media_only_serializer_with_both_encodings():
    start = {
        "stream_id": "test-stream",
        "call_control_id": "test-call",
        "media_format": {"encoding": "PCMA"},
    }
    serializer = build_media_serializer("telnyx", start_message={"start": start})
    assert isinstance(serializer, FillerSafeSerializer)
    assert isinstance(serializer.delegate, TelnyxFrameSerializer)
    params = serializer.delegate._params
    assert params.auto_hang_up is False
    assert params.outbound_encoding == "PCMA"
    assert params.inbound_encoding == "PCMA"


def test_telnyx_defaults_to_pcmu_in_both_directions():
    serializer = build_media_serializer("telnyx", start_message={"start": {"stream_id": "test-stream"}})
    params = serializer.delegate._params
    assert params.outbound_encoding == "PCMU"
    assert params.inbound_encoding == "PCMU"


@pytest.mark.parametrize(("provider", "start", "expected_clear"), [
    ("twilio", {"streamSid": "s", "callSid": "c"}, {"event": "clear", "streamSid": "s"}),
    ("plivo", {"streamId": "s", "callId": "c"}, {"event": "clearAudio", "streamId": "s"}),
    ("telnyx", {"stream_id": "s", "call_control_id": "c"}, {"event": "clear"}),
])
async def test_media_only_serializer_clears_playback_without_hanging_up(
    monkeypatch, provider, start, expected_clear,
):
    serializer = build_media_serializer(provider, start_message={"start": start})
    hang_up = AsyncMock()
    monkeypatch.setattr(serializer.delegate, "_hang_up_call", hang_up)

    assert json.loads(await serializer.serialize(InterruptionFrame())) == expected_clear
    for frame in (EndFrame(), CancelFrame(), EndFrame()):
        assert await serializer.serialize(frame) is None
    hang_up.assert_not_called()
