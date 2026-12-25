"""A closing line that ends the call.

A flow opts in on its start node (``"finalClose": true``). Without the key a
finished flow keeps the conversation it had: questions after the goodbye are
answered, and a changed answer walks the flow again.

With it, the closing line is the end of the call:

* whatever the caller says over or after it is written down and never
  answered: a hello, a yes, an echo, a late transcript or a decision that was
  still on its way cannot bring the call back;
* a closing line cut in its first words is spoken once more, then the call
  ends behind it;
* a closing that keeps being interrupted still ends: the speaking time of
  the line plus a margin after it first began, at the latest;
* one thing may bring the call back, once: the caller asking for the transfer
  in the words the flow's author listed for that request. The turn is then
  read as usual, and the flow confirms before anything is transferred (the
  consent gate treats every turn after a closing as unconfirmed).
"""

from __future__ import annotations

import asyncio

from voice_runtime import closing_lifecycle
from voice_runtime.recording import TurnRecord

ROUTE = "closing_final"
_CHARS_PER_SECOND = 12.0
# After the closing line first began: its speaking time plus this.
_MARGIN_S = 6.0
# A request to come back is being read: the end waits this much longer.
_REQUEST_MARGIN_S = 8.0
# A replayed line is given this long to finish before the call ends anyway.
_REPLAY_WAIT_S = 8.0
# Cut before this share of the line had played: the caller has not heard it.
_HEARD_SHARE = 0.6
_POLL_S = 0.1


def declared(brain, result: dict) -> None:
    """Learn from a flow's result that its closing lines are final."""
    final = result.get("closeFinal")
    if not isinstance(final, dict):
        return              # a result that says nothing changes nothing (see _state for another flow)
    state = vars(brain).setdefault("_final_close", {"asked_back": False, "replayed": False, "task": None})
    state["words"] = [str(word) for word in final.get("requestWords") or []]
    state["workflow"] = result.get("workflowId")


def _state(brain) -> dict | None:
    state = vars(brain).get("_final_close")
    if (state is None or brain._closing or brain._transfer_requested or brain._completed_workflow is None
            or brain._completed_workflow != state.get("workflow")      # only the flow that declared it
            or brain._active_workflow is not None or closing_lifecycle.dnc_in_force(brain)):
        return None
    return state


def started(brain) -> None:
    """A closing line was queued: from its first start the end is bounded."""
    state = _state(brain)
    if state is None or state["task"] is not None:
        return
    seconds = len(brain._workflow_farewell_text or "") / _CHARS_PER_SECOND + _MARGIN_S
    state["task"] = brain.create_task(_end(brain, brain._completed_workflow, state, seconds))


def _asks_to_come_back(state: dict, text: str) -> bool:
    from shared.orchestration.workflow_engine import _token_in

    lowered = (text or "").lower()
    return any(_token_in(word, lowered) for word in state.get("words") or ())


async def caller_turn(brain, text: str, audio_started_at: float | None) -> bool:
    """Words said over or after a final closing line. True when they were
    taken here (the close stands); False leaves the turn to the normal path."""
    state = _state(brain)
    if state is None:
        return False
    if not state["asked_back"] and _asks_to_come_back(state, text):
        state["asked_back"] = True
        state["extra"] = _REQUEST_MARGIN_S
        brain._recorder.add_event("workflow_closing_request_heard", workflow=brain._completed_workflow)
        return False
    await brain._cancel_generation(ROUTE)
    brain._interrupted_reply = None
    brain._caller_cut_reply = False
    brain._pending_level_samples.clear()
    brain._pending_turn_audio.clear()
    brain._pending_language = None
    brain._discard_decision_prefetch(ROUTE)
    brain._recorder.add_turn(TurnRecord(role="user", text=text, audio_started_at=audio_started_at, route=ROUTE))
    brain._recorder.add_event("workflow_closing_kept", workflow=brain._completed_workflow, by="final")
    farewell = brain._workflow_farewell_text
    cut, brain._farewell_cut_played = brain._farewell_cut_played, None
    if (cut is not None and farewell and not state["replayed"]
            and cut < _HEARD_SHARE * len(farewell) / _CHARS_PER_SECOND):
        state["replayed"] = True
        brain._recorder.add_event(
            "workflow_farewell_replayed", workflow=brain._completed_workflow, played_s=round(cut, 2),
        )
        brain._begin_reply_tracking()
        await brain._say(farewell)
    if _state(brain) is state:
        await brain._close_workflow_completed(brain._completed_workflow)
    return True


async def _end(brain, workflow: str, state: dict, seconds: float) -> None:
    """End the call when its closing has not ended it by then. Stops at once
    when the call ended, or when the flow was brought back."""
    waited = replay = 0.0
    while True:
        await asyncio.sleep(_POLL_S)
        waited += _POLL_S
        if _state(brain) is not state or brain._completed_workflow != workflow:
            state["task"] = None
            return
        if state.get("extra"):
            seconds, state["extra"] = seconds + state["extra"], 0.0
        if waited < seconds:
            continue
        if brain._bot_speaking and replay < _REPLAY_WAIT_S:
            replay += _POLL_S
            continue
        break
    brain._recorder.add_event("workflow_closing_forced", workflow=workflow)
    await brain._cancel_generation(ROUTE)
    state["task"] = None
    if _state(brain) is not state or brain._completed_workflow != workflow:
        return
    brain._cancel_workflow_close("final")
    pending = closing_lifecycle.reserve_fence(brain, workflow)
    # Committed before the first await, as an ordinary close is.
    brain._pending_workflow_close = None
    brain._closing = True
    brain._disarm_silence_timer()
    await closing_lifecycle.commit(brain, pending)
