"""Sends WhatsApp no-reply reminders and closing messages when they are due.

A chat whose channel sets ``noReplyReminderSeconds`` gets one reminder when
the person has not answered the bot's last message for that long, and is
closed with a goodbye ``noReplyCloseSeconds`` after the reminder if there is
still no answer (backend.whatsapp.chat). The due chats are kept in Redis;
this loop only looks for the ones that are due.

Disable the embedded loop with WHATSAPP_NO_REPLY_WORKER_EMBEDDED=false.
"""

import asyncio
import logging

from shared.config import get_settings

logger = logging.getLogger(__name__)

# The shortest wait between passes, whatever the setting says.
_MIN_POLL_SECONDS = 2.0


async def run_worker(stop_event: asyncio.Event | None = None) -> None:
    from backend.whatsapp.chat import run_due_no_reply

    stop = stop_event or asyncio.Event()
    while not stop.is_set():
        try:
            await run_due_no_reply()
        except Exception as exc:  # noqa: BLE001 — the next pass retries
            logger.warning("WhatsApp no-reply pass failed (%s); retrying next interval",
                           type(exc).__name__)
        interval = max(_MIN_POLL_SECONDS, get_settings().whatsapp_no_reply_poll_seconds)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass
