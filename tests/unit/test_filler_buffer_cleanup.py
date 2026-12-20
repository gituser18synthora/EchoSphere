"""Owner-selective cleanup at the real Pipecat transport buffering boundary.

Sender tests freeze playback so queued PCM can be inspected sample for sample.
They deliberately retain unrelated audio and owners with equal turn numbers.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import EndFrame, InterruptionFrame, OutputAudioRawFrame, TTSAudioRawFrame
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams
from pipecat.utils.frame_queue import FrameQueue

from voice_runtime.filler_transport import FillerOutputTransportMixin
from voice_runtime.frames import FillerAudioOwner, FillerAudioRawFrame


class BufferedOutput(FillerOutputTransportMixin, BaseOutputTransport):
    pass


def pcm(value, ms=20, rate=16000):
    return value.to_bytes(2, "little", signed=True) * (rate * ms // 1000)


def owned(owner, *, value=7000, ms=20, rate=16000):
    return FillerAudioRawFrame(
        audio=pcm(value, ms, rate), sample_rate=rate, num_channels=1,
        owner=owner,
    )


def response(*, value=12000, ms=40):
    return TTSAudioRawFrame(audio=pcm(value, ms), sample_rate=16000, num_channels=1)


def make_sender(chunk_ms):
    params = TransportParams(
        audio_out_enabled=True, audio_out_sample_rate=16000,
        audio_out_10ms_chunks=chunk_ms // 10, audio_out_end_silence_secs=0,
    )
    transport = BufferedOutput(params)
    sender = transport.MediaSender(
        transport, destination=None, sample_rate=16000,
        audio_chunk_size=len(pcm(0, chunk_ms)), params=params,
    )
    sender._audio_queue = FrameQueue()
    transport._media_senders[None] = sender
    return transport, sender


def queued(sender):
    result = []
    while not sender._audio_queue.empty():
        result.append(sender._audio_queue.get_nowait())
        sender._audio_queue.task_done()
    return result


@pytest.mark.parametrize("chunk_ms", [20, 40])
async def test_clear_discards_owned_queued_pcm_and_preserves_reply_and_other_owner(chunk_ms):
    _, sender = make_sender(chunk_ms)
    cancelled = FillerAudioOwner(turn_id=1)
    current = FillerAudioOwner(turn_id=1)
    await sender.handle_audio_frame(owned(cancelled, ms=80))
    await sender.handle_audio_frame(response(ms=80))
    unrelated = OutputAudioRawFrame(audio=pcm(3000, 80), sample_rate=16000, num_channels=1)
    await sender.handle_audio_frame(unrelated)
    await sender.handle_audio_frame(owned(current, value=5000, ms=80))
    cancelled.cancel()
    await sender.clear_filler(cancelled)
    frames = queued(sender)
    assert b"".join(frame.audio for frame in frames) == pcm(12000, 80) + pcm(3000, 80) + pcm(5000, 80)
    assert all(not isinstance(frame, FillerAudioRawFrame) or frame.owner is current for frame in frames)
    assert not current.cancelled


async def test_partial_filler_cannot_be_prepended_to_first_real_tts_chunk():
    _, sender = make_sender(40)
    owner = FillerAudioOwner(turn_id=3)
    await sender.handle_audio_frame(owned(owner, ms=20))
    owner.cancel()
    await sender.clear_filler(owner)
    await sender.handle_audio_frame(response(ms=40))
    frames = queued(sender)
    assert len(frames) == 1
    assert isinstance(frames[0], TTSAudioRawFrame)
    assert frames[0].audio == pcm(12000, 40)


async def test_partial_unrelated_audio_survives_owner_cleanup():
    _, sender = make_sender(40)
    owner = FillerAudioOwner(turn_id=3)
    await sender.handle_audio_frame(OutputAudioRawFrame(
        audio=pcm(3000, 20), sample_rate=16000, num_channels=1,
    ))
    await sender.handle_audio_frame(owned(owner, ms=20))
    owner.cancel()
    await sender.clear_filler(owner)
    await sender.handle_audio_frame(response(ms=20))
    assert b"".join(frame.audio for frame in queued(sender)) == pcm(3000, 20) + pcm(12000, 20)


@pytest.mark.parametrize("chunk_ms", [20, 40])
async def test_retired_frame_arriving_after_clear_is_rejected(chunk_ms):
    _, sender = make_sender(chunk_ms)
    owner = FillerAudioOwner(turn_id=4)
    owner.cancel()
    await sender.clear_filler(owner)
    await sender.handle_audio_frame(owned(owner, ms=80))
    await sender.handle_audio_frame(response(ms=80))
    assert b"".join(frame.audio for frame in queued(sender)) == pcm(12000, 80)


@pytest.mark.parametrize("chunk_ms", [20, 40])
async def test_six_turns_cleanup_never_leaks_previous_owner(chunk_ms):
    _, sender = make_sender(chunk_ms)
    previous = None
    for turn in range(1, 7):
        owner = FillerAudioOwner(turn_id=turn)
        if previous:
            await sender.handle_audio_frame(owned(previous, ms=80))
        await sender.handle_audio_frame(owned(owner, ms=60))
        owner.cancel()
        await sender.clear_filler(owner)
        await sender.handle_audio_frame(response(value=12000 + turn, ms=80))
        frames = queued(sender)
        assert b"".join(frame.audio for frame in frames) == pcm(12000 + turn, 80)
        assert all(isinstance(frame, TTSAudioRawFrame) for frame in frames)
        previous = owner


async def test_cancelling_one_call_does_not_touch_same_turn_in_other_call():
    _, call_a = make_sender(40)
    _, call_b = make_sender(40)
    owner_a = FillerAudioOwner(turn_id=1)
    owner_b = FillerAudioOwner(turn_id=1)
    await call_a.handle_audio_frame(owned(owner_a, ms=80))
    await call_b.handle_audio_frame(owned(owner_b, value=5000, ms=80))
    owner_a.cancel()
    await call_a.clear_filler(owner_a)
    assert queued(call_a) == []
    frames = queued(call_b)
    assert b"".join(frame.audio for frame in frames) == pcm(5000, 80)
    assert all(frame.owner is owner_b for frame in frames)
    assert not owner_b.cancelled


async def test_resampling_preserves_filler_identity_and_cannot_taint_reply():
    _, sender = make_sender(40)
    owner = FillerAudioOwner(turn_id=8)
    await sender.handle_audio_frame(owned(owner, ms=60, rate=48000))
    owner.cancel()
    await sender.clear_filler(owner)
    await sender.handle_audio_frame(response(ms=80))
    frames = queued(sender)
    assert b"".join(frame.audio for frame in frames) == pcm(12000, 80)
    assert all(isinstance(frame, TTSAudioRawFrame) for frame in frames)


async def test_cleanup_still_occurs_after_producer_has_finished():
    from voice_runtime.frames import FillerClearFrame
    from tests.unit.test_latency_filler import make_filler, _ShortLibrary, wait, DOWN
    filler = make_filler(delay_ms=10, library=_ShortLibrary(clip_ms=40))
    await filler.arm(turn_id=7, gender="male")
    await wait(0.08)
    assert filler._task is None and not filler.armed
    sent = [frame for frame, _ in filler.pushed if isinstance(frame, FillerAudioRawFrame)]
    assert sent and not sent[0].owner.cancelled
    reply = response()
    await filler.process_frame(reply, DOWN)
    clears = [frame for frame, _ in filler.pushed if isinstance(frame, FillerClearFrame)]
    assert len(clears) == 1 and clears[0].owner is sent[0].owner
    assert sent[0].owner.cancelled and filler.pushed[-1][0] is reply


@pytest.mark.parametrize("uninterruptible", [False, True])
async def test_interruption_clears_partial_pcm_before_bot_speaking(monkeypatch, uninterruptible):
    _, sender = make_sender(40)
    # Freeze task creation, not buffering or the actual interruption handler.
    for name in ("_cancel_clock_task", "_cancel_video_task", "_cancel_audio_task"):
        monkeypatch.setattr(sender, name, AsyncMock())
    for name in ("_create_clock_task", "_create_video_task", "_create_audio_task"):
        monkeypatch.setattr(sender, name, lambda: None)
    await sender.handle_audio_frame(response(value=3000, ms=10))
    end = EndFrame()
    if uninterruptible:
        sender._audio_queue.put_nowait(end)
    # pipecat >= 1.8: partial PCM waits in ``_audio_runs`` (was ``_audio_buffer``).
    assert not sender._bot_speaking and sender._buffered_audio_bytes > 0
    await sender.handle_interruptions(InterruptionFrame())
    assert sender._buffered_audio_bytes == 0
    await sender.handle_audio_frame(response(ms=40))
    frames = queued(sender)
    if uninterruptible:
        assert frames.pop(0) is end
    assert b"".join(frame.audio for frame in frames) == pcm(12000, 40)


async def test_a_text_is_on_the_line_only_when_the_output_reaches_its_audio():
    """The router's reference entry rides on the sound of a text; the sender
    queues a mark in front of that audio, arms it when the audio ahead of it
    is written and runs it once the next chunk has left the serializer."""
    from voice_runtime.frames import EchoPlayedFrame

    transport, sender = make_sender(20)
    played = []
    earlier = response(value=3000, ms=40)
    text = response(value=12000, ms=40)
    text.echo_played = lambda: played.append("text")
    await sender.handle_audio_frame(earlier)
    await sender.handle_audio_frame(text)
    frames = queued(sender)
    marks = [n for n, frame in enumerate(frames) if isinstance(frame, EchoPlayedFrame)]
    assert marks == [2] and played == []                  # behind the earlier audio
    await sender._handle_frame(frames[2])
    assert played == [] and transport._echo_armed         # armed, nothing written yet
    held = [len(frames[3].audio)]
    transport._packet_backlog = lambda: held[0]           # a packetizing serializer holds it
    transport._echo_wrote(len(frames[3].audio))
    assert played == []
    held[0] = 0                                           # the packet left
    transport._echo_due()
    assert played == ["text"]


async def test_a_written_but_held_text_is_lost_with_a_clear():
    transport, sender = make_sender(20)
    played = []
    transport._echo_armed.append((lambda: played.append("text"), True))
    transport._packet_backlog = lambda: 640
    transport._echo_wrote(640)
    left_before = transport._echo_handed - 640
    transport._echo_lost(left_before)                     # the serializer dropped what it held
    transport._packet_backlog = lambda: 0
    transport._echo_due()
    assert played == []


async def test_an_interruption_drops_armed_marks_but_keeps_protected_ones():
    transport, sender = make_sender(20)
    transport._echo_armed[:] = [("cut", True), ("kept", False)]

    async def no_task():
        pass

    sender._cancel_audio_task = sender._cancel_video_task = sender._cancel_clock_task = no_task
    sender._bot_stopped_speaking = no_task
    sender._create_audio_task = sender._create_video_task = sender._create_clock_task = lambda: None
    sender._clock_queue, sender._clock_frame = FrameQueue(), None
    sender._audio_task = object()
    await sender.handle_interruptions(InterruptionFrame())
    assert transport._echo_armed == [("kept", False)]


async def test_only_reply_audio_written_counts():
    from unittest.mock import AsyncMock

    transport, sender = make_sender(20)
    transport.write_audio_frame = AsyncMock(return_value=True)
    owner = FillerAudioOwner(turn_id=1)
    await sender._internal_write_audio_frame(owned(owner, ms=20))
    assert transport._echo_handed == 0
    await sender._internal_write_audio_frame(response(ms=20))
    assert transport._echo_handed == len(pcm(0, 20))
    transport.write_audio_frame = AsyncMock(return_value=False)
    await sender._internal_write_audio_frame(response(ms=20))   # not taken: nothing handed
    assert transport._echo_handed == len(pcm(0, 20))


async def test_a_cleared_queue_never_plays_the_text():
    _, sender = make_sender(20)
    played = []
    text = response(value=12000, ms=40)
    text.echo_played = lambda: played.append("text")
    await sender.handle_audio_frame(text)
    sender._audio_queue = FrameQueue()                    # what an interruption does to the queue
    assert played == []


async def test_filler_audio_carries_no_text():
    from voice_runtime.frames import EchoPlayedFrame

    _, sender = make_sender(20)
    owner = FillerAudioOwner(turn_id=1)
    frame = owned(owner, ms=40)
    frame.echo_played = lambda: None
    await sender.handle_audio_frame(frame)
    assert not any(isinstance(f, EchoPlayedFrame) for f in queued(sender))


def _websocket_output():
    from pipecat.frames.frames import BotStoppedSpeakingFrame
    from pipecat.serializers.base_serializer import FrameSerializer
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams

    from voice_runtime.filler_transport import FillerWebsocketOutputTransport

    class Holding(FrameSerializer):
        """A packetizing serializer: holds audio, lets it go at a flush."""

        def __init__(self):
            super().__init__()
            self._pending_audio = bytearray()
            self.stale_audio_dropped = 0

        async def serialize(self, frame):
            if isinstance(frame, InterruptionFrame):
                self._pending_audio.clear()
                return None
            if isinstance(frame, BotStoppedSpeakingFrame):
                self._pending_audio.clear()
                return b"flush"
            if isinstance(frame, OutputAudioRawFrame):
                self._pending_audio.extend(frame.audio)
            return None

        async def deserialize(self, data):
            return None

    class Client:
        is_connected = True
        is_closing = False

        async def send(self, data):
            pass

    serializer = Holding()
    output = FillerWebsocketOutputTransport(Client(), Client(), FastAPIWebsocketParams(
        serializer=serializer, audio_out_sample_rate=16000, audio_out_enabled=True,
        audio_out_10ms_chunks=2, audio_out_end_silence_secs=0,
    ))
    return output, serializer


async def test_a_held_text_goes_on_the_line_when_the_serializer_lets_it_go():
    from pipecat.frames.frames import BotStoppedSpeakingFrame

    output, serializer = _websocket_output()
    played = []
    serializer._pending_audio.extend(bytes(640))
    output._echo_handed, output._echo_pending = 640, [(640, lambda: played.append("text"))]
    output._echo_due()
    assert played == []                                   # still in the packet buffer
    await output._write_frame(BotStoppedSpeakingFrame())  # the end of the reply flushes it
    assert played == ["text"]


async def test_a_clear_at_the_serializer_drops_what_it_held():
    output, serializer = _websocket_output()
    played = []
    serializer._pending_audio.extend(bytes(640))
    output._echo_handed, output._echo_pending = 640, [(640, lambda: played.append("text"))]
    await output._write_frame(InterruptionFrame())
    assert played == [] and output._echo_pending == []


async def test_the_mark_keeps_the_protection_of_its_audio():
    from voice_runtime.frames import EchoPlayedFrame

    _, sender = make_sender(20)
    text = response(value=12000, ms=40)
    text.interruptible = False
    text.echo_played = lambda: None
    await sender.handle_audio_frame(text)
    [mark] = [frame for frame in queued(sender) if isinstance(frame, EchoPlayedFrame)]
    assert mark.interruptible is False


# ── R11B6: the end of a reply reaches a packetizing phone serializer ───────

async def test_an_uncut_reply_end_flushes_what_the_serializer_holds_but_a_cut_does_not(monkeypatch):
    transport, sender = make_sender(20)
    for name in ("_cancel_clock_task", "_cancel_video_task", "_cancel_audio_task"):
        monkeypatch.setattr(sender, name, AsyncMock())
    for name in ("_create_clock_task", "_create_video_task", "_create_audio_task"):
        monkeypatch.setattr(sender, name, lambda: None)
    monkeypatch.setattr(transport, "push_frame", AsyncMock())
    ends = []

    async def end():
        ends.append(sender._bot_speaking)

    transport._end_reply_on_wire = end
    sender._bot_speaking = True
    await sender._bot_stopped_speaking()
    assert ends == [False]                                    # after Pipecat's own stop
    await sender._bot_stopped_speaking()                      # not speaking: nothing ended
    assert ends == [False]
    sender._bot_speaking = True
    await sender.handle_interruptions(InterruptionFrame())
    assert ends == [False]                                    # a cut clears its audio instead


async def test_only_a_serializer_holding_reply_audio_gets_the_flush():
    from types import SimpleNamespace

    from voice_runtime.serializer import RawPCMSerializer

    class Ambience:
        sample_rate = 8000

        def __init__(self):
            self.sent, self.flushed = [], 0

        def note_sent(self, seconds):
            self.sent.append(seconds)

        def note_remnant_flushed(self):
            self.flushed += 1

    class Holder:
        def __init__(self):
            self._pending_audio = bytearray(b"\x01\x00" * 400)    # 50 ms at 8 kHz

    written = []

    async def write(frame):
        written.append(frame)
        holder._pending_audio.clear()

    holder, ambience = Holder(), Ambience()
    phone = SimpleNamespace(
        _params=SimpleNamespace(serializer=holder), _write_frame=write, _ambience=ambience,
        _reply_generation=1, _cut_generation=None,
    )
    await FillerOutputTransportMixin._end_reply_on_wire(phone)
    assert [frame.message for frame in written] == [{"type": "audio_flush"}]
    assert ambience.sent == [pytest.approx(0.05)] and ambience.flushed == 1
    browser = SimpleNamespace(
        _params=SimpleNamespace(serializer=RawPCMSerializer()), _write_frame=write,
        _reply_generation=1, _cut_generation=None,
    )
    await FillerOutputTransportMixin._end_reply_on_wire(browser)
    assert len(written) == 1                                  # nothing new on the browser's wire


async def test_a_phone_reply_keeps_its_last_packet_when_the_next_reply_comes_late():
    from tests.unit.test_background_ambience import Call, until

    async with Call("vaani", ambience=False) as call:
        await asyncio.sleep(0.2)
        queued = await call.reply(330, frame_ms=110)              # its last packet is partial
        await until(lambda: call.first_speech_after(queued) is not None)
        await asyncio.sleep(0.9)                                  # longer than the stale bound
        serializer = call.output._params.serializer
        assert not serializer._pending_audio
        await call.reply(110, frame_ms=110)
        await asyncio.sleep(0.4)
    assert serializer.stale_audio_dropped == 0


async def test_a_cut_queued_before_a_cue_ends_the_reply_leaves_its_tail_to_the_clear(monkeypatch):
    from types import SimpleNamespace

    from pipecat.processors.frame_processor import FrameDirection
    from pipecat.transports.base_output import BaseOutputTransport

    transport, sender = make_sender(20)
    # The bare transport has no task manager: frames are handled in place,
    # so the base's interruption recreates no queue task.
    monkeypatch.setattr(transport, "_enable_direct_mode", True)
    for name in ("_cancel_clock_task", "_cancel_video_task", "_cancel_audio_task"):
        monkeypatch.setattr(sender, name, AsyncMock())
    for name in ("_create_clock_task", "_create_video_task", "_create_audio_task"):
        monkeypatch.setattr(sender, name, lambda: None)
    monkeypatch.setattr(transport, "push_frame", AsyncMock())
    monkeypatch.setattr(BaseOutputTransport, "queue_frame", AsyncMock())
    holder = SimpleNamespace(_pending_audio=bytearray(b"\x01\x00" * 1280))
    monkeypatch.setattr(transport, "_params", SimpleNamespace(serializer=holder))
    written = []

    async def write(frame):
        written.append(frame)
        return True

    monkeypatch.setattr(transport, "_write_frame", write, raising=False)
    await sender._bot_started_speaking()
    await transport.queue_frame(InterruptionFrame())                # queued, not yet processed
    await sender._bot_stopped_speaking()                            # a woken cue ends the reply first
    assert written == []                                            # its tail is the clear's
    await transport.process_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
    assert transport._cut_generation is None                        # cleared: the mark is retired
    await sender._bot_started_speaking()
    await sender._bot_stopped_speaking()                            # the next reply ends as usual
    assert [frame.message for frame in written] == [{"type": "audio_flush"}]
    written.clear()
    await transport.queue_frame(InterruptionFrame())                # a cut whose clear never came
    await sender._bot_started_speaking()                            # ... and a new reply
    await sender._bot_stopped_speaking()
    assert len(written) == 1                                        # its mark suppresses nothing of this one
