"""One bounded LLM analysis per completed call → validated PostCallAnalysis.

A single structured request covers summary, outcome, commitments, slots and
the proposed Next Best Action (the deterministic layer in
:mod:`shared.post_call.nba` then reconciles the proposal with recorded
platform state). The prompt is built entirely from the bot's configured goal
policy plus the call's own transcript/final state — no tenant wording lives
here.

Failure never raises into the processor's control flow:
``analyze_call`` returns None (the caller retries or falls back) and
``fallback_analysis`` builds an honest deterministic record from what the
platform itself observed, so the next call still gets safe context even when
the model is down.
"""

import asyncio
import json
import logging
import re
import unicodedata
from datetime import datetime, timezone
from typing import NamedTuple

from shared.orchestration.goal_engine import BotGoalPolicy
from shared.orchestration.workflow_corrections import correction_from_state
from shared.ist import as_utc
from shared.orchestration.time_context import resolve_zone
from shared.post_call.nba import allowed_next_actions, decide_next_best_action
from shared.post_call.schema import (
    NextBestAction,
    PostCallAnalysis,
    parse_analysis,
)
from shared.post_call.structured import (
    derive_structured_fields,
    evidence_field_specs,
    evidence_fields_prompt_block,
    summary_fields_prompt_block,
)

logger = logging.getLogger(__name__)

_JSON_BLOCK = re.compile(r"\{.*\}", re.S)
_MAX_TURN_CHARS = 300
_MAX_TRANSCRIPT_TURNS = 60
# The provider's limit counts the model's own thinking as well as its answer.
# Measured on 2026-12-24 (gpt-6-luna, a 24-turn call): the answer alone is
# 700-890 tokens and the thinking 400-1,090 more. At the earlier limit of 900
# every such call came back empty (finish "length", all 900 spent thinking),
# so the calls with the most to summarise were the ones left without a
# summary. The limit is a ceiling against a runaway answer, not a target: a
# short call still stops at its own length.
_MAX_TOKENS = 4000
# The focused evidence request reads EVERY turn, whole (a correction early in
# a long call, a full address), and answers with a handful of keys. Its answer
# is small, its thinking is not; the same ceiling applies.
_EVIDENCE_TURN_CHARS = 4000
_EVIDENCE_MAX_TOKENS = 4000
_DEFAULT_TIMEOUT_SECONDS = 25.0

# Event kinds worth showing the analyst (verified facts and platform
# decisions); everything else in the event stream is diagnostics.
_FACT_EVENT_KINDS = (
    "tool_executed", "payment_verification", "call_control", "handoff",
    "intent_classified", "orchestration_decision", "language_detected",
)
_MAX_FACT_EVENTS = 12


def build_analysis_llm(config, *, direct: bool = False):
    """The LLM the post-call analysis runs on.

    Prefers the bot's configured orchestration engine (same override the
    Goal Engine uses); falls back to the conversation LLM. Deliberately free
    of any voice-runtime imports so the processor can run in any process.

    ``direct`` asks the same model for its answer at the lowest reasoning
    effort it accepts: the form a repeated attempt uses, because an attempt
    that ran out of room or time while thinking fails the same way when it is
    asked the same way again. Models without that option ignore it.
    """
    from shared.providers.base import ProviderConfig
    from shared.providers.factory import get_llm_provider

    llm_conf = dict(config.llm or {})
    orchestration = llm_conf.get("orchestration") or {}
    reuse = bool(orchestration.get("provider")) and orchestration.get(
        "source", "bot",
    ) in ("bot", "reasoning_fallback")
    chosen = orchestration if reuse else llm_conf
    # The decision engine's service tier (e.g. "fast", billed at a premium)
    # buys per-turn latency; post-call analysis is not latency-bound.
    extra = {k: v for k, v in (chosen.get("extra") or {}).items() if k != "service_tier"}
    if direct:
        extra["reasoning_effort"] = "lowest"
    return get_llm_provider(ProviderConfig(
        provider=chosen.get("provider") or "openai",
        model=chosen.get("model") or "",
        api_key_reference=chosen.get("api_key_reference") or "",
        timeout_seconds=float(chosen.get("timeout_seconds")
                              or _DEFAULT_TIMEOUT_SECONDS),
        extra=extra,
    ))


