"""Pinbot WhatsApp: webhook parsing, sending, chat outcomes, written style."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from backend.whatsapp import pinbot
from backend.whatsapp.chat import _outcome


def _payload(*messages, statuses=None, number="91 98765 43210", name="Asha"):
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": number, "phone_number_id": "1234567890"},
        "contacts": [{"wa_id": "919811122233", "profile": {"name": name}}],
    }
    if messages:
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "waba", "changes": [{"field": "messages", "value": value}]}]}


def _text(body, mid="wamid.1", sender="919811122233"):
    return {"from": sender, "id": mid, "timestamp": "1765400000",
            "type": "text", "text": {"body": body}}


# ── parsing ──────────────────────────────────────────────────────────────────


def test_text_message_parsed_with_sender_name_and_business_number():
    [msg] = pinbot.parse_inbound(_payload(_text("  mera order kab aayega  ")))
    assert msg.message_id == "wamid.1"
    assert msg.sender == "919811122233"
    assert msg.business_number == "919876543210"   # digits only
    assert msg.phone_number_id == "1234567890"
    assert msg.customer_name == "Asha"
    assert msg.kind == "text"
    assert msg.text == "mera order kab aayega"
    assert msg.timestamp == 1765400000
    assert pinbot.is_readable(msg)


def test_button_and_list_replies_read_as_the_tapped_title():
    button = {"from": "919811122233", "id": "wamid.b", "type": "interactive",
              "interactive": {"type": "button_reply",
                              "button_reply": {"id": "opt_yes", "title": "Haan"}}}
    listed = {"from": "919811122233", "id": "wamid.l", "type": "interactive",
              "interactive": {"type": "list_reply",
                              "list_reply": {"id": "row_2", "title": "Installation"}}}
    template = {"from": "919811122233", "id": "wamid.t", "type": "button",
                "button": {"text": "Call me later", "payload": "LATER"}}
    texts = [m.text for m in pinbot.parse_inbound(_payload(button, listed, template))]
    assert texts == ["Haan", "Installation", "Call me later"]


def test_media_without_caption_is_not_readable_and_caption_is():
    audio = {"from": "919811122233", "id": "wamid.a", "type": "audio",
             "audio": {"id": "media1", "mime_type": "audio/ogg; codecs=opus"}}
    image = {"from": "919811122233", "id": "wamid.i", "type": "image",
             "image": {"id": "media2", "caption": "bill photo"}}
    voice, photo = pinbot.parse_inbound(_payload(audio, image))
    assert voice.kind == "audio" and voice.text == "" and not pinbot.is_readable(voice)
    # A caption is text, but the bot still reads typed text only.
    assert photo.text == "bill photo" and not pinbot.is_readable(photo)


def test_status_callbacks_and_malformed_payloads_yield_nothing():
    assert pinbot.parse_inbound(_payload(statuses=[{"id": "wamid.x", "status": "read"}])) == []
    for bad in (None, [], "x", {"entry": "x"}, {"entry": [{"changes": [None]}]},
                {"entry": [{"changes": [{"value": {"messages": [{"id": "", "from": ""}]}}]}]}):
        assert pinbot.parse_inbound(bad) == []


def test_several_messages_keep_their_order():
    parsed = pinbot.parse_inbound(_payload(_text("one", "m1"), _text("two", "m2")))
    assert [m.text for m in parsed] == ["one", "two"]


# ── sending ──────────────────────────────────────────────────────────────────


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_send_text_posts_meta_body_with_apikey_header():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["apikey"] = request.headers.get("apikey")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})

    async def run():
        async with _client(handler) as client:
            return await pinbot.send_text(
                api_key="k-123", phone_number_id="1234567890", to="+91 98111 22233",
                text="Namaste", base_url="https://pinbot.example/", client=client,
            )

    assert asyncio.run(run()) == "wamid.out"
    assert seen["url"] == "https://pinbot.example/v3/1234567890/messages"
    assert seen["apikey"] == "k-123"
    assert seen["body"] == {
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": "919811122233", "type": "text",
        "text": {"preview_url": False, "body": "Namaste"},
    }


def test_send_text_cuts_to_whatsapp_limit_and_escapes_the_id():
    seen = {}

    def handler(request):
        seen["path"] = request.url.raw_path.decode()
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={})

    async def run():
        async with _client(handler) as client:
            return await pinbot.send_text(
                api_key="k", phone_number_id="12/../x", to="1", text="a" * 5000,
                base_url="https://pinbot.example", client=client,
            )

    assert asyncio.run(run()) is None
    assert seen["path"] == "/v3/12%2F..%2Fx/messages"
    assert len(seen["body"]["text"]["body"]) == pinbot.MAX_TEXT_LENGTH


def test_send_failure_names_the_status_never_the_key():
    def handler(request):
        return httpx.Response(401, json={"error": "Api key is invalid"})

    async def run():
        async with _client(handler) as client:
            await pinbot.send_text(api_key="secret-key-value", phone_number_id="1",
                                   to="1", text="x", base_url="https://p", client=client)

    with pytest.raises(pinbot.PinbotError) as caught:
        asyncio.run(run())
    assert "401" in str(caught.value)
    assert "secret-key-value" not in str(caught.value)


def _send_with_reply(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    async def run():
        async with _client(handler) as client:
            return await pinbot.send_text(api_key="secret-key-value", phone_number_id="1",
                                          to="1", text="x", base_url="https://p", client=client)

    return asyncio.run(run())


@pytest.mark.parametrize("payload, reason", [
    # Seen on DEMO 2026-12-14 while the business number was inactive.
    ({"code": 100, "status": "failed", "message": "WABA number is Inactive"},
     "WABA number is Inactive"),
    ({"status": "ERROR", "message": "Rate limit\n reached"}, "Rate limit reached"),
    ({"error": {"code": 131030, "message": "Recipient not in allowed list"}},
     "Recipient not in allowed list"),
    ({"status": "failed"}, "no reason given"),
])
def test_http_200_with_a_failure_body_is_a_pinbot_error(payload, reason):
    with pytest.raises(pinbot.PinbotError) as caught:
        _send_with_reply(payload)
    assert str(caught.value) == f"Pinbot refused the message: {reason}"
    assert "secret-key-value" not in str(caught.value)


def test_http_200_with_a_message_id_wins_over_a_status_field():
    assert _send_with_reply(
        {"status": "failed", "messages": [{"id": "wamid.ok"}]}) == "wamid.ok"


def test_network_failure_is_a_pinbot_error():
    def handler(request):
        raise httpx.ConnectError("down")

    async def run():
        async with _client(handler) as client:
            await pinbot.send_text(api_key="k", phone_number_id="1", to="1", text="x",
                                   base_url="https://p", client=client)

    with pytest.raises(pinbot.PinbotError, match="ConnectError"):
        asyncio.run(run())


# ── what a turn means for the chat ───────────────────────────────────────────


@pytest.mark.parametrize("result, expected", [
    ({"route": "chat"}, {"end": False, "handoff": False, "disposition": None}),
    ({"route": "call_control", "action": "hangup"},
     {"end": True, "handoff": False, "disposition": None}),
    ({"route": "call_control", "action": "do_not_call"},
     {"end": True, "handoff": False, "disposition": "do_not_call"}),
    ({"route": "handoff"}, {"end": False, "handoff": True, "disposition": None}),
    ({"route": "call_control", "action": "transfer"},
     {"end": False, "handoff": True, "disposition": None}),
    ({}, {"end": False, "handoff": False, "disposition": None}),
    # A workflow handover node: the chat is escalated for the support team.
    ({"route": "workflow", "workflow": {"status": "handoff"}},
     {"end": False, "handoff": True, "disposition": None}),
    ({"route": "workflow", "workflow": {"status": "done"}},
     {"end": False, "handoff": False, "disposition": None}),
    ({"route": "workflow", "workflow": None},
     {"end": False, "handoff": False, "disposition": None}),
])
def test_turn_outcome(result, expected):
    assert _outcome(result) == expected


# ── written chat style and wording ───────────────────────────────────────────


def test_written_reply_instruction_binds_language_and_asks_for_chat_style():
    from shared.orchestration.speech_style import (
        spoken_reply_instruction,
        written_reply_instruction,
    )

    written = written_reply_instruction("hi-IN")
    assert "Hindi" in written
    assert "text chat, not a phone call" in written
    assert "in digits" in written
    assert "Latin letters" in written
    # The spoken read-back rule is for speech; a typed value is exact.
    assert "Read digits individually" not in written
    assert "Read digits individually" in spoken_reply_instruction("hi-IN")
    assert written_reply_instruction(None).startswith("\n\n# Written chat")


def test_call_worded_fallbacks_have_chat_wording():
    from backend.core.written_phrases import _CHAT_PHRASES, chat_phrase
    from shared.orchestration.phrases import canned

    for key in ("safety", "error", "handoff", "hangup_ack", "dnc_ack"):
        assert chat_phrase(key, "en-IN") != canned(key, "en-IN")
        text = chat_phrase(key, "en-IN").lower()
        assert "call" not in text and "line" not in text and "hold" not in text
    # A phrase without a chat row is the shared one.
    assert chat_phrase("clarify", "hi-IN") == canned("clarify", "hi-IN")


def test_chat_phrases_cover_every_language_the_shared_table_does():
    import re

    from backend.core.written_phrases import _CHAT_PHRASES, chat_phrase

    scripts = {"hi": r"[\u0900-\u097f]", "ml": r"[\u0d00-\u0d7f]", "ta": r"[\u0b80-\u0bff]"}
    for key, entry in _CHAT_PHRASES.items():
        assert {"en", "hi", "ml", "ta"} <= set(entry), key
        for lang, script in scripts.items():
            assert re.search(script, entry[lang]), (key, lang)
    assert chat_phrase("text_only", "mr-IN") == _CHAT_PHRASES["text_only"]["en"]


# ── the published profile reads published prompt versions ──────────────────


def test_profile_prompt_version_picks_draft_or_published():
    from backend.routers.testing import (
        STUDIO_CHAT_TEST,
        ChatTurnProfile,
        _profile_prompt_version,
    )

    v1, v2 = SimpleNamespace(version=1), SimpleNamespace(version=2)
    prompt = SimpleNamespace(versions=[v1, v2], active_version=2, published_version=1)
    live = ChatTurnProfile(prompt_source="published")
    assert _profile_prompt_version(prompt, STUDIO_CHAT_TEST) is v2
    assert _profile_prompt_version(prompt, live) is v1
    unpublished = SimpleNamespace(versions=[v1], active_version=1, published_version=None)
    assert _profile_prompt_version(unpublished, live) is None


def test_live_profile_context_values_never_read_the_test_payload():
    from backend.routers.testing import ChatTurnProfile, _chat_context_values

    class NoDb:  # a live profile must not even look the schema up
        def scalar(self, *_args, **_kwargs):
            raise AssertionError("test payload lookup on a live channel")

    bot = SimpleNamespace(id="bot_x", tenant_id="tn_x")
    live = ChatTurnProfile(channel="whatsapp", use_test_payload=False,
                           context_values={"customer_name": "Asha"})
    values = _chat_context_values(NoDb(), bot, "hi-IN", live)
    assert values == {"customer_name": "Asha", "call_channel": "whatsapp",
                      "bot_language": "hi-IN"}


# ── customer facts a chat may use ────────────────────────────────────────────


def _context_from(payload_source):
    from shared.runtime_context import build_runtime_context

    fields = [{"key": "customer_name", "type": "string"},
              {"key": "product", "type": "string"}]
    return build_runtime_context(
        tenant_id="tn_x", bot_id="bot_x", field_definitions=fields,
        payload={"customer_name": "Test Person", "product": "AC"},
        payload_source=payload_source, system_values={"call_channel": "whatsapp"},
    )


def _person_context_with(monkeypatch, context):
    import shared.runtime_context as runtime_context
    from backend.whatsapp import chat

    async def fake_load(*args, **kwargs):
        return context

    monkeypatch.setattr(runtime_context, "load_runtime_context", fake_load)
    return asyncio.run(chat._person_context("tn_x", "bot_x", "919811122233"))


def test_the_studio_test_customer_never_reaches_a_real_chat(monkeypatch):
    # No record matched the number, so the loader fell back to the schema's
    # test payload: none of it may be told to the person writing in.
    facts = _person_context_with(monkeypatch, _context_from("test"))
    assert "customer_name" not in facts and "product" not in facts
    assert "Test Person" not in json.dumps(facts)


def test_a_real_record_for_the_number_is_used(monkeypatch):
    facts = _person_context_with(monkeypatch, _context_from("record"))
    assert facts.get("customer_name") == "Test Person"
    assert facts.get("product") == "AC"
    assert "call_channel" not in facts


# ── chat replies use the bot's reply options ─────────────────────────────────


def test_chat_reply_carries_the_reply_reasoning_effort_and_keeps_settings():
    from backend.routers.testing import _chat_llm_extra

    extra = _chat_llm_extra("bot_x", {"max_tokens": 256, "reply_reasoning_effort": "lowest",
                                      "reply_service_tier": "fast"})
    assert extra["reasoning_effort"] == "lowest"
    assert extra["service_tier"] == "fast"
    assert extra["prompt_cache_key"] == "bot_x"
    assert extra["max_tokens"] == 256


def test_chat_reply_without_reply_options_adds_only_the_cache_key():
    from backend.routers.testing import _chat_llm_extra

    extra = _chat_llm_extra("bot_x", {"temperature": 0.3})
    assert "reasoning_effort" not in extra and "service_tier" not in extra
    assert extra == {"temperature": 0.3, "prompt_cache_key": "bot_x"}


# ── Roman Hinglish chat phrases and withheld digits ─────────────────────────


def test_a_latin_typing_hindi_chat_gets_roman_hinglish_phrases():
    from backend.core.written_phrases import chat_phrase, writes_in_latin

    assert writes_in_latin("mera AC kharab hai") is True
    assert writes_in_latin("मेरा AC खराब है") is False
    assert writes_in_latin("1234") is False
    roman = chat_phrase("safety", "hi-IN", latin=True)
    assert roman.startswith("Aapki suraksha") and not any("ऀ" <= c <= "ॿ" for c in roman)
    assert any("ऀ" <= c <= "ॿ" for c in chat_phrase("safety", "hi-IN"))
    # English and phrases without a Roman row are unchanged.
    assert chat_phrase("safety", "en-IN", latin=True) == chat_phrase("safety", "en-IN")
    assert chat_phrase("clarify", "hi-IN", latin=True).startswith("Maaf kijiye")


def test_withheld_digits_hide_otps_and_card_numbers_only():
    from backend.whatsapp.chat import withhold_digits

    assert withhold_digits("OTP 482913 hai, paani leak ho raha hai") == "OTP [withheld] hai, paani leak ho raha hai"
    assert withhold_digits("card 4111 1111 1111 1111") == "card [withheld]"
    assert withhold_digits("2 din se AC band hai") == "2 din se AC band hai"


# ── no reply: one reminder, then the chat is closed ─────────────────────────


_REMIND = {"noReplyReminderSeconds": 180, "noReplyCloseSeconds": 120}


def _plan(config=_REMIND, *, state=None, result=None, outcome=None, delivered=True,
          typed="mera fridge kharab hai"):
    from backend.whatsapp.chat import _no_reply_plan

    state = {} if state is None else state
    result = result or {}
    plan = _no_reply_plan(
        config_values=config, state=state, outcome=outcome or _outcome(result),
        result=result, delivered=delivered, sent_at=1000.0, language="hi-IN", typed=typed,
    )
    return plan, state


@pytest.mark.parametrize("config, expected", [
    ({}, (0, 0)),
    ({"noReplyReminderSeconds": 180, "noReplyCloseSeconds": 120}, (180, 120)),
    ({"noReplyReminderSeconds": 180}, (180, 0)),
    # A close without a reminder never runs; junk reads as off.
    ({"noReplyCloseSeconds": 120}, (0, 0)),
    ({"noReplyReminderSeconds": "x", "noReplyCloseSeconds": -5}, (0, 0)),
])
def test_no_reply_timers(config, expected):
    from backend.whatsapp.chat import no_reply_timers

    assert no_reply_timers(config) == expected


def test_a_delivered_reply_sets_one_reminder_in_the_persons_script():
    plan, _ = _plan()
    assert plan == {"stage": "reminder", "due": 1180.0, "language": "hi-IN", "latin": True}
    devanagari, _ = _plan(typed="मेरा फ्रिज खराब है")
    assert devanagari["latin"] is False


@pytest.mark.parametrize("kwargs", [
    {"config": {}},                                                     # feature off
    {"delivered": False},                                               # never seen
    {"result": {"route": "call_control", "action": "do_not_call"}},     # do not contact
    {"result": {"route": "call_control", "action": "hangup"}},          # goodbye said
    {"result": {"route": "handoff"}},                                   # passed to team
    {"result": {"route": "workflow", "workflow": {"status": "handoff"}}},
    {"result": {"route": "workflow", "workflow": {"status": "done"}}},  # thanks sent
    {"result": {"route": "workflow", "workflow": {"status": "error"}}},
])
def test_no_reminder_once_the_chat_is_concluded_or_the_reply_not_seen(kwargs):
    plan, _ = _plan(**kwargs)
    assert plan is None


def test_a_finished_flow_stays_quiet_until_a_flow_is_active_again():
    state: dict = {}
    _plan(state=state, result={"route": "workflow", "workflow": {"status": "done"}})
    assert state["flow_finished"] is True
    # "thanks" after the closing: an ordinary reply, still concluded.
    plan, _ = _plan(state=state, result={"route": "chat"})
    assert plan is None
    # A new request starts a flow again: the person is reminded again.
    plan, _ = _plan(state=state, result={"route": "workflow",
                                         "workflow": {"status": "collecting"}})
    assert plan is not None and state["flow_finished"] is False


def test_no_reply_phrases_in_english_hindi_and_roman_hinglish():
    from backend.core.written_phrases import chat_phrase

    for key in ("no_reply_reminder", "no_reply_close"):
        roman = chat_phrase(key, "hi-IN", latin=True)
        assert not any("ऀ" <= c <= "ॿ" for c in roman)
        assert any("ऀ" <= c <= "ॿ" for c in chat_phrase(key, "hi-IN"))
        # A language without a row reads English.
        assert chat_phrase(key, "fr-FR") == chat_phrase(key, "en-IN")
    assert "last message" in chat_phrase("no_reply_reminder", "en-IN")
    close = chat_phrase("no_reply_close", "hi-IN", latin=True)
    assert "dobara message" in close and "band" in close


def _whatsapp_config(**extra):
    from backend.routers.channels import WhatsAppChannelConfigModel

    model = WhatsAppChannelConfigModel(**{
        "whatsappNumber": "+917304609236", "provider": "pinbot",
        "phoneNumberId": "822615140946099", "apiKeyReference": "env:WHATSAPP_API_KEY",
        "webhookSecretReference": "env:WHATSAPP_WEBHOOK_SECRET", **extra,
    })
    model.check()
    return model.model_dump(by_alias=True)


def test_channel_no_reply_settings_are_validated():
    from shared.errors import ApiError

    saved = _whatsapp_config(noReplyReminderSeconds="180", noReplyCloseSeconds="120")
    assert (saved["noReplyReminderSeconds"], saved["noReplyCloseSeconds"]) == (180, 120)
    assert _whatsapp_config()["noReplyReminderSeconds"] == 0   # off by default
    for bad in ({"noReplyCloseSeconds": 120},                          # close without reminder
                {"noReplyReminderSeconds": 30},                        # too short
                {"noReplyReminderSeconds": 180, "noReplyCloseSeconds": 30},
                {"noReplyReminderSeconds": 1500, "noReplyCloseSeconds": 600},  # past the chat window
                {"noReplyReminderSeconds": 180, "provider": "meta"}):  # Pinbot chats only
        with pytest.raises(ApiError):
            _whatsapp_config(**bad)
    with pytest.raises(Exception):
        _whatsapp_config(noReplyReminderSeconds="soon")


def test_the_no_reply_worker_keeps_going_after_a_failure_and_stops_on_request(monkeypatch):
    from backend.whatsapp import chat
    from backend.workers import whatsapp_no_reply

    passes: list[int] = []
    stop = asyncio.Event()

    async def fake_run_due(now=None):
        passes.append(1)
        if len(passes) == 1:
            raise RuntimeError("redis down")
        if len(passes) == 3:
            stop.set()
        return 0

    monkeypatch.setattr(chat, "run_due_no_reply", fake_run_due)
    monkeypatch.setattr(whatsapp_no_reply, "get_settings",
                        lambda: SimpleNamespace(whatsapp_no_reply_poll_seconds=0))
    monkeypatch.setattr(whatsapp_no_reply, "_MIN_POLL_SECONDS", 0.01)
    asyncio.run(asyncio.wait_for(whatsapp_no_reply.run_worker(stop), timeout=5))
    assert len(passes) == 3

