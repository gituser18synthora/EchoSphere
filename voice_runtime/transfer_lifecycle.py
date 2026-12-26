"""One transfer request, from the decision to the switch.

A transfer that has left cannot be called back: the switch bridges the call
and the bot's media socket closes moments later. The request therefore waits
here until three things hold together:

* the turn that decided it still stands (a rewound turn takes it back);
* its announcement has left the output queue, which the same ordered fence
  proves that a closing line uses, or nothing was announced at all;
* the caller is neither speaking nor waiting for an answer.

Caller speech never sends it. Words said before it left are read first: a
plain no takes it back, a plain yes or a mere reaction lets it go on, and
anything else gets one short question. Speech that leaves no words (noise)
changes nothing: the announcement is spoken again and the transfer follows.
"""

import asyncio
import time
from dataclasses import dataclass

from shared.orchestration.deterministic_answers import closing_reaction, yes_no_polarity
from shared.orchestration.phrases import canned
from shared.orchestration.router import classify_user_signal, detect_do_not_call, detect_hangup
from voice_runtime import consent_evidence
from voice_runtime.frames import TransferFenceFrame
from voice_runtime.recording import TurnRecord

ROUTE = "transfer_pending"
_POLL_S = 0.05
# Speech cut the announcement and left no words: the line stays quiet this
# long before the announcement is spoken again.
_QUIET_AFTER_CUT_S = 1.2
# The announcement is spoken at most this often. After that a transfer nobody
# took back goes out on a quiet line, so noise can never hold it for ever.
_MAX_ANNOUNCEMENTS = 2
# No playback receipt (speech synthesis failed): the speaking time of the
# line plus this margin, counted while the bot is not audibly speaking.
_RECEIPT_MARGIN_S = 6.0
_CHARS_PER_SECOND = 10.0
# Deterministic signals that take a transfer back without a question.
_TAKES_BACK = frozenset({"refusal", "callback", "wrong_person"})
_ORIGIN_FIELDS = (
    "question", "ask_shape", "identifier_confirmation", "hub_signals", "hub_edges",
    "hub_options", "hub_plain_yes", "exact_ahead",
)


@dataclass(eq=False)
class PendingTransfer:
    payload: dict
    line: str                      # the announcement as it was spoken ("" = none)
    origin: dict | None            # how the flow returns to the question; None = it cannot
    token: int = 0                 # the fence now in flight; 0 = none
    announcements: int = 1
    played: bool = False           # the fence came back: the line left the output queue
    held: bool = False             # the caller spoke before it left
    question: str = ""             # the confirmation asked, while its answer is awaited
    confirmed: bool = False
    task: asyncio.Task | None = None


def _origin(brain, result: dict | None) -> dict | None:
    """What puts the flow back at the question this turn answered. A turn
    outside a flow, or one that ran a tool, cannot be taken back that way."""
    turn = brain._open_turn
    if result is None or turn.workflow is None or result.get("toolEvents"):
        return None
    return {"marker": turn.workflow, **{name: getattr(turn, "pending_" + name) for name in _ORIGIN_FIELDS}}


def _stop(transfer: PendingTransfer) -> None:
    task, transfer.task = transfer.task, None
    if task is not None and not task.done() and task is not asyncio.current_task():
        task.cancel()


async def _fence(brain, transfer: PendingTransfer) -> None:
    """Order a new fence behind whatever is being spoken. A receipt for an
    older fence, or one that arrives after the transfer was taken back,
    matches nothing."""
    _stop(transfer)
    brain._workflow_close_serial += 1
    transfer.token = token = brain._workflow_close_serial
    transfer.played = transfer.held = False
    transfer.task = brain.create_task(_settle(brain, transfer, token))
    await brain.push_frame(TransferFenceFrame(token=token))


async def request(brain, payload: dict, result: dict | None = None) -> None:
    """The turn decided a transfer and (usually) announced it: queue it."""
    drop(brain)
    brain._transfer_requested = True
    line = brain._last_bot_reply if brain._turn_reply_queued else ""
    transfer = brain._transfer = PendingTransfer(payload, line or "", _origin(brain, result))
    brain._pending_controls = [payload]
    await _fence(brain, transfer)


def played(brain, frame) -> None:
    transfer = brain._transfer
    if transfer is not None and transfer.token and frame.token == transfer.token:
        transfer.played = True


