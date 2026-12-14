"""Per-call ownership for the offline local Silero/Sarvam turn pipeline."""

import asyncio
from contextvars import copy_context
from dataclasses import dataclass
from weakref import WeakKeyDictionary, WeakSet

from pipecat.frames.frames import (
    AggregatedTextFrame, Frame, LLMFullResponseEndFrame, LLMFullResponseStartFrame,
    LLMTextFrame, OutputTransportMessageUrgentFrame, TextFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.turns.user_turn_processor import UserTurnProcessor

from voice_runtime.brain import ConversationBrain
from voice_runtime.frames import GreetingPlaybackFrame, ReplyMarkerFrame, TTSFlushHintFrame


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class ReplyTicket:
    """A grant owned by one task in one call."""

    call: object
    episode: int
    generation: int


class TurnPort:
    def __init__(self):
        self._call = object()
        self._episode = 0
        self._generation = 0
        self.generation_task: asyncio.Task | None = None
        self._tickets: WeakKeyDictionary[asyncio.Task, ReplyTicket] = WeakKeyDictionary()
        self._revoked: WeakSet[ReplyTicket] = WeakSet()
        self.dispatch_task: asyncio.Task | None = None
        self.dispatch_requested = False

    def set_generation(self, task: asyncio.Task | None) -> None:
        self.generation_task = task
        if task is not None and task not in self._tickets:
            self._generation += 1
            self._tickets[task] = ReplyTicket(self._call, self._episode, self._generation)

    def ticket_for(self, task: asyncio.Task) -> ReplyTicket | None:
        return self._tickets.get(task)

    def accept_start(self) -> None:
        self.revoke_reply()
        self._episode += 1

    def revoke_reply(self) -> None:
        task = self.generation_task
        if task is not None and not task.done():
            self._revoked.add(self._tickets[task])

    def is_revoked(self, task: asyncio.Task) -> bool:
        ticket = self.ticket_for(task)
        return ticket is not None and ticket in self._revoked

    def take_dispatch(self) -> bool:
        if self.dispatch_task is not None:
            self.dispatch_requested = True
            return False
        self.dispatch_task = asyncio.current_task()
        self.dispatch_requested = False
        return True

    def finish_dispatch(self) -> None:
        self.dispatch_task = None


def _reply_output(frame: Frame) -> bool:
    # The brain constructs plain TextFrame for reply text. Incoming STT frames
    # also derive from TextFrame and must retain their independent input rights.
    if type(frame) is TextFrame or isinstance(frame, (
        LLMTextFrame, AggregatedTextFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame,
        TTSFlushHintFrame, ReplyMarkerFrame, GreetingPlaybackFrame,
    )):
        return True
    if isinstance(frame, OutputTransportMessageUrgentFrame):
        message = frame.message
        return isinstance(message, dict) and (
            message.get("type") == "bot_text" or
            (message.get("type") == "event" and message.get("name") == "bot_speaking_started")
        )
    return False


class EnforceConversationBrain(ConversationBrain):
    def __init__(self, *, port: TurnPort, **kwargs):
        self.turn_port = port
        super().__init__(**kwargs)
        self._fenced_tasks: WeakSet[asyncio.Task] = WeakSet()

    # Observe the base's actual assignment, including the queued greeting and
    # detach/restore during self-cancellation. There is only one task slot.
    @property
    def _generation(self) -> asyncio.Task | None:
        return self.turn_port.generation_task

    @_generation.setter
    def _generation(self, task: asyncio.Task | None) -> None:
        self.turn_port.set_generation(task)

    def create_task(self, coroutine, name=None, context=None):
        # The base binds the joined utterance's onset at task creation. An
        # SDK manager with a preset Context would otherwise replace it.
        if (context is None and self.turn_port.dispatch_task is asyncio.current_task()
                and self._turn_audio_start.get() is not None):
            context = copy_context()
        return super().create_task(coroutine, name, context)

    async def _consume_pending_turn(self) -> None:
        while self.turn_port.take_dispatch():
            try:
                await super()._consume_pending_turn()
            finally:
                self.turn_port.finish_dispatch()
            if not self.turn_port.dispatch_requested or not self._pending_segments:
                return

    def _check_reply(self) -> None:
        # A reply may have begun the terminal close since the SDK start.
        if self._closing:
            return
        task = asyncio.current_task()
        if task is not None and self.turn_port.is_revoked(task):
            self._fenced_tasks.add(task)
            raise asyncio.CancelledError

    async def push_frame(self, frame: Frame, direction=FrameDirection.DOWNSTREAM):
        if not _reply_output(frame):
            return await super().push_frame(frame, direction)
        self._check_reply()
        await super().push_frame(frame, direction)
        self._check_reply()

    async def _say(self, text, *, guardrail_exempt=False, authored=True):
        self._check_reply()
        return await super()._say(text, guardrail_exempt=guardrail_exempt, authored=authored)

    async def _record_bot_text(self, text):
        self._check_reply()
        return await super()._record_bot_text(text)

    async def _push_reply_marker(self):
        self._check_reply()
        await super()._push_reply_marker()

    def _generation_in_flight(self):
        return super()._generation_in_flight() or (
            self._generation is not None and self._generation in self._fenced_tasks
        )

    async def cancel_task(self, task, timeout=1.0):
        await super().cancel_task(task, timeout)
        # The base cancellation path now owns the recorder event.
        self._fenced_tasks.discard(task)

    async def _cancel_generation(self, reason):
        task = self._generation
        await super()._cancel_generation(reason)
        if task is not None and task in self._fenced_tasks and task.cancelled():
            self._fenced_tasks.discard(task)
            self._recorder.flush_event_soon("generation_cancelled", reason=reason)


class EnforceUserTurnProcessor(UserTurnProcessor):
    def __init__(self, *, port: TurnPort, **kwargs):
        super().__init__(**kwargs)
        self.turn_port = port

    async def _on_user_turn_started(self, controller, strategy, params):
        self.turn_port.accept_start()
        await super()._on_user_turn_started(controller, strategy, params)
