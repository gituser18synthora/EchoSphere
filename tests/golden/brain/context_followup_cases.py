"""Clause-decisive inputs for context follow-up and ambiguous workflow answers.

Each row changes one boundary of the real router/schema collaboration. These
extend the original table without changing any previously recorded input.
"""
from copy import deepcopy


_FRAME = {
    "original_question": "Where did it happen?",
    "clarification_question": "Do you mean the technician's visit or the complaint rejection?",
    "business_question": "Did a technician call or visit?",
}


def build_cases(make_case):
    """Return fresh rows through the existing characterization case builder."""
    rows = []

    def followup(name, text="I meant the technician's visit", **overrides):
        values = {
            "active": True,
            "pending": "yes_no",
            "decision": {
                "signal": None, "scope": "in_scope", "confidence": .95,
                "next_action": "answer",
            },
            "state": {
                "pending_context_clarification": deepcopy(_FRAME),
                "last_bot_reply": _FRAME["clarification_question"],
            },
        }
        values.update(overrides)
        row = make_case("clause_followup_" + name, text, "english", "short_answer", **values)
        rows.append(row)
        return row

    # A retained referent question cannot keep owning the turn once the
    # workflow is absent, or when the collections policy owns understanding.
    followup("no_active_workflow", active=False)
    followup("collections_policy", policy=True)

    # These real router routes bypass decision understanding, but must also
    # bypass the paused referent clarification.
    for name, text in (
        ("repeat_control", "Please repeat that"),
        ("human_handoff", "Connect me to a human agent"),
        ("sensitive_disclosure", "My OTP is 123456"),
    ):
        followup(name, text)

    # Semantically supplied signals are independent of the caller's surface
    # wording. Explicit hold wording corroborates hold without model trust.
    for signal, text in (
        ("hold", "Please wait a minute"),
        ("wrong_person", "I meant the technician's visit"),
    ):
        followup(signal + "_signal", text, decision={
            "signal": signal, "scope": "in_scope", "confidence": .95,
            "next_action": "answer",
        })

    tool_intents = [{
        "name": "booking_status", "samples": ["Check my booking status"],
        "route": "tool:check_booking_status", "confidence_threshold": .7,
    }]
    followup("configured_tool", intents=tool_intents, decision={
        "intent": "booking_status", "signal": None, "scope": "in_scope",
        "confidence": .95, "next_action": "answer",
    })
    followup("advisory_tool_request", decision={
        "signal": None, "scope": "in_scope", "confidence": .95,
        "next_action": "answer", "tool_request": "check_booking_status",
    })

    for action in ("end_call", "escalate_to_human"):
        followup("requested_" + action, decision={
            "signal": None, "scope": "in_scope", "confidence": .95,
            "next_action": action,
        })

    # Failure leaves both classification and decision absent. All optional
    # collaborator guards in the follow-up block must short-circuit safely.
    followup("failed_engine", engine="failed")
    followup("disabled_engine", engine="disabled", classifier={
        "signal": None, "confidence": .95,
    })
    followup("presence_answer_to_context_question", "Yes", decision={
        "signal": "question", "scope": "in_scope", "confidence": .95,
        "context_question": True, "next_action": "answer",
    })

    # The follow-up route is CHAT after rewriting. An off-goal decision is
    # intentionally retained, so its ambiguity must not be misapplied as a
    # workflow answer merely because a workflow is paused underneath it.
    followup("off_goal_ambiguous", decision={
        "signal": None, "scope": "out_of_scope", "confidence": .95,
        "next_action": "redirect_to_goal", "needs_clarification": True,
    })

    for outcome in ("ambiguous", "needs_clarification"):
        rows.append(make_case(
            "clause_workflow_answer_" + outcome + "_with_signal",
            "The technician visited yesterday afternoon", "english", "short_answer",
            active=True, pending="date", decision={
                "decision": outcome, "signal": "affirm", "scope": "in_scope",
                "confidence": .95, "next_action": "continue_workflow",
            },
        ))

    rows.append(make_case(
        "clause_workflow_answer_no_active_workflow",
        "Review the service report", "english", "short_answer",
        intents=[{
            "name": "service_report", "samples": ["Review the service report"],
            "route": "workflow:wf-review", "confidence_threshold": .7,
        }], decision={
            "intent": "service_report", "signal": "affirm", "scope": "in_scope",
            "confidence": .95, "needs_clarification": True,
            "next_action": "answer",
        },
    ))
    rows.append(make_case(
        "clause_workflow_answer_context_question",
        "Did you mean the technician's visit?", "english", "question",
        active=True, pending="date", decision={
            "signal": "question", "scope": "in_scope", "confidence": .95,
            "context_question": True, "needs_clarification": True,
            "next_action": "answer",
        },
    ))
    return rows
