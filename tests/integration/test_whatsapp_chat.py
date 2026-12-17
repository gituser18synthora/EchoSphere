"""Live WhatsApp chat over Pinbot: webhook security, the chat's state, its
conversation record and the bot's reply, against the local databases.

Pinbot itself is never called: ``send_text`` is replaced by a recorder. A
throwaway published bot is created per module and every row and document it
touches is removed in teardown.
"""

import asyncio
import json
import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.core.security import create_access_token
from backend.main import app

pytestmark = pytest.mark.integration

API = "/api/v1"
_SUFFIX = uuid.uuid4().hex[:8]
_BUSINESS = "+1997" + str(int(_SUFFIX, 16))[:7].zfill(7)
_SECRET = f"wa-pinbot-secret-{_SUFFIX}"
_KEY_ENV = "WA_PINBOT_TEST_KEY"
_SECRET_ENV = "WA_PINBOT_TEST_SECRET"


def _sender(tag: int) -> str:
    """A per-run, per-test WhatsApp number (digits, as Pinbot sends it)."""
    return f"91{int(_SUFFIX, 16) % 10**6:06d}{tag:04d}"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _bearer(email: str) -> dict:
    from sqlalchemy import select

    from shared.db.mysql import get_sessionmaker
    from shared.models import User

    session = get_sessionmaker()()
    try:
        user = session.execute(select(User).where(User.email == email)).scalar_one()
        token = create_access_token(user_id=user.id, role=user.role.code,
                                    tenant_id=user.tenant_id)
        return {"Authorization": f"Bearer {token}"}
    finally:
        session.close()


def _data(response):
    body = response.json()
    assert body.get("success") is True, body
    return body["data"]


@pytest.fixture(scope="module")
def tenant_admin():
    return _bearer("priya.sharma@meridianhealth.com")  # tenant_admin of tn-001


def _enabled_language() -> str:
    """Any currently-enabled platform language (the shared dev DB is curated)."""
    from sqlalchemy import select

    from shared.db.mysql import get_sessionmaker
    from shared.models import SupportedLanguage

    session = get_sessionmaker()()
    try:
        codes = session.scalars(
            select(SupportedLanguage.code).where(SupportedLanguage.enabled.is_(True))
        ).all()
        for preferred in ("en-IN", "en-US", "hi-IN"):
            if preferred in codes:
                return preferred
        assert codes, "no enabled platform language"
        return codes[0]
    finally:
        session.close()


@pytest.fixture(scope="module")
def wa_bot(client, tenant_admin):
    """A published tn-001 bot with a Pinbot WhatsApp channel."""
    os.environ[_KEY_ENV] = "pinbot-test-key"
    os.environ[_SECRET_ENV] = _SECRET
    created = _data(client.post(f"{API}/bots", headers=tenant_admin, json={
        "name": f"WhatsApp Chat Bot {_SUFFIX}", "useCase": "whatsapp",
        "languages": [_enabled_language()],
    }))
    bot_id = created["id"]
    from shared.db.mysql import get_sessionmaker
    from shared.models import VoiceBot

    session = get_sessionmaker()()
    try:
        bot = session.get(VoiceBot, bot_id)
        bot.status = "published"
        bot.live_version = "v1.0.0"
        session.commit()
    finally:
        session.close()
    channel = _data(client.put(
        f"{API}/bots/{bot_id}/channels/whatsapp", headers=tenant_admin, json={"config": {
            "whatsappNumber": _BUSINESS, "provider": "pinbot", "phoneNumberId": "1234567890",
            "apiKeyReference": f"env:{_KEY_ENV}", "webhookSecretReference": f"env:{_SECRET_ENV}",
        }},
    ))
    _data(client.post(f"{API}/bots/{bot_id}/channels/whatsapp/activate", headers=tenant_admin))
    yield {"id": bot_id, "channel_id": channel["id"]}
    _purge(bot_id)


