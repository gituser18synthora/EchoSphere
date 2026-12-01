"""Independent witnesses for hold corroboration and wording recovery clauses.

Each row uses the real router, decision validation and intent pipeline.  The
malformed classifier payloads deliberately exercise its documented regex
fallback, rather than substituting a synthetic classification object.
"""
from __future__ import annotations


def build_cases(make_case) -> list[dict]:
    """Append focused cases without changing the existing characterization rows."""
    def row(name, text, *, engine="decision", policy=False, decision=None,
            classifier=None, trust=False):
        extras = {
            "engine": engine, "policy": policy, "active": True,
            "pending": "free_text", "state": {"hold_trust_decision": trust},
        }
        if decision is not None:
            extras["decision"] = decision
        if classifier is not None:
            extras["classifier"] = classifier
        return make_case("clause_hold_" + name, text, "english", "hold", **extras)

    hold = {"signal": "hold", "scope": "in_scope", "confidence": .95,
            "next_action": "answer"}
    unlabelled = {"signal": None, "scope": "in_scope", "confidence": .95,
                  "next_action": "answer"}
    return [
        row("counter_without_wording", "I have no time", decision=dict(hold), trust=True),
        row("counter_with_wording", "Please give me some time; I have no time",
            decision=dict(hold), trust=True),
        row("classifier_cannot_be_trusted", "I am considering the details carefully",
            engine="disabled", classifier={"signal": "hold", "confidence": .95},
            trust=True),
        row("question_cannot_be_trusted", "Is this appropriate?",
            decision=dict(hold), trust=True),
        row("wording_only_requires_no_policy", "thoda time dijiye",
            engine="failed", policy=True),
        row("wording_only_preserves_model_reading",
            "Please give me some time so that I can check", decision=unlabelled),
        row("wording_only_preserves_classifier_reading",
            "Please give me some time so that I can check", engine="disabled",
            classifier={"signal": None, "confidence": .95}),
        row("wording_regex_question", "Can you give me some time so that I can check?",
            engine="disabled", classifier=[]),
        row("wording_regex_unlabelled", "Please give me some time so that I can check",
            engine="disabled", classifier=[]),
        row("wording_regex_callback", "Call me later; please give me some time",
            engine="disabled", classifier=[]),
    ]
