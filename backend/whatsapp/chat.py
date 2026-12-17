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
   transcript, so it shows on the Conversations page like a call,
7. when the channel asks for it (``noReplyReminderSeconds``), sets when the
   person is reminded if they do not answer.

No reply: the person gets ONE reminder ``noReplyReminderSeconds`` after the
bot's last message, and ``noReplyCloseSeconds`` after the reminder the chat
is closed with a goodbye (disposition ``no_response``). Any message from the
person resets this. Nothing is sent once the chat is concluded (closing or
handover sent, do-not-contact) or when the bot's last reply was not
delivered. The due steps are kept in Redis and sent by
backend.workers.whatsapp_no_reply.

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
from dataclasses import dataclass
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


# ── no reply: settings ───────────────────────────────────────────────────────

# Chats waiting for the person's answer, as "{channel_id}|{sender}" scored by
# when their next no-reply step is due.
_NO_REPLY_KEY = "wachat:noreply"
# A workflow in one of these states has finished: the chat is concluded
# (closing or handover sent, or the flow failed) and nobody is reminded.
_FLOW_FINISHED_STATUSES = frozenset({"done", "handoff", "error"})
# A due step whose person has a message being answered is looked at again
# after this long; that answer normally sets the next step itself.
_NO_REPLY_BUSY_RETRY_SECONDS = 5.0
# A step overdue by more than this (the API was down) is not sent: a reminder
# or goodbye that late reads as a mistake. The chat is closed without one.
_NO_REPLY_STALE_SECONDS = 600
_NO_REPLY_BATCH = 50
NO_RESPONSE = "no_response"


def no_reply_timers(config: dict) -> tuple[int, int]:
    """A channel's (reminder after, close after the reminder), in seconds.

    0 is off; there is no close without a reminder.
    """
    def seconds(key: str) -> int:
        try:
            return max(0, int((config or {}).get(key) or 0))
        except (TypeError, ValueError):
            return 0

    reminder = seconds("noReplyReminderSeconds")
    return reminder, seconds("noReplyCloseSeconds") if reminder else 0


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


def _lock_key(channel_id: str, sender: str) -> str:
    return f"wachat:lock:{channel_id}:{sender}"


async def _try_lock(channel_id: str, sender: str) -> tuple[str, str] | None:
    """The per-person lock if it is free now, else None (no waiting)."""
    key = _lock_key(channel_id, sender)
    token = uuid.uuid4().hex
    try:
        if await get_redis().set(key, token, nx=True, ex=_LOCK_TTL_SECONDS):
            return key, token
    except Exception:  # noqa: BLE001
        logger.warning("whatsapp chat lock unavailable")
    return None


async def _lock(channel_id: str, sender: str) -> tuple[str, str] | None:
    key = _lock_key(channel_id, sender)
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


async def _set_no_reply(channel_id: str, sender: str, plan: dict | None) -> None:
    """Put the chat's next no-reply step on the due list, or take it off."""
    member = f"{channel_id}|{sender}"
    try:
        redis = get_redis()
        if plan:
            await redis.zadd(_NO_REPLY_KEY, {member: float(plan["due"])})
        else:
            await redis.zrem(_NO_REPLY_KEY, member)
    except Exception:  # noqa: BLE001
        logger.warning("whatsapp no-reply schedule unavailable")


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
    end_reason: str | None = None,
) -> None:
    """Create or update the chat's conversation row (Conversations page).

    ``end_reason`` no_response: the chat was closed for no answer; the row
    says so unless an earlier turn already gave it a disposition.
    """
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
    if end_reason == NO_RESPONSE and not row.disposition:
        row.disposition = NO_RESPONSE
    db.commit()


