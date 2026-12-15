"""Canonicalize caller transcripts at the speech-to-text output."""

from functools import wraps

from pipecat.frames.frames import Frame, InterimTranscriptionFrame, TranscriptionFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from shared.transcript_text import caller_text
from voice_runtime.frames import STTEagerEndOfTurnFrame


CALLER_TRANSCRIPT_FRAMES = (InterimTranscriptionFrame, TranscriptionFrame, STTEagerEndOfTurnFrame)


def normalize_transcript_output(service: FrameProcessor) -> None:
    """Rewrite before the adapter's own guards and Pipecat's first-push observers."""
    push = service.push_frame

    @wraps(push)
    async def push_frame(frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM):
        if isinstance(frame, CALLER_TRANSCRIPT_FRAMES):
            frame.text = caller_text(frame.text)
        return await push(frame, direction)

    service.push_frame = push_frame