def _cut_off_note(result, limit: int) -> str | None:
    """Why an answer stopped at the limit, or None when it ended by itself.

    Providers name the cause differently ("length", "max_tokens",
    "MAX_TOKENS"); the numbers say whether the room went to thinking.
    """
    reason = str(getattr(result, "finish_reason", "") or "").lower()
    if reason != "length" and "max_tokens" not in reason:
        return None
    return "%d output tokens (%d of them thinking) at a limit of %d" % (
        int(getattr(result, "output_tokens", 0) or 0),
        int(getattr(result, "reasoning_tokens", 0) or 0),
        limit,
    )


def _transcript_block(turns: list[dict], *, numbered: bool = False) -> str:
    """The transcript as the analyst sees it.

    Compact by default (the last 60 turns, 300 characters each — enough for
    a narrative). ``numbered`` is the evidence request's form: every turn,
    whole, prefixed ``[turn N]`` so the model can cite a customer turn by
    number (N counts every recorded turn, spoken or not, so the citation maps
    straight back onto ``turns``).
    """
    lines: list[str] = []
    for index, turn in enumerate(turns if numbered else turns[-_MAX_TRANSCRIPT_TURNS:]):
        role = "Customer" if turn.get("role") == "user" else "Bot"
        text = " ".join(str(turn.get("text") or "").split())[
            :_EVIDENCE_TURN_CHARS if numbered else _MAX_TURN_CHARS
        ]
        if text:
            prefix = f"[turn {index + 1}] " if numbered else ""
            lines.append(f"{prefix}{role}: {text}")
    return "\n".join(lines) or "(no spoken turns)"


# Quotation marks a model wraps its quote in are not part of the utterance.
_QUOTE_WRAPPERS = "\"'“”‘’«»`"


def _normalized_words(text) -> str:
    return " ".join(unicodedata.normalize("NFC", str(text or "")).casefold().split())


def _span_in_turn(quote, turn_text: str) -> str | None:
    """The quote as it occurs in the turn (verbatim up to case, Unicode form,
    whitespace and surrounding punctuation), else None."""
    if not isinstance(quote, str):
        return None
    wanted = _normalized_words(quote.strip().strip(_QUOTE_WRAPPERS).strip(" .!?,।॥"))
    if not wanted:
        return None
    text = " ".join(str(turn_text or "").split())
    folded = _normalized_words(text)
    if len(folded) != len(text):
        # Case folding changed the length (rare scripts): fall back to a
        # whole-turn match, the attribution check still holds.
        return text if wanted in folded else None
    start = folded.find(wanted)
    return text[start:start + len(wanted)] if start >= 0 else None


def _expand_turn_references(raw, turns: list[dict]) -> dict[str, str]:
    """``{field: cited customer text}`` from the model's evidence map.

    The preferred form is ``{"turn": N, "quote": "<words>"}``: the turn must
    be the customer's and the quote must occur verbatim in THAT turn — the
    quote, as it reads in the transcript, becomes the evidence (a bot turn or
    a quote the cited turn does not contain drops the entry, so the field
    fails closed). A bare turn number (older prompt shape) expands to the
    whole customer turn; a bare string is kept for customer_evidence to check.
    """
    if not isinstance(raw, dict):
        return {}
    expanded: dict[str, str] = {}
    for name, value in raw.items():
        quote = None
        if isinstance(value, dict):
            quote = value.get("quote")
            value = value.get("turn")
            if isinstance(value, str) and value.strip().isdigit():
                value = int(value.strip())
        if type(value) is int:
            turn = turns[value - 1] if 1 <= value <= len(turns) else {}
            if turn.get("role") != "user":
                continue
            text = " ".join(str(turn.get("text") or "").split())[:_EVIDENCE_TURN_CHARS]
            if isinstance(quote, str) and quote.strip():
                span = _span_in_turn(quote, text)
                if span is None:
                    continue
                expanded[str(name)] = span
            else:
                expanded[str(name)] = text
        elif isinstance(value, str) and value.strip():
            expanded[str(name)] = value
    return expanded