def _purge(bot_id: str) -> None:
    from sqlalchemy import text as sa_text

    from shared.db.mysql import get_engine

    ids: list[str] = []
    with get_engine().begin() as conn:
        ids = [row[0] for row in conn.execute(sa_text(
            "SELECT id FROM conversation_sessions WHERE bot_id = :b"), {"b": bot_id})]
        conn.execute(sa_text("DELETE FROM conversation_sessions WHERE bot_id = :b"), {"b": bot_id})
        conn.execute(sa_text("DELETE FROM audit_logs WHERE entity_id IN "
                             "(SELECT id FROM channel_configs WHERE bot_id = :b)"), {"b": bot_id})
        for table in ("channel_configs", "voice_bot_settings", "voice_bot_readiness",
                      "bot_languages", "workflows", "phone_numbers", "prompts"):
            conn.execute(sa_text(f"DELETE FROM `{table}` WHERE bot_id = :b"), {"b": bot_id})
        conn.execute(sa_text("DELETE FROM voice_bots WHERE id = :b"), {"b": bot_id})

    async def _drop_docs():
        from shared.db.mongo import Mongo

        await Mongo.transcripts().delete_many({"bot_id": bot_id})

    _run(_drop_docs())


def _run(coro):
    """Run ``coro`` on a fresh loop with its own Mongo client, restoring the
    app's client afterwards (Motor clients are bound to their loop)."""
    from shared.db.mongo import Mongo

    async def wrapped():
        saved = (Mongo._client, Mongo._db)
        await Mongo.connect()
        try:
            return await coro
        finally:
            await Mongo.disconnect()
            Mongo._client, Mongo._db = saved

    return asyncio.run(wrapped())


def _message(sender: str, text: str = "", *, kind: str = "text", mid: str | None = None,
             business: str = _BUSINESS):
    from backend.whatsapp.pinbot import InboundMessage, digits

    return InboundMessage(
        message_id=mid or f"wamid.{uuid.uuid4().hex}", sender=sender,
        business_number=digits(business), phone_number_id="1234567890",
        customer_name="Test Person", kind=kind, text=text, timestamp=int(time.time()),
    )


@pytest.fixture()
def sent(monkeypatch):
    """Record every reply instead of calling Pinbot."""
    from backend.whatsapp import chat

    replies: list[dict] = []

    async def fake_send_text(**kwargs):
        replies.append(kwargs)
        return f"wamid.out.{len(replies)}"

    monkeypatch.setattr(chat.pinbot, "send_text", fake_send_text)
    return replies


@pytest.fixture()
def scripted_turns(monkeypatch):
    """Replace the bot's turn with a recorder that answers by script."""
    from backend.whatsapp import chat

    calls: list[dict] = []

    async def fake_bot_turn(db, bot, config, message, state):
        calls.append({"text": message.text, "session": state["session_id"],
                      "history": list(state.get("history") or [])})
        return {"reply": f"reply to {message.text}", "route": "chat",
                "matchedIntent": "order_status", "language": "en-IN"}

    monkeypatch.setattr(chat, "_bot_turn", fake_bot_turn)
    return calls


def _conversation(conversation_id: str):
    from shared.db.mysql import get_sessionmaker
    from shared.models import ConversationSession

    session = get_sessionmaker()()
    try:
        return session.get(ConversationSession, conversation_id)
    finally:
        session.close()


def _transcript(conversation_id: str) -> dict | None:
    async def fetch():
        from shared.db.mongo import Mongo

        return await Mongo.transcripts().find_one({"session_id": conversation_id})

    return _run(fetch())


def _state(channel_id: str, sender: str) -> dict | None:
    from backend.whatsapp.chat import _load_state

    return asyncio.run(_load_state(channel_id, sender))


# ── webhook ──────────────────────────────────────────────────────────────────


def _hook(channel_id: str, token: str) -> str:
    return f"{API}/channels/whatsapp/webhook/{channel_id}/{token}"


def _payload(sender: str, text: str, mid: str):
    return {"entry": [{"changes": [{"value": {
        "metadata": {"display_phone_number": _BUSINESS.lstrip("+"), "phone_number_id": "1234567890"},
        "contacts": [{"wa_id": sender, "profile": {"name": "Test Person"}}],
        "messages": [{"from": sender, "id": mid, "type": "text", "text": {"body": text}}],
    }}]}]}


@pytest.fixture()
def queued(monkeypatch):
    from backend.whatsapp import chat

    batches: list = []

    async def fake_handle_messages(channel_id, messages):
        batches.append((channel_id, messages))

    monkeypatch.setattr(chat, "handle_messages", fake_handle_messages)
    return batches


