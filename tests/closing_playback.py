"""Drive the ordered transport receipt on an in-memory brain's frame sink."""

from pipecat.frames.frames import EndWorkerFrame
from pipecat.processors.frame_processor import FrameDirection

from voice_runtime.frames import TransferFenceFrame, WorkflowClosingFrame, WorkflowClosingPlayedFrame


async def finish_playback(brain):
    assert not brain._closing
    assert not any(isinstance(frame, EndWorkerFrame) for frame in brain._pushed)
    fence = next(frame for frame in reversed(brain._pushed) if isinstance(frame, WorkflowClosingFrame))
    await brain.process_frame(WorkflowClosingPlayedFrame(token=fence.token), FrameDirection.UPSTREAM)
    await brain._workflow_close_task
    assert brain._closing


def with_tasks(brain):
    """A bare brain has no pipeline task manager: give it the loop's."""
    import asyncio

    brain.create_task = lambda coro, name=None: asyncio.get_event_loop().create_task(coro)
    return brain


def transfer_fences(brain, pushed="_pushed"):
    return [frame for frame in getattr(brain, pushed) if isinstance(frame, TransferFenceFrame)]


async def finish_transfer_announcement(brain, pushed="_pushed"):
    """The transport's receipt for the newest transfer announcement, then the
    quiet wait behind it: the transfer leaves if nothing holds it."""
    transfer = brain._transfer
    await brain.process_frame(
        WorkflowClosingPlayedFrame(token=transfer_fences(brain, pushed)[-1].token), FrameDirection.UPSTREAM,
    )
    if transfer is not None and transfer.task is not None:
        await transfer.task
