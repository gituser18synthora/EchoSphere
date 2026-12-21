"""Keep the graph's offer key with the edges saved for rollback and reopening."""
import re

from shared.orchestration import lang
from shared.orchestration.deterministic_answers import yes_no_polarity


class PendingEdges(list):
    def __init__(self, edges, context):
        super().__init__(dict(e) for e in edges if isinstance(e, dict))
        self.context = context


def refresh(brain, text):
    context = getattr(brain._pending_hub_edges, "context", None)
    if not context or not brain._active_workflow:
        return
    graph_key, hub, previous = context["key"]
    code = brain._conversation_language.split("-")[0].lower()
    for candidate in ("te", "ta", "kn", "ml", "gu"):
        if any(c.isalpha() for c in re.findall(f"[{lang.get(candidate).letters}]", text)):
            code = candidate
            break
    if code == previous:
        return
    fields = brain._workflows.refresh_hub(graph_key, hub, code)
    if fields is None:
        return
    # Keep a previously presented menu for the turn that switches back.
    if brain._pending_hub_options and not fields["awaitingOptions"]:
        return
    brain._pending_hub_edges = PendingEdges(fields["awaitingEdges"], fields["hubContext"])
    brain._pending_hub_options = fields["awaitingOptions"]
    brain._pending_hub_plain_yes = fields["awaitingPlainYes"]


def ambiguous(edges, text):
    context = getattr(edges, "context", None)
    if context and context["blocked"]:
        polarity = yes_no_polarity(text, with_thanks=True)
        return {"yes": "affirm", "no": "refusal"}.get(polarity) in context["blocked"]
    return False


def inputs(edges):
    context = getattr(edges, "context", None)
    return {"offer_key": context["key"]} if context else {}


def workflow_signal(edges, signal, decision):
    # A rejected hold cannot silence the call, but its contradictory option
    # is still unsafe evidence for leaving an inferred menu.
    context = getattr(edges, "context", None)
    raw = getattr(decision, "signal", None)
    if context and context["inferred"] and raw in ("hold", "question"):
        return raw
    return signal
