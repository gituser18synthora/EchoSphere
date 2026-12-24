"""Conversations: metadata in MySQL, transcripts in MongoDB.

Why MongoDB for transcripts: each session's transcript is a nested list of
turns whose per-turn shape varies (api calls, retrieval chunks, confidences,
prompt versions, latencies) and can grow large. That maps naturally to one
document per session; the relational metadata used for lists/filters/analytics
stays in MySQL as the source of truth.
"""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.core.audit import record_audit
from backend.core.conversation_search import conversation_search_clause
from backend.core.date_filters import parse_date_range
from backend.core.deps import (
    assert_tenant_access,
    can_view_costs,
    get_current_user,
    is_super_admin,
    require_tenant_admin,
    resolve_tenant_id,
)
from backend.core.transcripts import (
    find_transcript_doc,
    recording_descriptor,
    resolve_recording_path,
    ui_turns,
)
from shared.errors import NotFoundError
from shared.ids import new_id
from shared.ist import normalize_body_instant
from shared.models.billing_models import BASE_CURRENCY
from backend.core.pagination import PageParams, apply_sort, page_params
from backend.core.responses import ok, paginated
from shared.db.mongo import Mongo
from shared.db.mysql import get_db
from shared.models import ConversationMemory, ConversationSession, UsageEvent, User, VoiceBot
from shared.post_call.dispositions import structured_dispositions
from shared.transfer_outcomes import transfer_view
from backend.serializers import (
    serialize_conversation,
    serialize_conversation_memory,
)

router = APIRouter(tags=["Conversations"])


def _bot_names(db: Session, bot_ids: list[str]) -> dict[str, str]:
    if not bot_ids:
        return {}
    return dict(
        db.execute(select(VoiceBot.id, VoiceBot.name).where(VoiceBot.id.in_(bot_ids))).all()
    )


