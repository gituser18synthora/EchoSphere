"""Call-local goodbye intent. The transport's existing workflow fence owns commit."""

import asyncio
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from pipecat.frames.frames import EndWorkerFrame, InterruptionFrame

from shared.guardrails import guardrail_reply
from shared.orchestration.caller_request import call_control_phrase, read_turn_requests
from shared.orchestration.decision_schema import SCOPE_IN, SCOPE_INJECTION, ConversationDecision
from shared.orchestration.deterministic_answers import closing_reaction, contact_check_only
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind, detect_do_not_call, detect_hangup
from voice_runtime import transfer_lifecycle, turn_recovery
from voice_runtime.endpointing import is_filler_only
from voice_runtime.frames import WorkflowClosingFrame
from voice_runtime.recording import TurnRecord
from voice_runtime.silence_policy import NO_RESPONSE_END_REASON, SILENCE_CLOSE_KEY
from voice_runtime.turn_understanding import _HISTORY_MAX_TURNS


logger = logging.getLogger(__name__)

_REQUEST_START_BOUND_S = 0.300
_farewell_reader = ContextVar("farewell_reader", default=None)
# After a bot goodbye, any other signal carries something to answer.
_SILENT_CLOSE_SIGNALS = (None, "affirm")

_ENDS = {
    "hangup": "caller_hangup_request",
    "do_not_call": "do_not_call_request",
    "no_response": NO_RESPONSE_END_REASON,
    "decision": "decision_end_call",
    "policy": "policy_completed",
}
_GOODBYES = {"hangup": "hangup_ack", "do_not_call": "dnc_ack", "no_response": SILENCE_CLOSE_KEY}
_DNC_INSTRUCTION = (
    "# After the do-not-call request\n"
    "The caller asked not to be called again. That request is recorded and stays in force, "
    "and this is your FINAL reply: the call ends right after it. In one or two short "
    "sentences answer only what the caller asks about the request or this call, or "
    "acknowledge what they say. Do not ask any question. Do not make, repeat or hint at an "
    "offer, do not offer to arrange, book, check, note or continue anything, do not "
    "persuade, and do not continue the earlier conversation. If the caller wants help now, "
    "say only that they are welcome to contact the company themselves. End with a short "
    "goodbye."
)


@dataclass
class RequestStart:
    final_at: float
    deadline: float
    passed: asyncio.Event = field(default_factory=asyncio.Event)
    continuation: asyncio.Task | None = None

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def waiting(self) -> bool:
        return not self.passed.is_set() and self.remaining() > 0


@dataclass
class CloseIntent:
    kind: str
    reason: str
    farewell: str
    question: str
    prompts: int
    cut_seconds: float | None = None
    replayed: bool = False
    transport_played: bool = False
    request_start: RequestStart | None = None
    invitation_line: str = ""
    source_workflow: str | None = None


@dataclass
class ClosingTurn:
    handled: bool = False
    decided: bool = False
    decision: ConversationDecision | None = None


def reserve_fence(brain, name):
    brain._workflow_close_serial += 1
    pending = (brain._workflow_close_serial, name)
    brain._pending_workflow_close = pending
    return pending


def _reserve(brain, intent):
    brain._close_intent = intent
    intent.transport_played = False
    pending = reserve_fence(brain, intent.kind)
    brain._disarm_silence_timer()
    brain._recorder.add_event("closing_started", close=intent.kind)
    return pending


def dnc_in_force(brain):
    return brain._dnc and not brain._closing and not brain._transfer_requested


def has_close(brain):
    return brain._close_intent is not None or dnc_in_force(brain)


def remember_flow_farewell(brain):
    brain._workflow_farewell_text = brain._last_bot_reply
    brain._farewell_cut_played = None
    if brain._dnc and brain._dnc_intent is None:
        # Keep the delivered wording, including any adaptation by the flow.
        brain._dnc_intent = CloseIntent(
            "do_not_call", "", brain._workflow_farewell_text, "", 0, source_workflow=brain._completed_workflow,
        )


