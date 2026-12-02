"""Observable state changes across understanding's awaited boundaries.

Only changed turns are recorded. The companion test removes each wait input
and checks that the same turn without the assignment behaves differently.
"""
from copy import deepcopy


_FRAME = {
    "original_question": "Where did it happen?",
    "clarification_question": "Do you mean the technician's visit or the complaint rejection?",
    "business_question": "Did a technician call or visit?",
}


def build_cases(make_case):
    """Add five decision waits, two classifier waits, and safe-reply entry."""
    rows = []

    def add(name, **overrides):
        values = {
            "active": False,
            "pending": "none",
            "decision": {
                "signal": None, "scope": "in_scope", "confidence": .95,
                "next_action": "answer",
            },
        }
        values.update(overrides)
        row = make_case(
            "wait_" + name, "I meant another event", "english", "short_answer",
            **values,
        )
        rows.append(row)
        return row

    def context_setup():
        return {
            "active": True,
            "pending": "yes_no",
            "state": {
                "pending_context_clarification": deepcopy(_FRAME),
                "last_bot_reply": _FRAME["clarification_question"],
            },
        }

    add(
        "decision_active_workflow_clear", **context_setup(),
        decision_wait_state={"_active_workflow": None},
    )
    add(
        "decision_conversation_language_switch",
        state={"last_turn_detected_language": None},
        decision_wait_state={"_conversation_language": "hi-IN"},
    )
    add(
        "decision_detected_language_switch",
        decision_wait_state={"_last_turn_detected_language": "hi-IN"},
    )
    add(
        "decision_context_clarification_clear", **context_setup(),
        decision_wait_state={"_pending_context_clarification": None},
    )
    add(
        "decision_workflow_entry_permission",
        state={"workflow_ever_routed": False},
        intents=[{
            "name": "opening_confirmation", "samples": ["haan"],
            "route": "workflow:wf-x", "confidence_threshold": .7,
            "fallback_behavior": "clarify",
        }],
        decision_wait_state={"_workflow_ever_routed": True},
    )

    for name, attribute in (
        ("active_workflow_clear", "_active_workflow"),
        ("context_clarification_clear", "_pending_context_clarification"),
    ):
        add(
            "classifier_" + name, **context_setup(), engine="disabled",
            classifier={"signal": None, "confidence": .95},
            classifier_wait_state={attribute: None},
        )

    rows.append(make_case(
        "wait_guardrail_safe_reply_entry",
        "My card number is 4111 1111 1111 1111", "english", "guardrail",
        record_say_entry=True,
    ))
    return rows