def caller_spoke(brain) -> None:
    """Caller speech began before the transfer left: it is held, never sent."""
    transfer = brain._transfer
    if transfer is None or transfer.question:
        return
    if not transfer.held:
        transfer.held = True
        brain._recorder.add_event("transfer_held", reason="caller_speech", played=transfer.played)
    if brain._interrupted_reply and brain._interrupted_reply == transfer.line:
        # The cut announcement is spoken again from here, behind a new fence.
        brain._interrupted_reply = None


def turn_rewound(brain, claimed) -> None:
    """The open turn is being rewound to be read again with more words. A
    transfer still waiting was decided by that turn and goes with it."""
    if brain._transfer is not None and claimed is not None and (claimed[0] or claimed[2]):
        withdraw(brain, "turn_rewound")


def drop(brain, reason: str | None = None) -> None:
    """Forget the pending transfer without sending it."""
    transfer, brain._transfer = brain._transfer, None
    brain._pending_controls = []
    if transfer is not None:
        _stop(transfer)
        if reason:
            brain._recorder.add_event("transfer_not_sent", reason=reason)


def withdraw(brain, reason: str) -> bool:
    """The decision behind the pending transfer no longer stands."""
    if brain._transfer is None:
        return False
    drop(brain)
    brain._transfer_requested = False
    brain._recorder.add_event("transfer_withdrawn", reason=reason)
    return True


def _busy(brain) -> bool:
    """The caller is speaking, their words are still being taken in, or a
    reply is being prepared or played: the same test a closing waits on."""
    from voice_runtime import brain as runtime

    return bool(
        brain._physical_speech_active or brain._turn_active
        or brain._pending_segments or brain._finalize_pending()
        or brain._generation_in_flight() or brain._bot_speaking
        or brain._segments_settling
        or brain._close_intent is not None
        or (
            brain._last_vad_stopped_at is not None
            and not brain._episode_final_in()
            and time.monotonic() - brain._last_vad_stopped_at < runtime._SMART_TURN_FINAL_WAIT_S
        )
    )


async def _settle(brain, transfer: PendingTransfer, token: int) -> None:
    """Send the transfer once its announcement has played out and the line
    is quiet. One task per fence; a newer fence or a taken-back transfer
    ends it without sending anything."""
    bound = time.monotonic() + len(transfer.line) / _CHARS_PER_SECOND + _RECEIPT_MARGIN_S
    quiet_since = None
    while True:
        await asyncio.sleep(_POLL_S)
        if brain._transfer is not transfer or transfer.token != token or brain._closing:
            return
        now = time.monotonic()
        if _busy(brain):
            quiet_since = None
            if brain._bot_speaking:
                bound = max(bound, now + _RECEIPT_MARGIN_S)
            continue
        if transfer.played:
            break
        if quiet_since is None:
            quiet_since = now
        if transfer.held:
            if now - quiet_since >= _QUIET_AFTER_CUT_S:
                # Speech cut the announcement and no words came of it.
                await _go_on(brain, transfer)
                return
        elif now >= bound:
            brain._recorder.add_event("transfer_playback_receipt_missing")
            break
    await _send(brain, transfer)


async def _send(brain, transfer: PendingTransfer) -> None:
    if brain._transfer is not transfer or brain._closing:
        return
    # Committed before the first await: no receipt, timer or second caller
    # can send it again, and nothing sends it once it was taken back.
    brain._transfer = None
    _stop(transfer)
    pending, brain._pending_controls = brain._pending_controls, []
    for payload in pending:
        await brain._notify_client(payload)


async def _go_on(brain, transfer: PendingTransfer) -> None:
    """Nothing took the transfer back. An announcement that did not play out
    is spoken once more behind a new fence; otherwise the transfer leaves."""
    if transfer.played or not transfer.line or transfer.announcements >= _MAX_ANNOUNCEMENTS:
        await _send(brain, transfer)
        return
    transfer.announcements += 1
    brain._recorder.add_event("transfer_announcement_repeated", attempt=transfer.announcements)
    brain._begin_reply_tracking()
    await brain._say(transfer.line)
    if brain._transfer is transfer:
        await _fence(brain, transfer)


