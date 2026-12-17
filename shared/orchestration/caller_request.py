"""Bind a model's proposed call-control request to the current caller turn."""
from __future__ import annotations

import unicodedata
from typing import Callable, NamedTuple

from .decision_schema import CALLER_REQUEST_KINDS, SCOPE_INJECTION, ConversationDecision
from .hold_intent import hold_counter_evidence
from .router import hangup_negated, not_now_call_request


class RequestReading(NamedTuple):
    kind: str
    accepted: bool
    reason: str


class TurnRequests(NamedTuple):
    caller: RequestReading
    action: str | None
    reason: str

    @property
    def waiting(self) -> bool:
        return self.action == "hold"

    def signal_for(self, signal: str | None) -> str | None:
        if self.waiting:
            return "hold"
        return None if self.action == "invite" else signal

    def for_reopening(self, decision: ConversationDecision | None) -> ConversationDecision | None:
        """Keep the post-goodbye choice local to this turn and out of model JSON."""
        if decision is None:
            return None
        reopened = decision.model_copy()
        reopened._closing_requests = self
        return reopened


def call_control_phrase(action: str | None, floor_kind: str = "") -> str:
    if action == "invite":
        return "invite_ask" if floor_kind == "ask" else "invite_speak"
    return "ack"


def _comparable(text: str) -> str:
    # Preserve vowel signs and other combining marks in every script.
    folded = unicodedata.normalize("NFC", text).casefold()
    spaced = "".join(" " if unicodedata.category(c).startswith("P") else c for c in folded)
    return " ".join(spaced.split())


def read_caller_request(decision: ConversationDecision | None, text: str) -> RequestReading:
    """Return the named request and the first failed check, without the quote."""
    request = decision.caller_request if decision is not None else None
    if request is None or request.kind not in CALLER_REQUEST_KINDS:
        return RequestReading("", False, "none")

    kind = request.kind
    evidence = _comparable(request.evidence)
    if not evidence or evidence not in _comparable(text):
        return RequestReading(kind, False, "evidence_not_in_turn")
    # A permanent refusal can also answer an offer to call back.
    if kind == "stop_calling":
        wrong_target = request.about in ("", "other")
    else:
        wrong_target = request.about != "this_call"
    if wrong_target:
        return RequestReading(kind, False, f"about_{request.about or 'empty'}")
    if kind != "wait" and not request.explicit:
        return RequestReading(kind, False, "bare_request")
    if decision.scope == SCOPE_INJECTION:
        return RequestReading(kind, False, "injection_attempt")
    if decision.needs_clarification:
        return RequestReading(kind, False, "needs_clarification")
    if decision.confidence < 0.6:
        return RequestReading(kind, False, "low_confidence")
    if kind in ("end_call", "wait") and decision.signal == "callback":
        return RequestReading(kind, False, "callback_signal")
    if kind == "end_call":
        if decision.signal == "hold":
            return RequestReading(kind, False, "hold_signal")
        # The fast path's report guard also matches first-person insistence.
        # Leave speaker attribution to the decision, but always veto negation.
        if hangup_negated(text):
            return RequestReading(kind, False, "negated")
    elif kind == "wait":
        counter = hold_counter_evidence(text)
        if counter is not None:
            return RequestReading(kind, False, f"counter_{counter}")
    elif not_now_call_request(text):
        return RequestReading(kind, False, "not_now")
    return RequestReading(kind, True, "accepted")


def floor_requested(decision: ConversationDecision | None, *, add_event: Callable | None = None) -> bool:
    """An announcement yields the floor only if there is no question to answer."""
    if decision is None:
        return False
    if not decision.floor_request:
        reason = "not_requested"
    elif decision.signal == "question":
        reason = "question_signal"
    elif decision.next_action == "answer_from_knowledge":
        reason = "answer_from_knowledge"
    elif decision.scope == SCOPE_INJECTION:
        reason = "injection_attempt"
    elif decision.needs_clarification:
        reason = "needs_clarification"
    elif decision.confidence < 0.6:
        reason = "low_confidence"
    else:
        reason = "accepted"
    accepted = reason == "accepted"
    if add_event is not None and "floor_request" in decision.model_fields_set:
        add_event("floor_request", accepted=accepted, reason=reason)
    return accepted


def read_turn_requests(
    decision: ConversationDecision | None, text: str, add_event: Callable, *, after_goodbye: bool = False,
) -> TurnRequests:
    """Read and record both proposals once, even when a close reopens."""
    if decision is not None and decision._closing_requests is not None:
        return decision._closing_requests
    caller = read_caller_request(decision, text)
    if caller.kind:
        add_event("caller_request", request=caller.kind, accepted=caller.accepted,
                  reason=caller.reason, signal=decision.signal)
    floor = floor_requested(decision, add_event=add_event)
    kind = caller.kind if caller.accepted else None
    if kind == "stop_calling":
        return TurnRequests(caller, "do_not_call", "caller_request_stop_calling")
    # After a goodbye the caller gets to speak even if the model also
    # proposed ending the call. In ordinary conversation an explicit end wins.
    if floor and (after_goodbye or kind != "end_call"):
        return TurnRequests(caller, "invite", "floor_request")
    if kind == "end_call":
        return TurnRequests(caller, "hangup", "caller_request_end_call")
    if kind == "wait":
        return TurnRequests(caller, "hold", "caller_request_wait")
    return TurnRequests(caller, None, "")