def test_webhook_with_the_secret_queues_the_messages(client, wa_bot, queued):
    sender = _sender(1)
    r = client.post(_hook(wa_bot["channel_id"], _SECRET),
                    json=_payload(sender, "hello", f"wamid.{_SUFFIX}.1"))
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"received": True, "messages": 1}
    [(channel_id, [message])] = queued
    assert channel_id == wa_bot["channel_id"]
    assert message.sender == sender and message.text == "hello"


def test_webhook_with_a_wrong_secret_looks_like_an_unknown_channel(client, wa_bot, queued):
    r = client.post(_hook(wa_bot["channel_id"], "wrong-secret"),
                    json=_payload(_sender(2), "hello", f"wamid.{_SUFFIX}.2"))
    assert r.status_code == 404
    unknown = client.post(_hook("ch_does_not_exist", _SECRET), json={})
    assert unknown.status_code == 404
    assert r.json()["message"] == unknown.json()["message"]
    assert queued == []


def test_status_callbacks_are_acknowledged_without_a_turn(client, wa_bot, queued):
    status = {"entry": [{"changes": [{"value": {"statuses": [{"id": "x", "status": "read"}]}}]}]}
    r = client.post(_hook(wa_bot["channel_id"], _SECRET), json=status)
    assert r.status_code == 200
    assert r.json()["data"]["messages"] == 0
    assert queued == []


def test_invalid_json_is_rejected(client, wa_bot, queued):
    r = client.post(_hook(wa_bot["channel_id"], _SECRET), content=b"{not json",
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    assert queued == []


def test_disabled_channel_refuses_messages(client, wa_bot, tenant_admin, queued):
    _data(client.post(f"{API}/bots/{wa_bot['id']}/channels/whatsapp/deactivate",
                      headers=tenant_admin))
    try:
        r = client.post(_hook(wa_bot["channel_id"], _SECRET),
                        json=_payload(_sender(3), "hello", f"wamid.{_SUFFIX}.3"))
        assert r.status_code == 403
        assert queued == []
    finally:
        _data(client.post(f"{API}/bots/{wa_bot['id']}/channels/whatsapp/activate",
                          headers=tenant_admin))


def test_pinbot_channel_requires_phone_id_and_webhook_secret(client, wa_bot, tenant_admin):
    base = {"whatsappNumber": _BUSINESS, "provider": "pinbot",
            "apiKeyReference": f"env:{_KEY_ENV}"}
    no_phone = client.put(f"{API}/bots/{wa_bot['id']}/channels/whatsapp", headers=tenant_admin,
                          json={"config": {**base, "webhookSecretReference": f"env:{_SECRET_ENV}"}})
    assert no_phone.status_code == 422
    no_secret = client.put(f"{API}/bots/{wa_bot['id']}/channels/whatsapp", headers=tenant_admin,
                           json={"config": {**base, "phoneNumberId": "1234567890"}})
    assert no_secret.status_code == 422


# ── the chat ─────────────────────────────────────────────────────────────────


def test_a_message_gets_a_reply_and_a_conversation_record(wa_bot, sent, scripted_turns):
    from backend.whatsapp.chat import handle_message

    sender = _sender(10)
    _run(handle_message(wa_bot["channel_id"], _message(sender, "where is my order")))

    [reply] = sent
    assert reply["to"] == sender
    assert reply["text"] == "reply to where is my order"
    assert reply["api_key"] == "pinbot-test-key"
    assert reply["phone_number_id"] == "1234567890"

    state = _state(wa_bot["channel_id"], sender)
    row = _conversation(state["conversation_id"])
    assert row.channel == "whatsapp"
    assert row.bot_id == wa_bot["id"]
    assert row.intents == ["order_status"]
    assert row.contained is True
    assert sender not in (row.caller_masked or "")   # masked, never the full number
    doc = _transcript(state["conversation_id"])
    assert [(t["speaker"], t["text"]) for t in doc["turns"]] == [
        ("user", "where is my order"), ("bot", "reply to where is my order"),
    ]
    assert doc["channel"] == "whatsapp" and doc["tenant_id"] == "tn-001"
    assert doc["turns"][1]["messageId"] == "wamid.out.1"


def test_the_next_message_continues_the_same_chat_with_its_history(
        wa_bot, sent, scripted_turns):
    from backend.whatsapp.chat import handle_message

    sender = _sender(11)
    _run(handle_message(wa_bot["channel_id"], _message(sender, "first")))
    _run(handle_message(wa_bot["channel_id"], _message(sender, "second")))

    assert scripted_turns[0]["session"] == scripted_turns[1]["session"]
    assert scripted_turns[1]["history"] == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "reply to first"},
    ]
    state = _state(wa_bot["channel_id"], sender)
    doc = _transcript(state["conversation_id"])
    assert [t["turn"] for t in doc["turns"]] == [1, 2, 3, 4]