def _intent_for_turn(brain):
    """A wait, invitation or different pending goodbye cannot revoke a recorded request."""
    brain._cancel_workflow_close("caller_turn")
    intent = brain._close_intent
    if dnc_in_force(brain) and (intent is None or intent.kind != "do_not_call"):
        brain._end_hold("caller_turn")
        brain._workflow_farewell_active = False
        brain._farewell_cut_played = None
        if brain._dnc_intent is None:
            # Revocation was recorded before the flow could deliver its ending.
            line = canned("dnc_ack", brain._conversation_language)
            brain._dnc_intent = CloseIntent("do_not_call", "", line, "", 0)
        brain._close_intent = brain._dnc_intent
        brain._recorder.add_event("closing_resumed", close="do_not_call")
    return brain._close_intent


def note_played(brain):
    intent = brain._close_intent or brain._dnc_intent
    if intent is not None:
        intent.transport_played = True


@contextmanager
def request_start(brain, frame):
    """Capture the held start before buffering or replacing the previous reply."""
    previous = brain._close_intent
    waiting = previous.request_start if previous else None
    if brain._transfer_requested:
        yield None
        return
    final_at = brain._last_final_at
    if waiting and waiting.waiting():
        # The new request has its own timestamp but awaits the same physical start.
        wait = RequestStart(final_at, waiting.deadline)
    elif not brain._speech_start_open and (brain._bot_speaking or turn_recovery.reply_in_preparation(brain)):
        wait = RequestStart(final_at, final_at + _REQUEST_START_BOUND_S)
    else:
        yield None
        return

    # Pipecat can cancel the data-frame handler from its system-frame queue
    # during the filler clear. Keep this accepted request alive through begin.
    interruptible = frame.interruptible
    frame.interruptible = False
    try:
        yield wait
    finally:
        frame.interruptible = interruptible


def owns_start(brain, reason):
    intent = brain._close_intent
    return (reason in ("caller_interruption", "barge_in") and intent is not None
            and intent.request_start is not None and intent.request_start.waiting())


def start_pushed(brain, frame):
    intent = brain._close_intent
    if isinstance(frame, InterruptionFrame) and intent is not None and intent.request_start is not None:
        intent.request_start.passed.set()


def cancelled(brain, pending, reason):
    intent = brain._close_intent
    if intent is None:
        brain._recorder.add_event("workflow_closing_cancelled", workflow=pending[1], reason=reason)
        intent = brain._dnc_intent
        if intent is None:
            return
    else:
        brain._recorder.add_event("closing_cancelled", close=intent.kind, reason=reason)
    wait, intent.request_start = intent.request_start, None
    if wait and wait.continuation:
        wait.continuation.cancel()
    if reason == "caller_interruption" and not intent.transport_played:
        if wait or brain._reply_audio_started_at is None:
            intent.cut_seconds = 0.0
        elif brain._bot_speaking:
            intent.cut_seconds = brain._reply_played_seconds()
        else:
            intent.cut_seconds = None


def _clear_controls(brain, kind):
    transfer_lifecycle.drop(brain)
    brain._end_identifier_capture()
    if kind in ("hangup", "do_not_call"):
        brain._active_workflow = None
        brain._clarify_rollback = None


def _record_dnc(brain):
    brain._recorder.disposition = "do_not_call"
    # Recording the request must not depend on what else the recorder holds.
    brain._recorder.call_state = {
        **(getattr(brain._recorder, "call_state", None) or {}),
        "last_disposition": "do_not_call", "is_final_transcript": True,
    }
    brain._recorder.flush_event_soon("call_control", action="do_not_call")


def _record_request(brain, text):
    if text is not None:
        brain._recorder.add_turn(TurnRecord(
            role="user", text=text, audio_started_at=brain._transcript_timing.take_start(),
            route=RouteKind.CALL_CONTROL.value,
        ))


def _record_control(brain, intent):
    if intent.kind == "hangup":
        brain._recorder.flush_event_soon("call_control", action="hangup")
    else:
        if hasattr(brain._recorder, "disposition") and not brain._recorder.disposition:
            brain._recorder.disposition = NO_RESPONSE_END_REASON
        brain._recorder.flush_event_soon(
            "call_control", action="hangup", reason=NO_RESPONSE_END_REASON, prompts=intent.prompts,
        )


