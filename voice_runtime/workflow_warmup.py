"""Prepare the workflows of recently called bots before a process takes calls.

A process builds a workflow's graph and compiles its entity patterns the
first time a call needs that workflow version. For a large flow (Haier: 755
nodes, 2,530 edges, 1 MB of patterns) that is seconds of CPU. It runs in a
worker thread, but the thread still competes with the event loop for the
interpreter lock, and the loop carries every call's audio. On production
(2026-12-04, 8 freshly restarted gateway instances, 17 calls at once), 48 of
the 51 audio gaps over 100 ms fell in the first ~10 s of each instance's
first calls, up to 370 ms each; a call that started on an instance that had
already done this work had none.

So the voice worker and the gateway do this work in their start-up, before
uvicorn opens the listening socket: for every published bot with a call in
the last ``VOICE_WARM_WORKFLOWS_HOURS`` hours (default 24; 0 turns it off),
at most ``VOICE_WARM_WORKFLOWS_MAX_BOTS`` (default 8) bots with the most
calls first, each workflow its intents route to, at the version its
published release pins. Behind the load balancer the instance is simply not
up yet while this runs. ``VOICE_WARM_WORKFLOWS_TIMEOUT_S`` (default 90)
bounds the wait; whatever is still building then goes on in the background
while the process starts serving. Nothing here can stop the process from
starting: every failure is logged and skipped.

A workflow saved or published after start-up, or a bot not called in the
window, is prepared by its first call as before (``prewarm_opening_flow``).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def _env_number(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        logger.warning("%s=%r is not a number; using %s", name, os.environ.get(name), default)
        return default


def _recent_call_bots(hours: float, limit: int) -> list[str]:
    """Bot ids with a conversation started in the last ``hours``, most
    conversations first. Sync: run it in a thread."""
    from sqlalchemy import func, select

    from shared.db.mysql import get_sessionmaker
    from shared.models import ConversationSession

    # started_at is stored as naive UTC
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
    calls = func.count(ConversationSession.id)
    session = get_sessionmaker()()
    try:
        rows = session.execute(
            select(ConversationSession.bot_id, calls)
            .where(
                ConversationSession.started_at >= since,
                ConversationSession.is_deleted.is_(False),
            )
            .group_by(ConversationSession.bot_id)
            .order_by(calls.desc())
            .limit(limit)
        ).all()
    finally:
        session.close()
    return [str(row[0]) for row in rows if row[0]]


def workflow_actions(intents: list[dict] | None) -> list[str]:
    """Names of the workflows a bot's intents route to, in intent order, the
    same way the router reads them (``route: workflow:<name>`` or
    ``workflow_id``)."""
    names: list[str] = []
    for intent in intents or []:
        if not isinstance(intent, dict):
            continue
        route = str(intent.get("route") or "")
        if route.startswith("workflow:"):
            name = route.split(":", 1)[1].strip()
        elif intent.get("workflow_id"):
            name = str(intent["workflow_id"]).strip()
        else:
            continue
        if name and name not in names:
            names.append(name)
    return names


async def _warm_bot(engine, bot_id: str) -> tuple[int, int]:
    """(flows prepared, flows that failed) for one bot."""
    from shared.bot_config import resolve_bot_config

    try:
        config = await resolve_bot_config(bot_id, require_published=True)
    except Exception as exc:  # noqa: BLE001 — unpublished, archived, deleted: nothing to warm
        logger.info("workflow warm-up: bot %s skipped (%s)", bot_id, exc.__class__.__name__)
        return 0, 0
    ready = failed = 0
    for name in workflow_actions(config.intents):
        started = time.monotonic()
        try:
            prepared = await engine.warm_flow(
                tenant_id=config.tenant_id, bot_id=config.bot_id, workflow_name=name,
                pinned_versions=getattr(config, "workflow_pins", None) or None,
            )
        except Exception:  # noqa: BLE001 — the first call prepares it instead
            failed += 1
            logger.warning("workflow warm-up: %s / %s failed", bot_id, name, exc_info=True)
            continue
        if prepared:
            ready += 1
            logger.info("workflow warm-up: %s / %s ready in %.1f s",
                        bot_id, name, time.monotonic() - started)
    return ready, failed


async def _warm(hours: float, max_bots: int) -> None:
    from shared.orchestration.workflow_engine import get_workflow_engine

    started = time.monotonic()
    bot_ids = await asyncio.to_thread(_recent_call_bots, hours, max_bots)
    engine = get_workflow_engine()
    ready = failed = 0
    for bot_id in bot_ids:
        done, bad = await _warm_bot(engine, bot_id)
        ready += done
        failed += bad
    logger.info("workflow warm-up: %d bot(s), %d flow(s) ready, %d failed, %.1f s",
                len(bot_ids), ready, failed, time.monotonic() - started)


_running: set[asyncio.Future] = set()  # a warm-up that outlived its timeout


def _finished(task: asyncio.Future) -> None:
    _running.discard(task)
    if not task.cancelled() and task.exception() is not None:
        logger.warning("workflow warm-up failed: %r", task.exception())


async def warm_recent_workflows() -> None:
    """Start-up hook. Never raises; returns after the warm-up or its timeout."""
    hours = _env_number("VOICE_WARM_WORKFLOWS_HOURS", 24)
    max_bots = int(_env_number("VOICE_WARM_WORKFLOWS_MAX_BOTS", 8))
    timeout = _env_number("VOICE_WARM_WORKFLOWS_TIMEOUT_S", 90)
    if hours <= 0 or max_bots <= 0:
        return
    task = asyncio.ensure_future(_warm(hours, max_bots))
    _running.add(task)
    task.add_done_callback(_finished)
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=timeout if timeout > 0 else None)
    except asyncio.TimeoutError:
        logger.warning("workflow warm-up still running after %.0f s; serving calls meanwhile", timeout)
    except Exception:  # noqa: BLE001 — a warm-up must never stop the service; _finished logs it
        pass
