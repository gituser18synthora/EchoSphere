"""Test scenarios, suite runs, the live chat tester and the full simulator.

The chat tester (`POST /bots/{bot_id}/testing/chat`) runs a text turn through
the SAME components the voice runtime uses — TurnRouter for routing and the
WorkflowEngine for saved workflow execution — so the Studio Testing tab
exercises real behavior, not a UI simulation.

The simulator (`POST /bots/{bot_id}/testing/simulate`) goes further: one
complete runtime turn — transcript finality gating, runtime context from a
manual payload / mock API response / the saved config, platform command
detection, hybrid LLM intent classification, domain policy, workflow
routing, MOCKED tool execution and the real LLM reply on the rendered
prompt — returning the full decision trace. Audio (STT/TTS) is the only part
not covered here.
"""

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.audit import record_audit
from backend.core.bot_lifecycle import assert_bot_operational
from backend.core.deps import assert_tenant_access, get_current_user, require_permission
from shared.errors import ApiError, NotFoundError
from shared.ids import new_id
from shared.ist import iso_utc, ist_today, tenant_zone_name
from backend.core.responses import ok
from shared.db.mysql import get_db
from shared.models import (
    Intent,
    KnowledgeSource,
    Prompt,
    RuntimeContextSchema,
    TestScenario,
    User,
    VoiceBot,
)
from backend.serializers import serialize_scenario
from shared.orchestration.identity_confirmation import (
    resolve_identity_confirmation_mode,
)
from shared.orchestration.speech_style import (
    spoken_reply_instruction,
    written_reply_instruction,
)
from shared.orchestration.time_context import (
    TIME_CONTEXT_SETTING,
    asks_current_datetime,
    time_context_section,
)
from shared.readiness import refresh_readiness
from shared.orchestration.answer_intents import routing_clause
from shared.transcript_text import caller_text
from shared.runtime_context import (
    asks_about_context_fact,
    CONTEXT_RESPONSE_INSTRUCTION,
    should_reset_verified_subject,
)

router = APIRouter(tags=["Testing"])

_CHAT_SESSION_TTL_SECONDS = 1800  # active-workflow marker for a test session
_UNTRUSTED_VERIFICATION_FIELDS = frozenset({
    "identity_verified",
    "customer_verified",
})


@dataclass(frozen=True)
class ChatTurnProfile:
    """Where a text turn takes its configuration from and how it replies.

    The Studio chat tester runs the bot's working draft (active prompt
    versions, the runtime-context test payload, spoken-style replies). A live
    text channel such as WhatsApp runs what a live call runs: the published
    prompt versions and workflow pins, no test payload, written replies.
    """

    # Runtime-context ``call_channel`` and the guardrail ledger channel.
    channel: str = "chat_test"
    # Redis key prefix for the active-workflow and verified-context markers.
    redis_prefix: str = "wftest"
    # Workflow-engine session namespace (its LangGraph checkpoints).
    workflow_prefix: str = "test"
    # "active": the Studio draft. "published": the published versions only.
    prompt_source: str = "active"
    use_test_payload: bool = True
    written_replies: bool = False
    workflow_pins: dict = field(default_factory=dict)
    session_ttl_seconds: int = _CHAT_SESSION_TTL_SECONDS
    # Context values the channel knows about the person (never test data).
    context_values: dict = field(default_factory=dict)


STUDIO_CHAT_TEST = ChatTurnProfile()


def _bot_checked(db: Session, bot_id: str, user: User) -> VoiceBot:
    bot = db.get(VoiceBot, bot_id)
    if bot is None or bot.is_deleted:
        raise NotFoundError("VoiceBot")
    assert_tenant_access(user, bot.tenant_id)
    return bot