@router.get("/conversations")
def list_conversations(
    params: PageParams = Depends(page_params),
    tenant_id: str | None = Query(None, alias="tenantId"),
    bot_id: str | None = Query(None, alias="botId"),
    channel: str | None = Query(None),
    sentiment: str | None = Query(None),
    contained: bool | None = Query(None),
    flagged: bool | None = Query(None),
    date_from: str | None = Query(
        None, alias="dateFrom", max_length=40,
        description="Inclusive start of the call date range (YYYY-MM-DD or ISO-8601 instant)",
    ),
    date_to: str | None = Query(
        None, alias="dateTo", max_length=40,
        description="Inclusive end of the call date range (YYYY-MM-DD or ISO-8601 instant)",
    ),
    call_id: str | None = Query(
        None, alias="callId", max_length=64,
        description="Exact telephony call id (the dialer's callId / CallSid)",
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tid = resolve_tenant_id(user, tenant_id)
    started_from, started_before = parse_date_range(date_from, date_to)
    stmt = select(ConversationSession).where(
        ConversationSession.tenant_id == tid, ConversationSession.is_deleted.is_(False)
    )
    if call_id and call_id.strip():
        # Exact, never LIKE: a call id is an identifier the integrator holds.
        stmt = stmt.where(ConversationSession.call_id == call_id.strip())
    if bot_id:
        stmt = stmt.where(ConversationSession.bot_id == bot_id)
    if channel:
        stmt = stmt.where(ConversationSession.channel == channel)
    # Filtering on started_at (not created_at): the review page is about when
    # the call happened. Rows with no start time cannot be placed on a day and
    # are therefore outside any range.
    if started_from is not None:
        stmt = stmt.where(ConversationSession.started_at >= started_from)
    if started_before is not None:
        stmt = stmt.where(ConversationSession.started_at < started_before)
    if params.search and params.search.strip():
        stmt = stmt.where(conversation_search_clause(tid, params.search))
    # Tab counts for the review page: how many calls in this scope (bot, dates,
    # search) are escalated / flagged / negative. Taken before the outcome
    # filters below, so the tabs keep their numbers while one of them is open
    # and never depend on which page has been fetched.
    counts = _scope_counts(db, stmt)
    if sentiment:
        stmt = stmt.where(ConversationSession.sentiment == sentiment)
    if contained is not None:
        stmt = stmt.where(ConversationSession.contained.is_(contained))
    if flagged is not None:
        stmt = stmt.where(ConversationSession.flagged.is_(flagged))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Sort keys are the serialized field names; unknown keys fall back to the
    # historical order (startedAt desc). The id tie-break keeps pages stable
    # when many calls share a start second.
    stmt = apply_sort(
        stmt, ConversationSession, params, _SORT_COLUMNS, ConversationSession.started_at,
    ).order_by(ConversationSession.id.desc())
    rows = db.scalars(stmt.offset(params.offset).limit(params.page_size)).all()
    names = _bot_names(db, [c.bot_id for c in rows])
    # Structured-summary dispositions for this page (one query): bots whose
    # runtime never sets the session disposition still show their official
    # disposition in the list column.
    dispositions = structured_dispositions(db, [c.id for c in rows])
    include_costs = can_view_costs(user)
    body = paginated(
        [serialize_conversation(c, bot_name=names.get(c.bot_id, "—"),
                                include_costs=include_costs,
                                structured_disposition=dispositions.get(c.id))
         for c in rows],
        page=params.page, page_size=params.page_size, total=total,
    )
    body["meta"]["counts"] = counts
    return body


def _scope_counts(db: Session, scope) -> dict[str, int]:
    """Totals for the review page's tabs over ``scope`` in one query."""

    def tally(condition):
        return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

    total, escalated, flagged, negative = db.execute(
        scope.with_only_columns(
            func.count(),
            tally(ConversationSession.contained.is_(False)),
            tally(ConversationSession.flagged.is_(True)),
            tally(ConversationSession.sentiment == "negative"),
        )
    ).one()
    return {
        "all": int(total), "escalated": int(escalated),
        "flagged": int(flagged), "negative": int(negative),
    }


_SORT_COLUMNS = {
    "startedAt": ConversationSession.started_at,
    "caller": ConversationSession.caller_masked,
    "contained": ConversationSession.contained,
    # The list shows the bot's name, so that is what its column sorts by.
    "bot": select(VoiceBot.name).where(VoiceBot.id == ConversationSession.bot_id).scalar_subquery(),
    "durationSec": ConversationSession.duration_sec,
    "costUsd": ConversationSession.cost_usd,
    "sentiment": ConversationSession.sentiment,
    "csat": ConversationSession.csat,
    "qaScore": ConversationSession.qa_score,
    "createdAt": ConversationSession.created_at,
}


def _find_conversation(
    db: Session, user: User, key: str, tenant_id: str | None,
) -> ConversationSession:
    """A conversation by its own id, else by the telephony call id.

    The call-id fallback is tenant-scoped (a tenant role searches its own
    tenant; a super admin must say which via ``tenantId``) and returns the
    newest match, since a dialer may retry a call under the same id. Both
    misses are the same 404 — existence is never revealed across tenants.
    """
    key = (key or "").strip()
    c = db.get(ConversationSession, key) if key else None
    if c is not None and not c.is_deleted:
        assert_tenant_access(user, c.tenant_id)
        return c
    if not key:
        raise NotFoundError("Conversation")
    if is_super_admin(user) and not tenant_id:
        raise NotFoundError("Conversation")
    tid = resolve_tenant_id(user, tenant_id)
    c = db.scalar(
        select(ConversationSession)
        .where(
            ConversationSession.tenant_id == tid,
            ConversationSession.call_id == key,
            ConversationSession.is_deleted.is_(False),
        )
        .order_by(ConversationSession.started_at.desc(), ConversationSession.created_at.desc())
        .limit(1)
    )
    if c is None:
        raise NotFoundError("Conversation")
    return c


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    currency: str | None = Query(None, description="Display currency for the cost breakdown"),
    tenant_id: str | None = Query(
        None, alias="tenantId",
        description="Super admins only: the tenant to search when the path is a telephony call id",
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # The path accepts either the conversation id (cv_…) or the telephony
    # call id the dialer sent on the webhook (callId / CallSid).
    c = _find_conversation(db, user, conversation_id, tenant_id)
    doc = await find_transcript_doc(c)
    transcript = ui_turns((doc or {}).get("turns"), (doc or {}).get("events"))
    names = _bot_names(db, [c.bot_id])
    # The session link is what makes the cost auditable. Historical rows
    # predate the column, so fall back to the transcript document, which has
    # carried both ids all along — and persist it so the next read is a join.
    session_id = c.session_id or (doc or {}).get("session_id")
    if session_id and not c.session_id:
        c.session_id = session_id
        db.commit()
    include_costs = can_view_costs(user)
    return ok(serialize_conversation(
        c, bot_name=names.get(c.bot_id, "—"), transcript=transcript,
        structured_disposition=structured_dispositions(db, [c.id]).get(c.id),
        recording=recording_descriptor(c, doc),
        transfer=transfer_view(doc),
        # The breakdown is not even computed for viewers without costs.view.
        cost_breakdown=(
            _cost_breakdown(db, c, session_id, currency) if include_costs else None
        ),
        summary=_ai_summary(db, c),
        character_usage=_character_usage(db, c, session_id),
        include_costs=include_costs,
    ))


def _character_usage(
    db: Session, c: ConversationSession, session_id: str | None
) -> dict:
    """Actual STT/TTS characters and per-minute rates for one call.

    This is operational usage, not financial data, so it is returned for all
    tenant users. Only numeric counters are queried; transcripts are not read.
    """
    totals = {"stt": 0, "tts": 0}
    if session_id:
        rows = db.execute(
            select(
                UsageEvent.capability,
                func.coalesce(func.sum(UsageEvent.characters), 0),
            ).where(
                UsageEvent.session_id == session_id,
                UsageEvent.tenant_id == c.tenant_id,
                UsageEvent.capability.in_(("stt", "tts")),
            ).group_by(UsageEvent.capability)
        ).all()
        totals.update({capability: int(characters) for capability, characters in rows})
    minutes = c.duration_sec / 60 if c.duration_sec else 0
    return {
        "sttInputCharacters": totals["stt"],
        "ttsOutputCharacters": totals["tts"],
        "sttInputCharactersPerMin": round(totals["stt"] / minutes, 1) if minutes else None,
        "ttsOutputCharactersPerMin": round(totals["tts"] / minutes, 1) if minutes else None,
    }


def _ai_summary(db: Session, c: ConversationSession) -> dict | None:
    """Post-call intelligence for the detail view, if any was generated.

    Tenant scope is already asserted on the conversation row; the memory row
    is fetched strictly by that conversation's id, so it can never surface
    another tenant's data.
    """
    memory = db.execute(
        select(ConversationMemory).where(
            ConversationMemory.conversation_id == c.id,
            ConversationMemory.is_deleted.is_(False),
        )
    ).scalar_one_or_none()
    if memory is None:
        return None
    return serialize_conversation_memory(memory, _summary_field_specs(db, c.bot_id))


def _summary_field_specs(db: Session, bot_id: str) -> list[dict]:
    """The bot's configured goal_policy.summaryFields (authoritative order and
    labels for the structured summary); [] when the bot declares none."""
    from shared.models import VoiceBotSetting

    settings = db.execute(
        select(VoiceBotSetting.goal_policy).where(VoiceBotSetting.bot_id == bot_id)
    ).scalar_one_or_none()
    if not isinstance(settings, dict):
        return []
    specs = settings.get("summaryFields")
    if specs is None:
        specs = settings.get("summary_fields")
    return [s for s in (specs or []) if isinstance(s, dict)]


def _cost_breakdown(
    db: Session, c: ConversationSession, session_id: str | None, currency: str | None
) -> dict:
    """Auditable cost breakdown for one conversation, in the display currency.

    The breakdown is rebuilt from the conversation's usage events and their
    stored pricing snapshots, so it reproduces the historical rate that was
    actually applied rather than today's rate table. ``storedTotalUsd`` is the
    cached total the LIST shows: exposing both makes a drift between them
    visible instead of letting the two pages quietly disagree.
    """
    from shared.billing.conversation_cost import conversation_cost, display_rate

    costing = conversation_cost(db, session_id)
    target = (currency or BASE_CURRENCY).upper()
    rate = display_rate(db, target, as_of=c.started_at)
    payload = costing.as_dict(currency=target, rate=rate)
    stored = Decimal(str(c.cost_usd))
    payload["storedTotalUsd"] = str(stored)
    # Tolerance is one unit of stored precision: anything larger means the
    # cache is stale (events recorded after finalize, or a pricing backfill).
    payload["reconciled"] = abs(stored - costing.total_usd) <= Decimal("0.000001")
    return payload


@router.get("/conversations/{conversation_id}/recording")
async def get_conversation_recording(
    conversation_id: str,
    download: bool = Query(False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream the call audio. Same visibility rules as the conversation itself;
    the file reference always comes from the transcript document — clients
    never pass paths."""
    c = db.get(ConversationSession, conversation_id)
    if c is None or c.is_deleted:
        raise NotFoundError("Conversation")
    assert_tenant_access(user, c.tenant_id)
    doc = await find_transcript_doc(c)
    info = (doc or {}).get("recording") or {}
    full = resolve_recording_path(info.get("path"))
    if full is None:
        raise NotFoundError("Recording")
    kwargs: dict = {"media_type": info.get("mimeType") or "audio/wav"}
    if download:
        kwargs["filename"] = f"echosphere-call-{c.id}{full.suffix or '.wav'}"
    return FileResponse(full, **kwargs)


class TurnPayload(BaseModel):
    turn: int
    speaker: str = Field(pattern="^(user|bot)$")
    text: str = Field(max_length=8000)
    intent: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    chunksUsed: list[str] | None = None
    apiCalls: list[dict] | None = None
    promptVersion: str | None = None
    latencyMs: int | None = None
    costUsd: float | None = None


class CreateConversationRequest(BaseModel):
    bot_id: str = Field(alias="botId")
    channel: str = Field(default="voice", pattern="^(voice|whatsapp|web|mobile)$")
    caller_masked: str = Field(default="•••", alias="caller", max_length=50)
    started_at: datetime | None = Field(default=None, alias="startedAt")
    duration_sec: int = Field(default=0, alias="durationSec", ge=0)
    sentiment: str = Field(default="neutral", pattern="^(positive|neutral|negative)$")
    intents: list[str] = Field(default_factory=list)
    contained: bool = True
    escalation_reason: str | None = Field(default=None, alias="escalationReason")
    csat: int | None = Field(default=None, ge=1, le=5)
    cost_usd: float = Field(default=0, alias="costUsd", ge=0)
    language: str = Field(default="en-US", max_length=15)
    qa_score: int | None = Field(default=None, alias="qaScore", ge=0, le=100)
    transcript: list[TurnPayload] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


@router.post("/conversations", status_code=201)
async def create_conversation(
    body: CreateConversationRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    bot = db.get(VoiceBot, body.bot_id)
    if bot is None or bot.is_deleted:
        raise NotFoundError("VoiceBot")
    assert_tenant_access(user, bot.tenant_id)

    now = datetime.now(timezone.utc)
    c = ConversationSession(
        id=new_id("cv"),
        tenant_id=bot.tenant_id,
        bot_id=bot.id,
        channel=body.channel,
        caller_masked=body.caller_masked,
        # An offset is converted, never dropped; a value without one is UTC.
        started_at=normalize_body_instant(body.started_at) or now,
        duration_sec=body.duration_sec,
        sentiment=body.sentiment,
        intents=body.intents,
        contained=body.contained,
        escalation_reason=body.escalation_reason,
        csat=body.csat,
        cost_usd=body.cost_usd,
        language=body.language,
        qa_score=body.qa_score,
        flagged=False,
    )
    db.add(c)
    db.flush()
    await Mongo.transcripts().update_one(
        {"session_id": c.id},
        {
            "$set": {
                "session_id": c.id,
                "tenant_id": c.tenant_id,
                "bot_id": c.bot_id,
                "user_id": user.id,
                "status": "completed",
                "turns": [t.model_dump(exclude_none=True) for t in body.transcript],
                "metadata": {"channel": c.channel, "language": c.language},
                "updated_at": now,
            },
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )
    db.commit()
    names = _bot_names(db, [c.bot_id])
    return ok(
        serialize_conversation(
            c, bot_name=names.get(c.bot_id, "—"),
            transcript=[t.model_dump(exclude_none=True) for t in body.transcript],
            include_costs=can_view_costs(user),
        )
    )


class UpdateConversationRequest(BaseModel):
    flagged: bool | None = None
    qa_score: int | None = Field(default=None, alias="qaScore", ge=0, le=100)

    model_config = {"populate_by_name": True}


@router.patch("/conversations/{conversation_id}")
def update_conversation(
    conversation_id: str,
    body: UpdateConversationRequest,
    request: Request,
    user: User = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    c = db.get(ConversationSession, conversation_id)
    if c is None or c.is_deleted:
        raise NotFoundError("Conversation")
    assert_tenant_access(user, c.tenant_id)
    before = {"flagged": c.flagged, "qaScore": c.qa_score}
    if body.flagged is not None:
        c.flagged = body.flagged
    if body.qa_score is not None:
        c.qa_score = body.qa_score
    record_audit(
        db, user=user, action="Updated conversation review", entity_type="conversation",
        entity_id=c.id, target_label=c.id, tenant_id=c.tenant_id,
        previous_value=before, new_value={"flagged": c.flagged, "qaScore": c.qa_score},
        request=request,
    )
    db.commit()
    names = _bot_names(db, [c.bot_id])
    return ok(serialize_conversation(c, bot_name=names.get(c.bot_id, "—")))
