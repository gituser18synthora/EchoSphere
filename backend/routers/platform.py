"""Platform governance & operations: alerts, health, models, guardrails,
phone numbers, SIP trunks, reference templates, system settings."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.core.audit import _sanitize, record_audit
from backend.core.date_filters import parse_date_range
from shared.db.types import db_clock_as_utc
from backend.core.deps import (
    get_current_user,
    is_super_admin,
    require_super_admin,
    require_tenant_admin,
)
from shared.errors import ApiError, NotFoundError
from shared.ids import new_id
from backend.core.responses import ok
from backend.core.service_health import probe_services
from backend.core.monitoring import add_recorded_history
from shared.db.mysql import get_db
from shared.models import (
    ApprovedModel,
    AuditLog,
    ChannelConfig,
    Guardrail,
    GuardrailProfile,
    GuardrailProfileRule,
    GuardrailTrigger,
    PhoneNumber,
    PlatformAlert,
    PlatformTemplate,
    SipTrunk,
    SystemSetting,
    Tenant,
    User,
    VoiceBot,
)
from backend.serializers import (
    iso,
    serialize_alert,
    serialize_guardrail,
    serialize_guardrail_profile,
    serialize_guardrail_trigger,
    serialize_model,
    serialize_phone_number,
    serialize_sip_trunk,
)

router = APIRouter(tags=["Platform"])


# ── Alerts ───────────────────────────────────────────────────────────────────


def _alert_names(db: Session, rows: list[PlatformAlert]) -> dict[str, str]:
    ids = {value for row in rows for value in (row.acknowledged_by, row.resolved_by) if value}
    return dict(db.execute(select(User.id, User.name).where(User.id.in_(ids))).all()) if ids else {}


def _alert_payload(row: PlatformAlert, names: dict[str, str]) -> dict:
    return {
        **serialize_alert(row),
        "tenantId": row.tenant_id,
        "serviceKey": row.service_key,
        "acknowledgedBy": row.acknowledged_by,
        "acknowledgedByName": names.get(row.acknowledged_by),
        "acknowledgedAt": iso(row.acknowledged_at),
        "resolvedBy": row.resolved_by,
        "resolvedByName": names.get(row.resolved_by),
        "resolvedAt": iso(row.resolved_at),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def _visible_alerts(user: User, tenant_id: str | None = None):
    stmt = select(PlatformAlert).where(PlatformAlert.is_deleted.is_(False))
    if not is_super_admin(user):
        if not user.tenant_id or (tenant_id and tenant_id != user.tenant_id):
            raise NotFoundError("Organization")
        # A tenant id alone is insufficient: platform alerts must remain private.
        stmt = stmt.where(PlatformAlert.scope == "tenant", PlatformAlert.tenant_id == user.tenant_id)
    elif tenant_id:
        stmt = stmt.where(PlatformAlert.tenant_id == tenant_id)
    return stmt


@router.get("/alerts")
def list_alerts(
    status: str | None = Query(None, pattern="^(open|acknowledged|resolved)$"),
    severity: str | None = Query(None, pattern="^(good|warning|serious|critical|neutral|info)$"),
    scope: str | None = Query(None, pattern="^(platform|ai|telephony|tenant)$"),
    search: str | None = Query(None, max_length=200),
    tenant_id: str | None = Query(None, alias="tenantId", max_length=40),
    date_from: str | None = Query(None, alias="dateFrom", max_length=64),
    date_to: str | None = Query(None, alias="dateTo", max_length=64),
    paginated: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, alias="pageSize", ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = _visible_alerts(user, tenant_id)
    try:
        lower, upper = parse_date_range(date_from, date_to)
    except (ValueError, OverflowError):
        raise ApiError("Use a valid date or ISO-8601 timestamp.", 422) from None
    # occurred_at is UTC; created_at is the database's own clock (India time,
    # see shared.db.types), so it is brought to UTC before the two are mixed.
    occurred = func.coalesce(PlatformAlert.occurred_at, db_clock_as_utc(PlatformAlert.created_at))
    if severity:
        stmt = stmt.where(PlatformAlert.severity == severity)
    if scope:
        stmt = stmt.where(PlatformAlert.scope == scope)
    if search and search.strip():
        value = search.strip()
        stmt = stmt.where(or_(PlatformAlert.title.contains(value, autoescape=True),
                              PlatformAlert.source.contains(value, autoescape=True)))
    if lower:
        stmt = stmt.where(occurred >= lower)
    if upper:
        stmt = stmt.where(occurred < upper)
    counts = None
    if paginated:
        # Keep the other status totals useful while viewing a selected status.
        base = stmt.subquery()
        grouped = dict(db.execute(select(base.c.status, func.count()).group_by(base.c.status)).all())
        counts = {name: grouped.get(name, 0) for name in ("open", "acknowledged", "resolved")}
        counts["total"] = sum(grouped.values())
    if status:
        stmt = stmt.where(PlatformAlert.status == status)
    total = (db.scalar(select(func.count()).select_from(stmt.subquery())) or 0) if paginated else None
    stmt = stmt.order_by(occurred.desc(), PlatformAlert.id.desc())
    rows = list(db.scalars(stmt.offset((page - 1) * page_size).limit(page_size) if paginated else stmt.limit(100)).all())
    names = _alert_names(db, rows)
    meta = {"page": page, "pageSize": page_size, "total": total,
            "totalPages": max(1, -(-total // page_size)), "counts": counts} if paginated else None
    return ok([_alert_payload(row, names) for row in rows], meta=meta)


@router.get("/alerts/{alert_id}")
def alert_detail(alert_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.scalar(_visible_alerts(user).where(PlatformAlert.id == alert_id))
    if row is None:
        raise NotFoundError("Alert")
    history_query = select(AuditLog).where(AuditLog.entity_type == "alert", AuditLog.entity_id == row.id)
    # Old audit rows have no tenant id; the alert access check above still protects them.
    history_count = db.scalar(select(func.count()).select_from(history_query.subquery())) or 0
    events = db.scalars(history_query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(200)).all()
    return ok({**_alert_payload(row, _alert_names(db, [row])),
        "history": [{"id": event.id, "actor": event.actor_name or "System", "userId": event.user_id,
                     "action": event.action, "time": iso(event.created_at),
                     "previousValue": _sanitize(event.previous_value), "newValue": _sanitize(event.new_value),
                     "note": (event.new_value or {}).get("note")} for event in events],
        "historyCount": history_count, "historyTruncated": history_count > 200})


class AlertUpdateRequest(BaseModel):
    status: str = Field(pattern="^(open|acknowledged|resolved)$")
    expectedStatus: str | None = Field(None, pattern="^(open|acknowledged|resolved)$")
    note: str | None = Field(None, max_length=2000)


@router.patch("/alerts/{alert_id}")
def update_alert(
    alert_id: str,
    body: AlertUpdateRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    row = db.scalar(select(PlatformAlert).where(PlatformAlert.id == alert_id).with_for_update())
    if row is None or row.is_deleted:
        raise NotFoundError("Alert")
    if body.expectedStatus is not None and row.status != body.expectedStatus:
        raise ApiError("This alert has changed. Refresh it before updating its status.", 409)
    if row.status == body.status:
        return ok(_alert_payload(row, _alert_names(db, [row])))
    before = {"status": row.status, "acknowledgedBy": row.acknowledged_by,
              "acknowledgedAt": iso(row.acknowledged_at), "resolvedBy": row.resolved_by,
              "resolvedAt": iso(row.resolved_at)}
    row.status = body.status
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if body.status == "acknowledged":
        row.acknowledged_by, row.acknowledged_at = user.id, now
        row.resolved_by, row.resolved_at = None, None
    elif body.status == "resolved":
        row.resolved_by, row.resolved_at = user.id, now
    else:
        row.acknowledged_by, row.acknowledged_at = None, None
        row.resolved_by, row.resolved_at = None, None
    after = {"status": row.status, "acknowledgedBy": row.acknowledged_by,
             "acknowledgedAt": iso(row.acknowledged_at), "resolvedBy": row.resolved_by,
             "resolvedAt": iso(row.resolved_at)}
    if body.note and body.note.strip():
        after["note"] = body.note.strip()
    record_audit(
        db, user=user, action=f"Alert {body.status}", entity_type="alert",
        entity_id=row.id, target_label=row.title, tenant_id=row.tenant_id, previous_value=before,
        new_value=after, request=request,
    )
    db.commit()
    return ok(_alert_payload(row, _alert_names(db, [row])))


# ── Health ───────────────────────────────────────────────────────────────────


@router.get("/health-metrics")
async def platform_health(
    hours: int = Query(24, ge=1, le=24),
    user: User = Depends(require_super_admin),
):
    """Live status of the platform's runtime services.

    Probed on every request from the hosts/ports in ``.env`` — never read
    back from a stored snapshot, which could only ever report how things
    looked when it was written.
    """
    return ok(await add_recorded_history(await probe_services(), hours=hours))


# ── Approved models ──────────────────────────────────────────────────────────


@router.get("/models")
def list_models(user: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ApprovedModel)
        .where(ApprovedModel.is_deleted.is_(False))
        .order_by(ApprovedModel.created_at.asc())
    ).all()
    return ok([serialize_model(m) for m in rows])


class ModelUpdateRequest(BaseModel):
    status: str = Field(pattern="^(approved|testing|deprecated)$")


@router.patch("/models/{model_id}")
def update_model(
    model_id: str,
    body: ModelUpdateRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    row = db.get(ApprovedModel, model_id)
    if row is None or row.is_deleted:
        raise NotFoundError("Model")
    before = {"status": row.status}
    row.status = body.status
    row.updated_by = user.id
    record_audit(
        db, user=user,
        action="Approved model for production" if body.status == "approved" else "Updated model status",
        entity_type="approved_model", entity_id=row.id,
        target_label=f"{row.name} · {row.purpose}", previous_value=before,
        new_value={"status": row.status}, request=request,
    )
    db.commit()
    return ok(serialize_model(row))


# ── Guardrails ───────────────────────────────────────────────────────────────


@router.get("/guardrails")
def list_guardrails(user: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Guardrail)
        .where(Guardrail.is_deleted.is_(False))
        .order_by(Guardrail.created_at.asc())
    ).all()
    return ok([serialize_guardrail(g) for g in rows])


class GuardrailUpdateRequest(BaseModel):
    enabled: bool | None = None
    enforcement: str | None = Field(default=None, pattern="^(block|flag|redact)$")


@router.patch("/guardrails/{guardrail_id}")
def update_guardrail(
    guardrail_id: str,
    body: GuardrailUpdateRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Guardrail, guardrail_id)
    if row is None or row.is_deleted:
        raise NotFoundError("Guardrail")
    if row.is_mandatory and (
        body.enabled is False or (body.enforcement and body.enforcement != row.enforcement)
    ):
        raise ApiError(
            "Mandatory platform guardrails cannot be disabled or weakened.", 409
        )
    before = {"enabled": row.enabled, "enforcement": row.enforcement}
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.enforcement:
        row.enforcement = body.enforcement
    row.updated_by = user.id
    record_audit(
        db, user=user, action="Updated guardrail", entity_type="guardrail",
        entity_id=row.id, target_label=row.name, previous_value=before,
        new_value={"enabled": row.enabled, "enforcement": row.enforcement},
        request=request,
    )
    db.commit()
    return ok(serialize_guardrail(row))


# ── Guardrail profiles ───────────────────────────────────────────────────────


def _profile_guardrails(db: Session, profile_id: str) -> list[Guardrail]:
    return list(db.scalars(
        select(Guardrail)
        .join(GuardrailProfileRule, GuardrailProfileRule.guardrail_id == Guardrail.id)
        .where(GuardrailProfileRule.profile_id == profile_id,
               Guardrail.is_deleted.is_(False))
        .order_by(Guardrail.created_at.asc())
    ))


def _profile_usage(db: Session, profile_id: str) -> int:
    return db.scalar(
        select(func.count()).select_from(Tenant).where(
            Tenant.guardrail_profile_id == profile_id, Tenant.is_deleted.is_(False)
        )
    ) or 0


def _serialized_profile(db: Session, p: GuardrailProfile) -> dict:
    return serialize_guardrail_profile(
        p, _profile_guardrails(db, p.id), usage=_profile_usage(db, p.id)
    )


def _validated_guardrail_ids(db: Session, ids: list[str]) -> list[Guardrail]:
    rows = []
    for gid in dict.fromkeys(ids):  # de-dupe, keep order
        g = db.get(Guardrail, gid)
        if g is None or g.is_deleted:
            raise ApiError(f"Unknown guardrail: '{gid}'.", 422)
        rows.append(g)
    return rows


@router.get("/guardrail-profiles")
def list_guardrail_profiles(
    user: User = Depends(require_super_admin), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(GuardrailProfile)
        .where(GuardrailProfile.is_deleted.is_(False))
        .order_by(GuardrailProfile.created_at.asc())
    ).all()
    return ok([_serialized_profile(db, p) for p in rows])


class GuardrailProfileCreateRequest(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=150)
    description: str | None = None
    guardrail_ids: list[str] = Field(default_factory=list, alias="guardrailIds")

    model_config = {"populate_by_name": True}


@router.post("/guardrail-profiles", status_code=201)
def create_guardrail_profile(
    body: GuardrailProfileCreateRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    code = body.code.strip().lower().replace(" ", "_")
    if db.scalar(select(GuardrailProfile).where(GuardrailProfile.code == code)):
        raise ApiError(f"A guardrail profile with code '{code}' already exists.", 409)
    guardrails = _validated_guardrail_ids(db, body.guardrail_ids)
    profile = GuardrailProfile(
        id=new_id("gp"), code=code, name=body.name.strip(),
        description=body.description, created_by=user.id,
    )
    db.add(profile)
    db.flush()
    for g in guardrails:
        db.add(GuardrailProfileRule(
            id=new_id("gpr"), profile_id=profile.id, guardrail_id=g.id,
            created_by=user.id,
        ))
    record_audit(
        db, user=user, action="Created guardrail profile",
        entity_type="guardrail_profile", entity_id=profile.id,
        target_label=profile.name,
        new_value={"code": code, "guardrails": [g.code or g.name for g in guardrails]},
        request=request,
    )
    db.commit()
    return ok(_serialized_profile(db, profile))


class GuardrailProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    guardrail_ids: list[str] | None = Field(default=None, alias="guardrailIds")

    model_config = {"populate_by_name": True}


@router.patch("/guardrail-profiles/{profile_id}")
def update_guardrail_profile(
    profile_id: str,
    body: GuardrailProfileUpdateRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    profile = db.get(GuardrailProfile, profile_id)
    if profile is None or profile.is_deleted:
        raise NotFoundError("Guardrail profile")
    before_rules = [g.code or g.name for g in _profile_guardrails(db, profile.id)]
    before = {"name": profile.name, "description": profile.description or "",
              "version": profile.version, "guardrails": before_rules}
    changed = False
    if body.name is not None and body.name.strip() != profile.name:
        profile.name = body.name.strip()
        changed = True
    if body.description is not None and body.description != (profile.description or ""):
        profile.description = body.description
        changed = True
    if body.guardrail_ids is not None:
        guardrails = _validated_guardrail_ids(db, body.guardrail_ids)
        new_ids = [g.id for g in guardrails]
        current = db.scalars(select(GuardrailProfileRule).where(
            GuardrailProfileRule.profile_id == profile.id
        )).all()
        current_ids = [r.guardrail_id for r in current]
        if set(new_ids) != set(current_ids):
            for r in current:
                if r.guardrail_id not in new_ids:
                    db.delete(r)
            for gid in new_ids:
                if gid not in current_ids:
                    db.add(GuardrailProfileRule(
                        id=new_id("gpr"), profile_id=profile.id,
                        guardrail_id=gid, created_by=user.id,
                    ))
            changed = True
    if changed:
        # Version pins which profile revision a call/trigger ran under.
        profile.version += 1
        profile.updated_by = user.id
        db.flush()
        record_audit(
            db, user=user, action="Updated guardrail profile",
            entity_type="guardrail_profile", entity_id=profile.id,
            target_label=profile.name, previous_value=before,
            new_value={"name": profile.name,
                       "description": profile.description or "",
                       "version": profile.version,
                       "guardrails": [g.code or g.name
                                      for g in _profile_guardrails(db, profile.id)]},
            request=request,
        )
    db.commit()
    return ok(_serialized_profile(db, profile))


class GuardrailProfileStatusRequest(BaseModel):
    status: str = Field(pattern="^(active|inactive|archived)$")


@router.post("/guardrail-profiles/{profile_id}/status")
def set_guardrail_profile_status(
    profile_id: str,
    body: GuardrailProfileStatusRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    profile = db.get(GuardrailProfile, profile_id)
    if profile is None or profile.is_deleted:
        raise NotFoundError("Guardrail profile")
    if body.status == "archived" and _profile_usage(db, profile.id) > 0:
        raise ApiError(
            "This profile is assigned to tenants and cannot be archived. "
            "Deactivate it instead — existing assignments keep working; only "
            "new assignments are blocked.", 409,
        )
    before = {"status": profile.status}
    profile.status = body.status
    profile.updated_by = user.id
    record_audit(
        db, user=user, action="Changed guardrail profile status",
        entity_type="guardrail_profile", entity_id=profile.id,
        target_label=profile.name, previous_value=before,
        new_value={"status": profile.status}, request=request,
    )
    db.commit()
    return ok(_serialized_profile(db, profile))


@router.get("/guardrail-triggers")
def list_guardrail_triggers(
    tenant_id: str | None = Query(None, alias="tenantId"),
    limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    """Runtime guardrail-enforcement ledger. Tenant admins see their own
    tenant only; Super Admin may filter by tenant."""
    stmt = select(GuardrailTrigger)
    if not is_super_admin(user):
        stmt = stmt.where(GuardrailTrigger.tenant_id == user.tenant_id)
    elif tenant_id:
        stmt = stmt.where(GuardrailTrigger.tenant_id == tenant_id)
    rows = db.scalars(
        stmt.order_by(GuardrailTrigger.created_at.desc()).limit(limit)
    ).all()
    return ok([serialize_guardrail_trigger(t) for t in rows])


# ── Phone numbers ────────────────────────────────────────────────────────────


@router.get("/phone-numbers")
def list_phone_numbers(
    user: User = Depends(require_super_admin), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(PhoneNumber)
        .where(PhoneNumber.is_deleted.is_(False))
        .order_by(PhoneNumber.created_at.asc())
    ).all()
    tenant_names = dict(db.execute(select(Tenant.id, Tenant.name)).all())
    bot_names = dict(db.execute(select(VoiceBot.id, VoiceBot.name)).all())
    return ok([
        serialize_phone_number(
            p,
            tenant_name=tenant_names.get(p.tenant_id),
            bot_name=bot_names.get(p.bot_id),
        )
        for p in rows
    ])


class PhoneNumberRequest(BaseModel):
    number: str = Field(min_length=5, max_length=30)
    country: str = Field(default="US", max_length=5)
    provider: str = Field(default="", max_length=50)
    tenant_id: str | None = Field(default=None, alias="tenantId")
    bot_id: str | None = Field(default=None, alias="botId")
    status: str = Field(default="available", pattern="^(assigned|available|porting|error)$")
    monthly_cost: float = Field(default=0, alias="monthlyCost", ge=0)

    model_config = {"populate_by_name": True}


class PhoneNumberUpdateRequest(BaseModel):
    """PATCH body — only provided fields change (tenant/bot accept null to clear)."""

    number: str | None = Field(default=None, min_length=5, max_length=30)
    country: str | None = Field(default=None, max_length=5)
    provider: str | None = Field(default=None, max_length=50)
    tenant_id: str | None = Field(default=None, alias="tenantId")
    bot_id: str | None = Field(default=None, alias="botId")
    status: str | None = Field(default=None, pattern="^(assigned|available|porting|error)$")
    monthly_cost: float | None = Field(default=None, alias="monthlyCost", ge=0)

    model_config = {"populate_by_name": True}


def _validated_e164(number: str) -> str:
    """Trimmed number, after checking its normalized form is E.164."""
    from backend.routers.channels import _E164_RE, _norm_phone

    trimmed = number.strip()
    if not _E164_RE.match(_norm_phone(trimmed)):
        raise ApiError(
            "Enter a valid E.164 number, e.g. +14155550119.", 422,
            errors=[{"field": "number", "message": "Invalid E.164 number."}],
        )
    return trimmed


def _number_conflict(db: Session, number: str, *, exclude_id: str | None = None) -> bool:
    """True when another (non-deleted) row holds the same number in any formatting."""
    from backend.routers.channels import _norm_phone

    normalized = _norm_phone(number)
    for candidate in db.scalars(
        select(PhoneNumber).where(PhoneNumber.is_deleted.is_(False))
    ):
        if candidate.id != exclude_id and _norm_phone(candidate.number) == normalized:
            return True
    return False


def _voice_channel_claim(db: Session, row: PhoneNumber) -> ChannelConfig | None:
    """The voice ChannelConfig that claimed this number, if any.

    A claimed number's identity and assignment are owned by the bot's channel
    configuration — admins must edit them there, so the trusted inbound
    routing map and the channel config can never disagree.
    """
    from backend.routers.channels import _norm_phone

    if not row.bot_id:
        return None
    channel = db.scalar(select(ChannelConfig).where(
        ChannelConfig.bot_id == row.bot_id,
        ChannelConfig.type == "voice",
        ChannelConfig.is_deleted.is_(False),
    ))
    if channel is None:
        return None
    claimed = (channel.config or {}).get("phoneNumber") or ""
    return channel if _norm_phone(claimed) == _norm_phone(row.number) else None


def _validated_assignment(
    db: Session, tenant_id: str | None, bot_id: str | None
) -> tuple[str | None, str | None]:
    """Resolve/validate a tenant+bot assignment pair."""
    bot = None
    if bot_id:
        bot = db.get(VoiceBot, bot_id)
        if bot is None or bot.is_deleted:
            raise ApiError("Unknown bot for this assignment.", 422,
                           errors=[{"field": "botId", "message": "Unknown bot."}])
        tenant_id = tenant_id or bot.tenant_id
        if bot.tenant_id != tenant_id:
            raise ApiError("Bot does not belong to the selected tenant.", 422,
                           errors=[{"field": "botId", "message": "Bot belongs to another tenant."}])
    if tenant_id:
        tenant = db.get(Tenant, tenant_id)
        if tenant is None or getattr(tenant, "is_deleted", False):
            raise ApiError("Unknown tenant for this assignment.", 422,
                           errors=[{"field": "tenantId", "message": "Unknown tenant."}])
    return tenant_id, bot_id


def _phone_number_or_404(db: Session, number_id: str) -> PhoneNumber:
    row = db.get(PhoneNumber, number_id)
    if row is None or row.is_deleted:
        raise NotFoundError("Phone number")
    return row


def _serialized_number(db: Session, row: PhoneNumber) -> dict:
    tenant_name = db.scalar(select(Tenant.name).where(Tenant.id == row.tenant_id)) \
        if row.tenant_id else None
    bot_name = db.scalar(select(VoiceBot.name).where(VoiceBot.id == row.bot_id)) \
        if row.bot_id else None
    return serialize_phone_number(row, tenant_name=tenant_name, bot_name=bot_name)


@router.post("/phone-numbers", status_code=201)
def create_phone_number(
    body: PhoneNumberRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    number = _validated_e164(body.number)
    if _number_conflict(db, number):
        raise ApiError("This phone number already exists.", 409)
    tenant_id, bot_id = _validated_assignment(db, body.tenant_id, body.bot_id)
    row = PhoneNumber(
        id=new_id("pn"), number=number, country=body.country,
        provider=body.provider, tenant_id=tenant_id, bot_id=bot_id,
        status="assigned" if tenant_id else body.status,
        monthly_cost=body.monthly_cost, created_by=user.id,
    )
    db.add(row)
    record_audit(
        db, user=user, action="Added phone number", entity_type="phone_number",
        entity_id=row.id, target_label=row.number, tenant_id=tenant_id,
        request=request,
    )
    db.commit()
    return ok(_serialized_number(db, row))


@router.patch("/phone-numbers/{number_id}")
def update_phone_number(
    number_id: str,
    body: PhoneNumberUpdateRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    from backend.routers.channels import _norm_phone

    row = _phone_number_or_404(db, number_id)
    claim = _voice_channel_claim(db, row)

    if body.number is not None and _norm_phone(body.number) != _norm_phone(row.number):
        if claim is not None:
            raise ApiError(
                "This number is claimed by a bot's voice channel — change it "
                "from that bot's Channels tab.", 409,
            )
        number = _validated_e164(body.number)
        if _number_conflict(db, number, exclude_id=row.id):
            raise ApiError("This phone number already exists.", 409)
        row.number = number

    provided = body.model_fields_set
    if "tenant_id" in provided or "bot_id" in provided:
        new_tenant = body.tenant_id if "tenant_id" in provided else row.tenant_id
        new_bot = body.bot_id if "bot_id" in provided else row.bot_id
        # Removing the current bot returns the number to the global pool.  Do
        # not leave an implicit tenant reservation behind after a bot release.
        if "bot_id" in provided and body.bot_id is None and row.bot_id is not None:
            new_tenant = None
        if new_tenant is None:
            new_bot = None  # clearing the tenant releases the bot too
        if (new_tenant, new_bot) != (row.tenant_id, row.bot_id):
            if claim is not None:
                raise ApiError(
                    "This number is claimed by a bot's voice channel — release "
                    "it from that bot's Channels tab first.", 409,
                )
            new_tenant, new_bot = _validated_assignment(db, new_tenant, new_bot)
            if new_tenant and not row.is_active:
                raise ApiError(
                    "This phone number is inactive and cannot take new "
                    "assignments. Activate it first.", 409,
                )
            row.tenant_id, row.bot_id = new_tenant, new_bot
            row.status = "assigned" if new_tenant else "available"

    if body.country is not None:
        row.country = body.country
    if body.provider is not None:
        row.provider = body.provider
    if body.monthly_cost is not None:
        row.monthly_cost = body.monthly_cost
    if body.status is not None:
        if body.status == "assigned" and not row.tenant_id:
            raise ApiError("An unassigned number cannot be marked assigned.", 422,
                           errors=[{"field": "status", "message": "Assign a tenant first."}])
        row.status = body.status

    row.updated_by = user.id
    record_audit(
        db, user=user, action="Updated phone number", entity_type="phone_number",
        entity_id=row.id, target_label=row.number, tenant_id=row.tenant_id,
        request=request,
    )
    db.commit()
    return ok(_serialized_number(db, row))


def _set_phone_number_active(
    db: Session, request: Request, user: User, number_id: str, active: bool
) -> dict:
    row = _phone_number_or_404(db, number_id)
    if bool(row.is_active) != active:
        row.is_active = active
        row.updated_by = user.id
        record_audit(
            db, user=user,
            action="Activated phone number" if active else "Deactivated phone number",
            entity_type="phone_number", entity_id=row.id, target_label=row.number,
            tenant_id=row.tenant_id, request=request,
        )
        db.commit()
    return ok(_serialized_number(db, row))


@router.post("/phone-numbers/{number_id}/activate")
def activate_phone_number(
    number_id: str,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    return _set_phone_number_active(db, request, user, number_id, True)


@router.post("/phone-numbers/{number_id}/deactivate")
def deactivate_phone_number(
    number_id: str,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    """Deactivation blocks NEW assignments only — the current assignment and
    live routing are preserved (deliberate: deactivating must never silently
    break an existing deployment)."""
    return _set_phone_number_active(db, request, user, number_id, False)


# ── SIP trunks ───────────────────────────────────────────────────────────────


@router.get("/sip-trunks")
def list_sip_trunks(user: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(SipTrunk).where(SipTrunk.is_deleted.is_(False)).order_by(SipTrunk.name)
    ).all()
    return ok([serialize_sip_trunk(t) for t in rows])


# ── Reference templates (governance libraries, journeys, action blocks) ─────


@router.get("/templates")
def list_templates(
    kind: str = Query(..., max_length=40),
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(PlatformTemplate)
        .where(PlatformTemplate.kind == kind, PlatformTemplate.is_deleted.is_(False))
        .order_by(PlatformTemplate.sort_order, PlatformTemplate.created_at)
    ).all()
    return ok([
        {
            "id": t.id, "kind": t.kind, "name": t.name,
            "description": t.description or "", "status": t.status,
            **(t.payload or {}),
        }
        for t in rows
    ])


# ── System settings ──────────────────────────────────────────────────────────


@router.get("/system-settings")
def get_system_settings(
    user: User = Depends(require_super_admin), db: Session = Depends(get_db)
):
    rows = db.scalars(select(SystemSetting).order_by(SystemSetting.key)).all()
    return ok([
        {"key": s.key, "value": s.value, "description": s.description or ""}
        for s in rows
    ])


class SystemSettingRequest(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: dict | list | str | int | bool | None = None
    description: str | None = Field(default=None, max_length=500)


@router.put("/system-settings")
def upsert_system_setting(
    body: SystemSettingRequest,
    request: Request,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == body.key))
    before = {"value": row.value} if row else None
    if row is None:
        row = SystemSetting(id=new_id("sys"), key=body.key, created_by=user.id)
        db.add(row)
    row.value = body.value
    if body.description is not None:
        row.description = body.description
    row.updated_by = user.id
    record_audit(
        db, user=user, action="Updated system setting", entity_type="system_setting",
        entity_id=row.id, target_label=row.key, previous_value=before,
        new_value={"value": row.value}, request=request,
    )
    db.commit()
    return ok({"key": row.key, "value": row.value, "description": row.description or ""})
