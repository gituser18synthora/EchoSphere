"""Structured conversation decisions — the contract between understanding and speech.

Stage A of every orchestrated turn produces ONE validated
:class:`ConversationDecision`; Stage B (response generation) and every state
transition run strictly AFTER that decision has been validated. The schema is
domain-neutral by construction: nothing in it knows about loans, patients or
policies — domain meaning arrives through the bot's configured goals
(shared.orchestration.goal_engine), never through shared Python constants.

Hard rules the schema itself enforces (so no caller can forget them):

- a slot value exists ONLY when the caller actually provided one
  (``status == "provided"``). "हाँ, नंबर है" arrives as ``exists_claimed`` and
  carries NO value — saying a value exists is never the value;
- an out-of-scope or injection-attempt turn can never request a tool and is
  forced onto a redirect action — a caller cannot steer the bot off its
  configured goal by asking nicely (or by asking it to ignore its rules);
- confidence is clamped to [0, 1]; unknown enum values degrade to safe
  defaults instead of raising mid-call;
- ``parse_decision`` returns None for output that carries no recognizable
  decision content at all, so the caller falls back to its deterministic
  path instead of acting on noise.
"""

import math
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from shared.orchestration.response_modes import language_code

if TYPE_CHECKING:
    from .caller_request import TurnRequests

# Identity/confirmation outcomes a decision may report for a pending question.
DECISION_OUTCOMES = (
    "confirmed", "denied", "ambiguous", "unrelated", "needs_clarification",
)

# Scope classification of the caller's utterance against the bot's goals.
SCOPE_IN = "in_scope"
SCOPE_OUT = "out_of_scope"
SCOPE_INJECTION = "injection_attempt"
SCOPE_RESULTS = (SCOPE_IN, SCOPE_OUT, SCOPE_INJECTION)

CALLER_REQUEST_KINDS = ("end_call", "wait", "stop_calling")
_REQUEST_TARGETS = ("this_call", "all_future_calls", "your_question", "other")

# What the caller's slot-related utterance actually established.
SLOT_STATUSES = ("provided", "exists_claimed", "unavailable", "refused", "unclear")

# The validated next-action vocabulary. The runtime maps these onto its own
# guarded transitions — an action outside this list never routes anywhere.
NEXT_ACTIONS = (
    "continue_workflow",
    "ask_identity_confirmation",
    "request_slot_value",
    "clarify",
    "answer",
    "answer_from_knowledge",
    "redirect_to_goal",
    "call_tool",
    "escalate_to_human",
    "end_call",
)

_MAX_RESPONSE_CHARS = 600
_MAX_SLOT_VALUE_CHARS = 120
_MAX_REASON_CHARS = 300


class SlotObservation(BaseModel):
    """One slot as the caller's LAST utterance affected it.

    ``value`` survives validation only for ``status == "provided"`` — every
    other status states a fact ABOUT the value ("I have it", "I don't have
    it", refusal, noise) without supplying one, and downstream code must ask
    for the actual value instead of pretending it was captured.
    """

    model_config = ConfigDict(extra="ignore")

    status: str = "unclear"
    value: str | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _clamp_status(cls, v):
        v = str(v or "").strip().lower()
        return v if v in SLOT_STATUSES else "unclear"

    @field_validator("value", mode="before")
    @classmethod
    def _clean_value(cls, v):
        if v is None or isinstance(v, (dict, list)):
            return None
        text = str(v).strip()
        return text[:_MAX_SLOT_VALUE_CHARS] or None

    @model_validator(mode="after")
    def _value_requires_provided(self):
        if self.status != "provided":
            self.value = None
        elif self.value is None:
            # A "provided" claim with no value is not a provided value.
            self.status = "unclear"
        return self


class CallerCorrection(BaseModel):
    """An explicit contradiction of a fact/outcome, never a new backend action.

    The runtime still binds ``evidence`` to the current caller turn and limits
    ``slots`` to existing facts. A model flag alone never amends platform state.
    """

    model_config = ConfigDict(extra="ignore")

    evidence: str = ""
    slots: list[str] = Field(default_factory=list)

    @field_validator("evidence", mode="before")
    @classmethod
    def _clean_evidence(cls, value):
        return str(value or "").strip()[:180] if not isinstance(value, (dict, list)) else ""

    @field_validator("slots", mode="before")
    @classmethod
    def _clean_slots(cls, value):
        if not isinstance(value, list):
            return []
        return list(dict.fromkeys(
            str(name).strip()[:64] for name in value[:8]
            if isinstance(name, str) and name.strip()
        ))


