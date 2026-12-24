"""Conversation transcript lookup and canonical turn shape.

Two writers persist transcript documents in Mongo `conversation_transcripts`:

- the control-plane API (POST /conversations, demo seed): documents keyed by
  the conversation row id (``session_id == conversation_sessions.id``), turns
  already in the UI shape ``{turn, speaker, text, intent?, ...}``;
- the voice runtime (``SessionRecorder``): documents keyed by the runtime
  session id (``vs_*``), turns in the runtime shape
  ``{role, text, ts, route, kbUsed, kbSources, latencyMs}``. The runtime also
  stamps ``control_plane_id`` — the MySQL row id it creates at call end.

``find_transcript_doc`` resolves a conversation row to its document across
all generations (including legacy runtime docs written before
``control_plane_id`` existed, matched by tenant/bot/start-time). ``ui_turns``
converts either turn shape into the one the frontend and exporters consume.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from pathlib import Path

from shared.config import get_settings
from shared.db.mongo import Mongo
from shared.models import ConversationSession

# Clock skew allowance between the runtime's started_at and the MySQL row's
# when matching legacy documents that carry no control_plane_id.
_LEGACY_MATCH_WINDOW_S = 10


async def find_transcript_doc(c: ConversationSession) -> dict | None:
    col = Mongo.transcripts()
    doc = await col.find_one({
        "tenant_id": c.tenant_id,
        "$or": [{"session_id": c.id}, {"control_plane_id": c.id}],
    })
    if doc is not None or c.started_at is None:
        return doc

    # Legacy runtime documents: keyed by a vs_* session id and written before
    # control_plane_id existed. Match on tenant/bot and closest start time.
    window = timedelta(seconds=_LEGACY_MATCH_WINDOW_S)
    best: dict | None = None
    best_gap = float("inf")
    cursor = col.find({
        "tenant_id": c.tenant_id,
        "bot_id": c.bot_id,
        "control_plane_id": {"$exists": False},
        "started_at": {"$gte": c.started_at - window, "$lte": c.started_at + window},
    })
    async for candidate in cursor:
        started = candidate.get("started_at")
        gap = abs((started - c.started_at).total_seconds()) if started else float("inf")
        # Same-second bursts: prefer the document whose duration also agrees.
        gap += abs(int(candidate.get("duration_sec") or 0) - int(c.duration_sec or 0)) * 0.001
        if gap < best_gap:
            best, best_gap = candidate, gap
    return best


def _runtime_turn(index: int, turn: dict) -> dict:
    out: dict = {
        "turn": index + 1,
        "speaker": "bot" if turn.get("role") == "bot" else "user",
        "text": str(turn.get("text") or ""),
    }
    ts = turn.get("ts")
    if isinstance(ts, (int, float)) and ts > 0:
        out["at"] = (
            datetime.fromtimestamp(ts, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
    start = _epoch_seconds(turn.get("audioStartTs"))
    if start is not None and isinstance(ts, (int, float)) and start <= ts:
        out["audioStartedAt"] = _iso_timestamp(start)
    route = turn.get("route")
    if route:
        out["route"] = str(route)
    sources = turn.get("kbSources") or []
    if sources:
        out["chunksUsed"] = [
            f"{s.get('documentId') or s.get('kbId') or 'doc'}"
            + (f" · p{s.get('page')}" if s.get("page") is not None else "")
            for s in sources
            if isinstance(s, dict)
        ]
    latency = turn.get("latencyMs")
    if isinstance(latency, dict) and latency:
        total = latency.get("total")
        if not isinstance(total, (int, float)):
            nums = [v for v in latency.values() if isinstance(v, (int, float))]
            total = sum(nums) if nums else None
        if isinstance(total, (int, float)):
            out["latencyMs"] = int(round(total))
    elif isinstance(latency, (int, float)):
        out["latencyMs"] = int(round(latency))
    return out


def _epoch_seconds(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
        return float(value)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc).timestamp() if parsed.tzinfo is None else parsed.timestamp()
        except (ValueError, OverflowError, OSError):
            pass
    return None


def _iso_timestamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _add_playback_timing(turns: list[dict], events: list | None) -> None:
    """Use existing timing evidence without changing displayed completion times.

    Old turn_timing events have epoch milliseconds and no transcript id. Only
    an unambiguous dispatch within one second of the accepted user turn is
    joined; nearby unrelated/noise events must never shift another turn.
    """
    users = [turn for turn in turns if turn.get("speaker") == "user"]
    matched: set[int] = set()
    bot_ends: list[float] = []
    for event in events or []:
        if not isinstance(event, dict):
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else event
        if event.get("kind") == "bot_audio_end":
            end = _epoch_seconds(data.get("audio_end_ts"))
            if end is not None:
                bot_ends.append(end)
        if event.get("kind") != "turn_timing":
            continue
        start_ms = _epoch_seconds(data.get("user_speech_start_at"))
        dispatch_ms = _epoch_seconds(data.get("turn_dispatched_at"))
        if start_ms is None or dispatch_ms is None or start_ms > dispatch_ms:
            continue
        start, dispatched = start_ms / 1000, dispatch_ms / 1000
        candidates = [turn for turn in users if id(turn) not in matched
                      and (accepted := _epoch_seconds(turn.get("at"))) is not None
                      and 0 <= accepted - dispatched <= 1]
        if len(candidates) != 1:
            continue
        turn = candidates[0]
        matched.add(id(turn))
        turn.setdefault("audioStartedAt", _iso_timestamp(start))
    for turn in users:
        if turn.get("audioStartedAt") or turn.get("playbackAt"):
            continue
        accepted = _epoch_seconds(turn.get("at"))
        if accepted is None:
            continue
        # Keep the fallback after the preceding bot's text was queued and
        # before this user turn was accepted. Never use the current reply.
        previous_bots = [bot for bot in turns if bot.get("speaker") == "bot"
                         and (queued := _epoch_seconds(bot.get("at"))) is not None and queued < accepted]
        previous = max((_epoch_seconds(bot["at"]) for bot in previous_bots), default=None)
        ends = [end for end in bot_ends if (previous is None or end >= previous) and end <= accepted]
        if ends:
            turn["playbackAt"] = _iso_timestamp(max(ends))


def ui_turns(raw: list | None, events: list | None = None) -> list[dict]:
    """Map stored turns (either shape) to the UI shape, chronologically."""
    turns: list[dict] = []
    for index, turn in enumerate(raw or []):
        if not isinstance(turn, dict):
            continue
        if "speaker" in turn:  # already the UI/API shape
            out = dict(turn)
            out.setdefault("turn", index + 1)
            turns.append(out)
        else:
            turns.append(_runtime_turn(index, turn))
    turns.sort(key=lambda t: t.get("turn") or 0)
    _add_playback_timing(turns, events)
    return turns


# ── call recordings ──────────────────────────────────────────────────────────

def resolve_recording_path(relative_path: str | None) -> Path | None:
    """Resolve a stored recording reference under the recordings root.

    Returns None when the reference is absent, escapes the root (defense
    against a tampered document) or the file no longer exists.
    """
    if not relative_path:
        return None
    root = Path(get_settings().voice_recordings_dir).resolve()
    try:
        full = (root / relative_path).resolve()
    except (OSError, ValueError):
        return None
    if not full.is_relative_to(root) or not full.is_file():
        return None
    return full


def recording_descriptor(c: ConversationSession, doc: dict | None) -> dict | None:
    """Public shape for a conversation's recording, or None when unavailable."""
    info = (doc or {}).get("recording") or {}
    full = resolve_recording_path(info.get("path"))
    if full is None:
        return None
    result = {
        "url": f"/api/v1/conversations/{c.id}/recording",
        "mimeType": info.get("mimeType") or "audio/wav",
        "durationSec": float(info.get("durationSec") or 0),
        "sizeBytes": full.stat().st_size,
    }
    # New recordings expose their actual sample-zero origin. Older documents
    # retain a session-time fallback; do not invent missing audio timestamps.
    for raw, source in (
        (info.get("startedAt"), "recording"),
        ((doc or {}).get("started_at"), "session"),
        (c.started_at, "session"),
    ):
        try:
            start = datetime.fromisoformat(raw.replace("Z", "+00:00")) if isinstance(raw, str) else raw
            if not isinstance(start, datetime):
                continue
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            result["startedAt"] = start.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            result["timingSource"] = source
            break
        except (ValueError, OverflowError):
            continue
    return result


