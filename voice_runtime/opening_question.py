"""A question about the call as the caller's FIRST reply, for a flow that
asked to read it.

Before any workflow has run on a call, "who is this?" or "where are you
calling from?" is answered outside the flow: the flow has not started, and
nothing it would say can follow that answer. That remains the rule for every
flow.

A flow whose first hub answers the call's opening line (``answersOpening``)
may also set ``answersOpeningQuestions: true`` on that hub. The question then
enters the flow as its first reply and the hub's own edges read it, like any
other first reply. The flow can so answer with its own line (who is calling
and why, in one turn) and it knows afterwards that it has said so. A question
about the call that comes later, inside the flow, pauses the flow as before.

Nothing here applies to a flow that does not declare it, and nothing here is
decided from the caller's words: the question is the decision's
``context_question``, the flow is the bot's configured opening flow.
"""
from __future__ import annotations

from shared.orchestration.router import RouteDecision, RouteKind

# Route reason of such a turn.
REASON = "opening_context_question_workflow"


def flows(brain) -> set[str]:
    """The flows of this call known to have declared it (kept on the call)."""
    return vars(brain).setdefault("_flow_opening_questions", set())


def learned(brain, name: str, declared: dict) -> dict:
    """Note what the engine reported for the flow ``name``; returns it."""
    if declared.get("openingQuestions") is True:
        flows(brain).add(name)
    return declared


def entry(brain) -> tuple[str, str] | None:
    """(intent name, workflow) the question enters: only before any workflow
    has run on the call, and only for the opening flow that declared it. None
    otherwise, also while the declaration is not known yet: the question is
    then answered outside the flow, as for every flow that declares nothing."""
    if (brain._workflow_ever_routed or brain._active_workflow is not None
            or brain._completed_workflow is not None or brain._workflows is None):
        return None
    opening = brain._router.affirm_entry
    if opening is None or opening[1] not in flows(brain):
        return None
    return opening


def route(brain, classification) -> RouteDecision | None:
    """The route of a question about the call asked before the flow started,
    when it enters the opening flow; None for the ordinary answer."""
    opening = entry(brain)
    if opening is None:
        return None
    return RouteDecision(
        kind=RouteKind.WORKFLOW, intent=opening[0], action=opening[1],
        confidence=classification.confidence, reason=REASON, signal="question",
    )


def pauses(decision, classification) -> bool:
    """Whether this workflow turn pauses the flow for a question about the
    call. The turn that enters the opening flow does not: it is that flow's
    first reply, and there is no step yet that it could pause."""
    return bool(
        classification is not None and classification.context_question
        and decision.reason != REASON
    )
