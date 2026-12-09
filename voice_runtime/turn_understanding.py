"""Understand one caller turn through live conversation-state ports.

Immutable input and collaborators arrive with each call. State that may change
across an await is read from the port at each original read site; writes happen
in place. This module neither imports nor accesses the conversation brain.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Protocol

from shared.guardrails import GuardrailEngine, guardrail_reply
from shared.orchestration.decision_schema import SCOPE_IN, ConversationDecision
from shared.orchestration.deterministic_answers import ASK_KIND_HUB, DeterministicAnswer
from shared.orchestration.goal_engine import GoalEngine
from shared.orchestration.hold_intent import (
    explicit_wait_request,
    hold_counter_evidence,
    hold_evidence,
)
from shared.orchestration.intent_classifier import HybridIntentPipeline, IntentClassification
from shared.orchestration.naturalness import SpeechNaturalnessPlanner
from shared.orchestration.router import (
    RouteDecision,
    RouteKind,
    TurnRouter,
    classify_user_signal,
    looks_like_question,
)
from shared.orchestration.time_context import asks_current_datetime
from shared.runtime_context import RuntimeContext, asks_about_context_fact
from voice_runtime.call_policy import CollectionCallPolicy
from voice_runtime.identity_confirmation import IdentityConfirmation
from voice_runtime.recording import TurnRecord

_ENTRY_WORKFLOW_REASONS = (
    "affirm_entry_workflow", "llm_affirm_entry_workflow", "llm_intent_workflow",
)
_HISTORY_MAX_TURNS = 20
# Hold / wait handling (see shared.orchestration.hold_intent and
# ``_acknowledge_hold``).  A model 'hold' label is honoured with wait wording
# at this confidence; without any wording only for a tenant that opted in,
# and then at the higher one.
_HOLD_LABEL_MIN_CONFIDENCE = 0.6
_HOLD_TRUST_MIN_CONFIDENCE = 0.9


@dataclass
class UnderstandingCollaborators:
    router: TurnRouter
    runtime_context: RuntimeContext | None
    guardrails: GuardrailEngine
    goal_engine: GoalEngine
    intent_pipeline: HybridIntentPipeline
    policy: CollectionCallPolicy | None
    identity: IdentityConfirmation
    naturalness: SpeechNaturalnessPlanner


@dataclass(frozen=True)
class UnderstandingInput:
    text: str
    turn_timestamp: float
    audio_started_at: float | None
    completed_followup: bool
    hold_trust_decision: bool
    time_context_enabled: bool


@dataclass
class UnderstandingResult:
    decision: RouteDecision
    classification: IntentClassification | None
    orchestrated: ConversationDecision | None
    signal: str | None
    fast_path: str | None
    context_clarification_reply: bool | None
    handled: bool


class PendingAskView(Protocol):
    @property
    def kind(self) -> str: ...


class UnderstandingPorts(Protocol):
    """Live state and brain operations resolved at their call boundaries."""

    @property
    def collaborators(self) -> UnderstandingCollaborators: ...
    @property
    def active_workflow(self) -> str | None: ...
    @property
    def workflow_ever_routed(self) -> bool: ...
    @property
    def conversation_language(self) -> str: ...
    @property
    def last_turn_detected_language(self) -> str | None: ...
    @property
    def pending_context_clarification(self) -> dict[str, Any] | None: ...
    @pending_context_clarification.setter
    def pending_context_clarification(self, value: dict[str, Any] | None) -> None: ...
    @property
    def history(self) -> list[dict[str, Any]]: ...
    @property
    def open_turn_text(self) -> str | None: ...
    @open_turn_text.setter
    def open_turn_text(self, value: str | None) -> None: ...
    @property
    def open_turn_record(self) -> TurnRecord | None: ...
    @open_turn_record.setter
    def open_turn_record(self, value: TurnRecord | None) -> None: ...

    def pending_ask(self) -> PendingAskView: ...
    def identifier_payload(self, text: str) -> bool: ...
    def identifier_confirmation_answer(self, text: str) -> bool: ...
    def discard_decision_prefetch(self, reason: str) -> None: ...
    def deterministic_fast_path(self, text: str, decision: RouteDecision) -> str | None: ...
    def deterministic_answer(self, text: str, decision: RouteDecision) -> DeterministicAnswer | None: ...
    def deterministic_answer_decision(self, answer: DeterministicAnswer) -> ConversationDecision: ...
    def identity_rule_decision(self) -> ConversationDecision: ...
    def start_kb_prefetch(self, text: str) -> None: ...
    def start_extraction_ahead(self, text: str, decision: RouteDecision) -> None: ...
    def start_speculative_reply(self, text: str, decision: RouteDecision) -> None: ...
    async def take_decision(self, text: str) -> ConversationDecision | None: ...
    async def classify_turn(self, text: str) -> IntentClassification: ...
    def apply_classification(self, decision: RouteDecision, classification: IntentClassification) -> RouteDecision: ...
    def hmm_affirm(self, text: str) -> str | None: ...
    def presence_check_only(self, text: str) -> bool: ...
    def snapshot_context_clarification(self, text: str) -> None: ...
    async def say(
        self, text: str, *, guardrail_exempt: bool = False,
    ) -> TurnRecord | None: ...
    def add_turn(self, turn: TurnRecord) -> None: ...
    def add_event(self, kind: str, **data: Any) -> None: ...
    def flush_event_soon(self, kind: str, **data: Any) -> None: ...


class _UnderstandingTrace:
    """Authored diagnostic labels only; never retain caller/model payloads."""

    def __init__(self) -> None:
        self.stages: list[dict[str, str]] = []
        self.overruled: list[dict[str, str]] = []
        self.route_decided_by: str = "route"
        self.understood_by: str | None = None
        self.decision_latency_ms: float | None = None
        self.classifier_latency_ms: float | None = None

    def add(self, stage: str, decided: bool, source: str, reason: str) -> None:
        self.stages.append({
            "stage": stage, "outcome": "decided" if decided else "passed",
            "source": source, "reason": reason,
        })
        if decided and stage in (
            "identifier_capture", "deterministic_fast_path", "deterministic_answer",
            "identity_rule", "decision_engine", "fallback_classifier",
            "regex_signal_fallback", "wording_only_wait",
        ):
            self.understood_by = stage

    def overrule(self, stage: str, by: str, what: str) -> None:
        self.overruled.append({"stage": stage, "by": by, "what": what})

    def route_change(self, before: RouteDecision, after: RouteDecision, stage: str) -> None:
        if (before.kind, before.action, before.reason) != (after.kind, after.action, after.reason):
            self.overrule(self.route_decided_by, stage, "route")
            self.route_decided_by = stage

    def as_event(self) -> dict[str, Any]:
        return {
            "route_decided_by": self.route_decided_by,
            "understood_by": self.understood_by,
            "stages": self.stages,
            "overruled": self.overruled,
            "decision_latency_ms": (
                round(self.decision_latency_ms, 1) if self.decision_latency_ms is not None else None
            ),
            "classifier_latency_ms": (
                round(self.classifier_latency_ms, 1) if self.classifier_latency_ms is not None else None
            ),
        }


class TurnUnderstanding:
    async def run(self, turn: UnderstandingInput, ports: UnderstandingPorts) -> UnderstandingResult:
        text = turn.text
        collaborators = ports.collaborators
        trace = _UnderstandingTrace()
        decision = self._route(turn, ports, collaborators, trace)
        if await self._guardrail(turn, ports, collaborators, decision, trace):
            return UnderstandingResult(
                decision=decision, classification=None, orchestrated=None,
                signal=None, fast_path=None,
                context_clarification_reply=None, handled=True,
            )
        if decision.kind == RouteKind.KNOWLEDGE:
            # Retrieval runs concurrently with the decision stage below; the
            # embedding + pgvector round trip is otherwise pure serial time.
            ports.start_kb_prefetch(text)
        if not turn.completed_followup:
            ports.start_extraction_ahead(text, decision)
        decision, classification, orchestrated, fast_path = await self._understand(
            turn, ports, collaborators, decision, trace,
        )
        decision, classification, signal = self._reconcile_signal(
            turn, ports, collaborators, decision, classification, orchestrated, trace,
        )
        decision, classification, orchestrated, signal, context_clarification_reply = self._resolve_clarification(
            turn, ports, collaborators, decision, classification, orchestrated, signal, trace,
        )
        decision = self._identity_reask_before_entry(
            decision, orchestrated, ports, collaborators, trace,
        )
        entry = collaborators.router.apply_entry_fallback(
            decision, active_workflow=ports.active_workflow, allow_affirm_entry=not ports.workflow_ever_routed,
            question_unheard=bool(collaborators.identity.opening_unheard),
        )
        trace.route_change(decision, entry, "entry_fallback")
        if entry.reason == "entry_resume":
            trace.add("entry_fallback", True, "router", "entry_resume")
            classification = orchestrated = None
            collaborators.identity.opening_reasked = True
        else:
            reprompt = entry.reason == "entry_reprompt"
            trace.add("entry_fallback", reprompt, "router", "entry_reprompt" if reprompt else "unchanged")
        ports.add_event("turn_understanding", **trace.as_event())
        return UnderstandingResult(
            decision=entry, classification=classification, orchestrated=orchestrated,
            signal=signal, fast_path=fast_path,
            context_clarification_reply=context_clarification_reply, handled=False,
        )

    def _identity_reask_before_entry(
        self, decision: RouteDecision, orchestrated: ConversationDecision | None,
        ports: UnderstandingPorts, collaborators: UnderstandingCollaborators,
        trace: _UnderstandingTrace,
    ) -> RouteDecision:
        identity = collaborators.identity
        if not identity.reask_before_entry:
            return decision
        acted = (
            orchestrated is not None
            and orchestrated.decision == "ambiguous"
            and orchestrated.next_action == "ask_identity_confirmation"
            and decision.reason in _ENTRY_WORKFLOW_REASONS
            and not ports.workflow_ever_routed
            and collaborators.policy is None
            and not identity.entry_reask_used
        )
        if acted:
            identity.entry_reask_used = True
            before = decision
            decision = RouteDecision(
                kind=RouteKind.CHAT, confidence=orchestrated.confidence,
                reason="identity_reask_before_entry", signal=before.signal,
            )
            trace.route_change(before, decision, "identity_reask_before_entry")
        trace.add(
            "identity_reask_before_entry", acted, "decision_engine",
            "reask_requested" if acted else "not_requested",
        )
        return decision

    def _route(
        self, turn: UnderstandingInput, ports: UnderstandingPorts,
        collaborators: UnderstandingCollaborators, trace: _UnderstandingTrace,
    ) -> RouteDecision:
        text = turn.text
        decision = collaborators.router.decide(
            text,
            active_workflow=ports.active_workflow,
            allow_affirm_entry=not ports.workflow_ever_routed,
            # A <=2-word reply while a question is pending routes to CHAT
            # (short_answer_to_pending) instead of the canned clarification.
            pending_kind=ports.pending_ask().kind,
        )
        trace.add("route", True, "router", "initial_route")
        if (
            decision.kind == RouteKind.KNOWLEDGE
            and collaborators.runtime_context is not None
            and asks_about_context_fact(text, collaborators.runtime_context.prompt_values())
        ):
            # The caller is asking about their OWN facts ("what is my
            # check-in date?"): the call context answers it. Tenant knowledge
            # must neither hijack it (a generic check-in-policy article) nor
            # fail it into the canned KB-miss phrase. prompt_values() already
            # hides gated facts until the verification workflow succeeds.
            trace_before = decision
            decision = RouteDecision(
                kind=RouteKind.CHAT, confidence=1.0,
                reason="context_fact_question", considered_kb=True,
            )
            trace.route_change(trace_before, decision, "route")
            trace.add("route", True, "runtime_context", "context_fact_question")
        if (
            decision.kind == RouteKind.KNOWLEDGE
            and turn.time_context_enabled
            and asks_current_datetime(text)
        ):
            # "What is today's date?" is answered by the runtime's current
            # date/time context — tenant knowledge would miss and dead-end
            # in the canned KB-miss phrase.
            trace_before = decision
            decision = RouteDecision(
                kind=RouteKind.CHAT, confidence=1.0,
                reason="time_context_question", considered_kb=True,
            )
            trace.route_change(trace_before, decision, "route")
            trace.add("route", True, "time_context", "time_context_question")
        return decision

    async def _guardrail(
        self, turn: UnderstandingInput, ports: UnderstandingPorts,
        collaborators: UnderstandingCollaborators, decision: RouteDecision,
        trace: _UnderstandingTrace,
    ) -> bool | None:
        text = turn.text
        # Deterministic guardrail check on the caller's words, BEFORE any
        # understanding, tools, knowledge or generation. A blocked turn is
        # recorded, answered with the localized safe reply and goes no
        # further; the mandatory unsafe-tool rule keeps every tool call in
        # this turn denied. Call-control/handoff still work — a caller who
        # says a card number and asks to hang up gets both protections.
        collaborators.guardrails.begin_turn()
        guard_input = collaborators.guardrails.check_user_input(text)
        if guard_input.blocked and decision.kind not in (
            RouteKind.CALL_CONTROL, RouteKind.HANDOFF,
        ):
            trace.overrule(trace.route_decided_by, "guardrail", "route")
            trace.route_decided_by = "guardrail"
            trace.add("guardrail", True, "guardrail", "blocked")
            collaborators.naturalness.set_turn_criticality(True, "compliance_route")
            # The blocked utterance enters the turn record and LLM history
            # only in redacted form — a spoken card number must not resurface
            # through conversation history in a later generation.
            safe_text = collaborators.guardrails.redact_for_persistence(text, record=False)
            ports.add_turn(TurnRecord(
                role="user",
                text=safe_text,
                timestamp=turn.turn_timestamp,
                audio_started_at=turn.audio_started_at,
                route="guardrail",
            ))
            ports.history.append({"role": "user", "content": safe_text})
            del ports.history[:-_HISTORY_MAX_TURNS]
            # Early return: the dispatch-time merge marker must not survive a
            # turn that was fully answered by the safe reply.
            ports.open_turn_text = ports.open_turn_record = None
            ports.flush_event_soon(
                "guardrail_blocked_turn",
                stage="input",
                rules=[h.rule.code for h in guard_input.hits],
            )
            ports.add_event("turn_understanding", **trace.as_event())
            await ports.say(
                guardrail_reply(guard_input.reply_key, ports.conversation_language),
                guardrail_exempt=True,
            )
            return True
        if guard_input.blocked:
            trace.overrule("guardrail", "route", "block")
        trace.add(
            "guardrail", False, "guardrail",
            "blocked_control_exempt" if guard_input.blocked else "allowed",
        )

    async def _understand(
        self, turn: UnderstandingInput, ports: UnderstandingPorts,
        collaborators: UnderstandingCollaborators, decision: RouteDecision,
        trace: _UnderstandingTrace,
    ) -> tuple[RouteDecision, IntentClassification | None, ConversationDecision | None, str | None]:
        text = turn.text
        # Business understanding of the COMPLETED turn: deterministic platform
        # commands were already decided above (and hang-up/DNC even earlier,
        # per segment). Everything else runs Stage A — ONE structured Goal
        # Engine call that decides intent, signal, identity/gate outcome,
        # scope and slot observations under the bot's configured goals. On
        # any engine failure the legacy hybrid pipeline (LLM classification →
        # phrase fast path → regex signals) is the deterministic fallback,
        # including the policy's regex preemption for pending identity /
        # transaction-number answers.
        classification: IntentClassification | None = None
        orchestrated: ConversationDecision | None = None
        fast_path: str | None = None
        if decision.kind not in (
            RouteKind.CALL_CONTROL, RouteKind.HANDOFF, RouteKind.SAFETY,
        ):
            # An active deterministic workflow awaiting a matcher-backed
            # identifier OUTRANKS Goal Engine scope guesses: a digit-dominant
            # turn routes straight to the workflow — no decision request is
            # spent on it, and no LLM classification can mark a dictated
            # order/booking/phone number out_of_scope. Hang-up, DNC, safety
            # and explicit transfer were all decided before this point and
            # keep their higher priority.
            if (
                (ports.identifier_payload(text) or ports.identifier_confirmation_answer(text))
                and ports.active_workflow is not None
                and decision.kind == RouteKind.WORKFLOW
            ):
                trace.add("identifier_capture", True, "deterministic", "identifier_pending")
                fast_path = "identifier_capture"
                ports.discard_decision_prefetch("identifier_capture")
                ports.add_event(
                    "deterministic_fast_path", rule=fast_path,
                )
            else:
                trace.add("identifier_capture", False, "deterministic", "not_identifier_pending")
                # Deterministic fast path: a turn the policy/parser resolves
                # with high confidence against the CURRENT pending question (a
                # clear yes/no identity answer, an explicit transaction
                # reference, an accepted agent offer, a clear payment
                # commitment/refusal) never pays the decision-LLM latency —
                # the same deterministic handling the fallback path runs on
                # consumes it directly. Ambiguous, compound or off-question
                # turns return None here and are judged by the Goal Engine as
                # before.
                fast_path = ports.deterministic_fast_path(text, decision)
                trace.add(
                    "deterministic_fast_path", fast_path is not None, "deterministic",
                    "fast_path" if fast_path is not None else "no_fast_path",
                )
            if fast_path is None and (
                answer := (ports.deterministic_answer(text, decision)
                           if ports.pending_context_clarification is None else None)
            ) is not None:
                trace.add("deterministic_answer", True, "deterministic", "pending_answer")
                # The paused workflow question resolves this short reply
                # deterministically (deterministic_answers): the workflow takes
                # its edge / fills its slot without the decision LLM.
                fast_path = "deterministic_answer"
                ports.discard_decision_prefetch("deterministic_answer")
                ports.add_event(
                    "decision_skipped_deterministic",
                    resolver=answer.resolver, ask_kind=answer.kind,
                    signal=answer.signal,
                    # Yes/no, option labels and authored edge tokens only —
                    # never a spoken number, day or time.
                    value=(
                        answer.value if answer.kind in ("yes_no", "choice", ASK_KIND_HUB)
                        else None
                    ),
                )
                orchestrated = ports.deterministic_answer_decision(answer)
            elif fast_path is not None:
                trace.add("deterministic_answer", False, "deterministic", "fast_path_already_decided")
                if fast_path != "identifier_capture":
                    ports.discard_decision_prefetch("deterministic_fast_path")
                    ports.add_event(
                        "deterministic_fast_path", rule=fast_path,
                    )
                if collaborators.policy is None and fast_path.startswith("identity_"):
                    trace.add("identity_rule", True, "identity", "identity_rule")
                    ports.add_event(
                        "identity_rule", outcome=fast_path,
                        mode=collaborators.identity.mode,
                        explicit_asked=collaborators.identity.explicit_asked,
                    )
                    if fast_path == "identity_confirmed":
                        # The decision this rule stands in for; the turn
                        # then runs exactly as a confirmed decision would.
                        orchestrated = ports.identity_rule_decision()
                    else:
                        trace_before = decision
                        decision = RouteDecision(
                            kind=RouteKind.CHAT, confidence=1.0,
                            reason="identity_explicit_reask", signal="affirm",
                        )
                        trace.route_change(trace_before, decision, "identity_rule")
                else:
                    trace.add("identity_rule", False, "identity", "not_identity_rule")
            else:
                trace.add("deterministic_answer", False, "deterministic", "no_pending_answer")
                ports.start_speculative_reply(text, decision)
                orchestrated = await ports.take_decision(text)
                trace.decision_latency_ms = getattr(orchestrated, "latency_ms", None)
                trace.add(
                    "decision_engine", orchestrated is not None, "decision_engine",
                    "decision" if orchestrated is not None else "unavailable",
                )
            if orchestrated is not None:
                # The decision carries language explicitly: what the caller
                # spoke this turn and the language the reply MUST be in. The
                # conversation language was already switched (per-turn) before
                # dispatch, so responseLanguage is the post-switch locale.
                orchestrated.user_language = (
                    ports.last_turn_detected_language
                    or ports.conversation_language
                )
                orchestrated.response_language = ports.conversation_language
                classification = collaborators.intent_pipeline.from_decision(orchestrated)
                ports.add_event(
                    "intent_classified", **classification.as_event()
                )
                trace_before = decision
                decision = ports.apply_classification(decision, classification)
                trace.route_change(trace_before, decision, trace.understood_by)
            elif fast_path is None and not collaborators.goal_engine.enabled and not (
                collaborators.policy is not None and collaborators.policy.preempts_turn(text)
            ):
                # Engine DISABLED: the hybrid classifier is the understanding
                # layer, as before. When the engine is enabled but FAILED this
                # turn, the deterministic regex signals take over directly —
                # a second model call on top of a timed-out first one is how a
                # slow provider turns into a doubled worst case.
                classification = await ports.classify_turn(text)
                trace.classifier_latency_ms = classification.latency_ms
                trace.add("fallback_classifier", True, "classifier", "classification")
                trace_before = decision
                decision = ports.apply_classification(decision, classification)
                trace.route_change(trace_before, decision, "fallback_classifier")
        return decision, classification, orchestrated, fast_path

    def _reconcile_signal(
        self, turn: UnderstandingInput, ports: UnderstandingPorts,
        collaborators: UnderstandingCollaborators, decision: RouteDecision,
        classification: IntentClassification | None, orchestrated: ConversationDecision | None,
        trace: _UnderstandingTrace,
    ) -> tuple[RouteDecision, IntentClassification | None, str | None]:
        text = turn.text
        if orchestrated is not None:
            # The validated decision is the single source of meaning for the
            # turn — the regex bank must not resurrect a signal the decision
            # layer did not issue (e.g. payment words inside an off-goal or
            # injection utterance).
            signal = classification.signal if classification is not None else None
        else:
            signal = (
                (classification.signal if classification is not None else None)
                or decision.signal
                or classify_user_signal(text)
                or ports.hmm_affirm(text)
            )
            trace.add(
                "regex_signal_fallback", bool(signal) and not (
                    (classification.signal if classification is not None else None) or decision.signal
                ), "regex_or_hmm", "upstream_label" if (
                    (classification.signal if classification is not None else None) or decision.signal
                ) else "wording_signal" if signal else "no_signal",
            )
        if signal == "hold" and classify_user_signal(text) != "hold":
            # A model 'hold' is not acted on by itself. Honouring a wrong one
            # makes the bot acknowledge and then WAIT in silence: on live
            # MDND calls "Koi nahi hai sir" (an answer to "whom did you hand
            # the order to?") and "haan bataiye kya bol rahe ho sir" (spoken
            # right after the first hold acknowledgement — a hold loop) were
            # both labelled hold. The command lexicon (ruko / hold on / line
            # par raho / kat mat karo …) is the first corroboration.
            #
            # It is not the only one: callers mostly ask for TIME or say what
            # they are doing ("जी, मुझे थोड़ा टाइम दीजिए, मैं देख रहा हूँ।",
            # "can you just give me some time so that I can check the VID?",
            # "Please stay on the line." — DEMO cv_274f233cec5a,
            # cv_1f3a067e03ab: labelled hold at 0.98-0.99, dropped here, sent
            # to the workflow as an unmatched answer, two "sorry, I did not
            # understand" and then the ask's fallback edge). Such wording
            # corroborates the label too, unless the same turn says the wait
            # is refused, already over, or carries the answer
            # (shared.orchestration.hold_intent).
            source = "decision" if orchestrated is not None else "classifier"
            confidence = getattr(
                orchestrated if orchestrated is not None else classification,
                "confidence", None,
            )
            try:
                confidence = None if confidence is None else float(confidence)
            except (TypeError, ValueError):
                confidence = None
            evidence = hold_evidence(text)
            counter = hold_counter_evidence(text)
            # Wording absent: only the decision layer's own confident,
            # non-question reading is left. Recorded for every tenant
            # (``would_trust``), acted on for a tenant that opted in.
            would_trust = bool(
                evidence is None and counter is None and orchestrated is not None
                and confidence is not None and confidence >= _HOLD_TRUST_MIN_CONFIDENCE
                and not looks_like_question(text)
            )
            if evidence is not None and counter is None and (
                confidence is None or confidence >= _HOLD_LABEL_MIN_CONFIDENCE
            ):
                ports.add_event(
                    "hold_label_corroborated", source=source, evidence=evidence,
                )
                trace.add("hold_reconciliation", False, "hold_wording", "hold_label_corroborated")
            elif would_trust and turn.hold_trust_decision:
                ports.add_event(
                    "hold_label_corroborated", source=source, evidence="decision_trusted",
                )
                trace.add("hold_reconciliation", False, "hold_trust", "hold_label_trusted")
            else:
                ports.add_event(
                    "hold_label_rejected", source=source, evidence=evidence,
                    counter=counter, would_trust=would_trust,
                )
                trace.overrule(
                    trace.understood_by if trace.understood_by is not None else "route",
                    "hold_reconciliation", "signal",
                )
                signal = None
                if classification is not None:
                    classification.signal = None
                trace.add("hold_reconciliation", True, "hold_wording", "hold_label_rejected")
        elif (
            signal in (None, "question") and orchestrated is None and collaborators.policy is None
            and getattr(classification, "source", "regex") in ("regex", "none")
        ):
            trace.add("hold_reconciliation", False, "hold_wording", "no_uncorroborated_hold")
            # No model read this turn (the decision call failed, or the
            # classifier ran out of its budget and fell back to regex), so
            # there is no label to corroborate. Wording that asks the BOT for
            # time or to stay on the line still means what it says (LOCAL
            # voice run 2026-11-26: "जी मुझे थोड़ा टाइम दीजिए मैं देख रहा हूँ" at a
            # Terminal ID ask, classifier timeout at 2.0 s → "sorry, I did
            # not understand"). Bots with a domain policy keep their own
            # reading: on a collections call "thoda time dijiye" asks for
            # more time to pay. The regex 'question' shape does not stand in
            # the way ("can you give me some time so that I can check?");
            # a question ABOUT time ("kitna time lagega?") is no request.
            explicit = explicit_wait_request(text)
            if explicit is not None:
                ports.add_event(
                    "hold_label_corroborated", source="wording", evidence=explicit,
                )
                signal = "hold"
                trace.add("wording_only_wait", True, "wording", "explicit_wait")
            else:
                trace.add("wording_only_wait", False, "wording", "no_explicit_wait")
        else:
            trace.add("hold_reconciliation", False, "hold_wording", "no_uncorroborated_hold")
        # Opening fallback must see the semantic understanding, even when
        # classification found no configured business intent to upgrade.
        decision = replace(decision, signal=signal)
        return decision, classification, signal

    def _resolve_clarification(
        self, turn: UnderstandingInput, ports: UnderstandingPorts,
        collaborators: UnderstandingCollaborators, decision: RouteDecision,
        classification: IntentClassification | None, orchestrated: ConversationDecision | None,
        signal: str | None,
        trace: _UnderstandingTrace,
    ) -> tuple[
        RouteDecision, IntentClassification | None, ConversationDecision | None, str | None, bool,
    ]:
        text = turn.text
        if (
            ports.pending_context_clarification is not None
            and ports.active_workflow is not None and collaborators.policy is None
            and orchestrated is not None and orchestrated.scope == SCOPE_IN
            and orchestrated.confidence >= .85 and not orchestrated.context_question
            and not orchestrated.needs_clarification
            and orchestrated.requested_action == "continue_workflow"
            and not orchestrated.tool_request
            and decision.kind not in (
                RouteKind.CALL_CONTROL, RouteKind.HANDOFF, RouteKind.SAFETY,
                RouteKind.KNOWLEDGE, RouteKind.TOOL,
            )
            and signal not in ("question", "hold", "stop", "wrong_person")
            and not ports.presence_check_only(text) and not looks_like_question(text)
        ):
            # The caller may abandon their side-question and explicitly
            # answer the actual business question instead. Require a clear
            # validated answer with substance; bare acknowledgements stay
            # owned by the clarification and cannot grant business consent.
            ports.snapshot_context_clarification(text)
            ports.pending_context_clarification = None
            trace_before = decision
            decision = replace(
                decision, kind=RouteKind.WORKFLOW, action=ports.active_workflow,
                reason="context_clarification_return_to_business",
            )
            trace.route_change(trace_before, decision, "context_clarification_return")
            ports.add_event("context_clarification_return_to_business")
            trace.add("context_clarification_return", True, "context", "return_to_business")
        else:
            trace.add("context_clarification_return", False, "context", "no_return_to_business")
        context_clarification_reply = bool(
            ports.pending_context_clarification is not None
            and ports.active_workflow is not None and collaborators.policy is None
            and decision.kind not in (
                RouteKind.CALL_CONTROL, RouteKind.HANDOFF, RouteKind.SAFETY,
                RouteKind.TOOL, RouteKind.KNOWLEDGE,
            )
            and signal != "hold"
            and signal not in ("stop", "wrong_person")
            and not (decision.kind == RouteKind.WORKFLOW and decision.action
                     and decision.action != ports.active_workflow)
            and not (classification is not None and classification.tool_name)
            and not (orchestrated is not None and orchestrated.tool_request)
            and not (orchestrated is not None and orchestrated.requested_action in (
                "end_call", "escalate_to_human",
            ))
        )
        if context_clarification_reply:
            # The last audible question asked which event/person the caller
            # meant. Even an affirmative cannot answer the business step
            # underneath it. Control, scope and explicit tool routes retain
            # their ordinary priority below.
            trace_before = decision
            decision = replace(
                decision, kind=RouteKind.CHAT, action=None, signal="question",
                reason="context_clarification_followup",
            )
            trace.route_change(trace_before, decision, "context_clarification_followup")
            signal = "question"
            if orchestrated is not None and orchestrated.scope == SCOPE_IN:
                orchestrated = ConversationDecision(
                    signal="question", confidence=orchestrated.confidence,
                    context_question=True,
                    needs_clarification=(orchestrated.needs_clarification
                                         or not orchestrated.context_question
                                         or ports.presence_check_only(text)),
                    next_action="answer", source=orchestrated.source,
                )
            classification = None
            trace.add("context_clarification_followup", True, "context", "clarification_owns_reply")
        else:
            trace.add("context_clarification_followup", False, "context", "no_clarification_reply")
        if (
            ports.active_workflow is not None and decision.kind == RouteKind.WORKFLOW
            and orchestrated is not None
            and not orchestrated.context_question
            and (orchestrated.needs_clarification or orchestrated.decision in (
                "ambiguous", "needs_clarification",
            ))
        ):
            # A polarity label is not permission to advance when the same
            # validated decision explicitly says the answer is unclear.
            # Keep the pending step and its side effects untouched.
            signal = None
            trace_before = decision
            decision = replace(
                decision, kind=RouteKind.CHAT, signal=None,
                reason="workflow_answer_ambiguous",
            )
            trace.route_change(trace_before, decision, "ambiguous_workflow_answer")
            if classification is not None:
                classification.signal = None
            ports.add_event("workflow_answer_needs_clarification")
            trace.add("ambiguous_workflow_answer", True, "decision_engine", "workflow_answer_ambiguous")
        else:
            trace.add("ambiguous_workflow_answer", False, "decision_engine", "no_ambiguous_workflow_answer")
        return decision, classification, orchestrated, signal, context_clarification_reply
