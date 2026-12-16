"""Run scripted WhatsApp chats against the LOCAL "Haier WhatsApp Support" bot.

Each message goes through the real WhatsApp chat path (backend/whatsapp/chat.py:
de-duplication, per-person state, published config, the bot's turn, the
conversation record), with the real language model. Only the Pinbot sender is
replaced, so nothing leaves this machine. Writes the local conversation
records the chat path normally writes.

Run (from the repository root, after setup_local.py --apply --publish --channel):
    env/bin/python haier/whatsapp/run_local_chat.py            # all scenarios
    env/bin/python haier/whatsapp/run_local_chat.py repair     # scenarios whose name contains "repair"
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
]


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

    wanted = [a.lower() for a in sys.argv[1:]]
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
        state = await chat._load_state(channel_id, sender)  # None once a chat has ended
        with get_sessionmaker()() as db:
            row = db.get(ConversationSession, state["conversation_id"]) if state else None
            if row is not None:
                print("RECORD:", json.dumps({
                    "id": row.id, "contained": row.contained, "escalation": row.escalation_reason,
                    "disposition": row.disposition, "language": row.language, "intents": row.intents,
                }))


if __name__ == "__main__":
    asyncio.run(run())