def _read(text: str, brain=None) -> str:
    """no | yes | reaction | other, from the words alone. Deliberately
    narrow: only a reply that is nothing but a no (or a hang-up, callback,
    wrong-person or stop-calling request) takes the transfer back, and only
    one that is nothing but a yes or a reaction lets it go on.

    In a flow with a consent rule the caller's request for the transfer in
    the flow's own words is a yes as well: "बात करें जोड़िए।" said to "shall
    I put you through now?" took the transfer back (PRODUCTION 2026-12-26,
    cv ...c65d02edd88f, twice in one call)."""
    polarity = yes_no_polarity(text, with_thanks=True)
    if (polarity == "no" or detect_hangup(text) or detect_do_not_call(text)
            or classify_user_signal(text) in _TAKES_BACK):
        return "no"
    if polarity == "yes" and "?" not in text:
        return "yes"
    if brain is not None and consent_evidence.asks_again(brain, text):
        return "yes"
    return "reaction" if closing_reaction(text) else "other"


def _record(brain, text: str, audio_started_at: float | None) -> None:
    brain._history.append({"role": "user", "content": text})
    brain._recorder.add_turn(TurnRecord(
        role="user", text=text, audio_started_at=audio_started_at, route=ROUTE,
    ))


async def _reopen(brain, origin: dict | None) -> None:
    """Put the flow back at the question the taken-back turn answered, so the
    caller's new words are read there."""
    if origin is None or brain._workflows is None:
        return
    name, previous_active, turn_text = origin["marker"]
    try:
        rolled = await brain._workflows.rollback_last_turn(
            session_id=brain._recorder.session_id, workflow_name=name, user_text=turn_text,
        )
    except Exception:  # noqa: BLE001 — a failed rewind leaves the turn to the router
        rolled = False
    if not rolled:
        return
    brain._active_workflow = previous_active
    brain._pending_workflow_question = origin["question"]
    for name_ in _ORIGIN_FIELDS[1:]:
        setattr(brain, "_pending_" + name_, origin[name_])
    brain._unheard_reply = None
    consent_evidence.flow_reopened(brain)
    brain._recorder.add_event("workflow_reopened_after_transfer_withdrawn", workflow=name)


async def _ask(brain, transfer: PendingTransfer) -> bool:
    """One short question. While its answer is awaited no transfer is armed,
    so the silence ladder and every other rule of an open call apply."""
    _stop(transfer)
    transfer.token = 0
    transfer.played = transfer.held = False
    brain._transfer_requested = False
    brain._pending_controls = []
    brain._begin_reply_tracking()
    record = await brain._say(canned("transfer_confirm", brain._conversation_language))
    if record is None:
        return False
    transfer.question = record.text
    brain._recorder.add_event("transfer_confirmation_asked")
    brain._arm_silence_timer()
    return True


async def caller_turn(brain, text: str, audio_started_at: float | None) -> bool:
    """Read what the caller said before the transfer left. True when the turn
    was answered here; False gives it to the normal turn path (nothing was
    pending, or the transfer was taken back and the words are read there)."""
    transfer = brain._transfer
    if transfer is None or brain._closing:
        return False
    reading = _read(text, brain)
    asked = bool(transfer.question)
    if reading == "no" or (asked and not (
        reading == "yes" and brain._last_bot_reply == transfer.question
    )):
        withdraw(brain, "caller_refused" if reading == "no" else "not_confirmed")
        await _reopen(brain, transfer.origin)
        return False
    _record(brain, text, audio_started_at)
    brain._interrupted_reply = None
    brain._caller_cut_reply = False
    await brain._cancel_generation("new_turn")
    if brain._transfer is not transfer:
        return True
    if asked:
        transfer.question, transfer.confirmed = "", True
        transfer.announcements = _MAX_ANNOUNCEMENTS - 1
        brain._transfer_requested = True
        brain._pending_controls = [transfer.payload]
        brain._disarm_silence_timer()
        brain._recorder.add_event("transfer_confirmed")
        await _go_on(brain, transfer)
    elif reading in ("yes", "reaction") or transfer.confirmed:
        brain._recorder.add_event("transfer_kept", after=reading)
        await _go_on(brain, transfer)
    elif not await _ask(brain, transfer):
        withdraw(brain, "not_confirmed")
        await _reopen(brain, transfer.origin)
    return True