def _local_reference(policy: BotGoalPolicy, reference: datetime) -> datetime:
    """The call moment on the clock the caller lives by: the zone an
    evidence-backed date field names, India time otherwise. On the UTC clock
    a call at 02:00 IST belongs to the previous day and 'kal' resolves one
    day early."""
    local_date_spec = next((
        spec for spec in policy.summary_fields
        if spec.evidence_required and spec.type == "date" and spec.timezone
    ), None)
    zone = resolve_zone(local_date_spec.timezone if local_date_spec else None)
    return as_utc(reference).astimezone(zone)


def _fact_events_block(events: list[dict]) -> str:
    lines: list[str] = []
    for event in events:
        kind = event.get("kind")
        if kind not in _FACT_EVENT_KINDS:
            continue
        detail = {
            k: v for k, v in event.items()
            if k not in ("kind", "at") and v not in (None, "", [], {})
        }
        lines.append(f"- {kind}: {json.dumps(detail, ensure_ascii=False, default=str)[:220]}")
        if len(lines) >= _MAX_FACT_EVENTS:
            break
    return "\n".join(lines)


def _policy_block(policy: BotGoalPolicy) -> str:
    lines = [f"- Role: {policy.role or 'voice assistant'}"]
    if policy.domain:
        lines.append(f"- Domain: {policy.domain}")
    for goal in policy.goals:
        if goal.description:
            lines.append(
                f"- Goal: {goal.description}"
                + (f" (complete when: {goal.completion})" if goal.completion else "")
            )
    if policy.slots:
        lines.append(
            "- Values the bot collects (use these EXACT names in "
            "collected_slots / missing_slots): "
            + ", ".join(spec.name for spec in policy.slots)
        )
    if policy.completion_criteria:
        lines.append("- Completion criteria: " + "; ".join(policy.completion_criteria[:6]))
    return "\n".join(lines)