def record_policy_disposition(brain):
    recorder = brain._recorder
    if brain._dnc:
        recorder.disposition = "do_not_call"
        recorder.call_state = {**(getattr(recorder, "call_state", None) or {}), "last_disposition": "do_not_call"}
    else:
        recorder.disposition = brain._policy.disposition() if brain._policy else None
    return recorder.disposition


def _record_completion(brain, intent, flush_policy):
    if intent.kind in ("no_response", "hangup"):
        _record_control(brain, intent)
    elif intent.kind == "policy":
        disposition = record_policy_disposition(brain)
        if brain._policy is not None:
            brain._policy.mark_closed()
        return flush_policy(
            "call_completed_by_policy", disposition=disposition, completion_reason=intent.reason or None,
        )
    elif intent.kind == "decision":
        brain._recorder.flush_event_soon("call_completed_by_decision", reason=intent.reason)


def settle_on_shutdown(brain):
    intent = brain._close_intent
    if intent is not None:
        # The caller disconnected before the receipt. Finalize drains queued writes.
        _record_completion(brain, intent, brain._recorder.flush_event_soon)
        brain._close_intent = None


async def commit(brain, pending):
    intent, brain._close_intent = brain._close_intent, None
    if intent is None or intent.source_workflow is not None:
        # A resumed do-not-call intent owns the new fence. The flow that
        # recorded the request still gets its single completion at playback.
        workflow = pending[1] if intent is None else intent.source_workflow
        disposition = record_policy_disposition(brain)
        if brain._policy is not None:
            brain._policy.mark_closed()
        brain._recorder.flush_event_soon(
            "call_completed_by_workflow", workflow=workflow, disposition=disposition,
        )
        await brain.push_frame(EndWorkerFrame(reason="workflow_completed"))
        return
    if intent.kind in ("no_response", "hangup"):
        _clear_controls(brain, intent.kind)
    # Policy completion is flushed before the worker ends on the ordinary played path.
    if intent.kind == "policy":
        await _record_completion(brain, intent, brain._recorder.flush_event)
    else:
        _record_completion(brain, intent, brain._recorder.flush_event_soon)
    # End behind the goodbye so the worker drains speech before it hangs up the leg.
    await brain.push_frame(EndWorkerFrame(reason=_ENDS[intent.kind]))


async def _deliver(brain, pending, farewell):
    if farewell:
        await brain._say(farewell)
    if brain._pending_workflow_close == pending:
        await brain.push_frame(WorkflowClosingFrame(token=pending[0]))


async def begin(brain, kind, *, reason="", text=None, request_start=None):
    if brain._closing:
        return
    if kind == "no_response" and (brain._close_intent is not None or brain._pending_workflow_close is not None):
        return
    transfer = brain._transfer_requested
    if transfer and kind in ("policy", "decision"):
        # The dialplan owns the bridge. Ending the worker would close the
        # media socket while the transfer was still in progress.
        if kind == "policy":
            brain._recorder.add_event("close_skipped_transfer_pending", completion_reason=reason)
        return
    previous = brain._close_intent
    if not transfer and previous and brain._dnc:
        kind = "do_not_call"
    if not transfer and previous and previous.kind == kind:
        if text is not None:
            brain._pending_segments.clear()
            brain._pending_language = brain._last_buffered_final = None
        if brain._pending_workflow_close is None:
            await retain(brain, previous, "reaction")
        return
    question = ""
    if not transfer:
        brain._cancel_workflow_close("replaced")
        brain._workflow_farewell_active = False
        question = brain._pending_ask().question
    goodbye = (canned(_GOODBYES[kind], brain._conversation_language) if kind in _GOODBYES
               else brain._last_bot_reply)
    intent = CloseIntent(kind, reason, goodbye, question, brain._silence_prompts, request_start=request_start)
    brain._open_turn.text = brain._open_turn.record = None
    if transfer:
        brain._closing = True
        brain._disarm_silence_timer()
        pending = None
    else:
        pending = _reserve(brain, intent)
    if kind not in _GOODBYES:
        await _deliver(brain, pending, None)
        return
    if kind == "hangup" and question and not transfer:
        brain._hearing_probe_pending = {"question": question, "nodes": list(brain._reply_nodes)}
    if kind == "do_not_call":
        brain._dnc = True
        if not transfer:
            brain._dnc_intent = intent
            _record_dnc(brain)
    if transfer or kind == "do_not_call":
        _clear_controls(brain, kind)
    brain._pending_segments.clear()
    brain._pending_language = brain._last_buffered_final = None
    if kind != "do_not_call":
        brain._held_multiword.clear()
        brain._cancel_held_continuation_timer()
    if not transfer:
        _record_request(brain, text)
    brain._discard_decision_prefetch(kind)
    if transfer:
        await brain._cancel_finalize()
        await brain._cancel_generation(kind)
    else:
        await brain._cancel_generation(kind)
        if brain._pending_workflow_close != pending:
            return
        await brain._cancel_finalize()
        if brain._pending_workflow_close != pending:
            return
    await brain._stop_backchannel_monitor()
    brain._end_backchannel_window()
    if not transfer and brain._pending_workflow_close != pending:
        return
    if request_start and request_start.waiting():
        request_start.continuation = brain.create_task(_wait_for_start(brain, pending, intent, request_start))
        return
    await _finish_begin(brain, pending, intent, text)


