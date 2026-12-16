"""Live WhatsApp chat: one inbound message → one bot reply in the same chat.

The webhook verifies the request and hands the parsed messages here; this
module then, per message:

1. drops a message it has already seen (Pinbot retries; ids repeat),
2. takes a per-person lock, so two quick messages answer in order,
3. continues the person's open chat, or starts a new one after the idle
   window (``whatsapp_chat_idle_seconds``),
4. runs the bot's turn with the PUBLISHED configuration (published prompt
   versions, workflow pins, the runtime context loaded for the person's
   number — what a live call runs), replying in written-chat style,
5. sends the reply through Pinbot,
6. records the chat as a conversation (channel ``whatsapp``) with its
   transcript, so it shows on the Conversations page like a call.

Every failure is contained per message: one bad message never stops the
next, and the webhook has already answered Pinbot.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.whatsapp import pinbot
from backend.whatsapp.pinbot import InboundMessage
from shared.config import get_settings
from shared.db.mongo import Mongo
from shared.db.mysql import get_sessionmaker
from shared.db.redis import get_redis
from shared.ids import new_id
from shared.knowledge.security import mask_pii

logger = logging.getLogger(__name__)

CHANNEL = "whatsapp"
# A message id is remembered this long to drop Pinbot's retries.
_SEEN_TTL_SECONDS = 24 * 3600
# The per-person lock: held while one message is answered; a crashed holder
# frees it after _LOCK_TTL_SECONDS. A waiting message gives up after
# _LOCK_WAIT_SECONDS and is answered anyway (out of order beats unanswered).
_LOCK_TTL_SECONDS = 120
_LOCK_WAIT_SECONDS = 90
_LOCK_POLL_SECONDS = 0.25
# History the bot's language model sees: the latest messages of this chat.
_HISTORY_LIMIT = 20
# The turn request accepts this many characters of one message.
_MESSAGE_LIMIT = 1000
_HISTORY_MESSAGE_LIMIT = 4000
# Runtime-context values a chat never passes on: "system" describes the
# platform, not the person; "test" is the Studio test customer, which the
# loader falls back to when no record matches the number, and must never be
# told to a real person (seen on DEMO 2026-12-14: "Am I speaking with
# <test customer>?").
_DROPPED_CONTEXT_SOURCES = frozenset({"system", "test"})


# Turn routes on which the person's message is stored with digits withheld.
_WITHHELD_ROUTES = frozenset({"safety", "guardrail"})
_DIGIT_RUN_RE = re.compile(r"\d(?:[\s-]?\d){3,}")


def withhold_digits(text: str) -> str:
    """Replace every run of four or more digits with a marker."""
    return _DIGIT_RUN_RE.sub("[withheld]", text or "")


def _now() -> float:
    return time.time()


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _iso(ts: float) -> str:
    return _utc(ts).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _state_key(channel_id: str, sender: str) -> str:
    return f"wachat:state:{channel_id}:{sender}"


# ── message dedupe and per-person ordering ───────────────────────────────────


async def _first_sighting(channel_id: str, message_id: str) -> bool:
    """True the first time this message id arrives on this channel."""
    try:
        return bool(await get_redis().set(
            f"wachat:seen:{channel_id}:{message_id}", "1",
            nx=True, ex=_SEEN_TTL_SECONDS,
        ))
    except Exception:  # noqa: BLE001 — without Redis, answer rather than drop
        logger.warning("whatsapp dedupe unavailable; answering message anyway")
        return True


async def _lock(channel_id: str, sender: str) -> tuple[str, str] | None:
    key = f"wachat:lock:{channel_id}:{sender}"
    token = uuid.uuid4().hex
    deadline = asyncio.get_running_loop().time() + _LOCK_WAIT_SECONDS
    try:
        redis = get_redis()
        while True:
            if await redis.set(key, token, nx=True, ex=_LOCK_TTL_SECONDS):
                return key, token
            if asyncio.get_running_loop().time() >= deadline:
                logger.warning("whatsapp chat lock wait expired; answering anyway")
                return None
            await asyncio.sleep(_LOCK_POLL_SECONDS)
    except Exception:  # noqa: BLE001
        logger.warning("whatsapp chat lock unavailable; answering anyway")
        return None


async def _unlock(held: tuple[str, str] | None) -> None:
    if held is None:
        return
    key, token = held
    try:
        redis = get_redis()
        if await redis.get(key) == token:
            await redis.delete(key)
    except Exception:  # noqa: BLE001 — the lock expires on its own
        pass


# ── chat state ───────────────────────────────────────────────────────────────


async def _load_state(channel_id: str, sender: str) -> dict | None:
    try:
        raw = await get_redis().get(_state_key(channel_id, sender))
    except Exception:  # noqa: BLE001
        logger.warning("whatsapp chat state unavailable; starting a new chat")
        return None
    if not raw:
        return None
    try:
        state = json.loads(raw)
    except ValueError:
        return None
    return state if isinstance(state, dict) and state.get("conversation_id") else None


async def _save_state(channel_id: str, sender: str, state: dict) -> None:
    try:
        await get_redis().set(
            _state_key(channel_id, sender), json.dumps(state, default=str),
            ex=get_settings().whatsapp_chat_idle_seconds,
        )
    except Exception:  # noqa: BLE001
        logger.warning("whatsapp chat state could not be saved")


async def _end_state(channel_id: str, sender: str) -> None:
    try:
        await get_redis().delete(_state_key(channel_id, sender))
    except Exception:  # noqa: BLE001
        pass


async def _person_context(tenant_id: str, bot_id: str, sender: str) -> dict:
    """The runtime context a live call would load for this number.

    Bounded and fail-open, as on a call: no schema, a slow source or an error
    gives an empty context and the chat goes on.
    """
    from shared.runtime_context import load_runtime_context

    try:
        context = await load_runtime_context(
            tenant_id, bot_id,
            phone=f"+{sender}",
            system_values={"call_channel": CHANNEL},
        )
    except Exception:  # noqa: BLE001
        logger.exception("whatsapp runtime context load failed (bot=%s)", bot_id)
        return {}
    if context is None:
        return {}
    dropped_keys = {
        item["key"] for item in context.items_with_sources()
        if item.get("source") in _DROPPED_CONTEXT_SOURCES
    }
    return {
        key: value for key, value in context.prompt_values().items()
        if key.split(".", 1)[0] not in dropped_keys
    }


def _new_state(message: InboundMessage, now: float) -> dict:
    return {
        "conversation_id": new_id("cv"),
        "session_id": f"wa_{uuid.uuid4().hex[:12]}",
        "started_at": now,
        "last_at": now,
        "language": None,
        "history": [],
        "turns": 0,
        "intents": [],
        "context": None,
        "customer_name": message.customer_name,
    }


# ── persistence ──────────────────────────────────────────────────────────────


def _save_conversation_row(
    db: Session, *, bot, state: dict, outcome: dict, sender: str,
) -> None:
    """Create or update the chat's conversation row (Conversations page)."""
    from shared.models import ConversationSession

    row = db.get(ConversationSession, state["conversation_id"])
    if row is None:
        row = ConversationSession(
            id=state["conversation_id"],
            session_id=state["session_id"],
            tenant_id=bot.tenant_id,
            bot_id=bot.id,
            channel=CHANNEL,
            caller_masked=mask_pii(f"+{sender}", kinds={"phone"}) or None,
            started_at=_utc(state["started_at"]).replace(tzinfo=None),
            contained=True,
            status="completed",
        )
        db.add(row)
    row.duration_sec = max(0, int(state["last_at"] - state["started_at"]))
    row.language = state.get("language") or row.language
    row.intents = list(state.get("intents") or [])
    if outcome.get("handoff"):
        row.contained = False
        row.escalation_reason = "human_handoff"
    if outcome.get("disposition"):
        row.disposition = outcome["disposition"]
    db.commit()