def _build_system(policy: BotGoalPolicy, *, reference: datetime) -> str:
    reference = _local_reference(policy, reference)
    actions = ", ".join(allowed_next_actions(policy))
    weekday = reference.strftime("%A")
    structured_block = summary_fields_prompt_block(policy, reference=reference)
    structured_json = (
        '  "structured_fields": {<field name>: <allowed value or null>},\n'
        if structured_block else ""
    )
    return (
        "You are the POST-CALL analyst for a phone voice agent. The call has "
        "ended. From the transcript and the recorded platform facts, produce "
        "ONE JSON object describing what happened — for the agent that will "
        "handle this customer's NEXT call. The customer may have spoken "
        "Hindi, English or mixed Hinglish.\n\n"
        "# The bot whose call you are analyzing\n"
        + _policy_block(policy)
        + (("\n\n" + structured_block) if structured_block else "")
        + f"\n\n# Time reference\nThe call happened on {reference.date().isoformat()} "
        f"({weekday}). Resolve every relative date the customer used "
        "(tomorrow, Monday, कल, परसों, अगले हफ़्ते…) to an ABSOLUTE ISO date "
        "using this reference.\n\n"
        "# Output — ONLY this JSON object, no prose, no fences\n"
        "{\n"
        '  "call_outcome": <short snake_case label for how the call ended, '
        "e.g. promise_to_pay, refusal, callback_requested, wrong_person, "
        "goal_completed, incomplete — pick what fits THIS domain>,\n"
        '  "summary": <3-6 factual sentences: what the bot asked, what the '
        "customer said, what was agreed or refused, and what remains open. "
        "Written in English regardless of the call language.>,\n"
        '  "customer_intent": <short snake_case label>,\n'
        '  "customer_sentiment": <short snake_case label, e.g. cooperative, '
        "firm_refusal, frustrated, neutral>,\n"
        '  "customer_commitments": [{"type": <payment|callback|document|'
        "appointment|other>, \"description\": <what was committed, their "
        'words>, "amount": <number or null>, "currency": <"INR" etc or "">, '
        '"due_date": <ABSOLUTE "YYYY-MM-DD" or null>, "raw_due_expression": '
        '<the words the customer used for the date, verbatim>, "status": '
        '"promised"}],\n'
        '  "objections": [<customer objections, short>],\n'
        '  "important_facts": [<facts worth knowing next call, short>],\n'
        '  "resolved_items": [<items settled this call, snake_case>],\n'
        '  "unresolved_items": [<items still open, snake_case>],\n'
        '  "collected_slots": {<slot name>: <value the customer provided>},\n'
        '  "missing_slots": [<configured slots still missing>],\n'
        + structured_json
        + '  "next_best_action": {"action": <one of: ' + actions + ">, "
        '"reason": <short>, "priority": <low|medium|high|urgent>, '
        '"recommended_at": <ISO datetime or null>},\n'
        '  "follow_up_required": <bool>,\n'
        '  "confidence": <0..1>,\n'
        '  "dominant_language": <the language the CUSTOMER mostly spoke: '
        'locale like "hi-IN"/"en-IN">,\n'
        '  "last_customer_language": <language of their final turns>\n'
        "}\n\n"
        "# Rules (non-negotiable)\n"
        "- Facts only. Never invent amounts, dates, names or agreements the "
        "transcript does not contain.\n"
        "- A customer CLAIMING something happened (a payment, a submission) "
        "is a claim, not a verified fact — unless the platform facts below "
        "show a successful backend verification, keep verification in "
        "unresolved_items and never report the claim as completed.\n"
        "- If call_state.workflow_outcome_correction is contested, its "
        "previous_slots are disputed preimages, not final facts. Describe "
        "the caller's correction and the need for review. Do not list the "
        "disputed outcome as resolved or claim that a real external action "
        "was reversed. Preserve unrelated verified facts.\n"
        "- Commitments: capture amount/date exactly as spoken; resolve the "
        "date to ISO using the time reference; status is always 'promised' "
        "for new commitments.\n"
        "- Choose next_best_action ONLY from the allowed list.\n"
        "- No sensitive values: never include OTPs, card numbers, or full "
        "account numbers anywhere in the output."
    )


def _build_evidence_system(policy: BotGoalPolicy, *, reference: datetime) -> str:
    """The focused evidence request: customer-reported facts only.

    One short prompt per call, separate from the narrative analysis — the
    fields' rules are the bulk of it and the model's whole job is to read
    every customer turn and classify, which the narrative request (summary,
    commitments, next action, slots) demonstrably crowds out: in-flow remarks
    ("mera refund kab milega?" while the bot asked for a visit date) came back
    null from the combined prompt and settled from this one.
    """
    reference = _local_reference(policy, reference)
    specs = evidence_field_specs(policy)
    keys = ", ".join(f'"{spec.name}": <allowed value or null>' for spec in specs)
    cites = ", ".join(
        f'"{spec.name}": {{"turn": <Customer turn number as integer>, '
        '"quote": <exact words from that turn>} or null'
        for spec in specs
    )
    return (
        "You extract CUSTOMER-REPORTED facts from the transcript of a finished phone "
        "call handled by a voice agent. The customer may speak Hindi, English or mixed "
        "Hinglish. Only what the customer actually said counts; the bot's questions, "
        "readbacks, promises or refusals never establish a fact.\n\n"
        f"# The call\n- Agent role: {policy.role or 'voice assistant'}"
        + (f"\n- Domain: {policy.domain}" if policy.domain else "")
        + f"\n\n# Time reference\nThe call happened on {reference.date().isoformat()} "
        f"({reference.strftime('%A')}). Resolve a relative day from this date AND the tense of "
        "its clause: 'kal'/'कल' is the day before with a past-tense verb (kiya tha, diya tha, ho "
        "gaya) and the day after with a future one (karna, karunga, aayenge); 'parso'/'परसों' "
        "likewise two days away.\n\n"
        "# Method\n"
        "1. Read EVERY Customer turn in order. A fact mentioned in passing — while the "
        "bot was asking about something else, or that the bot ignored or deflected — "
        "still counts.\n"
        "2. For each field, find the Customer turn(s) that speak to it and apply the "
        "field's rules; a later clear correction wins — cite the turn that settles the "
        "final value and quote its words.\n"
        "3. A field with no supporting Customer turn is null. Never guess, never infer "
        "from a booking or a bot line.\n\n"
        "# Output — ONLY this JSON object, no prose, no fences\n"
        "{\n"
        f'  "structured_fields": {{{keys}}},\n'
        f'  "structured_field_evidence": {{{cites}}}\n'
        "}\n\n"
        + evidence_fields_prompt_block(policy, reference=reference)
    )


