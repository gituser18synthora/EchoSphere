"""Opening workflow entry decisions with the per-call identity re-ask on and off."""
from .cases import _case


OPENING_CONFIRMATION = {"name": "opening_confirmation", "samples": ["haan"], "route": "workflow:wf-x",
                        "confidence_threshold": 0.7, "fallback_behavior": "clarify"}
OPENING_REPLY = {"name": "opening_reply", "samples": ["zzqq"], "route": "workflow:wf-x",
                 "confidence_threshold": 0.7}
OPENING_REPROMPT = dict(OPENING_CONFIRMATION, name="opening_reply")


def entry_case(name, text, *, enabled=True, intent=None, signal="affirm",
               decision="ambiguous", action="ask_identity_confirmation",
               state=None, engine="decision", policy=False, entry=OPENING_CONFIRMATION):
    settings = dict(state or {})
    if enabled:
        settings["reask_before_entry"] = True
    return _case(
        name, text, "english" if text in {"sorry", "I am on the line"} else "roman_hinglish",
        "short_answer", state=settings, engine=engine, policy=policy,
        intents=[dict(entry)],
        decision={"intent": intent, "signal": signal, "decision": decision, "scope": "in_scope",
                  "confidence": 0.98, "next_action": action},
    )


CASES = [
    entry_case("affirm_entry_on", "haan boliye"),
    entry_case("affirm_entry_off", "haan boliye", enabled=False),
    entry_case("intent_entry_on", "sorry", entry=OPENING_REPLY, intent="opening_reply", signal=None),
    entry_case("intent_entry_off", "sorry", entry=OPENING_REPLY, intent="opening_reply", signal=None, enabled=False),
    entry_case("intent_entry_reprompt_on", "sorry", entry=OPENING_REPROMPT, intent="opening_reply", signal=None),
    entry_case("model_affirm_entry_on", "I am on the line"),
    entry_case("model_affirm_entry_off", "I am on the line", enabled=False),
    entry_case("confirmed", "haan boliye", decision="confirmed", action="continue_workflow"),
    entry_case("other_action", "haan boliye", action="clarify"),
    entry_case("other_decision", "haan boliye", decision="needs_clarification"),
    entry_case("used_once", "haan boliye", state={"entry_reask_used": True}),
    entry_case("engine_failed", "haan boliye", engine="failed"),
    entry_case("after_a_workflow", "sorry", entry=OPENING_REPLY, intent="opening_reply", signal=None,
               state={"workflow_ever_routed": True}),
    entry_case("policy_bot", "haan boliye", policy=True),
    entry_case("other_entry_reason", "haan"),
]