async def _wait_for_start(brain, pending, intent, wait):
    try:
        async with asyncio.timeout(wait.remaining()):
            await wait.passed.wait()
    except TimeoutError:
        pass
    if brain._pending_workflow_close == pending:
        await _finish_begin(brain, pending, intent, None)


async def _finish_begin(brain, pending, intent, text):
    kind, goodbye = intent.kind, intent.farewell
    transfer = pending is None
    if kind != "no_response":
        # Clear the old reply from the TTS contexts and the transport's audio queue.
        await brain.push_frame(InterruptionFrame())
        if not transfer and brain._pending_workflow_close != pending:
            return
    brain._naturalness.set_turn_criticality(True, "compliance_route" if kind == "do_not_call" else "call_control")
    if transfer:
        _record_request(brain, text)
        if kind == "do_not_call":
            _record_dnc(brain)
        else:
            _record_control(brain, intent)
        await brain._say(goodbye)
        await brain.push_frame(EndWorkerFrame(reason=_ENDS[kind]))
    elif brain._pending_workflow_close == pending:
        wait, intent.request_start = intent.request_start, None
        if wait and wait.continuation:
            brain._recorder.add_event(
                "closing_goodbye_waited", ms=round((time.monotonic() - wait.final_at) * 1000, 1),
                by="start" if wait.passed.is_set() else "bound",
            )
        brain._begin_reply_tracking()
        await _speak_and_fence(brain, pending, goodbye)


async def _speak_and_fence(brain, pending, farewell):
    # The stopped reply does not own the goodbye. A later caller start
    # cancels this delivery through the normal generation slot.
    task = brain.create_task(_deliver(brain, pending, farewell))
    brain._generation = task
    try:
        await task
    except asyncio.CancelledError:
        if not task.cancelled() or asyncio.current_task().cancelling():
            raise


async def retain(brain, intent, by, *, repeat=False):
    brain._recorder.add_event("closing_retained", close=intent.kind, by=by)
    if brain._pending_workflow_close is not None:
        return
    cut, intent.cut_seconds = intent.cut_seconds, None
    replay = cut is not None and cut < 0.6 * len(intent.farewell or "") / 14 and not intent.replayed
    fresh = repeat or bool(intent.invitation_line)
    if fresh or replay:
        # A fresh goodbye after yielding the floor has its own early-cut allowance.
        intent.replayed = not fresh
        intent.invitation_line = ""
        brain._begin_reply_tracking()
    pending = _reserve(brain, intent)
    if fresh or replay:
        await _speak_and_fence(brain, pending, intent.farewell)
    else:
        await _deliver(brain, pending, None)