# ── transfer outcomes for report builders ────────────────────────────────────

_sync_client = None
_TRANSFER_LOOKUP_CHUNK = 500


def _sync_transcripts():
    """The transcripts collection for code that runs outside the event loop:
    report builders run in worker threads, where the Motor client of the API
    process cannot be awaited."""
    global _sync_client
    from pymongo import MongoClient

    from shared.db.mongo import COLLECTION_TRANSCRIPTS

    settings = get_settings()
    if _sync_client is None:
        _sync_client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=3000)
    return _sync_client[settings.mongodb_database][COLLECTION_TRANSCRIPTS]


def transfer_labels(tenant_id: str | None, conversation_ids: list[str]) -> dict[str, str]:
    """How the transfer of each conversation ended, in words, for the ones
    that asked for a transfer (shared.transfer_outcomes). A report is still
    produced when the transcripts cannot be read: the column is then empty."""
    import logging

    from shared.transfer_outcomes import transfer_view

    labels: dict[str, str] = {}
    try:
        collection = _sync_transcripts()
        for start in range(0, len(conversation_ids), _TRANSFER_LOOKUP_CHUNK):
            ids = conversation_ids[start:start + _TRANSFER_LOOKUP_CHUNK]
            query: dict = {
                "$and": [
                    {"$or": [{"session_id": {"$in": ids}}, {"control_plane_id": {"$in": ids}}]},
                    {"$or": [
                        {"transfer": {"$exists": True}}, {"end_reason": "transferred"},
                        {"events.kind": {"$in": ["transfer_requested", "handoff"]}},
                    ]},
                ],
            }
            if tenant_id:
                query["tenant_id"] = tenant_id
            projection = {
                "session_id": 1, "control_plane_id": 1, "transfer": 1, "end_reason": 1,
                "channel": 1, "events.kind": 1,
            }
            wanted = set(ids)
            for doc in collection.find(query, projection, max_time_ms=8000):
                view = transfer_view(doc)
                if view is None:
                    continue
                label = view["label"]
                if view.get("reasonLabel"):
                    label = f"{label} ({view['reasonLabel']})"
                for key in (doc.get("control_plane_id"), doc.get("session_id")):
                    if key in wanted:
                        labels[key] = label
    except Exception:  # noqa: BLE001 — a report must not fail on the document store
        logging.getLogger(__name__).warning("transfer outcomes unavailable for a report", exc_info=True)
    return labels