class CallerRequest(BaseModel):
    """The caller's own request, subject to validation against this turn."""

    model_config = ConfigDict(extra="ignore")

    about: str = ""
    kind: str = ""
    explicit: bool = False
    evidence: str = ""

    @field_validator("about", mode="before")
    @classmethod
    def _known_target(cls, value):
        return value if value in _REQUEST_TARGETS else ""

    @field_validator("kind", mode="before")
    @classmethod
    def _known_kind(cls, value):
        return value if value in CALLER_REQUEST_KINDS else ""

    @field_validator("explicit", mode="before")
    @classmethod
    def _explicit_only(cls, value):
        return value is True or value == "true"

    @field_validator("evidence", mode="before")
    @classmethod
    def _clean_evidence(cls, value):
        return value.strip()[:180] if isinstance(value, str) else ""


def _floor_flag(value: object) -> bool:
    return value is True or value in ("true", "ask", "say")


class ConversationDecision(BaseModel):
    """One validated Stage-A decision for one completed caller turn."""

    model_config = ConfigDict(extra="ignore")

    # Business intent (from the bot's configured list) and generic
    # conversation signal (platform vocabulary) — either may be None.
    intent: str | None = None
    signal: str | None = None
    # Outcome of the question the bot was waiting on (identity confirmation,
    # a yes/no gate): None when no such question was pending or answered.
    decision: str | None = None
    # Which of the answer options the live state offered for the pending
    # question the reply means (the option's id), None when it means none of
    # them. Advisory like every model field: the workflow hub accepts only an
    # id it declares and ignores anything else.
    option: str | None = None
    # Runtime bookkeeping: the model's output carried the "option" key (with
    # an id or with null). A decision that left the key out judged nothing
    # about the options; the authored labels then decide as before.
    option_stated: bool = False
    scope: str = SCOPE_IN
    confidence: float = 0.0
    reason: str = ""
    slots: dict[str, SlotObservation] = Field(default_factory=dict)
    next_action: str = "answer"
    # Advisory only: which configured tool the model believes applies. The
    # runtime binds tools from intent CONFIGURATION and the backend-validated
    # executor — this field never executes anything by itself.
    tool_request: str | None = None
    needs_clarification: bool = False
    context_question: bool = False
    # Optional; omitted on ordinary turns to preserve the decision budget.
    # An explicit caller correction can contest a conversational outcome;
    # it cannot reverse an executed external action or invent a new outcome.
    correction: CallerCorrection | None = None
    # Preserve the shape of ordinary turns when the model omits the request.
    caller_request: CallerRequest | None = Field(default=None, exclude_if=lambda value: value is None)
    floor_request: bool = Field(default=False, exclude_if=lambda value: not value)
    floor_kind: str = Field(default="", exclude_if=lambda value: not value)
    # The language the caller asked to continue in, by its English name.
    language_request: str = Field(default="", exclude_if=lambda value: not value)
    # That request is all the turn said: it answers nothing.
    language_only: bool = Field(default=False, exclude_if=lambda value: not value)
    # Optional co-generated reply. Spoken ONLY when the runtime's direct-speech
    # gate allows it (validated decision, no tool/knowledge/workflow involved).
    response_text: str = ""

    # Conversation language, carried explicitly (never model-supplied): the
    # runtime stamps what the caller spoke THIS turn (STT detection + script/
    # lexicon agreement) and the language the reply must be generated and
    # synthesized in. Response generation and TTS follow response_language.
    user_language: str = ""      # platform locale, e.g. "hi-IN" / "en-IN"
    response_language: str = ""

    # Runtime bookkeeping (never model-supplied).
    # A reopened turn carries the already resolved post-goodbye priority.
    _closing_requests: "TurnRequests | None" = PrivateAttr(default=None)
    source: str = "llm"          # llm | fallback
    latency_ms: float = 0.0
    # The model's OWN next_action, kept before the guardrails below rewrite
    # it (a denied gate answer turns end_call into a re-ask). A consumer that
    # must know what the model asked for — not what the gate allows — reads
    # this; everything else keeps following next_action.
    requested_action: str = ""

    @field_validator("intent", "signal", "tool_request", mode="before")
    @classmethod
    def _clean_name(cls, v):
        if v is None:
            return None
        text = str(v).strip()
        return text[:80] or None

    @field_validator("option", mode="before")
    @classmethod
    def _clean_option(cls, v):
        if v is None or isinstance(v, (dict, list, bool)):
            return None
        text = str(v).strip()
        # The model writes JSON null as a string often enough to matter.
        return None if not text or text.lower() in ("null", "none") or len(text) > 64 else text

    @field_validator("context_question", mode="before")
    @classmethod
    def _strict_context_question(cls, v):
        return v is True

    @field_validator("correction", mode="before")
    @classmethod
    def _structured_correction_only(cls, value):
        return value if isinstance(value, (dict, CallerCorrection)) else None

    @field_validator("caller_request", mode="before")
    @classmethod
    def _structured_request_only(cls, value):
        return value if isinstance(value, (dict, CallerRequest)) else None

    @field_validator("language_request", mode="before")
    @classmethod
    def _language_name_only(cls, value):
        return _language_name(value)

    @field_validator("language_only", mode="before")
    @classmethod
    def _stated_only(cls, value):
        return value is True or value == "true"

    @model_validator(mode="before")
    @classmethod
    def _read_floor_request(cls, data):
        """Derive the invitation from the raw flag before reducing it to a boolean."""
        if not isinstance(data, Mapping) or ("floor_request" not in data and "floor_kind" not in data):
            return data
        data = dict(data)
        data.pop("floor_kind", None)  # The model cannot supply it independently.
        if "floor_request" in data:
            value = data["floor_request"]
            data["floor_request"] = _floor_flag(value)
            if value == "ask":
                data["floor_kind"] = "ask"
        return data

    @field_validator("decision", mode="before")
    @classmethod
    def _clamp_decision(cls, v):
        if v is None:
            return None
        v = str(v).strip().lower()
        return v if v in DECISION_OUTCOMES else None

    @field_validator("scope", mode="before")
    @classmethod
    def _clamp_scope(cls, v):
        v = str(v or "").strip().lower()
        # A misread scope must not hijack the turn into a redirect: default in.
        return v if v in SCOPE_RESULTS else SCOPE_IN

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp_confidence(cls, v):
        try:
            return max(0.0, min(1.0, float(v)))
        except (TypeError, ValueError):
            return 0.0

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, v):
        return str(v or "").strip()[:_MAX_REASON_CHARS]

    @field_validator("next_action", mode="before")
    @classmethod
    def _clamp_action(cls, v):
        v = str(v or "").strip().lower()
        return v if v in NEXT_ACTIONS else "answer"

    @field_validator("response_text", mode="before")
    @classmethod
    def _clean_response(cls, v):
        if v is None or isinstance(v, (dict, list)):
            return ""
        return str(v).strip()[:_MAX_RESPONSE_CHARS]

    @field_validator("slots", mode="before")
    @classmethod
    def _coerce_slots(cls, v):
        if not isinstance(v, dict):
            return {}
        out: dict[str, dict] = {}
        for key, entry in list(v.items())[:16]:
            name = str(key).strip()[:64]
            if not name:
                continue
            if isinstance(entry, dict):
                out[name] = entry
            elif entry is None:
                out[name] = {"status": "unclear"}
            else:
                # A bare value means the caller supplied it.
                out[name] = {"status": "provided", "value": entry}
        return out

    @model_validator(mode="after")
    def _enforce_scope_rules(self):
        """Deterministic guardrails no model output can bypass."""
        # Recorded first and unconditionally: the model cannot supply it, and
        # every rewrite below leaves it untouched.
        self.requested_action = self.next_action
        if self.scope != SCOPE_IN or self.confidence < 0.85:
            self.correction = None
        if self.signal == "wrong_person" and self.decision == "confirmed":
            # The model contradicted itself. A wrong-number / "not me" signal
            # negates the identity gate, and the decision rules give negation
            # priority ("any negation means denied even if affirmative words
            # also appear"). Reproduced with live wording ("Actually main
            # customer nahi hoon" → wrong_person + confirmed): the generic
            # goal session would have CONFIRMED the identity and the
            # collections policy marked the caller verified before its own
            # wrong-party handling ran. Resolved here, before any consumer.
            self.decision = "denied"
        self.context_question = bool(
            self.context_question and self.scope == SCOPE_IN
            and self.signal == "question" and self.confidence >= 0.6
            and not self.slots and not self.tool_request
            and self.decision not in ("confirmed", "denied")
            and self.next_action in ("answer", "continue_workflow", "clarify", "ask_identity_confirmation")
        )
        if self.context_question or self.scope != SCOPE_IN:
            # A question about the call, or an off-goal turn, answers nothing.
            self.option = None
        if self.option is not None:
            self.option_stated = True
        if self.context_question:
            # A question about the call is not an answer to its pending gate.
            # The question itself may still need a narrow clarification of
            # its referent. Preserve that signal for the response stage;
            # it never authorizes a business question or state transition.
            self.decision = "unrelated" if self.decision is not None else None
            self.next_action = "answer"
        if self.scope != SCOPE_IN:
            # Off-goal turns never call tools, never fill slots, never
            # confirm a pending gate and never advance a workflow — they
            # redirect (or escalate/end when the model judged that necessary).
            self.tool_request = None
            self.slots = {}
            if self.decision is not None:
                self.decision = "unrelated"
            if self.next_action not in ("escalate_to_human", "end_call"):
                self.next_action = "redirect_to_goal"
        if self.decision in ("denied", "ambiguous", "needs_clarification"):
            # A denied/unclear gate answer can never simultaneously complete
            # anything: keep the conversation on the pending question.
            if self.next_action in ("continue_workflow", "end_call", "call_tool"):
                self.next_action = (
                    "ask_identity_confirmation"
                    if self.intent == "identity_confirmation"
                    else "clarify"
                )
        return self

    def provided_values(self) -> dict[str, str]:
        """Slot values the caller ACTUALLY provided this turn."""
        return {
            name: obs.value
            for name, obs in self.slots.items()
            if obs.status == "provided" and obs.value
        }

    def as_event(self) -> dict:
        """Log-safe summary: slot statuses only — never slot values."""
        event = {
            "intent": self.intent,
            "signal": self.signal,
            "decision": self.decision,
            "option": self.option,
            "option_stated": self.option_stated,
            "scope": self.scope,
            "confidence": round(self.confidence, 3),
            "reason": self.reason[:160],
            "slots": {name: obs.status for name, obs in self.slots.items()},
            "next_action": self.next_action,
            "requested_action": self.requested_action,
            "tool_request": self.tool_request,
            "needs_clarification": self.needs_clarification,
            "context_question": self.context_question,
            "has_correction": bool(self.correction and self.correction.evidence),
            "has_response_text": bool(self.response_text),
            "user_language": self.user_language or None,
            "response_language": self.response_language or None,
            "source": self.source,
            "latency_ms": round(self.latency_ms, 1),
        }
        if "caller_request" in self.model_fields_set:
            kind = self.caller_request.kind if self.caller_request else None
            event["caller_request"] = kind or None
        return event