@contextmanager
def farewell_context(brain, farewell):
    """Only the decision for the turn that took over the farewell sees it."""
    if not farewell:
        yield
        return
    token = _farewell_reader.set(brain)
    try:
        yield
    finally:
        _farewell_reader.reset(token)


def decorate_state(brain, state):
    intent = brain._close_intent
    if intent is not None:
        who = ("The caller asked to end the call" if intent.kind in ("hangup", "do_not_call")
               else "The bot ended the conversation")
        state.update(
            call_connected=True, closing_interrupted=True,
            pending_question=(
                f"{who} and the bot has said goodbye; the line is still open. "
                "Choose end_call when the words acknowledge, thank, say goodbye, or are not addressed "
                "to the bot (talk to someone else, background speech). Choose another action when the "
                "caller speaks to the bot to go on: calls for attention, hesitates or starts a thought "
                "without finishing it, asks to wait or not to disconnect, asks a question, objects, "
                "corrects something, raises a concern that is not resolved or gives information for "
                "this call. When the caller only calls for attention, or starts a thought and stops "
                "before saying it, add floor_request true; never when the turn already holds the "
                "question, objection, correction or information itself. "
                f"The question pending before the goodbye: {intent.question}"
            ),
        )
    elif brain._completed_workflow is not None and brain._active_workflow is None and (
        brain._workflow_farewell_active or _farewell_reader.get() is brain
    ):
        # Prefetch sees the live farewell. At dispatch the caller already owns
        # the floor, so a fresh decision uses the turn's captured context.
        state["pending_question"] += (
            " The bot has said goodbye. Choose end_call when the words only acknowledge, thank, "
            "say goodbye, or are not addressed to the bot (talk to someone else, background "
            "speech). Choose another action when the caller speaks to the bot to go on: calls for "
            "attention, asks to wait, asks a question, objects, corrects something, raises a "
            "concern that is not resolved or gives information for this call."
        )
    return state


async def _do_not_call(brain, text, started):
    if not brain._dnc and await brain._close_with_flow_do_not_call(text, started):
        return
    await begin(brain, "do_not_call", text=text)


async def _keep_close(brain, intent, text, audio_start, by, *, repeat=False):
    brain._recorder.add_turn(TurnRecord(role="user", text=text, audio_started_at=audio_start,
                                        route="closing_acknowledgement"))
    await retain(brain, intent, by, repeat=repeat)
    return ClosingTurn(handled=True)


def _reopen(brain, intent, decision, requests):
    brain._recorder.add_event("closing_reopened", close=intent.kind)
    brain._close_intent = None
    return ClosingTurn(decided=True, decision=requests.for_reopening(decision))


async def _record_followup(brain, text, audio_start, turn_at, route):
    brain._recorder.add_turn(TurnRecord(role="user", text=text, audio_started_at=audio_start, route=route))
    brain._turn_counter += 1
    brain._latency.turn_id = brain._turn_counter
    brain._history.append({"role": "user", "content": text})
    del brain._history[:-_HISTORY_MAX_TURNS]
    await brain._notify_client({"type": "transcript", "text": text, "at": turn_at})


async def _invite_attention(brain, text, audio_start, turn_at, *, wait=False, floor_kind=""):
    start_serial = brain._speech_start_serial
    brain._silence_prompts = 0
    brain._interrupted_reply = None
    brain._unheard_reply = None
    brain._discard_decision_prefetch("closing_attention")
    brain._naturalness.set_turn_criticality(True, "call_control")
    await _record_followup(brain, text, audio_start, turn_at, RouteKind.CALL_CONTROL.value)
    if not brain._closing and brain._close_intent is None and start_serial == brain._speech_start_serial:
        brain._begin_reply_tracking()
        if wait:
            await brain._acknowledge_hold(RouteDecision(kind=RouteKind.CALL_CONTROL, action="hold"))
        else:
            await brain._say(canned(call_control_phrase("invite", floor_kind), brain._conversation_language))
        if brain._dnc_intent is not None:
            brain._dnc_intent.invitation_line = brain._last_bot_reply


def at_farewell(brain):
    return (not dnc_in_force(brain) and brain._workflow_farewell_active and brain._completed_workflow is not None
            and brain._active_workflow is None)