async def _append_transcript(
    *, bot, state: dict, turns: list[dict], sender: str,
) -> None:
    now = datetime.now(timezone.utc)
    await Mongo.transcripts().update_one(
        {"session_id": state["conversation_id"]},
        {
            "$set": {
                "tenant_id": bot.tenant_id,
                "bot_id": bot.id,
                "channel": CHANNEL,
                "status": "completed",
                "language": state.get("language"),
                "duration_sec": max(0, int(state["last_at"] - state["started_at"])),
                "metadata": {
                    "channel": CHANNEL,
                    "language": state.get("language"),
                    "whatsapp_session_id": state["session_id"],
                    "customer_name": state.get("customer_name"),
                    "caller": mask_pii(f"+{sender}", kinds={"phone"}),
                },
                "updated_at": now,
            },
            "$push": {"turns": {"$each": turns}},
            "$setOnInsert": {
                "session_id": state["conversation_id"],
                "started_at": _utc(state["started_at"]),
                "created_at": now,
            },
        },
        upsert=True,
    )


# ── one message ──────────────────────────────────────────────────────────────


def _outcome(result: dict) -> dict:
    """What a turn result means for the chat: end it, escalate, dispose."""
    route = result.get("route")
    action = result.get("action")
    outcome: dict = {"end": False, "handoff": False, "disposition": None}
    if route == "call_control" and action in ("hangup", "do_not_call"):
        outcome["end"] = True
        if action == "do_not_call":
            outcome["disposition"] = "do_not_call"
    if route == "handoff" or (route == "call_control" and action == "transfer"):
        outcome["handoff"] = True
    # A workflow's handover node ends the flow with status "handoff": in a
    # chat nothing is transferred, so the conversation is marked escalated
    # for the support team, as a handoff route is.
    if (result.get("workflow") or {}).get("status") == "handoff":
        outcome["handoff"] = True
    return outcome


