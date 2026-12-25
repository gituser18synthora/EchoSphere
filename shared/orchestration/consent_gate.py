"""Whether a caller turn carries the caller's consent to be transferred.

A flow opts in on its handover step::

    "consent": {"confirm": "<hub that asks one short question>",
                "question": "<step that answers a question first>",   # optional
                "unconfirmed": "<where an unclear reply to that hub goes>",
                "minConfidence": 0.85}                                 # optional

Without the key a handover is reached exactly as before.

With it, a hub answer that leads to the handover is carried out only when the
consent is CLEAR. No single reader decides that: the flow's own words, the
plain yes/no reading, the decision model's choice and what the delivery layer
knows about the audio (was the offer heard, is this the caller's voice, was
the call already closed once) have to agree.

clear, one of
    * a plain yes, said after the offer was heard, not contradicted by the
      decision;
    * the caller's own request in the words the flow's author listed for it,
      said after the offer was heard, and the decision read it the same way.

never clear
    * words the delivery layer could not attribute to the caller, or said
      before the offer had been heard;
    * the first answer after the flow was reopened behind a closing line;
    * a yes or a request mixed with a no, or with the words of an answer
      that ends the call ("already done", "call me later"). A question added
      to the caller's own request ("put me through, which doctor is it?")
      takes nothing away from the request.

What is not clear is not refused either. Words that literally give another
answer ("already done", "call me later", "where is the clinic?") take that
answer's connection; a question is answered first when the flow names a step
for it; everything else gets the one short question of ``confirm``. An
unclear reply to that question goes to ``unconfirmed``: it is asked once.
"""

from __future__ import annotations

from dataclasses import dataclass

from shared.orchestration.ask_resolution import _BARE_NO_WORDS, _BARE_TOKEN_SPLIT
from shared.orchestration.deterministic_answers import yes_no_polarity
from shared.orchestration.router import looks_like_question

DEFAULT_MIN_CONFIDENCE = 0.85


@dataclass(frozen=True)
class Verdict:
    clear: bool
    reason: str
    to: str | None = None          # where an unclear turn goes; None = stay on the chosen path


def rule(node_config: dict | None, node_ids) -> dict | None:
    """The validated ``consent`` rule of a handover step, or None."""
    raw = (node_config or {}).get("consent")
    if not isinstance(raw, dict):
        return None
    confirm = str(raw.get("confirm") or "").strip()
    if not confirm or confirm not in node_ids:
        return None
    found = {"confirm": confirm, "minConfidence": DEFAULT_MIN_CONFIDENCE}
    for key in ("question", "unconfirmed"):
        target = str(raw.get(key) or "").strip()
        if target and target in node_ids:
            found[key] = target
    value = raw.get("minConfidence")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 <= float(value) <= 1.0:
        found["minConfidence"] = float(value)
    return found


def request_words(hits: list[tuple[str, str]], target: str) -> tuple[list[str], list[tuple[str, str]]]:
    """Split the flow's own words found in a reply: those of a connection
    into the handover (the caller's request) and those of any other
    connection (another answer), longest first."""
    request = sorted({token for token, to in hits if to == target}, key=len, reverse=True)
    other = sorted({(token, to) for token, to in hits if to != target}, key=lambda hit: len(hit[0]), reverse=True)
    return request, other


def judge(
    *, text: str, hub: str, target: str, gate: dict, hits: list[tuple[str, str]],
    requested_to: str | None, signal: str | None, evidence: dict | None, ends=(),
) -> Verdict:
    """Read one turn that the flow would answer with the handover ``target``.

    ``hits``: the specific words of the hub's connections found in the reply,
    as ``(word, where that connection leads)``. ``requested_to``: where the
    option named by the decision leads (None = it named none). ``ends``: the
    steps that end the call. ``evidence``:
    what the delivery layer knows (``heard``, ``voice``, ``reopened``,
    ``confidence``, ``decided``); a missing key counts against consent.
    """
    evidence = evidence or {}
    confirm = gate["confirm"]
    unclear_to = gate.get("unconfirmed") if hub == confirm else confirm

    def unclear(reason: str, to: str | None = None) -> Verdict:
        return Verdict(False, reason, to or unclear_to)

    if evidence.get("voice") is False:
        return unclear("not_the_caller")
    if evidence.get("reopened") and hub != confirm:
        # Brought back to a question the call had left: asked once more,
        # and the answer to that question is then read like any other.
        return unclear("after_closing")
    request, other = request_words(hits, target)
    asks = "?" in text or looks_like_question(text)
    polarity = None if "?" in text else yes_no_polarity(text, with_thanks=True)
    # A no-word inside the caller's own request, as the flow's author wrote
    # it ("put me through, won't you"), belongs to the request.
    rest = (text or "").lower()
    for token in request:
        rest = rest.replace(token.lower(), " ")
    says_no = any(word in _BARE_NO_WORDS for word in _BARE_TOKEN_SPLIT.split(rest) if word)
    if other and not request and polarity != "yes":
        # The caller's own words give another answer: it is taken, whatever
        # the decision made of the turn.
        return Verdict(False, "other_answer", other[0][1])
    if asks and not request:
        return unclear("question", gate.get("question") if hub != confirm else None)
    if any(to in ends for _, to in other) or (says_no and polarity != "yes"):
        return unclear("mixed_answer")
    if not evidence.get("heard"):
        return unclear("offer_not_heard")
    decided = bool(evidence.get("decided"))
    confidence = evidence.get("confidence")
    if polarity == "yes":
        if requested_to is not None and requested_to != target:
            return unclear("decision_disagrees")
        return Verdict(True, "plain_yes")
    if request:
        agrees = requested_to == target or (requested_to is None and signal in ("affirm", "agent_request"))
        if not decided or not agrees:
            return unclear("request_not_confirmed")
        if not isinstance(confidence, (int, float)) or float(confidence) < gate["minConfidence"]:
            return unclear("low_confidence")
        return Verdict(True, "own_request")
    return unclear("no_clear_words")