def farewell_contact(brain, text):
    return at_farewell(brain) and contact_check_only(text)


async def read_farewell(brain, text, audio_start, turn_at):
    """Read a contact check before testing for a farewell acknowledgement."""
    if contact_check_only(text):
        brain._workflow_farewell_active = False
        brain._farewell_cut_played = None
        await brain._cancel_generation("closing_attention")
        brain._pending_language = None
        brain._closing_followups += 1
        brain._recorder.add_event(
            "workflow_closing_followup", workflow=brain._completed_workflow,
            count=brain._closing_followups, closes=False, by="attention",
        )
        await _invite_attention(brain, text, audio_start, turn_at)
    elif brain._closing_acknowledgement(text):
        await brain._retain_completed_close(text, audio_start)
    else:
        return False
    return True


async def keep_farewell(brain, turn, result, reanswer):
    decision = result.orchestrated
    if reanswer is not None or result.caller_request_accepted or result.decision.kind == RouteKind.CALL_CONTROL:
        return False
    if decision is None or decision.confidence < 0.6 or decision.signal not in _SILENT_CLOSE_SIGNALS:
        return False
    if decision.next_action != "end_call" and decision.scope == SCOPE_IN:
        return False
    brain._recorder.add_event("workflow_closing_kept", workflow=brain._completed_workflow, by="decision")
    await brain._retain_completed_close(turn.text, turn.audio_started_at)
    return True


