"""Clause witnesses for early routing, language stamping and policy ownership."""
from __future__ import annotations


def build_cases(make_case) -> list[dict]:
    """Keep each boundary independently observable through real collaborators."""
    cases = []

    def row(name, text, **overrides):
        cases.append(make_case("clause_misc_" + name, text, "english",
                               "short_answer", **overrides))

    row("knowledge_without_runtime_context", "What is your cancellation policy?",
        state={"runtime_context": None})
    row("datetime_context_disabled", "What is today's date?",
        state={"time_context_enabled": False})
    row("own_fact_remains_workflow", "What is my check-in date?", active=True,
        pending="free_text", engine="failed")
    row("datetime_remains_workflow", "What is today's date?", active=True,
        pending="free_text", engine="failed")
    row("language_uses_conversation_fallback", "The technician called me yesterday.",
        state={"last_turn_detected_language": None})
    row("language_preserves_detected_locale", "The technician called me yesterday.",
        state={"last_turn_detected_language": "hi-IN"})
    row("policy_identity_keeps_policy_ownership", "Yes I am Ramesh Kumar",
        policy=True, pending="yes_no", state={
            "last_bot_reply": "Am I speaking with Ramesh Kumar?",
        }, policy_state={"verified": False, "awaiting_identity": True})
    row("policy_preempts_unclear_identity", "I might be the person you are calling",
        policy=True, pending="yes_no", engine="disabled", state={
            "last_bot_reply": "Am I speaking with Ramesh Kumar?",
        }, policy_state={"verified": False, "awaiting_identity": True})
    row("policy_does_not_preempt_question", "Why are you calling me?",
        policy=True, pending="yes_no", engine="disabled", state={
            "last_bot_reply": "Am I speaking with Ramesh Kumar?",
        }, policy_state={"verified": False, "awaiting_identity": True})
    row("policy_fast_path_skips_classifier", "Agent please",
        policy=True, engine="disabled")
    row("identifier_confirmation_precedes_short_answer", "Yes", active=True,
        pending="yes_no", state={
            "pending_identifier_confirmation": True,
            "deterministic_answers": True,
        })
    row("deterministic_answer_telemetry", "Yes", active=True, pending="yes_no",
        state={"deterministic_answers": True}, extra_events=["orchestration_turn"])
    row("fallback_classifier_routes_configured_workflow",
        "Please begin the appointment process", engine="disabled", intents=[{
            "name": "schedule_visit", "samples": ["book visit"],
            "route": "workflow:wf-new", "confidence_threshold": .7,
        }], classifier={"intent": "schedule_visit", "signal": None,
                        "confidence": .95})
    return cases