async def _bot_turn(db: Session, bot, config, message: InboundMessage,
                    state: dict) -> dict:
    """Run the bot's turn for one readable message."""
    from backend.routers.testing import (
        ChatHistoryMessage,
        ChatTestRequest,
        ChatTurnProfile,
        run_chat_turn,
    )

    history = [
        ChatHistoryMessage(role=item["role"], content=item["content"][:_HISTORY_MESSAGE_LIMIT])
        for item in state.get("history") or []
        if item.get("role") in ("user", "assistant") and item.get("content")
    ][-_HISTORY_LIMIT:]
    body = ChatTestRequest(
        message=message.text[:_MESSAGE_LIMIT],
        sessionId=state["session_id"],
        messages=history,
        language=state.get("language"),
    )
    idle = get_settings().whatsapp_chat_idle_seconds
    profile = ChatTurnProfile(
        channel=CHANNEL,
        redis_prefix="wachat:turn",
        workflow_prefix="wa",
        prompt_source="published",
        use_test_payload=False,
        written_replies=True,
        workflow_pins=dict(getattr(config, "workflow_pins", None) or {}),
        # The workflow markers outlive the chat state by a margin, so a chat
        # that is still open never loses its place in the flow.
        session_ttl_seconds=idle + 300,
        context_values=dict(state.get("context") or {}),
    )
    return await run_chat_turn(db, bot, body, profile)


async def handle_message(channel_id: str, message: InboundMessage) -> None:
    """Answer one WhatsApp message on ``channel_id``. Never raises."""
    if not await _first_sighting(channel_id, message.message_id):
        logger.info("whatsapp duplicate message ignored")
        return
    held = await _lock(channel_id, message.sender)
    try:
        await _answer(channel_id, message)
    except Exception:  # noqa: BLE001 — one message must not break the next
        logger.exception("whatsapp message handling failed (channel=%s)", channel_id)
    finally:
        await _unlock(held)