def test_a_repeated_message_id_is_answered_once(wa_bot, sent, scripted_turns):
    from backend.whatsapp.chat import handle_message

    sender = _sender(12)
    message = _message(sender, "hello", mid=f"wamid.{_SUFFIX}.dup")
    _run(handle_message(wa_bot["channel_id"], message))
    _run(handle_message(wa_bot["channel_id"], message))
    assert len(sent) == 1 and len(scripted_turns) == 1


def test_a_chat_idle_past_the_window_starts_a_new_conversation(
        wa_bot, sent, scripted_turns):
    from backend.whatsapp.chat import _save_state, handle_message

    sender = _sender(13)
    _run(handle_message(wa_bot["channel_id"], _message(sender, "earlier")))
    state = _state(wa_bot["channel_id"], sender)
    first_conversation = state["conversation_id"]
    state["last_at"] = time.time() - 4 * 3600     # long idle, key still present
    asyncio.run(_save_state(wa_bot["channel_id"], sender, state))

    _run(handle_message(wa_bot["channel_id"], _message(sender, "later")))
    fresh = _state(wa_bot["channel_id"], sender)
    assert fresh["conversation_id"] != first_conversation
    assert scripted_turns[1]["history"] == []


def test_a_voice_note_gets_a_please_type_reply_without_a_bot_turn(
        wa_bot, sent, scripted_turns):
    from backend.whatsapp.chat import handle_message
    from backend.core.written_phrases import chat_phrase

    sender = _sender(14)
    _run(handle_message(wa_bot["channel_id"], _message(sender, kind="audio")))
    assert scripted_turns == []
    [reply] = sent
    assert reply["text"] in {chat_phrase("text_only", lang) for lang in ("en", "hi", "ml", "ta")}
    state = _state(wa_bot["channel_id"], sender)
    doc = _transcript(state["conversation_id"])
    assert doc["turns"][0]["text"] == "[audio]"
    assert doc["turns"][0]["messageType"] == "audio"


def test_a_message_for_another_business_number_is_dropped(wa_bot, sent, scripted_turns):
    from backend.whatsapp.chat import handle_message

    sender = _sender(15)
    _run(handle_message(wa_bot["channel_id"],
                        _message(sender, "hello", business="+15550001111")))
    assert sent == [] and scripted_turns == []
    assert _state(wa_bot["channel_id"], sender) is None


def test_a_failed_delivery_is_recorded_on_the_bot_turn(wa_bot, monkeypatch, scripted_turns):
    from backend.whatsapp import chat

    async def failing_send_text(**kwargs):
        raise chat.pinbot.PinbotError("Pinbot send failed: HTTP 500")

    monkeypatch.setattr(chat.pinbot, "send_text", failing_send_text)
    sender = _sender(16)
    _run(chat.handle_message(wa_bot["channel_id"], _message(sender, "hello")))
    state = _state(wa_bot["channel_id"], sender)
    doc = _transcript(state["conversation_id"])
    assert doc["turns"][1]["deliveryError"] == "Pinbot send failed: HTTP 500"


def test_do_not_contact_runs_the_real_turn_and_ends_the_chat(wa_bot, sent):
    """No scripted turn: the real router, published profile and chat wording."""
    from backend.whatsapp.chat import handle_message
    from backend.core.written_phrases import chat_phrase

    sender = _sender(17)
    _run(handle_message(wa_bot["channel_id"],
                        _message(sender, "Please do not call me again")))
    [reply] = sent
    assert reply["text"] in {chat_phrase("dnc_ack", lang) for lang in ("en", "hi")}
    # The chat ended: no open state, and the record carries the disposition.
    assert _state(wa_bot["channel_id"], sender) is None
    from sqlalchemy import select

    from shared.db.mysql import get_sessionmaker
    from shared.models import ConversationSession

    session = get_sessionmaker()()
    try:
        row = session.scalars(select(ConversationSession).where(
            ConversationSession.bot_id == wa_bot["id"],
            ConversationSession.disposition == "do_not_call",
        )).first()
    finally:
        session.close()
    assert row is not None and row.channel == "whatsapp"