async def read_turn(brain, text, started, audio_start, turn_at, end_instruction):
    intent = _intent_for_turn(brain)
    brain._interrupted_reply = None
    brain._silence_prompts = 0
    recorded = intent.kind == "do_not_call"
    if recorded:
        brain._hearing_probe_pending = None
    contact = intent.kind != "no_response" and contact_check_only(text)
    if contact and intent.kind != "policy":
        if recorded and intent.invitation_line and intent.invitation_line == brain._last_bot_reply:
            return await _keep_close(brain, intent, text, audio_start, "recorded", repeat=True)
        brain._recorder.add_event("closing_reopened", close=intent.kind, by="attention")
        brain._close_intent = None
        await _invite_attention(brain, text, audio_start, turn_at)
        return ClosingTurn(handled=True)
    if intent.kind != "no_response" and not contact:
        if is_filler_only(text) or closing_reaction(text):
            return await _keep_close(brain, intent, text, audio_start, "reaction")
        if detect_hangup(text):
            if recorded:
                return await _keep_close(brain, intent, text, audio_start, "caller_request")
            await begin(brain, "hangup", text=text)
            return ClosingTurn(handled=True)
        if detect_do_not_call(text):
            if recorded:
                return await _keep_close(brain, intent, text, audio_start, "recorded", repeat=True)
            await _do_not_call(brain, text, started)
            return ClosingTurn(handled=True)
    if intent.kind in ("policy", "no_response"):
        # Let the normal turn guard and decide against the pending question.
        brain._recorder.add_event("closing_reopened", close=intent.kind)
        brain._close_intent = None
        return ClosingTurn()
    start_serial = brain._speech_start_serial
    # The goal decision also sees user input. Apply the same input guard
    # before sending a post-goodbye utterance to either model.
    brain._guardrails.begin_turn()
    guarded = brain._guardrails.check_user_input(text)
    if guarded.blocked:
        brain._recorder.add_event("closing_reopened", close=intent.kind)
        if intent.kind != "do_not_call":
            brain._close_intent = None
            return ClosingTurn(decided=True)  # Normal turn guard supplies the safe reply.
        safe = brain._guardrails.redact_for_persistence(text, record=False)
        brain._recorder.add_turn(TurnRecord(role="user", text=safe, audio_started_at=audio_start,
                                            route="guardrail"))
        await brain._say(guardrail_reply(guarded.reply_key, brain._conversation_language),
                         guardrail_exempt=True)
        if not brain._closing and brain._close_intent is intent and start_serial == brain._speech_start_serial:
            await _deliver(brain, _reserve(brain, intent), None)
        return ClosingTurn(handled=True)
    try:
        decision = await brain._take_decision(text)
    except Exception as exc:
        logger.warning("Closing decision unavailable (%s)", type(exc).__name__)
        decision = None
    if brain._closing or brain._close_intent is not intent or start_serial != brain._speech_start_serial:
        return ClosingTurn(handled=True)

    requests = read_turn_requests(decision, text, brain._recorder.add_event, after_goodbye=True)
    if requests.action == "do_not_call":
        if recorded:
            return await _keep_close(brain, intent, text, audio_start, "recorded", repeat=True)
        await _do_not_call(brain, text, started)
        return ClosingTurn(handled=True)
    # A do-not-call answer ends the call. Give the caller a chance to ask
    # when the model marked both an announcement and a question.
    announced_question = (
        recorded and requests.action is None
        and decision is not None and decision.floor_request and decision.signal == "question"
        and decision.next_action != "answer_from_knowledge"
        and decision.confidence >= 0.6 and not decision.needs_clarification
        and decision.scope != SCOPE_INJECTION
        and not (intent.invitation_line and intent.invitation_line == brain._last_bot_reply)
    )
    if requests.action in ("hold", "invite") or announced_question:
        brain._hearing_probe_pending = None
        if recorded:
            # Yield the floor without sending the turn back through policy, tools or the flow.
            detail = {"by": "announced_question"} if announced_question else {}
            brain._recorder.add_event("closing_reopened", close=intent.kind, **detail)
            brain._close_intent = None
            await _invite_attention(
                brain, text, audio_start, turn_at, wait=requests.waiting,
                floor_kind="ask" if announced_question else decision.floor_kind,
            )
            return ClosingTurn(handled=True)
        return _reopen(brain, intent, decision, requests)
    if requests.action == "hangup":
        return await _keep_close(brain, intent, text, audio_start, "caller_request")

    end = decision is not None and decision.next_action == "end_call"
    check = end and intent.kind == "hangup" and decision.confidence < 0.6
    if end and not check and (
        intent.kind != "decision" or (decision.confidence >= 0.6 and decision.signal in _SILENT_CLOSE_SIGNALS)
    ):
        return await _keep_close(brain, intent, text, audio_start, "decision")
    if recorded and (decision is None or decision.signal != "question"):
        return await _keep_close(brain, intent, text, audio_start, "recorded", repeat=True)
    restricted_reply = recorded or (
        intent.kind == "decision" and decision is not None and (end or decision.scope != SCOPE_IN)
    )
    if not restricted_reply and not check:
        return _reopen(brain, intent, decision, requests)
    if end and not check:
        brain._recorder.add_event("closing_retained", close=intent.kind, by="decision")
    else:
        brain._recorder.add_event("closing_reopened", close=intent.kind)
    if check:
        brain._close_intent = None
        brain._hearing_probe_pending = None
    await _record_followup(brain, text, audio_start, turn_at, "closing_followup")
    if check:
        if not brain._closing and brain._close_intent is None and start_serial == brain._speech_start_serial:
            brain._begin_reply_tracking()
            await brain._say(canned("closing_check", brain._conversation_language))
        return ClosingTurn(handled=True)
    brain._begin_reply_tracking()
    route = RouteDecision(kind=RouteKind.CHAT, reason=f"{intent.kind}_followup")
    instruction = _DNC_INSTRUCTION if recorded else end_instruction
    try:
        await brain._generate_reply(text, route, started, extra_system=instruction)
    except Exception as exc:
        logger.warning("Closing reply unavailable (%s)", type(exc).__name__)
        if not brain._closing and brain._close_intent is intent and start_serial == brain._speech_start_serial:
            await brain._say(canned("error", brain._conversation_language))
    if brain._closing or brain._close_intent is not intent or start_serial != brain._speech_start_serial:
        return ClosingTurn(handled=True)
    if not recorded:
        intent.farewell = brain._last_bot_reply
    intent.invitation_line = ""
    intent.cut_seconds = None
    intent.replayed = False
    pending = _reserve(brain, intent)
    await _deliver(brain, pending, None)
    return ClosingTurn(handled=True)
