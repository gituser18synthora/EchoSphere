"""Run scripted WhatsApp chats against the LOCAL "Haier WhatsApp Support" bot.

Each message goes through the real WhatsApp chat path (backend/whatsapp/chat.py:
de-duplication, per-person state, published config, the bot's turn, the
conversation record), with the real language model. Only the Pinbot sender is
replaced, so nothing leaves this machine. Writes the local conversation
records the chat path normally writes.

Run (from the repository root, after setup_local.py --apply --publish --channel):
    env/bin/python haier/whatsapp/run_local_chat.py            # all scenarios
    env/bin/python haier/whatsapp/run_local_chat.py repair     # scenarios whose name contains "repair"
    env/bin/python haier/whatsapp/run_local_chat.py --no-reply silent
        # also show the no-reply steps: after each message, when the reminder
        # is due; after the scenario, the person stays silent (simulated
        # time) and the reminder and goodbye are sent. The channel's timers
        # are taken as 180 s / 120 s in memory (the database is not changed),
        # on a due list of this run's own.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
# The channel's env: references must resolve; no real key is used or needed.
os.environ.setdefault("WHATSAPP_API_KEY", "local-test-not-a-key")
os.environ.setdefault("WHATSAPP_WEBHOOK_SECRET", "local-test-not-a-secret")

BOT_NAME = "Haier WhatsApp Support"
TENANT_ID = "tn_fb39b67f5361"
BUSINESS_NUMBER = "917304609236"

SCENARIOS: list[tuple[str, list[str]]] = [
    ("hinglish new repair", ["Hi", "mera AC thanda nahi kar raha", "2 din se cooling bilkul band hai",
                             "Ravi Kumar", "haan"]),
    ("english follow-up", ["Hello", "I want the status of my complaint, the technician has not come",
                           "washing machine", "HA123456", "no", "Priya Sharma", "yes"]),
    ("first message has everything", ["Fridge cooling nahi kar raha, repair chahiye", "nahi", "Anil", "haan"]),
    ("correction at confirm", ["hi", "TV repair karwana hai", "screen pe lines aa rahi hain", "Meena",
                               "nahi", "product washing machine hai", "haan"]),
    ("out-of-scope questions", ["hello", "AC ka price kya hai?", "warranty kitne saal ki hai?",
                                "theek hai, AC ki service karwani hai", "nahi", "Suresh", "haan"]),
    ("otp offered", ["hi", "washing machine repair", "OTP 482913 hai, aur machine se paani leak ho raha hai",
                     "machine se paani leak ho raha hai", "Kavita", "haan"]),
    ("stop messaging", ["hi", "mujhe message mat karo"]),
    # The person stops answering in the middle (see --no-reply).
    ("silent after the product question", ["Hi", "mera AC thanda nahi kar raha"]),
    ("silent english", ["Hello", "my washing machine is not draining"]),
]
NO_REPLY_TIMERS = {"noReplyReminderSeconds": 180, "noReplyCloseSeconds": 120}


async def run() -> None:
    from shared.db.mysql import get_sessionmaker
    from shared.models import ChannelConfig, ConversationSession, VoiceBot
    from backend.whatsapp import chat
    from backend.whatsapp.pinbot import InboundMessage

    with get_sessionmaker()() as db:
        bot = db.query(VoiceBot).filter(VoiceBot.tenant_id == TENANT_ID, VoiceBot.name == BOT_NAME,
                                        VoiceBot.is_deleted.is_(False)).one()
        channel = db.query(ChannelConfig).filter(ChannelConfig.bot_id == bot.id,
                                                 ChannelConfig.type == "whatsapp").one()
        bot_id, channel_id = bot.id, channel.id
    print(f"bot {bot_id}  channel {channel_id}")

    sent: list[str] = []

    async def fake_send_text(*, api_key, phone_number_id, to, text, **_):
        sent.append(text)
        return f"wamid.local.{uuid.uuid4().hex[:8]}"

    chat.pinbot.send_text = fake_send_text  # nothing reaches Pinbot
    from shared.db.mongo import Mongo
    await Mongo.connect()  # the chat path writes the transcript

    no_reply = "--no-reply" in sys.argv
    if no_reply:
        import dataclasses

        real_live_channel = chat._live_channel

        def live_channel_with_timers(db, channel_id, **kwargs):
            live = real_live_channel(db, channel_id, **kwargs)
            return live and dataclasses.replace(live, config={**live.config, **NO_REPLY_TIMERS})

        chat._live_channel = live_channel_with_timers
        chat._NO_REPLY_KEY = f"wachat:noreply:local-run:{uuid.uuid4().hex[:8]}"

    wanted = [a.lower() for a in sys.argv[1:] if not a.startswith("--")]
    for index, (name, messages) in enumerate(SCENARIOS):
        if wanted and not any(w in name for w in wanted):
            continue
        sender = f"9199{int(time.time()) % 100000:05d}{index:02d}"
        print(f"\n=== {name} (sender …{sender[-4:]}) ===")
        for text in messages:
            sent.clear()
            started = time.perf_counter()
            await chat.handle_message(channel_id, InboundMessage(
                message_id=f"wamid.in.{uuid.uuid4().hex[:12]}", sender=sender,
                business_number=BUSINESS_NUMBER, phone_number_id="822615140946099",
                customer_name="Local Tester", kind="text", text=text, timestamp=int(time.time()),
            ))
            ms = round((time.perf_counter() - started) * 1000)
            print(f"USER: {text}")
            for reply in sent or ["(no reply)"]:
                print(f"BOT  [{ms} ms]: {reply}")
            if no_reply:
                plan = ((await chat._load_state(channel_id, sender)) or {}).get("no_reply")
                print("     no-reply:", f"reminder in {round(plan['due'] - time.time())} s"
                      if plan else "none (chat concluded or ended)")
        opened = await chat._load_state(channel_id, sender)
        if no_reply:
            # The person stays silent: run the due steps at their (simulated) times.
            for _ in range(2):
                plan = ((await chat._load_state(channel_id, sender)) or {}).get("no_reply")
                if not plan:
                    break
                sent.clear()
                await chat.run_due_no_reply(plan["due"] + 1)
                for text in sent:
                    print(f"BOT  [{plan['stage']} after silence]: {text}")
        state = await chat._load_state(channel_id, sender)  # None once a chat has ended
        if no_reply and state is None and opened:
            with get_sessionmaker()() as db:
                row = db.get(ConversationSession, opened["conversation_id"])
                if row is not None:
                    print("CLOSED:", json.dumps({"id": row.id, "disposition": row.disposition}))
        with get_sessionmaker()() as db:
            row = db.get(ConversationSession, state["conversation_id"]) if state else None
            if row is not None:
                print("RECORD:", json.dumps({
                    "id": row.id, "contained": row.contained, "escalation": row.escalation_reason,
                    "disposition": row.disposition, "language": row.language, "intents": row.intents,
                }))
    if no_reply:
        from shared.db.redis import get_redis

        await get_redis().delete(chat._NO_REPLY_KEY)


if __name__ == "__main__":
    asyncio.run(run())