async def _answer(channel_id: str, message: InboundMessage) -> None:
    from shared.bot_config import resolve_bot_config
    from shared.models import ChannelConfig, VoiceBot
    from backend.core.written_phrases import chat_phrase, writes_in_latin

    db = get_sessionmaker()()
    try:
        row = db.get(ChannelConfig, channel_id)
        if row is None or row.is_deleted or row.type != CHANNEL or not row.enabled:
            logger.info("whatsapp message for an unavailable channel dropped")
            return
        config_values = row.config or {}
        if config_values.get("provider") != "pinbot":
            return
        expected_number = pinbot.digits(config_values.get("whatsappNumber"))
        if message.business_number and expected_number and (
            message.business_number != expected_number
        ):
            # The channel's URL received another number's message: answering
            # would speak for the wrong business.
            logger.warning("whatsapp message for another business number dropped")
            return
        bot = db.get(VoiceBot, row.bot_id)
        if bot is None or bot.is_deleted or bot.status != "published":
            logger.info("whatsapp message for an unpublished bot dropped")
            return
        api_key = get_settings().resolve_secret(config_values.get("apiKeyReference", ""))
        phone_number_id = str(config_values.get("phoneNumberId") or "")
        if not api_key or not phone_number_id:
            logger.error("whatsapp channel %s has no API key or phone number id", channel_id)
            return

        try:
            bot_config = await resolve_bot_config(bot.id, require_published=True)
        except Exception:  # noqa: BLE001
            logger.exception("whatsapp: published config unavailable (bot=%s)", bot.id)
            return

        now = _now()
        state = await _load_state(channel_id, message.sender)
        idle = get_settings().whatsapp_chat_idle_seconds
        if state is None or now - float(state.get("last_at") or 0) > idle:
            state = _new_state(message, now)
        if state.get("context") is None:
            state["context"] = await _person_context(bot.tenant_id, bot.id, message.sender)
        if message.customer_name:
            state["customer_name"] = message.customer_name

        received_at = (
            float(message.timestamp) if message.timestamp
            and abs(message.timestamp - now) < idle else now
        )
        started = time.perf_counter()
        result: dict = {}
        if pinbot.is_readable(message):
            user_text = message.text
            try:
                result = await _bot_turn(db, bot, bot_config, message, state)
                reply = str(result.get("reply") or "").strip()
            except Exception:  # noqa: BLE001 — the person still gets an answer
                logger.exception("whatsapp bot turn failed (bot=%s)", bot.id)
                db.rollback()
                reply = ""
            if not reply:
                reply = chat_phrase("error", state.get("language") or bot_config.language,
                                    latin=writes_in_latin(message.text))
            state["language"] = result.get("language") or state.get("language")
        else:
            user_text = message.text or f"[{message.kind}]"
            # No text to judge the script by: the person's last typed message.
            last_typed = next((item["content"] for item in reversed(state.get("history") or [])
                               if item.get("role") == "user"), "")
            reply = chat_phrase("text_only", state.get("language") or bot_config.language,
                                latin=writes_in_latin(last_typed))
        latency_ms = round((time.perf_counter() - started) * 1000)

        delivery_error: str | None = None
        provider_message_id: str | None = None
        try:
            provider_message_id = await pinbot.send_text(
                api_key=api_key, phone_number_id=phone_number_id,
                to=message.sender, text=reply,
            )
        except pinbot.PinbotError as exc:
            delivery_error = str(exc)
            logger.error("whatsapp reply not delivered (channel=%s): %s", channel_id, exc)

        sent_at = _now()
        outcome = _outcome(result)
        # A message the bot refused for sensitive data (an OTP, card number,
        # PIN) is kept only with its digits withheld: neither the stored
        # transcript nor a later reply's history may carry them.
        if result.get("route") in _WITHHELD_ROUTES:
            user_text = withhold_digits(user_text)
        intent = result.get("matchedIntent")
        if intent and intent not in state["intents"]:
            state["intents"].append(intent)
        state["last_at"] = sent_at
        user_turn = {
            "turn": state["turns"] + 1, "speaker": "user", "text": user_text,
            "at": _iso(received_at), "messageId": message.message_id,
        }
        if message.kind not in ("text",):
            user_turn["messageType"] = message.kind
        if intent:
            user_turn["intent"] = intent
        bot_turn = {
            "turn": state["turns"] + 2, "speaker": "bot", "text": reply,
            "at": _iso(sent_at), "latencyMs": latency_ms,
        }
        if result.get("route"):
            bot_turn["route"] = result["route"]
        if provider_message_id:
            bot_turn["messageId"] = provider_message_id
        if delivery_error:
            bot_turn["deliveryError"] = delivery_error
        state["turns"] += 2
        state["history"] = (state.get("history") or []) + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": reply},
        ]
        state["history"] = state["history"][-_HISTORY_LIMIT:]

        try:
            _save_conversation_row(db, bot=bot, state=state, outcome=outcome,
                                   sender=message.sender)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("whatsapp conversation row write failed")
        try:
            await _append_transcript(bot=bot, state=state,
                                     turns=[user_turn, bot_turn], sender=message.sender)
        except Exception:  # noqa: BLE001
            logger.exception("whatsapp transcript write failed")

        if outcome["end"]:
            await _end_state(channel_id, message.sender)
        else:
            await _save_state(channel_id, message.sender, state)
    finally:
        db.close()


async def handle_messages(channel_id: str, messages: list[InboundMessage]) -> None:
    """Answer a webhook's messages in order (the webhook's background task)."""
    for message in messages:
        await handle_message(channel_id, message)