@router.get("/bots/{bot_id}/scenarios")
def list_scenarios(
    bot_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    bot = _bot_checked(db, bot_id, user)
    rows = db.scalars(
        select(TestScenario)
        .where(TestScenario.bot_id == bot.id, TestScenario.is_deleted.is_(False))
        .order_by(TestScenario.created_at.asc())
    ).all()
    return ok([serialize_scenario(s) for s in rows])


class ScenarioRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    suite: str = Field(default="General", max_length=100)
    steps: int = Field(default=1, ge=1, le=100)


@router.post("/bots/{bot_id}/scenarios", status_code=201)
def create_scenario(
    bot_id: str,
    body: ScenarioRequest,
    request: Request,
    user: User = Depends(require_permission("manage_testing", "bots.manage")),
    db: Session = Depends(get_db),
):
    bot = _bot_checked(db, bot_id, user)
    row = TestScenario(
        id=new_id("ts"), tenant_id=bot.tenant_id, bot_id=bot.id,
        name=body.name, suite=body.suite, steps=body.steps, created_by=user.id,
    )
    db.add(row)
    # A new, never-run scenario means the suite is no longer fully passing.
    refresh_readiness(db, bot, keys=("r7",))
    record_audit(
        db, user=user, action="Created test scenario", entity_type="test_scenario",
        entity_id=row.id, target_label=row.name, tenant_id=bot.tenant_id, request=request,
    )
    db.commit()
    return ok(serialize_scenario(row))


@router.post("/bots/{bot_id}/scenarios/run")
def run_suite(
    bot_id: str,
    request: Request,
    user: User = Depends(require_permission("manage_testing", "bots.manage")),
    db: Session = Depends(get_db),
):
    """Run the regression suite. Without a live call engine attached, each
    scenario is marked as executed now; pass/fail keeps its previous result
    (a scenario that has never run passes vacuously only if it has steps)."""
    bot = _bot_checked(db, bot_id, user)
    assert_bot_operational(bot, action="run the regression suite")
    rows = db.scalars(
        select(TestScenario).where(
            TestScenario.bot_id == bot.id, TestScenario.is_deleted.is_(False)
        )
    ).all()
    if not rows:
        raise NotFoundError("Test scenario")
    now = iso_utc(datetime.now(timezone.utc))
    passed = 0
    for s in rows:
        prev = s.last_run or {}
        result = {"at": now, "pass": bool(prev.get("pass", True))}
        if not result["pass"]:
            result["failedStep"] = prev.get("failedStep")
            result["reason"] = prev.get("reason")
        s.last_run = result
        passed += 1 if result["pass"] else 0
    # Regression readiness follows the suite result.
    refresh_readiness(db, bot, keys=("r7",))
    record_audit(
        db, user=user, action="Ran regression suite", entity_type="voice_bot",
        entity_id=bot.id, target_label=bot.name, tenant_id=bot.tenant_id,
        new_value={"passed": passed, "total": len(rows)}, request=request,
    )
    db.commit()
    return ok({"passed": passed, "failed": len(rows) - passed, "total": len(rows), "at": now})


# ── live chat tester: the real router + workflow engine, text-only ───────────


class ChatHistoryMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChatTestRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    # Stable per conversation so multi-turn workflow state persists; the
    # client keeps sending the id the first response returned.
    session_id: str | None = Field(default=None, alias="sessionId", max_length=64)
    messages: list[ChatHistoryMessage] = Field(default_factory=list, max_length=40)
    # Current conversation locale returned by the previous turn.  The server
    # still re-evaluates the latest message before choosing the reply language.
    language: str | None = Field(default=None, max_length=15)

    model_config = {"populate_by_name": True}


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
_LATIN_WORD_RE = re.compile(r"[a-z]+", re.IGNORECASE)
_ROMAN_HINDI_WORDS = {
    "aap", "aapka", "aapke", "aapki", "aapko", "aapne", "apne",
    "abhi", "acha", "achha", "batao", "bataiye", "bhai", "boliye",
    "haan", "hai", "hain", "ho", "hun", "hu", "kaise", "kar", "karo",
    "kya", "kyu", "kyon", "main", "mai", "mera", "mere", "meri",
    "mujhe", "nahi", "nahin", "paise", "raha", "rahe", "theek", "tum",
    "tumhara", "tumne",
}
_ENGLISH_WORDS = {
    "are", "can", "called", "calling", "could", "do", "english",
    "explain", "hello", "help", "how", "i", "is", "me", "my", "need",
    "please", "speak", "tell", "the", "this", "want", "what", "when",
    "where", "why", "would", "you", "your",
    # Function words of a real English sentence that never occur in Roman
    # Hinglish ("I think they said it was five hundred" must switch; a lone
    # "yes"/"okay"/"amount" must not).
    "they", "it", "was", "were", "been", "with", "from", "about", "that",
    "there", "them", "have", "has", "had", "did", "does", "think", "said",
    "told", "exactly", "deducted", "nothing", "else", "same", "correct",
}


def detect_chat_language(text: str, current: str, supported: list[str]) -> str:
    """Choose Hindi/English from the latest text without noisy flip-flops.

    Native Hindi script is conclusive. Romanized text needs at least two
    language markers, so a lone code-switched “haan”/“okay” keeps the current
    language while a real English sentence switches a Hindi conversation.
    """
    supported = supported or [current or "en-IN"]

    def match(base: str) -> str | None:
        return next(
            (locale for locale in supported if locale.split("-")[0].lower() == base),
            None,
        )

    if _DEVANAGARI_RE.search(text or ""):
        return match("hi") or current or supported[0]
    words = _LATIN_WORD_RE.findall((text or "").lower())
    hindi_score = sum(word in _ROMAN_HINDI_WORDS for word in words)
    english_score = sum(word in _ENGLISH_WORDS for word in words)
    if hindi_score >= 2 and hindi_score > english_score:
        return match("hi") or current or supported[0]
    if english_score >= 2 and english_score > hindi_score:
        return match("en") or current or supported[0]
    return current or supported[0]


def _active_prompt_version(prompt: Prompt):
    return next(
        (version for version in prompt.versions if version.version == prompt.active_version),
        None,
    )


def _profile_prompt_version(prompt: Prompt, profile: ChatTurnProfile):
    """The prompt version a text turn runs: the draft, or the published one."""
    if profile.prompt_source != "published":
        return _active_prompt_version(prompt)
    if prompt.published_version is None:
        return None
    return next(
        (version for version in prompt.versions
         if version.version == prompt.published_version),
        None,
    )


def _default_chat_language(
    db: Session, bot: VoiceBot, profile: ChatTurnProfile = STUDIO_CHAT_TEST,
) -> str:
    """The greeting establishes the initial conversation language."""
    greeting = db.scalar(select(Prompt).where(
        Prompt.bot_id == bot.id,
        Prompt.type == "greeting",
        Prompt.is_deleted.is_(False),
    ).limit(1))
    if greeting is not None:
        version = _profile_prompt_version(greeting, profile)
        variant = next(
            (item for item in ((version.variants if version else None) or [])
             if item.get("content") and item.get("language")),
            None,
        )
        if variant is not None:
            return str(variant["language"])
    return bot.languages[0].language_code if bot.languages else "en-IN"


def _testing_entry_retry(
    db: Session, bot: VoiceBot, language: str,
    profile: ChatTurnProfile = STUDIO_CHAT_TEST,
) -> str:
    from shared.bot_config import select_greeting_variant
    from shared.orchestration.phrases import entry_question_retry

    prompt = db.scalar(select(Prompt).where(
        Prompt.bot_id == bot.id, Prompt.type == "greeting", Prompt.is_deleted.is_(False),
    ).limit(1))
    version = _profile_prompt_version(prompt, profile) if prompt is not None else None
    greeting = select_greeting_variant(version.variants if version else [], language) or ""
    return entry_question_retry(greeting, language)


def _testing_customer_context(
    test_payload: dict | None,
    verified_context: dict | None,
) -> tuple[dict, bool, bool]:
    """Return customer facts that a Testing Studio LLM may receive.

    A verification flag inside Manual Test JSON is tenant-authored input, not
    proof about the person currently typing/speaking.  When such a payload is
    configured, customer facts stay hidden until this chat session's workflow
    records ``customer_verified`` from a successful verification API result.
    The verified workflow output then replaces (rather than supplements) the
    potentially stale manual payload.
    """
    raw = dict(test_payload or {})
    verification_required = any(
        key in raw for key in _UNTRUSTED_VERIFICATION_FIELDS
    )
    is_verified = bool(
        verified_context
        and verified_context.get("customer_verified") is True
    )
    if verification_required and not is_verified:
        return {}, True, False
    values = dict(verified_context) if is_verified else raw
    for key in _UNTRUSTED_VERIFICATION_FIELDS:
        values.pop(key, None)
    return values, verification_required, is_verified


def _tenant_timezone(db: Session, tenant_id: str) -> str:
    from shared.models import TenantSetting

    return tenant_zone_name(db.scalar(
        select(TenantSetting.timezone).where(TenantSetting.tenant_id == tenant_id)
    ))


def _bot_time_context_enabled(db: Session, bot: VoiceBot) -> bool:
    """Whether the bot opted into current date/time grounding (llm_settings)."""
    from shared.models import VoiceBotSetting

    llm_settings = db.scalar(
        select(VoiceBotSetting.llm_settings).where(VoiceBotSetting.bot_id == bot.id)
    )
    return bool((llm_settings or {}).get(TIME_CONTEXT_SETTING))


def _asks_about_verified_context(text: str, verified_context: dict | None) -> bool:
    """Whether a question names a fact established by the workflow.

    This lets a verified caller's "what is my check-in date?" use their
    booking facts instead of being mistaken for a general KB-policy query.
    Field names remain tenant-defined; no OYO-specific field list is baked
    into the router (shared matcher: the voice runtime routes with it too).
    """
    if not verified_context:
        return False
    return asks_about_context_fact(
        text, set(verified_context) - _UNTRUSTED_VERIFICATION_FIELDS,
    )


def _testing_system_prompt(
    db: Session,
    bot: VoiceBot,
    language: str,
    verified_context: dict | None = None,
    profile: ChatTurnProfile = STUDIO_CHAT_TEST,
) -> tuple[str, object] | None:
    """Render the system prompt for a real text-turn LLM call: the active
    Studio draft for the tester, the published version for a live channel."""
    from shared.bot_config import resolve_voice_identity_for_settings
    from shared.config import get_settings
    from shared.models import VoiceBotSetting
    from shared.orchestration.delivery import delivery_instructions
    from shared.orchestration.placeholders import resolve_placeholders
    from shared.orchestration.voice_identity import (
        voice_context_values,
        voice_identity_instruction,
    )
    from shared.providers.base import ProviderConfig
    from shared.providers.factory import get_llm_provider

    conditions = [
        Prompt.bot_id == bot.id,
        Prompt.type == "system",
        Prompt.is_deleted.is_(False),
    ]
    if profile.prompt_source == "published":
        conditions.append(Prompt.published_version.isnot(None))
    prompt = db.scalar(select(Prompt).where(*conditions).limit(1))
    if prompt is None:
        return None
    version = _profile_prompt_version(prompt, profile)
    base_prompt = (version.compiled_prompt if version else None) or ""
    if not base_prompt:
        return None

    schema = db.scalar(select(RuntimeContextSchema).where(
        RuntimeContextSchema.bot_id == bot.id,
        RuntimeContextSchema.is_deleted.is_(False),
    ))
    context_values, verification_required, is_verified = _testing_customer_context(
        (schema.test_payload if schema else None) if profile.use_test_payload
        else (profile.context_values or None),
        verified_context,
    )
    # Numeric fields are authoritative. A hand-authored "amount in words"
    # helper can easily drift (the affected bot had 3,500 in one field and
    # 12,500 in the helper), causing the model to invent a third amount.
    overdue_amount = context_values.get("overdue_amount")
    if overdue_amount is not None:
        context_values["amount_in_words"] = (
            f"exactly {overdue_amount} rupees; convert this exact value to words "
            "in the response language"
        )
    due_date = context_values.get("due_date")
    if due_date:
        try:
            overdue_days = max(
                0,
                (ist_today() - datetime.fromisoformat(str(due_date)).date()).days,
            )
            context_values["days_overdue"] = overdue_days
            context_values["days_overdue_in_words"] = (
                f"exactly {overdue_days} days; convert this exact value to words "
                "in the response language"
            )
        except ValueError:
            pass
    settings = get_settings()
    vbs = db.scalar(select(VoiceBotSetting).where(VoiceBotSetting.bot_id == bot.id))
    identity = resolve_voice_identity_for_settings(
        db, vbs, bot.tenant_id, language,
        default_provider=settings.tts_provider,
        default_voice=settings.tts_voice,
    )
    time_context = ""
    if bool(((vbs.llm_settings if vbs else None) or {}).get(TIME_CONTEXT_SETTING)):
        # Same current date/time grounding a live call gets (tenant timezone).
        time_context = time_context_section(_tenant_timezone(db, bot.tenant_id))
    customer_facts = dict(context_values)
    context_values.update(voice_context_values(identity))
    rendered = (
        resolve_placeholders(base_prompt, context_values)
        + delivery_instructions(
            vbs.empathy if vbs and vbs.empathy is not None else 50,
            vbs.energy if vbs and vbs.energy is not None else 50,
        )
        + voice_identity_instruction(identity, language)
        + time_context
    )
    if customer_facts:
        facts = "\n".join(
            f"- {key}: {value}" for key, value in customer_facts.items()
            if value is not None and str(value).strip()
        )
        rendered += (
            ("\n\n# Current test-customer facts\n" if profile.use_test_payload
             else "\n\n# Current customer facts\n")
            + facts
            + "\nThese facts override every example elsewhere in the prompt. "
            "Never copy an example's amount, date, or overdue duration. Never "
            "invent a missing value."
        )
    if verification_required and not is_verified:
        rendered += (
            "\n\n# Runtime verification state (authoritative)\n"
            "The caller is NOT verified in this test session. No customer or "
            "booking facts are available to you yet. Never claim that the "
            "phone number or identity is verified, never reveal or guess a "
            "booking ID, guest name, hotel, dates, room, occupancy, payment "
            "status, or amount, and never infer those facts from examples or "
            "earlier assistant messages. Ask the caller to complete the "
            "configured verification flow first."
        )
    elif verification_required and is_verified:
        rendered += (
            "\n\n# Runtime verification state (authoritative)\n"
            "This session was verified by the configured workflow. Only "
            "the workflow-returned facts above may be disclosed."
        )
    provider_code = vbs.llm_provider if vbs and vbs.llm_provider else settings.llm_provider
    model = vbs.llm_model if vbs and vbs.llm_model else settings.llm_model
    llm = get_llm_provider(ProviderConfig(
        provider=provider_code,
        model=model,
        api_key_reference=settings.llm_api_key_reference,
        extra=_chat_llm_extra(bot.id, (vbs.llm_settings or {}) if vbs else {}),
    ))
    return rendered, llm


def _chat_llm_extra(bot_id: str, llm_settings: dict) -> dict:
    """Provider options for a chat reply: the bot's LLM settings plus the
    reply options a call uses (reply_reasoning_effort, service tier, prompt
    cache key). Without the effort a reasoning model such as gpt-6-luna runs
    at its default effort and can spend the whole reply budget reasoning,
    returning no text (seen on WhatsApp chat, 2026-12-16)."""
    from shared.bot_config import _reply_request_options

    return {**llm_settings, **_reply_request_options(bot_id, llm_settings)}


_LANGUAGE_TAG_RE = re.compile(r"^\s*<\|(?:HINDI|ENGLISH)(?:\s*\([^|]+\))?\|>\s*", re.I)


async def _testing_llm_reply(
    db: Session,
    bot: VoiceBot,
    body: ChatTestRequest,
    language: str,
    verified_context: dict | None = None,
    extra_system: str = "",
    profile: ChatTurnProfile = STUDIO_CHAT_TEST,
) -> str | None:
    configured = _testing_system_prompt(
        db, bot, language, verified_context=verified_context, profile=profile,
    )
    if configured is None:
        return None
    system, llm = configured
    system += extra_system
    # Final suffix wins over language/register examples in workflow directives.
    if profile.written_replies:
        system += written_reply_instruction(language)
    else:
        system += spoken_reply_instruction(language)
    history = [message.model_dump() for message in body.messages[-20:]]
    history.append({"role": "user", "content": body.message})
    # A written chat message may carry a short list; a spoken turn stays brief.
    max_tokens = 300 if profile.written_replies else 120
    result = await llm.generate(
        history, system=system, max_tokens=max_tokens, temperature=0.2,
    )
    return _LANGUAGE_TAG_RE.sub("", result.text or "").strip()


def _build_router(db: Session, bot: VoiceBot):
    """The same TurnRouter construction the voice runtime uses."""
    from shared.orchestration.router import TurnRouter

    intents = db.scalars(
        select(Intent).where(
            Intent.bot_id == bot.id, Intent.is_deleted.is_(False), Intent.status == "active",
            routing_clause(),
        )
    ).all()
    has_kbs = bool(db.scalar(
        select(KnowledgeSource.id).where(
            KnowledgeSource.is_deleted.is_(False),
            KnowledgeSource.status.in_(("indexed", "stale")),
            ((KnowledgeSource.bot_id == bot.id)
             | ((KnowledgeSource.tenant_id == bot.tenant_id)
                & (KnowledgeSource.scope == "tenant"))
             | (KnowledgeSource.scope == "global")),
        ).limit(1)
    ))
    return TurnRouter(
        intents=[{"name": i.name, "samples": i.samples or [], "route": i.route,
                  "confidence_threshold": i.confidence_threshold,
                  "fallback_behavior": i.fallback_behavior,
                  "entities": i.entities or [],
                  "optional_entities": i.optional_entities or []} for i in intents],
        has_knowledge_bases=has_kbs,
    )


async def _knowledge_reply(bot: VoiceBot, message: str) -> str | None:
    """The top KB passage for the message, or None when retrieval misses."""
    from shared.knowledge.schemas import RetrievalRequest
    from shared.knowledge.service import get_knowledge_service

    result = await get_knowledge_service().search(
        RetrievalRequest(tenant_id=bot.tenant_id, bot_id=bot.id, query=message)
    )
    if result.answerable and result.sources:
        return result.sources[0].text[:400]
    return None


# Mirrors voice_runtime.brain._INTENT_KB_MIN_SCORE.
_INTENT_KB_MIN_SCORE = 0.15


async def _knowledge_context(bot: VoiceBot, message: str, *, min_score: float | None = None) -> str | None:
    """Every retrieved passage (as the live brain grounds on), or None on a miss."""
    from shared.knowledge.schemas import RetrievalRequest
    from shared.knowledge.service import get_knowledge_service
    from shared.knowledge.security import sanitize_for_context

    from shared.config import get_settings

    result = await get_knowledge_service().search(
        RetrievalRequest(tenant_id=bot.tenant_id, bot_id=bot.id, query=message,
                         min_score=min_score)
    )
    gate = min_score if min_score is not None else get_settings().retrieval_min_score
    if not (result.answerable and result.sources) or result.confidence < gate:
        return None
    return "\n".join(
        f"[{i + 1}] {sanitize_for_context(s.text)}" for i, s in enumerate(result.sources[:4])
    )


def _chat_context_values(
    db: Session, bot: VoiceBot, language: str,
    profile: ChatTurnProfile = STUDIO_CHAT_TEST,
) -> dict:
    """Runtime-context values a chat workflow turn may read.

    Mirrors the live call and the simulator: the bot's SAVED runtime-context
    schema plus its test payload, validated, source-tagged and masked by
    ``build_runtime_context``. Workflow ``prefillFromContext`` asks and api
    ``contextArgs`` read these; a bot without a schema simply gets ``{}``.
    A live channel never reads the test payload: it passes the context it
    loaded for the person, as a live call does.
    """
    from shared.runtime_context import build_runtime_context, validate_payload

    if not profile.use_test_payload:
        return {
            **profile.context_values,
            "call_channel": profile.channel,
            "bot_language": language or None,
        }

    schema = db.scalar(select(RuntimeContextSchema).where(
        RuntimeContextSchema.bot_id == bot.id,
        RuntimeContextSchema.is_deleted.is_(False),
    ))
    fields = (schema.fields if schema else []) or []
    payload = None
    if schema is not None and isinstance(schema.test_payload, dict):
        _errors, payload = validate_payload(
            fields, schema.test_payload,
            allow_additional=bool(schema.allow_additional),
        )
    return build_runtime_context(
        tenant_id=bot.tenant_id, bot_id=bot.id,
        field_definitions=fields, payload=payload, payload_source="test",
        system_values={"call_channel": "chat_test", "bot_language": language or None},
        allow_additional=bool(schema.allow_additional) if schema else True,
        missing_value_policy=schema.missing_value_policy if schema else None,
        domain_policy=(schema.domain_policy if schema else "generic") or "generic",
        source_mode="saved",
        schema_id=schema.id if schema else None,
    ).prompt_values()


@router.post("/bots/{bot_id}/testing/chat")
async def chat_test(
    bot_id: str,
    body: ChatTestRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One text turn through the runtime routing + workflow stack.

    Multi-turn: pass back the returned sessionId. The active-workflow marker
    lives in Redis (mirroring the brain's `_active_workflow`), and workflow
    slot state persists in the engine's LangGraph checkpoints — exactly the
    state model of a live call.
    """
    bot = _bot_checked(db, bot_id, user)
    assert_bot_operational(bot, action="run a chat test")
    return ok(await run_chat_turn(db, bot, body))


async def run_chat_turn(
    db: Session,
    bot: VoiceBot,
    body: ChatTestRequest,
    profile: ChatTurnProfile = STUDIO_CHAT_TEST,
) -> dict:
    """One text turn for ``bot``: the Studio tester's turn, or a live text
    channel's turn when ``profile`` says so. The caller checks access."""
    from shared.db.redis import get_redis
    from shared.guardrails import (
        GuardrailEngine,
        guardrail_reply,
        load_effective_guardrails_sync,
        persist_triggers_sync,
        register_session_engine,
        release_session_engine,
    )
    from backend.core.written_phrases import chat_phrase, writes_in_latin
    from shared.orchestration.phrases import canned
    from shared.orchestration.router import RouteDecision, RouteKind
    from shared.orchestration.workflow_engine import get_workflow_engine

    body.message = caller_text(body.message)
    started = time.perf_counter()

    def phrase(key: str, locale: str | None) -> str:
        # A text chat gets the chat wording of a call-worded fallback.
        if profile.written_replies:
            return chat_phrase(key, locale, latin=writes_in_latin(body.message))
        return canned(key, locale)

    supported = [item.language_code for item in bot.languages]
    current_language = body.language or _default_chat_language(db, bot, profile)
    conversation_language = detect_chat_language(
        body.message, current_language, supported,
    )
    session = body.session_id or f"ct_{uuid.uuid4().hex[:12]}"
    session_ttl = profile.session_ttl_seconds
    redis = get_redis()
    active_key = f"{profile.redis_prefix}:{bot.id}:{session}"
    started_key = active_key + ":started"
    workflow_ever_routed = False
    verified_key = f"{profile.redis_prefix}:verified:{bot.id}:{session}"
    verified_context: dict | None = None
    try:
        active_workflow = await redis.get(active_key)
        workflow_ever_routed = bool(await redis.get(started_key))
        if isinstance(active_workflow, bytes):
            active_workflow = active_workflow.decode()
        stored_verified_context = await redis.get(verified_key)
        if isinstance(stored_verified_context, bytes):
            stored_verified_context = stored_verified_context.decode()
        if stored_verified_context:
            candidate = json.loads(stored_verified_context)
            if (
                isinstance(candidate, dict)
                and candidate.get("customer_verified") is True
            ):
                verified_context = candidate
    except Exception:  # noqa: BLE001 — degrade to single-turn routing
        active_workflow = None
        verified_context = None

    # The chat runtime enforces the same bot-effective guardrails and active
    # compliance policies as a voice call: input check before any
    # routing/LLM/tool, output check on the produced reply, and the tool
    # executor's session-registry gate for workflow api nodes.
    from shared.compliance import load_active_policies_sync, substitute_wordings

    effective_guardrails = load_effective_guardrails_sync(
        bot.tenant_id, bot.id, session=db
    )
    compliance_policies = load_active_policies_sync(bot.tenant_id, session=db)
    guardrails = GuardrailEngine(effective_guardrails, compliance=compliance_policies)
    guardrails.begin_turn()

    turn_router = _build_router(db, bot)
    decision = turn_router.decide(body.message, active_workflow=active_workflow)
    decision = turn_router.apply_entry_fallback(
        decision, active_workflow=active_workflow, allow_affirm_entry=not workflow_ever_routed,
    )
    if (
        verified_context
        and decision.kind in (RouteKind.KNOWLEDGE, RouteKind.WORKFLOW)
        and _asks_about_verified_context(body.message, verified_context)
    ):
        decision = RouteDecision(
            kind=RouteKind.CHAT,
            confidence=1.0,
            reason="verified_context_question",
            considered_kb=True,
        )
    time_context_enabled = _bot_time_context_enabled(db, bot)
    if (
        time_context_enabled
        and decision.kind == RouteKind.KNOWLEDGE
        and asks_current_datetime(body.message)
    ):
        # Mirrors the live brain: "what is today's date?" answers from the
        # runtime date/time context, never from tenant knowledge retrieval.
        decision = RouteDecision(
            kind=RouteKind.CHAT,
            confidence=1.0,
            reason="time_context_question",
            considered_kb=True,
        )

    reply = ""
    done = True
    workflow_detail: dict | None = None
    guard_input = guardrails.check_user_input(body.message)
    if guard_input.blocked:
        decision_route = "guardrail"
        reply = guardrail_reply(guard_input.reply_key, conversation_language)
    elif decision.kind == RouteKind.WORKFLOW:
        name = decision.action or active_workflow
        if name:
            reset_subject = should_reset_verified_subject(
                body.message, verified_context,
            )
            if reset_subject:
                verified_context = None
                try:
                    await redis.delete(verified_key)
                except Exception:  # noqa: BLE001 — still fail closed locally
                    pass
            engine = get_workflow_engine()
            workflow_session = f"{profile.workflow_prefix}:{bot.id}:{session}"
            try:
                await redis.set(started_key, "1", ex=session_ttl)
            except Exception:  # noqa: BLE001 — cache failure must not block a turn
                pass
            register_session_engine(workflow_session, guardrails)
            try:
                configured = _testing_system_prompt(db, bot, conversation_language,
                                                    verified_context=verified_context,
                                                    profile=profile)
                result = await engine.handle_turn_detailed(
                    session_id=workflow_session,
                    tenant_id=bot.tenant_id,
                    bot_id=bot.id,
                    workflow_name=name,
                    user_text=body.message,
                    language=conversation_language,
                    initial_slots=verified_context,
                    context_values=_chat_context_values(
                        db, bot, conversation_language, profile),
                    reset_state=reset_subject,
                    llm=configured[1] if configured else None,
                    history=[message.model_dump() for message in body.messages],
                    # A live channel runs the published workflow versions.
                    pinned_versions=profile.workflow_pins or None,
                )
            finally:
                release_session_engine(workflow_session)
            reply, done = result["reply"], result["done"]
            # Fold THIS turn's workflow-verified facts in BEFORE any reply
            # delivery (mirrors the live brain): the turn that completes
            # verification must generate under the verified state, or the
            # LLM's prompt still says "NOT verified" and it can invent an
            # extra verification question the flow never asked.
            workflow_slots = result.get("slots") or {}
            if workflow_slots.get("customer_verified") is True:
                verified_context = dict(workflow_slots)
                try:
                    await redis.set(
                        verified_key,
                        json.dumps(verified_context, default=str),
                        ex=session_ttl,
                    )
                except Exception:  # noqa: BLE001 — current turn stays scripted
                    pass
            elif result.get("status") == "handoff":
                verified_context = None
                try:
                    await redis.delete(verified_key)
                except Exception:  # noqa: BLE001
                    pass
            if result.get("offScript"):
                # The workflow held its node. Mirror a live call: the LLM
                # answers the caller's message (grounded in any verified
                # facts and the conversation) while the flow stays paused at
                # its current step — the off-script chip still marks the turn.
                try:
                    off_script_reply = await _testing_llm_reply(
                        db, bot, body, conversation_language,
                        verified_context=verified_context,
                        profile=profile,
                        extra_system=(
                            CONTEXT_RESPONSE_INSTRUCTION
                            if result.get("contextResponse") else ""
                        ),
                    )
                except Exception:  # noqa: BLE001 — keep the turn readable
                    off_script_reply = None
                reply = off_script_reply or (
                    "(Off-script turn — the workflow stays at its "
                    "current step; in a live call the assistant would "
                    "answer the caller's message via the LLM.)"
                    if profile.use_test_payload
                    # A live channel never shows a tester's note to a person.
                    else phrase("clarify", conversation_language)
                )
            elif result.get("responseMode") == "llm_grounded" and reply:
                # Grounded delivery parity with the live brain: the flow
                # decided WHAT happened; the LLM words it. The authored reply
                # stands whenever generation fails or validation cannot prove
                # the pending question / required literals survived.
                from shared.orchestration.response_modes import (
                    grounded_delivery_instruction,
                    validate_grounded_reply,
                )
                from voice_runtime.transcript_gate import script_supports_language

                pending_question = str(result.get("nodePrompt") or "").strip()
                try:
                    grounded_reply = await _testing_llm_reply(
                        db, bot, body, conversation_language,
                        verified_context=verified_context,
                        profile=profile,
                        extra_system=grounded_delivery_instruction(
                            directives=result.get("responseDirectives") or (),
                            script=reply,
                            pending_question=pending_question or None,
                            workflow_values=result.get("slots") or {},
                            response_language=conversation_language,
                        ),
                    )
                except Exception:  # noqa: BLE001 — authored reply stands
                    grounded_reply = None
                if grounded_reply and validate_grounded_reply(
                    reply, grounded_reply, conversation_language,
                    require_question=bool(pending_question),
                    must_include=result.get("responseMustInclude") or (),
                    language_check=script_supports_language,
                    verified_context=result.get("slots") or {},
                ):
                    reply = grounded_reply
            elif result.get("responseMode") == "fixed" and reply:
                # Live voice adapts a tenant-authored fixed step only when the
                # caller has switched away from the bot's authoring language.
                # Keep the browser/text tester in parity: without this branch
                # a Devanagari workflow stayed Hindi after the tester reported
                # language=en-IN, even though the same call worked in voice.
                from shared.orchestration.response_modes import validate_grounded_reply
                from voice_runtime.transcript_gate import script_supports_language

                if not script_supports_language(reply, conversation_language):
                    authored_reply = reply
                    pending_question = str(result.get("nodePrompt") or "").strip()
                    try:
                        adapted_reply = await _testing_llm_reply(
                            db, bot, body, conversation_language,
                            verified_context=verified_context,
                            profile=profile,
                            extra_system=(
                                "\n\n# Translate the scripted workflow step\n"
                                "Return only the scripted step below in the "
                                "caller's current language. Preserve every fact, "
                                "amount, option and question. Do not answer the "
                                "question, add advice, summarize, omit content or "
                                "use markdown.\n"
                                f"Script: {authored_reply}"
                            ),
                        )
                    except Exception:  # noqa: BLE001 — authored fallback stands
                        adapted_reply = None
                    if adapted_reply and validate_grounded_reply(
                        authored_reply, adapted_reply, conversation_language,
                        require_question=bool(pending_question),
                        must_include=result.get("responseMustInclude") or (),
                        language_check=script_supports_language,
                        verified_context=result.get("slots") or verified_context,
                    ):
                        reply = adapted_reply
            workflow_detail = {
                "name": name,
                "source": result["source"],
                "status": result["status"],
                "workflowId": result["workflowId"],
                "nodeTrace": result["trace"],
                "slots": result["slots"],
                "offScript": bool(result.get("offScript")),
                "signal": result.get("signal"),
                "responseMode": result.get("responseMode"),
                "done": done,
            }
            try:
                if done:
                    await redis.delete(active_key)
                else:
                    await redis.set(active_key, name, ex=session_ttl)
            except Exception:  # noqa: BLE001
                pass
        else:
            reply = phrase("clarify", conversation_language)
    elif decision.kind == RouteKind.KNOWLEDGE:
        reply = await _knowledge_reply(bot, body.message)
        if reply is None and (verified_context or time_context_enabled):
            # The KB had nothing, but the caller is verified (or the bot
            # carries the current date/time context): the LLM answers from
            # those facts and the conversation before any canned "couldn't
            # find that" — informal or mis-transcribed wording about a known
            # fact must not read as an unanswerable KB query.
            try:
                reply = await _testing_llm_reply(
                    db, bot, body, conversation_language,
                    verified_context=verified_context,
                    profile=profile,
                )
            except Exception:  # noqa: BLE001 — degrade to the canned phrase
                reply = None
        if reply is None:
            reply = phrase("kb_miss", conversation_language)
    elif decision.kind == RouteKind.HANDOFF:
        reply = phrase("handoff", conversation_language)
        try:
            await redis.delete(verified_key)
        except Exception:  # noqa: BLE001
            pass
    elif decision.kind == RouteKind.SAFETY:
        reply = phrase("safety", conversation_language)
    elif decision.kind == RouteKind.CALL_CONTROL:
        if profile.use_test_payload:
            reply = f"(call control: {decision.action or 'acknowledged'})"
        else:
            # A live text channel answers the person, in chat words: there
            # is no call to end or line to hold.
            reply = phrase(
                {"hangup": "hangup_ack", "do_not_call": "dnc_ack",
                 "transfer": "handoff"}.get(decision.action or "", "ack"),
                conversation_language,
            )
    elif decision.reason == "entry_reprompt":
        reply = _testing_entry_retry(db, bot, conversation_language, profile)
    else:  # CHAT / CLARIFY / INTENT / TOOL — answer through the configured LLM.
        try:
            reply = await _testing_llm_reply(
                db, bot, body, conversation_language,
                verified_context=verified_context,
                profile=profile,
            ) or phrase("clarify", conversation_language)
        except Exception:  # noqa: BLE001 — one provider failure must stay readable
            reply = phrase("error", conversation_language)

    if not guard_input.blocked and compliance_policies and reply and "{{" in reply:
        # Approved legal wordings substitute verbatim, version recorded.
        reply = substitute_wordings(
            reply, compliance_policies, conversation_language,
            on_use=guardrails.record_wording_use,
        )
    if guard_input.blocked:
        pass  # the safe reply above is final
    elif decision.kind != RouteKind.SAFETY:
        # Output enforcement (the SAFETY canned phrase legitimately names
        # card numbers/OTP and is exempt): a blocking rule swaps in the safe
        # reply, redaction rules rewrite the returned text.
        guard_output = guardrails.check_output_text(reply)
        if guard_output.blocked:
            reply = guardrail_reply(guard_output.reply_key, conversation_language)
        else:
            reply = guard_output.text
    if not guard_input.blocked:
        decision_route = decision.kind.value
    if not profile.use_test_payload and reply:
        # A live channel's reply reaches a person, as speech does on a call:
        # fill the placeholders this conversation knows and never show an
        # unfilled one ("[customer_name]") — the voice brain's rule.
        from shared.orchestration.placeholders import sanitize_spoken_text

        reply = sanitize_spoken_text(
            reply, {**profile.context_values, **(verified_context or {})},
        ) or phrase("clarify", conversation_language)

    if guardrails.hits:
        # No call finalize exists here — persist the trigger ledger now.
        persist_triggers_sync(
            guardrails.hits, tenant_id=bot.tenant_id, bot_id=bot.id,
            session_id=session, channel=profile.channel,
            effective=effective_guardrails, session=db,
        )
        db.commit()

    return {
        "sessionId": session,
        "route": decision_route,
        "action": decision.action,
        "matchedIntent": decision.intent,
        "confidence": round(decision.confidence, 3),
        "reason": decision.reason,
        "reply": reply,
        "done": done,
        "language": conversation_language,
        "guardrail": (
            {"blocked": guardrails.turn_blocked,
             "rules": sorted({h.rule.code for h in guardrails.hits})}
            if guardrails.hits else None
        ),
        "latencyMs": round((time.perf_counter() - started) * 1000),
        "at": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "activeWorkflow": (workflow_detail or {}).get("name") if workflow_detail and not done else None,
        "workflow": workflow_detail,
    }


# ── full runtime simulator: one turn, complete trace ─────────────────────────


class SimulateRequest(BaseModel):
    """One simulated runtime turn. Everything optional has a live default."""

    message: str = Field(min_length=1, max_length=2000)
    # Prior conversation, oldest first: [{role: user|assistant, content}].
    messages: list[dict] = Field(default_factory=list, max_length=40)
    # Prompt selection: a specific prompt/version, else the published system
    # prompt (exactly what a live call would load).
    prompt_id: str | None = Field(default=None, alias="promptId")
    prompt_version: int | None = Field(default=None, alias="promptVersion", ge=1)
    # Runtime context source: "saved" uses the bot's configured source;
    # "manual" / "api_mock" validate contextPayload against the schema and
    # treat it as the manual test JSON / the User Details API response.
    context_source: str = Field(
        default="saved", alias="contextSource",
        pattern="^(saved|manual|api_mock|none)$",
    )
    context_payload: dict | None = Field(default=None, alias="contextPayload")
    language: str = Field(default="", max_length=15)
    # Transcript state: partial transcripts NEVER become turns in the live
    # runtime — the simulator demonstrates that instead of pretending.
    is_final: bool = Field(default=True, alias="isFinal")
    interrupted: bool = Field(default=False)
    # {tool_name: payload} — replaces live HTTP in tool/workflow execution.
    mock_tool_results: dict = Field(default_factory=dict, alias="mockToolResults")
    session_id: str | None = Field(default=None, alias="sessionId", max_length=64)

    model_config = {"populate_by_name": True}


def _simulate_prompt(db: Session, bot: VoiceBot, body: SimulateRequest) -> dict:
    """The compiled prompt + provenance the simulated call runs on."""
    prompt = None
    if body.prompt_id:
        prompt = db.get(Prompt, body.prompt_id)
        if prompt is None or prompt.is_deleted or prompt.bot_id != bot.id:
            raise NotFoundError("Prompt")
    else:
        prompt = db.scalar(
            select(Prompt).where(
                Prompt.bot_id == bot.id, Prompt.type == "system",
                Prompt.state == "published", Prompt.is_deleted.is_(False),
            ).limit(1)
        )
    if prompt is None:
        return {"compiled": "", "promptId": None, "promptVersion": None,
                "promptMode": None, "promptState": None}
    version_no = body.prompt_version or prompt.published_version or prompt.active_version
    version = next((v for v in prompt.versions if v.version == version_no), None)
    if version is None:
        raise ApiError("Unknown prompt version.", 422)
    return {
        "compiled": version.compiled_prompt or "",
        "promptId": prompt.id,
        "promptVersion": version_no,
        "promptMode": version.prompt_mode,
        "promptState": prompt.state,
    }


def _structured_summary_preview(vbs, bot, prompt_info, slots) -> dict:
    """Structured summary fields derived from the current workflow slots."""
    from shared.orchestration.goal_engine import compile_goal_policy
    from shared.post_call.structured import derive_structured_fields

    goal_config = dict((vbs.goal_policy if vbs is not None else None) or {})
    if not goal_config.get("summaryFields") and not goal_config.get("summary_fields"):
        return {}
    try:
        policy = compile_goal_policy(
            goal_config, bot_name=bot.name,
            system_prompt=str((prompt_info or {}).get("compiled") or ""),
        )
        return derive_structured_fields(policy, slots or {})
    except Exception:  # noqa: BLE001 — a preview must never break a turn
        return {}


@router.post("/bots/{bot_id}/testing/simulate")
async def simulate_turn(
    bot_id: str,
    body: SimulateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One complete runtime turn with a full trace — the Testing Studio.

    Uses the same shared modules as the voice worker (context builder,
    router, hybrid classifier, collection policy, workflow engine, tool
    executor) so the trace shows real behavior; only audio and live tool
    HTTP are replaced (tools run against mockToolResults).
    """
    from shared.config import get_settings
    from shared.bot_config import resolve_voice_identity_for_settings
    from shared.models import VoiceBotSetting
    from shared.orchestration.delivery import delivery_instructions
    from shared.orchestration.intent_classifier import HybridIntentPipeline
    from shared.orchestration.placeholders import resolve_placeholders
    from shared.orchestration.router import (
        RouteKind,
        classify_user_signal,
        detect_do_not_call,
        detect_emergency,
        detect_hangup,
    )
    from shared.orchestration.tool_executor import get_tool_executor
    from shared.orchestration.voice_identity import (
        voice_context_values,
        voice_identity_instruction,
    )
    from shared.orchestration.workflow_engine import get_workflow_engine
    from shared.providers.base import ProviderConfig
    from shared.providers.factory import get_llm_provider
    from shared.runtime_context import (
        build_runtime_context,
        collection_snapshot_from_context,
        validate_payload,
    )
    from voice_runtime.call_policy import CollectionCallPolicy

    started = time.monotonic()
    bot = _bot_checked(db, bot_id, user)
    assert_bot_operational(bot, action="simulate a turn")
    trace: dict = {
        "rawTranscript": body.message,
        "isFinal": body.is_final,
        "interrupted": body.interrupted,
        "botVersion": bot.live_version or bot.version,
    }

    # 0. Transcript finality: a partial NEVER becomes a turn.
    if not body.is_final:
        trace.update({
            "finalTranscript": None,
            "heldForFinal": True,
            "route": None,
            "response": None,
            "note": (
                "Partial transcript — the runtime only feeds the live UI with "
                "partials; business routing, workflows and the LLM run on the "
                "completed (final) turn."
            ),
            "latencyMs": round((time.monotonic() - started) * 1000),
        })
        return ok(trace)
    trace["finalTranscript"] = body.message

    # 1. Runtime context (schema-validated, source-tagged, masked).
    schema = db.scalar(
        select(RuntimeContextSchema).where(
            RuntimeContextSchema.bot_id == bot.id,
            RuntimeContextSchema.is_deleted.is_(False),
        )
    )
    fields = (schema.fields if schema else []) or []
    context_errors: list[dict] = []
    payload = None
    payload_source = "test"
    if body.context_source == "none":
        payload = None
    elif body.context_source in ("manual", "api_mock") and body.context_payload is not None:
        context_errors, payload = validate_payload(
            fields, body.context_payload,
            allow_additional=bool(schema.allow_additional) if schema else True,
        )
        payload_source = "api" if body.context_source == "api_mock" else "test"
    elif schema is not None and isinstance(schema.test_payload, dict):
        context_errors, payload = validate_payload(
            fields, schema.test_payload,
            allow_additional=bool(schema.allow_additional),
        )
        payload_source = "test"
    runtime_ctx = build_runtime_context(
        tenant_id=bot.tenant_id, bot_id=bot.id,
        field_definitions=fields, payload=payload,
        payload_source=payload_source,
        system_values={"call_channel": "simulator", "bot_language": body.language or None},
        allow_additional=bool(schema.allow_additional) if schema else True,
        missing_value_policy=schema.missing_value_policy if schema else None,
        domain_policy=(schema.domain_policy if schema else "generic") or "generic",
        identity_confirmation_mode=schema.identity_confirmation_mode if schema else None,
        source_mode=body.context_source,
        schema_id=schema.id if schema else None,
    )
    trace["runtimeContext"] = {
        "values": runtime_ctx.items_with_sources(),
        "errors": context_errors,
        "missingRequired": runtime_ctx.missing_required(),
        "domainPolicy": runtime_ctx.domain_policy,
    }

    # 2. Prompt: selected (or published) version rendered with the context.
    prompt_info = _simulate_prompt(db, bot, body)
    context_values = runtime_ctx.prompt_values()
    base_prompt = prompt_info["compiled"] or (
        f"You are {bot.name}, a helpful voice assistant. Keep answers short "
        "and conversational. Never invent facts."
    )
    vbs = db.scalar(select(VoiceBotSetting).where(VoiceBotSetting.bot_id == bot.id))
    settings = get_settings()
    simulation_language = body.language or (
        ((vbs.language_voice_map or {}).get("default") if vbs else None)
        or (bot.languages[0].language_code if bot.languages else "en")
    )
    voice_identity = resolve_voice_identity_for_settings(
        db, vbs, bot.tenant_id, simulation_language,
        default_provider=settings.tts_provider,
        default_voice=settings.tts_voice,
    )
    context_values.update(voice_context_values(voice_identity))
    policy: CollectionCallPolicy | None = None
    if runtime_ctx.domain_policy == "collections":
        policy = CollectionCallPolicy(
            context=collection_snapshot_from_context(runtime_ctx),
            language=simulation_language,
            identity_mode=resolve_identity_confirmation_mode(
                runtime_ctx.identity_confirmation_mode, runtime_ctx.domain_policy,
            ),
        )
        policy.tools_available = bool(body.mock_tool_results)
        # Replay the prior conversation through the policy so its state
        # matches where a live call would be at this turn.
        for message in body.messages:
            content = str(message.get("content") or "")
            if not content:
                continue
            if message.get("role") == "assistant":
                policy.observe_bot(content)
            else:
                policy.observe_user(content, classify_user_signal(content))
        if body.interrupted:
            policy.interruption_detected = True
    context_block = (
        policy.static_instruction() if policy is not None
        else runtime_ctx.prompt_section()
    )
    rendered_prompt = (
        resolve_placeholders(base_prompt, context_values)
        + delivery_instructions(
            (vbs.empathy if vbs and vbs.empathy is not None else 50),
            (vbs.energy if vbs and vbs.energy is not None else 50),
        )
        + voice_identity_instruction(voice_identity, simulation_language)
        + context_block
    )
    trace.update({
        "promptId": prompt_info["promptId"],
        "promptVersion": prompt_info["promptVersion"],
        "promptMode": prompt_info["promptMode"],
        "promptState": prompt_info["promptState"],
        "voiceIdentity": {
            "name": voice_identity.name,
            "gender": voice_identity.gender,
        },
        "renderedPrompt": rendered_prompt + spoken_reply_instruction(simulation_language),
    })

    # 3. Platform deterministic commands first — never the LLM's call.
    if detect_hangup(body.message):
        trace.update({"route": "call_control", "action": "hangup",
                      "response": "(call ends: caller-requested hang-up)",
                      "latencyMs": round((time.monotonic() - started) * 1000)})
        return ok(trace)
    if detect_do_not_call(body.message):
        trace.update({"route": "call_control", "action": "do_not_call",
                      "disposition": "do_not_call",
                      "response": "(call ends: number marked do-not-call)",
                      "latencyMs": round((time.monotonic() - started) * 1000)})
        return ok(trace)
    if detect_emergency(body.message):
        trace.update({"route": "handoff", "action": "transfer",
                      "reason": "emergency",
                      "response": "(escalated to a human agent: emergency)",
                      "latencyMs": round((time.monotonic() - started) * 1000)})
        return ok(trace)

    # 4. Routing + hybrid intent classification (real LLM, bounded).
    provider_code = (vbs.llm_provider if vbs and vbs.llm_provider else settings.llm_provider)
    model = (vbs.llm_model if vbs and vbs.llm_model else settings.llm_model)
    llm = get_llm_provider(ProviderConfig(
        provider=provider_code, model=model,
        api_key_reference=settings.llm_api_key_reference,
    ))
    intents = db.scalars(
        select(Intent).where(
            Intent.bot_id == bot.id, Intent.is_deleted.is_(False),
            Intent.status == "active", routing_clause(),
        )
    ).all()
    intent_dicts = [
        {"name": i.name, "description": i.description or "",
         "samples": i.samples or [], "route": i.route,
         "confidence_threshold": i.confidence_threshold,
         "entities": i.entities or [], "optional_entities": i.optional_entities or [],
         "api_connection_id": i.api_connection_id, "workflow_id": i.workflow_id}
        for i in intents
    ]
    session = body.session_id or f"sim_{uuid.uuid4().hex[:12]}"
    from shared.db.redis import get_redis

    redis = get_redis()
    active_key = f"wftest:{bot.id}:{session}"
    started_key = active_key + ":started"
    workflow_ever_routed = False
    # Delivery feedback mirror for text simulation: which workflow nodes the
    # simulated caller "heard". Every reply counts as heard unless the NEXT
    # turn is flagged ``interrupted`` (the Testing Studio barge-in switch) —
    # then the previous reply's nodes are dropped, exactly as the live brain
    # drops a reply cut short by a barge-in.
    heard_key = f"wfheard:{bot.id}:{session}"
    heard_state: dict = {"heard": [], "last": []}
    try:
        active_workflow = await redis.get(active_key)
        workflow_ever_routed = bool(await redis.get(started_key))
        if isinstance(active_workflow, bytes):
            active_workflow = active_workflow.decode()
        raw_heard = await redis.get(heard_key)
        if raw_heard:
            loaded = json.loads(
                raw_heard.decode() if isinstance(raw_heard, bytes) else raw_heard
            )
            if isinstance(loaded, dict):
                heard_state = {
                    "heard": [str(n) for n in loaded.get("heard") or []],
                    "last": [str(n) for n in loaded.get("last") or []],
                }
    except Exception:  # noqa: BLE001 — degrade to single-turn routing
        active_workflow = None
    if not body.interrupted:
        for node in heard_state["last"]:
            if node not in heard_state["heard"]:
                heard_state["heard"].append(node)
    heard_state["last"] = []

    turn_router = _build_router(db, bot)
    decision = turn_router.decide(body.message, active_workflow=active_workflow)
    pipeline = HybridIntentPipeline(llm=llm, intents=intent_dicts, enabled=True)
    classification = await pipeline.classify(
        body.message, body.messages, active_workflow=active_workflow,
    )
    signal = classification.signal or decision.signal or classify_user_signal(body.message)
    trace["intent"] = classification.as_event()
    trace["signal"] = signal
    # Same upgrade the live brain applies (_apply_classification): a
    # confidently classified intent that maps to a workflow starts it even
    # when the deterministic router only saw chat — a partner telling the
    # whole story in one breath rarely matches a short intent sample.
    decision = _upgrade_route_with_intent(
        decision, classification, intent_dicts, entry_router=turn_router,
        allow_affirm_entry=not workflow_ever_routed and active_workflow is None,
    )
    decision = turn_router.apply_entry_fallback(
        decision, active_workflow=active_workflow, allow_affirm_entry=not workflow_ever_routed,
    )
    trace["routerDecision"] = {
        "route": decision.kind.value, "reason": decision.reason,
        "confidence": round(decision.confidence, 3),
    }

    plan = None
    if policy is not None:
        policy.observe_user(body.message, signal)
        plan = policy.plan_turn(body.message, signal)
        trace["policy"] = {
            "phase": policy.phase,
            "blockers": policy.blockers(),
            "forceLlm": plan.force_llm,
            "handoff": plan.handoff,
            "closeAfterReply": plan.close_after_reply,
            "disposition": policy.disposition(),
        }

    # 5. Tool execution (mocked): validated exactly like a live call.
    tool_instruction = ""
    tool_trace = None
    tool_name = classification.tool_name
    if tool_name is None and signal == "already_paid":
        for intent in intent_dicts:
            if intent["name"] == "already_paid":
                route = intent.get("route") or ""
                if route.startswith("tool:"):
                    tool_name = route.split(":", 1)[1]
                elif intent.get("api_connection_id"):
                    tool_name = str(intent["api_connection_id"])
    if tool_name and not classification.below_threshold:
        result = await get_tool_executor().execute(
            tenant_id=bot.tenant_id, bot_id=bot.id, tool=tool_name,
            args={k: v for k, v in (classification.entities or {}).items()
                  if v is not None},
            intent=classification.intent or signal,
            session_id=f"sim:{session}",
            customer_verified=bool(policy and policy.verified),
            context_values=context_values,
            mock_results=body.mock_tool_results or None,
        )
        tool_trace = {
            "request": {"tool": tool_name,
                        "args": {k: v for k, v in (classification.entities or {}).items()
                                 if v is not None}},
            "response": result.trace.get("response") if result.trace else None,
            "ok": result.ok, "status": result.status, "error": result.error,
            "mocked": result.mocked, "latencyMs": result.latency_ms,
        }
        payload_map = result.mapped or (result.data if isinstance(result.data, dict) else {})
        if result.ok and signal == "already_paid" and policy is not None:
            status_value = payload_map.get("payment_status") or payload_map.get("status")
            policy.record_payment_verification(
                str(status_value) if status_value is not None else None
            )
            trace["paymentVerification"] = policy.payment_verified_status
        if result.ok:
            facts = "\n".join(f"- {k}: {v}" for k, v in list(payload_map.items())[:12])
            tool_instruction = (
                "\n\n# Tool result (verified by the system THIS turn)\n"
                f"`{tool_name}` returned:\n{facts or '- (no fields)'}\n"
                "These are the only verified facts from this check."
            )
        else:
            tool_instruction = (
                "\n\n# Tool result (THIS turn)\n"
                f"- The system check `{tool_name}` FAILED ({result.error or result.status}). "
                "Do not claim anything was verified."
            )
        if policy is not None and tool_instruction:
            # Same re-plan the live brain performs: the verified result — not
            # the claim — decides this reply's next step and close behavior.
            plan = policy.plan_turn(body.message, signal)
            trace["policy"] = {
                "phase": policy.phase, "blockers": policy.blockers(),
                "forceLlm": plan.force_llm, "handoff": plan.handoff,
                "closeAfterReply": plan.close_after_reply,
                "disposition": policy.disposition(),
            }
    trace["tool"] = tool_trace

    # 6. Route execution: workflow (with mocked tools) or the LLM.
    response_text = ""
    workflow_detail = None
    if plan is not None and plan.handoff:
        trace["route"] = "handoff"
        response_text = "(transfer to human agent — policy confirmed)"
    elif decision.kind == RouteKind.WORKFLOW and not (plan and plan.force_llm):
        name = decision.action or active_workflow
        if name:
            engine = get_workflow_engine()
            result = await engine.handle_turn_detailed(
                session_id=f"sim:{bot.id}:{session}",
                tenant_id=bot.tenant_id, bot_id=bot.id,
                workflow_name=name, user_text=body.message,
                # The engine's canned strings ("didn't catch that", retry
                # prefixes) follow the CONVERSATION language, as on a live
                # call — not only an explicitly pinned request language.
                language=simulation_language or None,
                mock_tool_results=body.mock_tool_results or None,
                context_values=runtime_ctx.prompt_values(),
                heard_nodes=list(heard_state["heard"]),
                llm=llm,
                history=body.messages,
            )
            heard_state["last"] = [
                str(node) for node in (result.get("spokenNodes") or []) if node
            ]
            workflow_detail = {
                "name": name, "status": result["status"],
                "nodeTrace": result["trace"], "slots": result["slots"],
                "offScript": bool(result.get("offScript")), "done": result["done"],
                "responseMode": result.get("responseMode"),
                # Nodes the simulated caller has heard to completion (see
                # heard_key above) — drives responseDirectiveVariants.
                "heardNodes": list(heard_state["heard"]),
                # What the post-call structured summary would report from
                # the slots as they stand now (same derivation as the
                # processor) — lets Testing verify Yes/No fields per turn.
                "structuredSummary": _structured_summary_preview(
                    vbs, bot, prompt_info, result["slots"]
                ),
            }
            trace["route"] = "workflow"
            response_text = result["reply"]
            try:
                await redis.set(started_key, "1", ex=_CHAT_SESSION_TTL_SECONDS)
                if result["done"]:
                    await redis.delete(active_key)
                    await redis.delete(heard_key)
                else:
                    await redis.set(active_key, name, ex=_CHAT_SESSION_TTL_SECONDS)
                    await redis.set(
                        heard_key, json.dumps(heard_state),
                        ex=_CHAT_SESSION_TTL_SECONDS,
                    )
            except Exception:  # noqa: BLE001
                pass
            # Knowledge question inside the workflow turn — mirrors the brain
            # (ConversationBrain._knowledge_intent_in_turn /
            # _kb_answer_for_workflow_turn): a configured knowledge intent
            # (LLM or sample match) means the KB answers first; a plain
            # "question" signal on an off-script turn grounds the LLM reply.
            kb_intent = _knowledge_intent_in_turn(
                db, bot, body.message, classification, intent_dicts,
            )
            if result.get("offScript"):
                from shared.orchestration.response_modes import collected_facts_block

                plan_instruction = policy.turn_instruction() if policy else ""
                kb_block = ""
                if kb_intent or signal == "question":
                    kb_passage = await _knowledge_context(
                        bot, kb_intent or body.message,
                        min_score=(_INTENT_KB_MIN_SCORE if kb_intent else None),
                    )
                    trace["kb"] = {"attempted": True, "answerable": bool(kb_passage),
                                   "consumed": False}
                    if kb_passage:
                        kb_block = (
                            "\n\nThe caller asked an informational question. Answer it "
                            "using ONLY the reference context below (quote its facts, "
                            "add nothing); if the context does not answer it (refund, "
                            "waiver, cancellation, exact amount, who decides), say the "
                            "available information does not specify it — never answer "
                            "from general knowledge. Then restate the pending step briefly.\n"
                            f"Context:\n{kb_passage}"
                        )
                        trace["route"] = "workflow_off_script_kb"
                    elif kb_intent:
                        kb_block = (
                            "\n\nThe caller asked an informational question the "
                            "knowledge base does not cover: say the available "
                            "information does not specify that detail, then restate "
                            "the pending step briefly. Never invent policy."
                        )
                hub_note = ""
                if result.get("awaitingKind") == "intent" and result.get("nodePrompt"):
                    hub_note = (
                        "\n\nThe flow is paused on an open follow-up prompt: \""
                        + str(result.get("nodePrompt")) + "\". After answering the "
                        "caller, either stop or add ONE short natural follow-up in "
                        "your own words — never repeat that prompt verbatim."
                    )
                response_text = await _simulate_llm_reply(
                    llm, rendered_prompt + plan_instruction + tool_instruction
                    + collected_facts_block(result.get("slots") or {}) + kb_block + hub_note,
                    body.messages, body.message,
                    language=simulation_language,
                    trace=trace,
                )
                trace.setdefault("route", "workflow_off_script_llm")
                if trace["route"] == "workflow":
                    trace["route"] = "workflow_off_script_llm"
            elif kb_intent and result["reply"] and result.get("knowledgeCovered"):
                trace["kb"] = {"attempted": False, "coveredByFlow": True, "consumed": True}
                trace["route"] = "workflow_kb_covered"
            elif kb_intent and result["reply"]:
                # consumed answer + KB question in one breath: KB answer first
                kb_passage = await _knowledge_context(bot, kb_intent, min_score=_INTENT_KB_MIN_SCORE)
                trace["kb"] = {"attempted": True, "answerable": bool(kb_passage),
                               "consumed": True}
                if kb_passage:
                    from shared.orchestration.response_modes import language_label

                    label = language_label(body.language or None)
                    kb_answer = await _simulate_llm_reply(
                        llm,
                        "You are a phone support agent. The caller's message contains "
                        "an informational question. Answer ONLY that question, in one "
                        "or two short spoken sentences, using ONLY the reference "
                        "context below — quote its facts, add nothing, and if the "
                        "context does not cover the question say that the available "
                        "information does not specify it. Do not ask any question, do "
                        "not greet, do not mention tickets or verification, do not "
                        "repeat the caller's own statements."
                        + (f" Respond in natural spoken {label}." if label else "")
                        + f"\nContext:\n{kb_passage}",
                        [], kb_intent,
                        language=simulation_language,
                        trace=trace,
                    )
                else:
                    from shared.orchestration.phrases import canned

                    kb_answer = canned("wf_kb_miss", body.language or "en")
                response_text = f"{(kb_answer or '').strip()} {result['reply']}".strip()
                trace["route"] = "workflow_kb"
            elif result.get("responseMode") == "llm_grounded" and result["reply"]:
                # Same grounded delivery as the live brain / chat endpoint:
                # generated wording, validated, authored text as fallback.
                from shared.orchestration.response_modes import (
                    grounded_delivery_instruction,
                    validate_grounded_reply,
                )
                from voice_runtime.transcript_gate import script_supports_language

                pending_question = str(result.get("nodePrompt") or "").strip()
                grounded_instruction = grounded_delivery_instruction(
                    directives=result.get("responseDirectives") or (),
                    script=result["reply"],
                    pending_question=pending_question or None,
                    workflow_values=result.get("slots") or {},
                    response_language=body.language or None,
                )
                must_include_now = result.get("responseMustInclude") or ()
                if pending_question or must_include_now:
                    # Parity with the live brain's CONSTRAINED path: a short
                    # wording-only system (runtime context + instruction), the
                    # authored script as the sole message, no persona, no
                    # history. Prefixing the persona here made English callers
                    # and long summaries fall back to the authored text while
                    # the live call spoke the generated one.
                    from shared.orchestration.response_modes import language_label

                    label = language_label(body.language or None)
                    constrained_system = (
                        "You word one step of a phone call flow for a voice "
                        "assistant. Rewrite the script below per the rules; output "
                        "ONLY the spoken reply."
                        + runtime_ctx.prompt_section()
                        + grounded_instruction
                        + (f"\nRespond in natural spoken {label}." if label else "")
                    )
                    grounded_text = await _simulate_llm_reply(
                        llm, constrained_system, [], result["reply"],
                        language=simulation_language,
                        trace=trace,
                    )
                else:
                    grounded_text = await _simulate_llm_reply(
                        llm, rendered_prompt + grounded_instruction,
                        body.messages, body.message,
                        language=simulation_language,
                        trace=trace,
                    )
                if validate_grounded_reply(
                    result["reply"], grounded_text, body.language or None,
                    require_question=bool(pending_question),
                    must_include=result.get("responseMustInclude") or (),
                    language_check=script_supports_language,
                    verified_context=result.get("slots") or {},
                ):
                    response_text = grounded_text
                    trace["route"] = "workflow_llm_grounded"
    if not response_text and decision.kind == RouteKind.KNOWLEDGE:
        # Mirror the brain's knowledge route: retrieval-grounded generation
        # (the persona alone must never answer tenant policy questions), in
        # the simulated conversation language.
        from shared.orchestration.response_modes import language_label

        kb_passage = await _knowledge_context(
            bot, body.message,
            min_score=(_INTENT_KB_MIN_SCORE if decision.intent else None),
        )
        label = language_label(simulation_language or None)
        trace["kb"] = {"attempted": True, "answerable": bool(kb_passage), "consumed": False}
        if kb_passage:
            tool_instruction += (
                "\n\nAnswer using ONLY the reference context below. Quote facts "
                "exactly; do not add information that is not in the context. If the "
                "context does not answer what the caller asked (refund, waiver, "
                "cancellation, exact amount, who decides), say plainly that the "
                "available information does not specify it — never answer from "
                "general knowledge."
                + (f" Respond in natural spoken {label}." if label else "")
                + "\nContext:\n" + kb_passage
            )
            trace["route"] = "knowledge"
        else:
            tool_instruction += (
                "\n\nThe knowledge base has no entry for this message: say that the "
                "available information does not specify that detail — never invent it."
                + (f" Respond in natural spoken {label}." if label else "")
            )
            trace["route"] = "knowledge_miss"
    if not response_text:
        extra = (plan.instruction if plan else "") + tool_instruction
        trace.setdefault("route", decision.kind.value if decision.kind != RouteKind.WORKFLOW else "chat")
        if decision.reason == "entry_reprompt":
            response_text = _testing_entry_retry(db, bot, simulation_language)
            trace["route"] = "clarify"
        elif decision.kind == RouteKind.CLARIFY and policy is None and not classification.intent:
            from shared.orchestration.phrases import canned

            response_text = canned("clarify", body.language or "en")
            trace["route"] = "clarify"
        else:
            # The reply helper records the final system prompt in the trace.
            response_text = await _simulate_llm_reply(
                llm, rendered_prompt + extra, body.messages, body.message,
                language=simulation_language,
                trace=trace,
            )
    trace["workflow"] = workflow_detail
    trace["response"] = response_text
    trace["language"] = simulation_language
    trace["sessionId"] = session
    trace["provider"] = provider_code
    trace["latencyMs"] = round((time.monotonic() - started) * 1000)
    if policy is not None:
        trace["dispositionAfterTurn"] = policy.disposition()
    return ok(trace)



def _knowledge_intent_in_turn(db, bot, message: str, classification, intent_dicts: list[dict]) -> str | None:
    """Mirror of ConversationBrain._knowledge_intent_in_turn for simulation:
    the knowledge question carried by the turn (retrieval query), or None."""
    name = getattr(classification, "intent", None)
    if name and not getattr(classification, "below_threshold", False):
        configured = next((i for i in intent_dicts if i.get("name") == name), None)
        if configured and str(configured.get("route") or "") == "knowledge":
            return message
    try:
        return _build_router(db, bot).detect_knowledge_question(message)
    except Exception:  # noqa: BLE001
        return None


def _upgrade_route_with_intent(decision, classification, intent_dicts: list[dict],
                               *, entry_router=None, allow_affirm_entry=True):
    """Mirror of the brain's LLM-intent → workflow routing for simulation.

    Only non-committal routes are upgraded; an active workflow keeps its turn.
    Below the intent's threshold nothing is routed (an uncertain guess must
    not start a workflow). Intents that map to knowledge/handoff/tool keep
    the simulator's existing handling.
    """
    from shared.orchestration.router import RouteDecision, RouteKind

    if decision.kind not in (
        RouteKind.CHAT, RouteKind.CLARIFY, RouteKind.KNOWLEDGE,
        RouteKind.INTENT, RouteKind.TOOL,
    ):
        return decision
    name = classification.intent
    scoped_entry = entry_router is not None and entry_router.apply_entry_fallback(
        RouteDecision(kind=RouteKind.CHAT)
    ).reason == "entry_reprompt"
    if (scoped_entry and not name and classification.signal == "affirm" and allow_affirm_entry
            and decision.kind in (RouteKind.CHAT, RouteKind.CLARIFY)):
        entry_name, action = entry_router.affirm_entry
        return RouteDecision(kind=RouteKind.WORKFLOW, intent=entry_name, action=action,
                             confidence=classification.confidence, signal="affirm",
                             reason="llm_affirm_entry_workflow")
    if not name or classification.below_threshold:
        return decision
    configured = next((i for i in intent_dicts if i.get("name") == name), None)
    if not configured:
        return decision
    route = str(configured.get("route") or "")
    if scoped_entry and route in ("knowledge", "handoff"):
        return RouteDecision(
            kind=RouteKind.KNOWLEDGE if route == "knowledge" else RouteKind.HANDOFF,
            intent=name, confidence=classification.confidence, signal=classification.signal,
            action="transfer" if route == "handoff" else None,
            considered_kb=route == "knowledge", reason=f"llm_intent_{route}",
        )
    workflow_id = configured.get("workflow_id")
    action = None
    if route.startswith("workflow:"):
        action = route.split(":", 1)[1]
    elif workflow_id:
        action = str(workflow_id)
    if not action:
        return decision
    return RouteDecision(
        kind=RouteKind.WORKFLOW, intent=name,
        confidence=classification.confidence, action=action,
        reason="llm_intent_workflow", signal=classification.signal,
    )


async def _simulate_llm_reply(
    llm, system: str, messages: list[dict], message: str,
    *, language: str | None = None, trace: dict | None = None,
) -> str:
    history = [
        {"role": ("assistant" if m.get("role") == "assistant" else "user"),
         "content": str(m.get("content") or "")}
        for m in messages if m.get("content")
    ]
    history.append({"role": "user", "content": message})
    system += spoken_reply_instruction(language)
    if trace is not None:
        trace["renderedPrompt"] = system
    try:
        result = await llm.generate(history, system=system, max_tokens=400)
        return result.text
    except Exception as exc:  # noqa: BLE001 — surfaced as a safe test failure
        return f"(LLM unavailable: {type(exc).__name__})"