async def _append_transcript(
    *, bot, state: dict, turns: list[dict], sender: str,
    end_reason: str | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    ended = {"end_reason": end_reason} if end_reason else {}
    await Mongo.transcripts().update_one(
        {"session_id": state["conversation_id"]},
        {
            "$set": {
                **ended,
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


@dataclass(frozen=True)
class _LiveChannel:
    config: dict
    bot: object
    api_key: str
    phone_number_id: str


def _live_channel(db: Session, channel_id: str, *, business_number: str = "") -> _LiveChannel | None:
    """The channel and its bot when the bot may write on it now, else None.

    ``business_number``: the number a message was sent to; a message for
    another number is refused (answering would speak for the wrong business).
    """
    from shared.models import ChannelConfig, VoiceBot

    row = db.get(ChannelConfig, channel_id)
    if row is None or row.is_deleted or row.type != CHANNEL or not row.enabled:
        logger.info("whatsapp chat on an unavailable channel dropped")
        return None
    config_values = row.config or {}
    if config_values.get("provider") != "pinbot":
        return None
    expected_number = pinbot.digits(config_values.get("whatsappNumber"))
    if business_number and expected_number and business_number != expected_number:
        logger.warning("whatsapp message for another business number dropped")
        return None
    bot = db.get(VoiceBot, row.bot_id)
    if bot is None or bot.is_deleted or bot.status != "published":
        logger.info("whatsapp chat for an unpublished bot dropped")
        return None
    api_key = get_settings().resolve_secret(config_values.get("apiKeyReference", ""))
    phone_number_id = str(config_values.get("phoneNumberId") or "")
    if not api_key or not phone_number_id:
        logger.error("whatsapp channel %s has no API key or phone number id", channel_id)
        return None
    return _LiveChannel(config=config_values, bot=bot, api_key=api_key,
                        phone_number_id=phone_number_id)


def _no_reply_plan(*, config_values: dict, state: dict, outcome: dict, result: dict,
                   delivered: bool, sent_at: float, language: str | None,
                   typed: str) -> dict | None:
    """When to remind the person after this reply, or None for no reminder.

    Records on ``state`` whether the workflow has finished: a concluded chat
    (closing or handover sent) is not reminded until a flow is active again.
    """
    from backend.core.written_phrases import writes_in_latin

    workflow_status = (result.get("workflow") or {}).get("status")
    if outcome.get("handoff") or workflow_status in _FLOW_FINISHED_STATUSES:
        state["flow_finished"] = True
    elif workflow_status:
        state["flow_finished"] = False
    reminder_after, _ = no_reply_timers(config_values)
    if outcome.get("end") or not reminder_after or state.get("flow_finished") or not delivered:
        return None
    return {
        "stage": "reminder",
        "due": sent_at + reminder_after,
        # Worded like the chat so far: the person's language and script.
        "language": language,
        "latin": writes_in_latin(typed),
    }


async def _answer(channel_id: str, message: InboundMessage) -> None:
    from shared.bot_config import resolve_bot_config
    from backend.core.written_phrases import chat_phrase, writes_in_latin

    db = get_sessionmaker()()
    try:
        live = _live_channel(db, channel_id, business_number=message.business_number)
        if live is None:
            return
        config_values, bot = live.config, live.bot
        api_key, phone_number_id = live.api_key, live.phone_number_id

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
        # The person's latest typed words: the script later fixed phrases use.
        typed = message.text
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
            typed = next((item["content"] for item in reversed(state.get("history") or [])
                          if item.get("role") == "user"), "")
            reply = chat_phrase("text_only", state.get("language") or bot_config.language,
                                latin=writes_in_latin(typed))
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
        state["no_reply"] = _no_reply_plan(
            config_values=config_values, state=state, outcome=outcome, result=result,
            delivered=delivery_error is None, sent_at=sent_at,
            language=state.get("language") or bot_config.language, typed=typed,
        )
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
        await _set_no_reply(channel_id, message.sender, state["no_reply"])
    finally:
        db.close()


async def handle_messages(channel_id: str, messages: list[InboundMessage]) -> None:
    """Answer a webhook's messages in order (the webhook's background task)."""
    for message in messages:
        await handle_message(channel_id, message)


# ── no reply: the reminder and the close ─────────────────────────────────────


async def run_due_no_reply(now: float | None = None) -> int:
    """Run every no-reply step that is due; returns how many were run."""
    now = _now() if now is None else now
    redis = get_redis()
    members = await redis.zrangebyscore(_NO_REPLY_KEY, "-inf", now,
                                        start=0, num=_NO_REPLY_BATCH)
    ran = 0
    for member in members:
        # Taking the entry off claims it: of several API processes, one runs it.
        if not await redis.zrem(_NO_REPLY_KEY, member):
            continue
        channel_id, _, sender = str(member).partition("|")
        if channel_id and sender:
            await process_no_reply(channel_id, sender, now)
            ran += 1
    return ran


async def process_no_reply(channel_id: str, sender: str, now: float | None = None) -> None:
    """Send the chat's due reminder or goodbye. Never raises."""
    now = _now() if now is None else now
    held = await _try_lock(channel_id, sender)
    if held is None:
        # A message of the person's is being answered: that answer sets the
        # next step. Look again shortly in case it could not.
        await _set_no_reply(channel_id, sender,
                            {"due": now + _NO_REPLY_BUSY_RETRY_SECONDS})
        return
    try:
        await _no_reply_step(channel_id, sender, now)
    except Exception:  # noqa: BLE001 — one chat must not stop the others
        logger.exception("whatsapp no-reply step failed (channel=%s)", channel_id)
    finally:
        await _unlock(held)


async def _no_reply_step(channel_id: str, sender: str, now: float) -> None:
    """Under the person's lock: the chat's state decides what is due."""
    from backend.core.written_phrases import chat_phrase

    state = await _load_state(channel_id, sender)
    plan = (state or {}).get("no_reply")
    if not state or not isinstance(plan, dict):
        return  # answered, ended or expired since it was put on the list
    due = float(plan.get("due") or 0)
    if due > now:
        await _set_no_reply(channel_id, sender, plan)  # a later step replaced it
        return

    db = get_sessionmaker()()
    try:
        live = _live_channel(db, channel_id)
        reminder_after, close_after = no_reply_timers(live.config if live else {})
        stage = plan.get("stage")
        if live is None or not reminder_after or stage not in ("reminder", "close") or (
            stage == "close" and not close_after
        ):
            # The channel stopped or its settings changed: nothing more is sent.
            state["no_reply"] = None
            await _save_state(channel_id, sender, state)
            return
        if now - due > _NO_REPLY_STALE_SECONDS:
            logger.warning("whatsapp no-reply step overdue; chat closed without a message")
            await _close_for_no_reply(db, channel_id, sender, state, live, turns=[])
            return

        key = "no_reply_reminder" if stage == "reminder" else "no_reply_close"
        text = chat_phrase(key, plan.get("language"), latin=bool(plan.get("latin")))
        turn = await _send_no_reply_message(live, sender, text, state, route=key)
        if stage == "close":
            await _close_for_no_reply(db, channel_id, sender, state, live, turns=[turn])
            return

        state["history"] = ((state.get("history") or [])
                            + [{"role": "assistant", "content": text}])[-_HISTORY_LIMIT:]
        state["no_reply"] = (
            {**plan, "stage": "close", "due": state["last_at"] + close_after}
            if close_after else None
        )
        try:
            _save_conversation_row(db, bot=live.bot, state=state, outcome={}, sender=sender)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("whatsapp conversation row write failed")
        try:
            await _append_transcript(bot=live.bot, state=state, turns=[turn], sender=sender)
        except Exception:  # noqa: BLE001
            logger.exception("whatsapp transcript write failed")
        await _save_state(channel_id, sender, state)
        await _set_no_reply(channel_id, sender, state["no_reply"])
    finally:
        db.close()


async def _send_no_reply_message(live: _LiveChannel, sender: str, text: str,
                                 state: dict, *, route: str) -> dict:
    """Send a no-reply message; returns its transcript turn."""
    started = time.perf_counter()
    turn: dict = {"speaker": "bot", "text": text, "route": route}
    try:
        message_id = await pinbot.send_text(
            api_key=live.api_key, phone_number_id=live.phone_number_id,
            to=sender, text=text,
        )
        if message_id:
            turn["messageId"] = message_id
    except pinbot.PinbotError as exc:
        turn["deliveryError"] = str(exc)
        logger.error("whatsapp %s not delivered: %s", route, exc)
    sent_at = _now()
    state["turns"] = int(state.get("turns") or 0) + 1
    state["last_at"] = sent_at
    turn.update({"turn": state["turns"], "at": _iso(sent_at),
                 "latencyMs": round((time.perf_counter() - started) * 1000)})
    return turn


async def _close_for_no_reply(db: Session, channel_id: str, sender: str, state: dict,
                              live: _LiveChannel, *, turns: list[dict]) -> None:
    """End the chat for no answer: record it, then forget the chat."""
    try:
        _save_conversation_row(db, bot=live.bot, state=state, outcome={}, sender=sender,
                               end_reason=NO_RESPONSE)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("whatsapp conversation row write failed")
    try:
        await _append_transcript(bot=live.bot, state=state, turns=turns, sender=sender,
                                 end_reason=NO_RESPONSE)
    except Exception:  # noqa: BLE001
        logger.exception("whatsapp transcript write failed")
    await _end_state(channel_id, sender)
    await _set_no_reply(channel_id, sender, None)
