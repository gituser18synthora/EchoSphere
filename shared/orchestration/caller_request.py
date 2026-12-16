"""Bind a model's proposed call-control request to the current caller turn."""
from __future__ import annotations

import unicodedata
from typing import NamedTuple

from .decision_schema import CALLER_REQUEST_KINDS, SCOPE_INJECTION, ConversationDecision
from .hold_intent import hold_counter_evidence
from .router import hangup_negated, not_now_call_request


class RequestReading(NamedTuple):
    kind: str
    accepted: bool
    reason: str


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