def test_a_refused_sensitive_message_is_kept_with_digits_withheld(wa_bot, sent, monkeypatch):
    """A safety turn stores the person's message without the OTP, in the
    transcript and in the history a later reply is written from."""
    from backend.whatsapp import chat

    calls: list[dict] = []

    async def safety_turn(db, bot, config, message, state):
        calls.append({"history": list(state.get("history") or [])})
        route = "safety" if "OTP" in message.text else "chat"
        return {"reply": f"reply to {route}", "route": route, "language": "en-IN"}

    monkeypatch.setattr(chat, "_bot_turn", safety_turn)
    sender = _sender(40)
    _run(chat.handle_message(wa_bot["channel_id"], _message(sender, "my OTP is 482913")))
    _run(chat.handle_message(wa_bot["channel_id"], _message(sender, "the washer leaks")))
    state = _state(wa_bot["channel_id"], sender)
    doc = _transcript(state["conversation_id"])
    assert doc["turns"][0]["text"] == "my OTP is [withheld]"
    assert "482913" not in json.dumps(doc["turns"]) and "482913" not in json.dumps(state)
    assert calls[1]["history"][0] == {"role": "user", "content": "my OTP is [withheld]"}
    # An ordinary message is stored as written.
    assert doc["turns"][2]["text"] == "the washer leaks"


def test_a_workflow_handover_marks_the_chat_escalated(wa_bot, sent, monkeypatch):
    from backend.whatsapp import chat

    async def handover_turn(db, bot, config, message, state):
        return {"reply": "noted", "route": "workflow", "language": "en-IN",
                "workflow": {"status": "handoff"}}

    monkeypatch.setattr(chat, "_bot_turn", handover_turn)
    sender = _sender(41)
    _run(chat.handle_message(wa_bot["channel_id"], _message(sender, "yes")))
    row = _conversation(_state(wa_bot["channel_id"], sender)["conversation_id"])
    assert row.contained is False and row.escalation_reason == "human_handoff"


# ── no reply: one reminder, then the chat is closed ─────────────────────────



@pytest.fixture()
def no_reply(client, wa_bot, tenant_admin, monkeypatch):
    """The channel with a 180 s reminder and a close 120 s after it, and a
    due list of this test's own (the real one may hold other chats)."""
    from backend.whatsapp import chat

    monkeypatch.setattr(chat, "_NO_REPLY_KEY", f"wachat:noreply:test:{uuid.uuid4().hex}")
    base = {"whatsappNumber": _BUSINESS, "provider": "pinbot", "phoneNumberId": "1234567890",
            "apiKeyReference": f"env:{_KEY_ENV}", "webhookSecretReference": f"env:{_SECRET_ENV}"}

    def configure(**extra):
        _data(client.put(f"{API}/bots/{wa_bot['id']}/channels/whatsapp", headers=tenant_admin,
                         json={"config": {**base, **extra}}))

    configure(noReplyReminderSeconds=180, noReplyCloseSeconds=120)
    yield configure
    configure()
    asyncio.run(_drop_key(chat._NO_REPLY_KEY))


async def _drop_key(key: str) -> None:
    from shared.db.redis import get_redis

    await get_redis().delete(key)


def _due(sender: str, channel_id: str) -> float | None:
    from backend.whatsapp import chat
    from shared.db.redis import get_redis

    async def score():
        return await get_redis().zscore(chat._NO_REPLY_KEY, f"{channel_id}|{sender}")

    return asyncio.run(score())


def _run_due(now: float) -> int:
    from backend.whatsapp.chat import run_due_no_reply

    return _run(run_due_no_reply(now))


