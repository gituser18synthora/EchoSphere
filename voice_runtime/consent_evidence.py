"""What the delivery layer knows about a caller turn, for a flow whose
handover asks for consent (``shared.orchestration.consent_gate``).

The flow decides from the caller's words; only this layer knows about the
audio. Four facts go with the turn:

``heard``     the question the caller is answering was heard: its step played
              to its end at least once (as the flow's own line, or as the
              question spoken again after the assistant answered something),
              and this turn's words were not spoken before the question had
              begun, over its first moments, or over a line that never played;
``voice``     False when the words are the bot's own sentence coming back, or
              read like an automated line with nobody established on the call;
``reopened``  the call had already been closed, or a transfer taken back, and
              the flow was brought back to this question;
``decided``, ``confidence``  the decision model read this very turn, and how
              sure it was.
``quiet``     (only when True) the turn is one short yes far quieter than the
              caller's voice, which the background guard let through for
              the confirming question (``voice_runtime.quiet_answer``).

Nothing here is passed for a flow that does not declare the gate.
"""

from __future__ import annotations

import logging

from voice_runtime import answer_evidence, automated_line

logger = logging.getLogger(__name__)


def declared(brain, result: dict) -> None:
    """Learn from a flow's result that its handover asks for consent, and
    write down what the rule made of this turn."""
    if result.get("consentGate"):
        vars(brain)["_consent_gate"] = True
        vars(brain)["_consent_confirm"] = {str(node) for node in result.get("consentConfirm") or ()}
        vars(brain)["_consent_words"] = [str(word) for word in result.get("consentWords") or ()]
    verdict = result.get("consentVerdict")
    if isinstance(verdict, dict):
        brain._recorder.add_event("consent_gate", **verdict)
    reply, hub = result.get("reply"), result.get("hubNode")
    if (vars(brain).get("_consent_gate") and hub and reply and not result.get("spokenNodes")
            and reply in (result.get("nodePrompt"), result.get("nodeResumePrompt"))):
        # The flow asks its waiting question once more (after a "hello?" or
        # a "go on"): a line of the flow that names no step of its own.
        vars(brain)["_consent_resumed"] = str(hub)


def unheard_taken(brain, record: dict | None) -> None:
    """The unheard-reply record of the turn now being read, whatever the
    rules for repeating the reply make of it."""
    vars(brain)["_consent_unheard"] = (brain._turn_counter, record)


def decision_read(brain, text: str, decision) -> None:
    """The decision that read this turn (None = no model read it)."""
    vars(brain)["_consent_decision"] = (text, decision)


def flow_reopened(brain) -> None:
    """The flow was put back at a question it had already left: after a
    closing line, or after a transfer the caller took back."""
    vars(brain)["_consent_reopened"] = True
    vars(brain)["_consent_reopened_read"] = False


def question_resumed(brain) -> None:
    """The waiting question is being spoken again behind an answer of the
    assistant. Such a line is not one of the flow's tracked replies."""
    node = getattr(brain._pending_hub_edges, "node", None)
    if vars(brain).get("_consent_gate") and node:
        vars(brain)["_consent_resumed"] = str(node)


def reply_cut(brain) -> None:
    """The caller cut the line being spoken."""
    vars(brain).pop("_consent_resumed", None)


def bot_stopped(brain) -> None:
    """The bot's audio ended. A question spoken again that nobody cut, with
    nothing more of the reply to come, was heard to its end."""
    node = vars(brain).get("_consent_resumed")
    if node is None or brain._generation_in_flight():
        return
    del vars(brain)["_consent_resumed"]
    if not brain._caller_cut_reply:
        vars(brain).setdefault("_consent_heard", set()).add(node)
        brain._recorder.add_event("consent_question_heard", node=node)


def _heard(brain, node: str | None) -> bool:
    return bool(node and (node in brain._heard_nodes or node in vars(brain).get("_consent_heard", ())))


def _unheard(brain) -> bool:
    turn, record = vars(brain).get("_consent_unheard") or (None, None)
    return bool(record is not None and turn == brain._turn_counter and record.get("turn") == turn - 1)


def _own_voice(brain, text: str) -> bool:
    said = brain._last_bot_reply or ""
    if said and answer_evidence.echo_share(text, said) >= answer_evidence.ECHO_MIN_SHARE:
        return False
    tracker = brain._automated_line
    if tracker is None or automated_line.person_on_call(brain):
        return True
    return not (any(tracker.seen.values()) or automated_line.merged_turn_kind(brain, text))


def _came_back(brain, terminal) -> bool:
    """This is the first flow turn since the call was brought back: the
    words that brought it back. Read once."""
    marks, fresh = vars(brain), False
    if marks.get("_consent_reopened") and not marks.get("_consent_reopened_read"):
        marks["_consent_reopened_read"] = fresh = True
    if terminal and terminal.get("reopened") and not terminal.get("consent_read"):
        terminal["consent_read"] = fresh = True
    return fresh


def inputs(brain, text: str) -> dict:
    """``consent_evidence`` for this workflow turn; {} for a flow without the gate."""
    if not vars(brain).get("_consent_gate"):
        return {}
    try:
        node = getattr(brain._pending_hub_edges, "node", None)
        read_text, decision = vars(brain).get("_consent_decision") or (None, None)
        decided = decision is not None and read_text == text and decision.source == "llm"
        terminal = brain._terminal_turn
        evidence = {
            "heard": _heard(brain, node) and not _unheard(brain),
            "voice": _own_voice(brain, text),
            "reopened": bool(vars(brain).get("_consent_reopened") or (terminal and terminal.get("reopened"))),
            "decided": decided,
            "confidence": float(decision.confidence) if decided else None,
        }
        if evidence["reopened"] and _came_back(brain, terminal):
            evidence["came_back"] = True
        from voice_runtime import quiet_answer

        if quiet_answer.marks(brain, text):
            evidence["quiet"] = True
    except Exception:  # noqa: BLE001 - evidence that cannot be read counts against consent
        logger.exception("consent evidence not read")
        evidence = {"heard": False, "voice": True, "reopened": False, "decided": False, "confidence": None}
    brain._recorder.add_event("consent_evidence", **evidence)
    return {"consent_evidence": evidence}


def asks_again(brain, text: str) -> bool:
    """The reply is the caller's request for the transfer, or the go-ahead
    for it, in the words of the flow's author, with at most a yes word
    beside it: "जोड़िए।", "हाँ करवा दीजिए", "बात करें जोड़िए।". False for a
    flow without the consent rule."""
    from shared.orchestration.ask_resolution import _BARE_NO_WORDS, _BARE_TOKEN_SPLIT
    from shared.orchestration.deterministic_answers import yes_no_polarity
    from shared.orchestration.workflow_engine import _token_in

    rest = (text or "").lower()
    if "?" in rest:
        return False
    found = False
    for word in sorted(vars(brain).get("_consent_words") or (), key=len, reverse=True):
        if _token_in(word.lower(), rest):
            found, rest = True, rest.replace(word.lower(), " ")
    left = [word for word in _BARE_TOKEN_SPLIT.split(rest) if word.strip("'.")]
    return found and not any(word in _BARE_NO_WORDS for word in left) and (
        not left or yes_no_polarity(" ".join(left), with_thanks=True) == "yes")
