"""Decisive inputs for the clarification-to-business return condition.

The common row satisfies every independent return requirement. Each variation
then withholds one requirement, using the real decision schema and router.
"""

from copy import deepcopy


def build_cases(make_case):
    """Build additive case rows without importing the main case table."""
    frame = {
        "original_question": "Where did it happen?",
        "clarification_question": "Do you mean the technician's visit or the complaint rejection?",
        "business_question": "Did a technician call or visit?",
    }
    text = "The technician called me yesterday."
    decision = {
        "signal": "affirm", "scope": "in_scope", "confidence": .99,
        "next_action": "continue_workflow",
    }
    cases = []

    def add(label, *, utterance=text, decision_changes=None, **changes):
        payload = deepcopy(decision)
        payload.update(decision_changes or {})
        row = make_case(
            "review_context_return_" + label, utterance, "english", "short_answer",
            active=True, pending="yes_no", decision=payload,
            state={
                "pending_context_clarification": deepcopy(frame),
                "last_bot_reply": frame["clarification_question"],
            },
        )
        row.update(changes)
        cases.append(row)

    add("inactive_workflow", active=False)
    add("collections_policy", policy=True)
    add("out_of_scope", decision_changes={"scope": "out_of_scope"})
    add("injection_scope", decision_changes={"scope": "injection_attempt"})
    add("needs_clarification", decision_changes={"needs_clarification": True})
    add("answer_action", decision_changes={"next_action": "answer"})
    add("advisory_tool_request", decision_changes={"tool_request": "check_booking_status"})
    # Every listed signal is independent of the caller's surface wording.
    # The hold example supplies the corroboration the real runtime requires.
    for signal in ("question", "wrong_person"):
        add("signal_" + signal, decision_changes={"signal": signal})
    add(
        "signal_hold", utterance="Please give me some time so that I can check",
        decision_changes={"signal": "hold"},
    )
    add("question_wording", utterance="The technician called me yesterday?")
    return cases
