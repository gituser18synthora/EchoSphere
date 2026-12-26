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
    * a yes word beside the caller's own request and nothing else ("हाँ
      करवाइए"), on the same terms;
    * the caller's own request in the words the flow's author listed for it,
      said after the offer was heard, and the decision read it the same way
      (at the confirming question it need not be as sure: the caller is
      answering a second time).

never clear
    * words the delivery layer could not attribute to the caller, or said
      before the offer had been heard;
    * words far quieter than the caller's voice (``quiet``): they get the
      confirming question;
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
from shared.orchestration.deterministic_answers import hello_only, yes_no_polarity
from shared.orchestration.router import looks_like_question

DEFAULT_MIN_CONFIDENCE = 0.85
# At the confirming question the caller answers a second time: their own
# request there needs the decision to read it the same way, not to be as sure.
DEFAULT_CONFIRM_MIN_CONFIDENCE = 0.5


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
    found["confirmMinConfidence"] = DEFAULT_CONFIRM_MIN_CONFIDENCE
    for key in ("minConfidence", "confirmMinConfidence"):
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 <= float(value) <= 1.0:
            found[key] = float(value)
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
    requested_to: str | None, signal: str | None, evidence: dict | None, ends=(), leaning: bool = False,
) -> Verdict:
    """Read one turn that the flow would answer with the handover ``target``.

    ``hits``: the specific words of the hub's connections found in the reply,
    as ``(word, where that connection leads)``. ``requested_to``: where the
    option named by the decision leads (None = it named none). ``ends``: the
    steps that end the call. ``evidence``:
    what the delivery layer knows (``heard``, ``voice``, ``reopened``,
    ``confidence``, ``decided``); a missing key counts against consent.
    ``leaning``: no reading placed the reply and the flow brought it here
    only because something in it agrees ("हेलो। हाँ।", or "जी, डॉक्टर।" with
    no decision): never clear, it gets the confirming question.
    """
    evidence = evidence or {}
    confirm = gate["confirm"]
    unclear_to = gate.get("unconfirmed") if hub == confirm else confirm

    def unclear(reason: str, to: str | None = None) -> Verdict:
        return Verdict(False, reason, to or unclear_to)

    if evidence.get("voice") is False:
        return unclear("not_the_caller")
    if evidence.get("reopened") and (hub != confirm or evidence.get("came_back")):
        # Brought back to a question the call had left: asked once more,
        # and the answer to that question is then read like any other. The
        # same when the question it came back to is the confirming one: the
        # words that brought the call back do not also answer it.
        return Verdict(False, "after_closing", confirm)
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
    if leaning:
        return unclear("leaning_yes")
    if evidence.get("quiet") and hub != confirm:
        # Words far quieter than the caller's voice, in answer to the offer:
        # possibly the caller, possibly the room. Asked, never assumed.
        return unclear("quiet_voice")
    decided = bool(evidence.get("decided"))
    confidence = evidence.get("confidence")
    # A yes word beside the caller's own request, and nothing else: "हाँ
    # करवाइए", "ठीक है, करवा दीजिए". Two readings of the words agree.
    yes_and_request = bool(request) and "?" not in text and yes_no_polarity(rest, with_thanks=True) == "yes"
    if polarity == "yes" or yes_and_request:
        if requested_to is not None and requested_to != target:
            return unclear("decision_disagrees")
        return Verdict(True, "plain_yes" if polarity == "yes" else "yes_and_request")
    if request:
        # At the confirming question the request alone ("करो।", "जोड़िए।")
        # answers a second time; with other words around it ("व्हाट्सएप
        # करो") it is read as strictly as anywhere.
        beside = " ".join(word for word in _BARE_TOKEN_SPLIT.split(rest) if word.strip("'."))
        alone = not beside or hello_only(beside)        # a hello beside it is not another word
        if not decided and hub == confirm and alone and not asks:
            # No decision read the turn (the model failed or ran out of
            # time). The caller was asked the one short question and answers
            # it with the request itself, word for word as the author wrote
            # it: a goodbye here would lose a caller who asked twice.
            return Verdict(True, "request_to_confirm")
        agrees = requested_to == target or (requested_to is None and signal in ("affirm", "agent_request"))
        if not decided or not agrees:
            return unclear("request_not_confirmed")
        floor = (gate.get("confirmMinConfidence", DEFAULT_CONFIRM_MIN_CONFIDENCE)
                 if hub == confirm and alone else gate["minConfidence"])
        if not isinstance(confidence, (int, float)) or float(confidence) < floor:
            return unclear("low_confidence")
        return Verdict(True, "own_request")
    return unclear("no_clear_words")