# Keys that make a raw model payload recognizable as a decision at all.
_LANGUAGE_NAME = re.compile(r"[^\W\d_]{2,20}(?:-[^\W\d_]{2,4})?")


def _language_name(value: object) -> str:
    """A language name or code as the model may give it ("Tamil", "ta-IN"):
    one word. "" for anything else, so that no other text travels as a
    language and no qualifier ("not Tamil") is read as one."""
    value = value.strip().replace("_", "-") if isinstance(value, str) else ""
    return value if _LANGUAGE_NAME.fullmatch(value) else ""


def _stated_confidence(value: object) -> bool:
    """A confidence the model really gave: a finite number, not a flag."""
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


_MEANINGFUL_KEYS = (
    "intent", "signal", "decision", "option", "scope", "next_action", "nextAction",
    "slots", "entities", "response_text", "responseText", "needs_clarification",
)


def parse_decision(
    raw: object,
    *,
    allowed_intents: set[str] | frozenset[str] = frozenset(),
    allowed_signals: tuple[str, ...] | set[str] = (),
) -> ConversationDecision | None:
    """Validate one raw model payload into a decision, or None to fall back.

    Tolerant on shape (camelCase aliases, entities-as-slots) but strict on
    meaning: an intent outside the configured list is discarded (a made-up
    intent name must never route anywhere), a platform signal placed in the
    intent slot is recovered as the signal, and a payload with none of the
    recognizable keys is rejected outright.
    """
    if not isinstance(raw, dict):
        return None
    if (
        not any(key in raw for key in _MEANINGFUL_KEYS) and not _floor_flag(raw.get("floor_request"))
        and not (
            language_code(_language_name(raw.get("language_request")))
            and _stated_confidence(raw.get("confidence"))
        )
    ):
        # A named request can stand alone even when signal was omitted.
        # A malformed optional field alone must still fall back.
        request = raw.get("caller_request")
        if not isinstance(request, dict) or request.get("kind") not in CALLER_REQUEST_KINDS:
            return None

    data = dict(raw)
    # camelCase aliases in model output stay accepted.
    for camel, snake in (
        ("nextAction", "next_action"),
        ("responseText", "response_text"),
        ("needsClarification", "needs_clarification"),
        ("toolRequest", "tool_request"),
    ):
        if camel in data and snake not in data:
            data[snake] = data[camel]
    # Classifier-style "entities" fold into slots as provided values.
    entities = data.get("entities")
    if isinstance(entities, dict) and not isinstance(data.get("slots"), dict):
        data["slots"] = {
            key: {"status": "provided", "value": value}
            for key, value in entities.items()
            if value is not None and not isinstance(value, (dict, list))
        }

    if (
        str(data.get("scope") or "").strip() == "out_of_scope"
        and str(data.get("signal") or "").strip() == "wrong_person"
        and str(data.get("decision") or "").strip() != "confirmed"
    ):
        # A wrong-number / "not me" reply answers the bot's own identity
        # question and is in scope by the rulebook. Out of scope would strip
        # the wrong_person signal (from_decision), rewrite the gate outcome
        # to 'unrelated' (scope rules below) and redirect a non-customer to
        # the goal instead of closing — seen on live survey calls ("Actually
        # main customer nahi hoon" → out_of_scope + end_call). Decided on the
        # raw payload: the scope validator would already have erased the
        # evidence. Deliberately narrow (2026-10-09 audit of 678 payloads):
        # only the demonstrated combination, and never when the model also
        # claims the identity gate 'confirmed' — on an identity-gated bot
        # that would confirm a non-customer; those payloads keep today's
        # redirect. injection_attempt is never touched.
        data["scope"] = SCOPE_IN
    data["option_stated"] = "option" in raw
    try:
        decision = ConversationDecision.model_validate(data)
    except Exception:  # noqa: BLE001 — malformed output falls back, never raises
        return None

    signals = set(allowed_signals)
    if decision.intent and decision.intent not in allowed_intents:
        # The model may put a platform signal in the intent slot — accept it
        # as the signal; anything else unknown is discarded.
        if decision.intent in signals and not decision.signal:
            decision.signal = decision.intent
        decision.intent = None
    if decision.signal and signals and decision.signal not in signals:
        decision.signal = None
    _settle_language_request(decision, _stated_confidence(raw.get("confidence")))
    return decision


def _settle_language_request(decision: ConversationDecision, stated: bool) -> None:
    """What a decision says about the language of the call, made coherent
    with the rest of it once its signal is known.

    A turn the model rejects as an injection attempt changes nothing, and
    neither does a decision whose confidence is not a number the model gave
    (``stated``). "The
    request for a language is all the turn says" holds only for a decision
    that states nothing else: with an answer of any kind the answer stands
    and the claim falls; without one the claim stands, and such a turn names
    no intent and settles no pending gate."""
    if decision.scope == SCOPE_INJECTION or not stated:
        decision.language_request, decision.language_only = "", False
    decision.language_only = bool(
        decision.language_only and decision.language_request and decision.confidence >= 0.6
        and (decision.signal or "other") == "other" and decision.option is None
        and not decision.tool_request and not decision.needs_clarification
        and decision.decision not in ("ambiguous", "needs_clarification")
        and all(slot.status == "unclear" for slot in decision.slots.values())
    )
    if decision.language_only:
        decision.intent = None
        decision.decision = "unrelated" if decision.decision is not None else None