def test_no_answer_gets_one_reminder_then_a_goodbye_and_the_chat_closes(
        wa_bot, sent, scripted_turns, no_reply):
    from backend.core.written_phrases import chat_phrase
    from backend.whatsapp.chat import handle_message

    channel = wa_bot["channel_id"]
    sender = _sender(50)
    before = time.time()
    _run(handle_message(channel, _message(sender, "where is my order")))
    state = _state(channel, sender)
    plan = state["no_reply"]
    assert plan["stage"] == "reminder" and before + 180 <= plan["due"] <= time.time() + 180
    assert _due(sender, channel) == pytest.approx(plan["due"])

    # Not yet due: nothing is sent.
    assert _run_due(plan["due"] - 1) == 0 and len(sent) == 1

    assert _run_due(plan["due"] + 1) == 1
    assert sent[1]["text"] == chat_phrase("no_reply_reminder", "en-IN")
    assert sent[1]["to"] == sender
    state = _state(channel, sender)
    assert state["no_reply"]["stage"] == "close"
    assert state["no_reply"]["due"] == pytest.approx(state["last_at"] + 120)
    assert state["history"][-1] == {"role": "assistant", "content": sent[1]["text"]}
    # One reminder only: until the close is due, nothing more is sent.
    assert _run_due(state["no_reply"]["due"] - 1) == 0 and len(sent) == 2

    assert _run_due(state["no_reply"]["due"] + 1) == 1
    assert sent[2]["text"] == chat_phrase("no_reply_close", "en-IN")
    conversation_id = state["conversation_id"]
    assert _state(channel, sender) is None and _due(sender, channel) is None
    row = _conversation(conversation_id)
    assert row.disposition == "no_response" and row.contained is True
    doc = _transcript(conversation_id)
    assert doc["end_reason"] == "no_response"
    assert [(t["speaker"], t.get("route")) for t in doc["turns"]] == [
        ("user", None), ("bot", "chat"), ("bot", "no_reply_reminder"), ("bot", "no_reply_close"),
    ]
    assert [t["turn"] for t in doc["turns"]] == [1, 2, 3, 4]

    # The next message starts a new chat.
    _run(handle_message(channel, _message(sender, "hello again")))
    assert _state(channel, sender)["conversation_id"] != conversation_id


def test_an_answer_after_the_reminder_resets_the_wait(wa_bot, sent, scripted_turns, no_reply):
    from backend.whatsapp.chat import handle_message

    channel = wa_bot["channel_id"]
    sender = _sender(51)
    _run(handle_message(channel, _message(sender, "first")))
    _run_due(_state(channel, sender)["no_reply"]["due"] + 1)          # the reminder
    close_due = _state(channel, sender)["no_reply"]["due"]
    _run(handle_message(channel, _message(sender, "yes, still here")))
    state = _state(channel, sender)
    assert state["no_reply"]["stage"] == "reminder" and state["no_reply"]["due"] > close_due
    # The old close moment passes: nothing is sent, the chat stays open.
    assert _run_due(close_due + 1) == 0
    assert len(sent) == 3 and _state(channel, sender) is not None


def test_a_reminder_without_a_close_leaves_the_chat_open(
        wa_bot, sent, scripted_turns, no_reply):
    from backend.whatsapp.chat import handle_message

    no_reply(noReplyReminderSeconds=180)
    channel = wa_bot["channel_id"]
    sender = _sender(52)
    _run(handle_message(channel, _message(sender, "hello")))
    _run_due(_state(channel, sender)["no_reply"]["due"] + 1)
    assert len(sent) == 2
    state = _state(channel, sender)
    assert state["no_reply"] is None and _due(sender, channel) is None
    assert _run_due(time.time() + 3600) == 0 and len(sent) == 2


def test_a_roman_hinglish_chat_is_reminded_in_roman_hinglish(
        wa_bot, sent, monkeypatch, no_reply):
    from backend.core.written_phrases import chat_phrase
    from backend.whatsapp import chat

    async def hindi_turn(db, bot, config, message, state):
        return {"reply": "Kaunsa product hai?", "route": "workflow", "language": "hi-IN",
                "workflow": {"status": "collecting"}}

    monkeypatch.setattr(chat, "_bot_turn", hindi_turn)
    channel = wa_bot["channel_id"]
    sender = _sender(53)
    _run(chat.handle_message(channel, _message(sender, "mera fridge kharab hai")))
    _run_due(_state(channel, sender)["no_reply"]["due"] + 1)
    assert sent[1]["text"] == chat_phrase("no_reply_reminder", "hi-IN", latin=True)