class TokenUsage(NamedTuple):
    """The tokens of one post-call request, as the provider reported them."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0

    @classmethod
    def of(cls, result) -> "TokenUsage":
        return cls(*(int(getattr(result, name, 0) or 0) for name in cls._fields))

    def plus(self, other: tuple) -> "TokenUsage":
        return TokenUsage(*(a + b for a, b in zip(self, TokenUsage(*other), strict=True)))


async def analyze_call(
    llm,
    *,
    policy: BotGoalPolicy,
    turns: list[dict],
    events: list[dict],
    final_state: dict,
    reference: datetime,
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
) -> tuple[PostCallAnalysis | None, TokenUsage | None]:
    """Run the single post-call analysis. Returns (analysis, token usage)."""
    state_lines = [
        f"- {key}: {json.dumps(value, ensure_ascii=False, default=str)[:200]}"
        for key, value in (final_state or {}).items()
        if value not in (None, "", [], {})
    ]
    facts = _fact_events_block(events or [])
    user = (
        "# Transcript\n" + _transcript_block(turns)
        + "\n\n# Platform facts recorded during the call (authoritative)\n"
        + ("\n".join(state_lines) or "- (none)")
        + (("\n" + facts) if facts else "")
        + "\n\nProduce the JSON object now."
    )
    try:
        result = await asyncio.wait_for(
            llm.generate(
                [{"role": "user", "content": user}],
                system=_build_system(policy, reference=reference),
                temperature=0.0,
                max_tokens=_MAX_TOKENS,
            ),
            timeout=timeout_seconds,
        )
    except Exception as exc:  # noqa: BLE001 — the processor retries/falls back
        logger.warning("post-call analysis LLM failed: %s", exc)
        return None, None
    usage = TokenUsage.of(result)
    raw = (getattr(result, "text", "") or "").strip()
    cut_off = _cut_off_note(result, _MAX_TOKENS)
    if cut_off:
        logger.warning("post-call analysis ran out of room: %s", cut_off)
    match = _JSON_BLOCK.search(raw)
    if match is None:
        logger.warning("post-call analysis returned no JSON: %r", raw[:120])
        return None, usage
    try:
        parsed = json.loads(match.group(0))
    except ValueError:
        logger.warning("post-call analysis returned invalid JSON: %r", raw[:120])
        return None, usage
    analysis = parse_analysis(parsed)
    if analysis is None:
        return None, usage
    analysis.resolve_dates(reference=_local_reference(policy, reference))
    return analysis, usage


async def extract_evidence_fields(
    llm,
    *,
    policy: BotGoalPolicy,
    turns: list[dict],
    reference: datetime,
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
) -> tuple[dict[str, str | None] | None, dict[str, str] | None, TokenUsage]:
    """The focused request for the evidence-required fields.

    Returns ``(proposed, evidence, usage)``: one proposed value per evidence
    field (None = unsettled) and the cited customer turn's text per field,
    both still to be validated by merge_structured_fields (vocabulary,
    attribution, topic clause). ``(None, None, usage)`` when the model failed
    or answered without JSON — the caller decides whether to retry. A policy
    without evidence fields costs nothing: ``({}, {}, TokenUsage())``.
    """
    specs = evidence_field_specs(policy)
    if not specs:
        return {}, {}, TokenUsage()
    user = (
        "# Transcript\n" + _transcript_block(turns, numbered=True)
        + "\n\nProduce the JSON object now."
    )
    try:
        result = await asyncio.wait_for(
            llm.generate(
                [{"role": "user", "content": user}],
                system=_build_evidence_system(policy, reference=reference),
                temperature=0.0,
                max_tokens=_EVIDENCE_MAX_TOKENS,
            ),
            timeout=timeout_seconds,
        )
    except Exception as exc:  # noqa: BLE001 — the processor retries/falls back
        logger.warning("post-call evidence extraction LLM failed: %s", exc)
        return None, None, TokenUsage()
    usage = TokenUsage.of(result)
    raw = (getattr(result, "text", "") or "").strip()
    cut_off = _cut_off_note(result, _EVIDENCE_MAX_TOKENS)
    if cut_off:
        logger.warning("post-call evidence extraction ran out of room: %s", cut_off)
    match = _JSON_BLOCK.search(raw)
    if match is None:
        logger.warning("post-call evidence extraction returned no JSON: %r", raw[:120])
        return None, None, usage
    try:
        parsed = json.loads(match.group(0))
    except ValueError:
        logger.warning("post-call evidence extraction returned invalid JSON: %r", raw[:120])
        return None, None, usage
    if not isinstance(parsed, dict):
        return None, None, usage
    fields_raw = parsed.get("structured_fields", parsed.get("structuredFields"))
    fields_raw = fields_raw if isinstance(fields_raw, dict) else {}
    lowered = {str(key).strip().lower(): value for key, value in fields_raw.items()}
    proposed: dict[str, str | None] = {}
    for spec in specs:
        value = lowered.get(spec.name.lower())
        if value is None or isinstance(value, (dict, list, bool)):
            proposed[spec.name] = None
        else:
            proposed[spec.name] = " ".join(str(value).split())[:1000] or None
    evidence = _expand_turn_references(
        parsed.get("structured_field_evidence", parsed.get("structuredFieldEvidence")), turns,
    )
    return proposed, evidence, usage


def fallback_analysis(
    *,
    final_state: dict,
    policy: BotGoalPolicy | None = None,
    reference: datetime | None = None,
) -> PostCallAnalysis:
    """Deterministic memory when analysis is unavailable.

    Built only from what the platform itself recorded (disposition, call
    state, language) — honest, low-confidence, never invented.
    """
    reference = reference or datetime.now(timezone.utc)
    disposition = str(final_state.get("disposition") or "").strip().lower()
    analysis = PostCallAnalysis(
        call_outcome=disposition or str(final_state.get("end_reason") or "incomplete"),
        summary="",
        confidence=0.0,
        source="fallback",
        dominant_language=str(final_state.get("language") or ""),
        last_customer_language=str(final_state.get("language") or ""),
    )
    if policy is not None and policy.summary_fields:
        # The workflow slots are platform-recorded facts — safe to report even
        # without an analysis; unknown fields stay None.
        derived = derive_structured_fields(
            policy, final_state.get("workflow_slots") or {},
            correction=correction_from_state(final_state.get("call_state")),
        )
        analysis.structured_fields = derived
        analysis.structured_field_sources = {
            name: "workflow" for name, value in derived.items() if value is not None
        }
    if correction_from_state(final_state.get("call_state")):
        analysis.call_outcome = "incomplete"
        analysis.follow_up_required = True
        if "workflow_outcome_contested" not in analysis.unresolved_items:
            analysis.unresolved_items.append("workflow_outcome_contested")
    analysis.next_best_action = decide_next_best_action(
        analysis,
        policy=policy,
        disposition=disposition or None,
        call_state=final_state.get("call_state") or {},
        escalated=bool(final_state.get("escalated")),
        workflow_active=bool(final_state.get("workflow_active")),
        now=reference,
    )
    if analysis.next_best_action.action in (
        "do_not_contact", "close_goal_completed", "no_action",
    ):
        analysis.follow_up_required = False
    return analysis


__all__ = [
    "TokenUsage",
    "analyze_call",
    "build_analysis_llm",
    "extract_evidence_fields",
    "fallback_analysis",
    "NextBestAction",
]
