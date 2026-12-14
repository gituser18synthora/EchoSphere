"""Drive the ordered transport receipt on an in-memory brain's frame sink."""

from pipecat.frames.frames import EndWorkerFrame
from pipecat.processors.frame_processor import FrameDirection

from voice_runtime.frames import WorkflowClosingFrame, WorkflowClosingPlayedFrame


async def finish_playback(brain):
    assert not brain._closing
    assert not any(isinstance(frame, EndWorkerFrame) for frame in brain._pushed)
    fence = next(frame for frame in reversed(brain._pushed) if isinstance(frame, WorkflowClosingFrame))
    await brain.process_frame(WorkflowClosingPlayedFrame(token=fence.token), FrameDirection.UPSTREAM)
    await brain._workflow_close_task
    assert brain._closing