@pytest.mark.parametrize("result", [
    {"reply": "Thank you, our team will contact you.", "route": "workflow",
     "language": "en-IN", "workflow": {"status": "handoff"}},
    {"reply": "Thank you!", "route": "workflow", "language": "en-IN",
     "workflow": {"status": "done"}},
])
def test_a_concluded_chat_gets_no_reminder(wa_bot, sent, monkeypatch, no_reply, result):
    from backend.whatsapp import chat

    async def closing_turn(db, bot, config, message, state):
        return dict(result)

    monkeypatch.setattr(chat, "_bot_turn", closing_turn)
    channel = wa_bot["channel_id"]
    sender = _sender(54 if result["workflow"]["status"] == "handoff" else 55)
    _run(chat.handle_message(channel, _message(sender, "yes")))
    assert _state(channel, sender)["no_reply"] is None
    assert _due(sender, channel) is None
    assert _run_due(time.time() + 3600) == 0 and len(sent) == 1


def test_an_undelivered_reply_gets_no_reminder(wa_bot, monkeypatch, scripted_turns, no_reply):
    from backend.whatsapp import chat

    async def failing_send_text(**kwargs):
        raise chat.pinbot.PinbotError("Pinbot send failed: HTTP 500")

    monkeypatch.setattr(chat.pinbot, "send_text", failing_send_text)
    channel = wa_bot["channel_id"]
    sender = _sender(56)
    _run(chat.handle_message(channel, _message(sender, "hello")))
    assert _state(channel, sender)["no_reply"] is None and _due(sender, channel) is None


def test_a_step_overdue_after_downtime_closes_without_a_message(
        wa_bot, sent, scripted_turns, no_reply):
    from backend.whatsapp.chat import handle_message

    channel = wa_bot["channel_id"]
    sender = _sender(57)
    _run(handle_message(channel, _message(sender, "hello")))
    state = _state(channel, sender)
    assert _run_due(state["no_reply"]["due"] + 601) == 1
    assert len(sent) == 1                     # no late "are you still there?"
    assert _state(channel, sender) is None
    assert _conversation(state["conversation_id"]).disposition == "no_response"


def test_a_due_step_waits_while_a_message_is_being_answered(
        wa_bot, sent, scripted_turns, no_reply):
    from backend.whatsapp import chat

    channel = wa_bot["channel_id"]
    sender = _sender(58)
    _run(chat.handle_message(channel, _message(sender, "hello")))
    due = _state(channel, sender)["no_reply"]["due"]

    async def busy_step():
        held = await chat._lock(channel, sender)
        try:
            return await chat.run_due_no_reply(due + 1)
        finally:
            await chat._unlock(held)

    assert _run(busy_step()) == 1
    assert len(sent) == 1                                  # nothing sent while busy
    assert _due(sender, channel) == pytest.approx(due + 1 + 5)   # looked at again shortly
    assert _run_due(due + 7) == 1 and len(sent) == 2       # then the reminder goes


def test_no_reply_settings_are_validated_by_the_api(client, wa_bot, tenant_admin):
    base = {"whatsappNumber": _BUSINESS, "provider": "pinbot", "phoneNumberId": "1234567890",
            "apiKeyReference": f"env:{_KEY_ENV}", "webhookSecretReference": f"env:{_SECRET_ENV}"}
    url = f"{API}/bots/{wa_bot['id']}/channels/whatsapp"
    for bad in ({"noReplyCloseSeconds": 120}, {"noReplyReminderSeconds": 20},
                {"noReplyReminderSeconds": "soon"}):
        r = client.put(url, headers=tenant_admin, json={"config": {**base, **bad}})
        assert r.status_code == 422, (bad, r.text)
    saved = _data(client.put(url, headers=tenant_admin, json={"config": {
        **base, "noReplyReminderSeconds": "180", "noReplyCloseSeconds": "120"}}))
    assert saved["config"]["noReplyReminderSeconds"] == 180
    _data(client.put(url, headers=tenant_admin, json={"config": base}))


def test_a_stale_due_entry_never_overrides_a_newer_step(wa_bot, sent, scripted_turns, no_reply):
    """The due list was read before the person's answer moved the step: the
    chat's state decides, nothing is sent and the newer step is kept."""
    from backend.whatsapp import chat
    from shared.db.redis import get_redis

    channel = wa_bot["channel_id"]
    sender = _sender(59)
    _run(chat.handle_message(channel, _message(sender, "hello")))
    due = _state(channel, sender)["no_reply"]["due"]

    async def stale_entry():
        await get_redis().zadd(chat._NO_REPLY_KEY, {f"{channel}|{sender}": due - 100})

    _run(stale_entry())
    assert _run_due(due - 50) == 1
    assert len(sent) == 1
    assert _due(sender, channel) == pytest.approx(due)
