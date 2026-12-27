"""Re-price stored LLM usage that ran on a paid service tier at standard rates.

Until 2026-12-27 every LLM request was costed at the model's standard rates,
whatever tier it ran on. Which tier each request ran on was recorded all along
in the call's transcript document, so those events can be corrected exactly:

- ``<session>:llm-decision``: every ``orchestration_decision`` of the call
  carries the tier OpenAI reported;
- ``<session>:llm``: ``models.llm_service_tiers`` counts the replies per tier.

An event is corrected only when ALL its recorded requests ran on one tier with
a published ratio and its stored cost is what its own price snapshot says. What
was never recorded (warm-ups, prompt tokens written to the cache, requests that
timed out) is not estimated.

What changes, per tenant and India day, each part in one transaction:

1. ``usage_events``: ``cost_usd`` and the snapshot's rates; ``usage_metadata``
   gets the tier and ``repriced`` with the previous cost. The tenant charge
   (selling price) does not follow the tier and stays;
2. ``conversation_sessions.cost_usd``: the sum of the call's events;
3. ``usage_records``: that day's cost columns, the sum of the day's events.

An event that already has a tier is never touched, and totals are set to a sum
instead of being increased: a second run changes nothing. A total that did not
agree with its events beforehand (beyond rounding) is reported and left alone.

    env/bin/python -m backend.scripts.reprice_tiered_usage --dry-run
    env/bin/python -m backend.scripts.reprice_tiered_usage --apply --backup FILE
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import bindparam, text

from shared.billing.request_rates import normalized_tier, scaled, tier_ratio
from shared.reporting_day import reporting_day, reporting_day_bounds

SIX = Decimal("0.000001")
PART = 1000  # events per transaction
CAPABILITIES = ("llm", "tts", "stt", "embedding", "telephony")
# One addition to a four-decimal daily total was off by at most half a unit.
ROUNDING_PER_EVENT = Decimal("0.00005")


def _json(value) -> dict:
    return (json.loads(value) if isinstance(value, str) else value) or {}


def single_tier(kind: str, requests: int, trace: dict | None) -> str | None:
    """The one paid tier every recorded request of the event ran on, or None."""
    counts = (trace or {}).get(kind) or {}
    tiers = {normalized_tier(name) for name in counts}
    if len(tiers) != 1 or None in tiers:
        return None
    # Replies are counted per request; a decision re-read has no trace entry
    # of its own but runs on the same engine with the same request options.
    if kind == "llm" and sum(counts.values()) != requests:
        return None
    return tiers.pop()


def repriced(snapshot: dict, cost: Decimal, ratio: tuple[int, int]) -> tuple[dict, Decimal] | None:
    """(snapshot, cost) at the tier's rates; None when the stored cost is not
    what the stored snapshot says."""
    priced = {name: part for name, part in snapshot.items() if name != "missing"}
    total = sum((Decimal(part["cost"]) for part in priced.values()), Decimal(0))
    if not priced or total.quantize(SIX) != cost or any("basePrice" in part for part in priced.values()):
        return None
    out = dict(snapshot)
    for name, part in priced.items():
        out[name] = {
            **part, "basePrice": part["unitPrice"],
            "unitPrice": str(scaled(Decimal(part["unitPrice"]), ratio)),
            "cost": str(Decimal(part["cost"]) * ratio[0] / ratio[1]),
        }
    return out, (total * ratio[0] / ratio[1]).quantize(SIX)


def _traces() -> dict[str, dict]:
    """session_id -> {"llm-decision": {tier: n}, "llm": {tier: n}}."""
    from pymongo import MongoClient

    from shared.config import get_settings

    settings = get_settings()
    transcripts = MongoClient(settings.mongodb_uri)[settings.mongodb_database]["conversation_transcripts"]
    found: dict[str, dict] = {}
    for doc in transcripts.aggregate([
        {"$project": {"session_id": 1, "replies": "$models.llm_service_tiers", "events": {"$filter": {
            "input": {"$ifNull": ["$events", []]}, "as": "e",
            "cond": {"$eq": ["$$e.kind", "orchestration_decision"]}}}}},
        {"$project": {"session_id": 1, "replies": 1, "tiers": {"$map": {
            "input": "$events", "as": "e", "in": {"$ifNull": ["$$e.service_tier", ""]}}}}},
    ]):
        seen = found.setdefault(doc.get("session_id"), {"llm-decision": Counter(), "llm": Counter()})
        seen["llm-decision"].update(doc.get("tiers") or [])
        seen["llm"].update(doc.get("replies") or {})
    return found


def _plan(conn, before: datetime, traces: dict[str, dict], tenant_id: str | None) -> tuple[list[dict], Counter]:
    """Every correction to make, and why the other events are left alone."""
    corrections, left = [], Counter()
    for row in conn.execute(text(
        "SELECT id, tenant_id, bot_id, session_id, request_id, occurred_at, provider_code, model_code,"
        " requests, cost_usd, pricing_snapshot, usage_metadata FROM usage_events"
        " WHERE capability = 'llm' AND occurred_at < :before AND session_id IS NOT NULL AND cost_usd > 0"
        " AND (:tenant IS NULL OR tenant_id = :tenant)"
    ), {"before": before, "tenant": tenant_id}).mappings():
        kind = str(row["request_id"] or "").removeprefix(f"{row['session_id']}:")
        if kind not in ("llm-decision", "llm"):
            continue
        metadata = _json(row["usage_metadata"])
        if metadata.get("serviceTier"):
            left["already priced by tier"] += 1
            continue
        tier = single_tier(kind, row["requests"], traces.get(row["session_id"]))
        if tier is None:
            left[f"{kind}: ran at standard rates, or not proven otherwise"] += 1
            continue
        ratio = tier_ratio(row["provider_code"], row["model_code"], tier)
        new = repriced(_json(row["pricing_snapshot"]), row["cost_usd"], ratio) if ratio else None
        if new is None:
            left[f"{kind}: no published ratio, or the snapshot does not give the cost"] += 1
            continue
        corrections.append({
            "id": row["id"], "kind": kind, "tenant": row["tenant_id"], "bot": row["bot_id"],
            "session": row["session_id"], "day": reporting_day(row["occurred_at"]),
            "old": row["cost_usd"], "new": new[1], "snapshot": new[0], "tier": tier, "metadata": metadata,
        })
    return corrections, left


_EVENT_SUMS = (
    "SELECT bot_id, capability, COUNT(*) AS n, SUM(cost_usd) AS cost FROM usage_events"
    " WHERE tenant_id = :tenant AND occurred_at >= :start AND occurred_at < :end GROUP BY bot_id, capability"
)


def _day_sums(conn, tenant: str, day) -> dict:
    start, end = reporting_day_bounds(day, day)
    sums: dict = defaultdict(lambda: [0, Decimal(0)])
    for row in conn.execute(text(_EVENT_SUMS), {"tenant": tenant, "start": start, "end": end}).mappings():
        for bot in {None, row["bot_id"]}:
            sums[(bot, row["capability"])][0] += row["n"]
            sums[(bot, row["capability"])][1] += row["cost"]
    return sums


def _correct_day(conn, tenant: str, day, rows: list[dict], now: str, report: Counter,
                 totals_done: set, *, apply: bool) -> None:
    """One tenant's day (or a part of it), inside the caller's transaction."""
    # The writers lock these rows (the tenant's first) before they add a cost,
    # so nothing can be added between reading the events and writing the sums.
    totals = conn.execute(text(
        "SELECT id, bot_id, cost_llm, cost_tts, cost_stt, cost_embedding, cost_telephony FROM usage_records"
        " WHERE tenant_id = :tenant AND date = :day ORDER BY bot_id IS NOT NULL, bot_id"
        + (" FOR UPDATE" if apply else "")
    ), {"tenant": tenant, "day": day}).mappings().all()
    before = _day_sums(conn, tenant, day)
    sessions = sorted({row["session"] for row in rows})
    by_session = text(
        "SELECT session_id, SUM(cost_usd) FROM usage_events WHERE session_id IN :sessions GROUP BY session_id"
    ).bindparams(bindparam("sessions", expanding=True))
    calls = text(
        "SELECT id, session_id, cost_usd FROM conversation_sessions WHERE session_id IN :sessions"
    ).bindparams(bindparam("sessions", expanding=True))
    stored = conn.execute(calls, {"sessions": sessions}).all()
    old_sums = dict(conn.execute(by_session, {"sessions": sessions}).all())

    after, new_sums = {key: [n, cost] for key, (n, cost) in before.items()}, dict(old_sums)
    for row in rows:
        report["events corrected"] += 1
        new_sums[row["session"]] += row["new"] - row["old"]
        for bot in {None, row["bot"]}:
            after[(bot, "llm")][1] += row["new"] - row["old"]
        if not apply:
            continue
        changed = conn.execute(text(
            "UPDATE usage_events SET cost_usd = :new, pricing_snapshot = :snapshot, usage_metadata = :metadata"
            " WHERE id = :id AND cost_usd = :old AND JSON_EXTRACT(usage_metadata, '$.serviceTier') IS NULL"
        ), {
            "id": row["id"], "old": row["old"], "new": row["new"], "snapshot": json.dumps(row["snapshot"]),
            "metadata": json.dumps({**row["metadata"], "serviceTier": row["tier"], "repriced": {
                "at": now, "previousCostUsd": str(row["old"]), "reason": "service tier"}}),
        }).rowcount
        if changed != 1:
            raise RuntimeError(f"usage event {row['id']} changed meanwhile: this part is rolled back")
    if apply:
        written = dict(conn.execute(by_session, {"sessions": sessions}).all())
        if written != new_sums or _day_sums(conn, tenant, day) != after:
            raise RuntimeError(f"{tenant} {day}: the written costs do not add up, this part is rolled back")

    for call_id, session, cost in stored:
        if cost != old_sums[session]:
            report["calls left alone: total did not match their events"] += 1
            continue
        report["calls corrected"] += 1
        if apply and conn.execute(
            text("UPDATE conversation_sessions SET cost_usd = :cost WHERE id = :id AND cost_usd = :old"),
            {"cost": new_sums[session], "id": call_id, "old": cost},
        ).rowcount != 1:
            raise RuntimeError(f"call {call_id} changed meanwhile: this part is rolled back")

    for total in totals:
        for capability in CAPABILITIES:
            key, column = (total["bot_id"], capability), f"cost_{capability}"
            n, events_before = before.get(key, (0, Decimal(0)))
            new = after.get(key, (0, Decimal(0)))[1]
            if abs(total[column] - events_before) > ROUNDING_PER_EVENT * n:
                report["daily totals left alone: did not match their events"] += 1
                continue
            if total[column] == new:
                continue
            totals_done.add((total["id"], column))
            if apply:
                conn.execute(text(f"UPDATE usage_records SET {column} = :cost WHERE id = :id"),
                             {"cost": new, "id": total["id"]})


def run(engine, *, before: datetime, apply: bool, backup: str | None = None,
        tenant_id: str | None = None, traces: dict[str, dict] | None = None) -> dict:
    """Correct the records, or without ``apply`` only read and report."""
    if before > datetime.utcnow() - timedelta(hours=1):
        raise SystemExit("--before must be at least an hour ago: a call may still be settling")
    traces = _traces() if traces is None else traces
    with engine.connect() as conn:
        corrections, left = _plan(conn, before, traces, tenant_id)
        # Days without a correction too: their totals carry the old rounding.
        days: dict = {
            (tenant, day): [] for tenant, day in conn.execute(text(
                "SELECT DISTINCT tenant_id, DATE(occurred_at + INTERVAL 330 MINUTE) FROM usage_events"
                " WHERE occurred_at < :before AND (:tenant IS NULL OR tenant_id = :tenant)"
            ), {"before": before, "tenant": tenant_id})
        }
    if apply and corrections and backup:
        with open(backup, "x", encoding="utf-8") as out:
            for row in corrections:
                out.write(json.dumps({"id": row["id"], "session": row["session"], "old": str(row["old"]),
                                      "new": str(row["new"])}) + "\n")
    for row in corrections:
        days[(row["tenant"], row["day"])].append(row)
    report, totals_done = Counter(), set()
    now = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    for (tenant, day), rows in sorted(days.items(), key=lambda item: (item[0][1], item[0][0])):
        # Small transactions: a live call that ends meanwhile waits a moment at most.
        for first in range(0, max(len(rows), 1), PART):
            done: Counter = Counter()
            with engine.connect() as conn, conn.begin():
                _correct_day(conn, tenant, day, rows[first:first + PART], now, done, totals_done, apply=apply)
            report += done
    report["daily totals corrected"] = len(totals_done)
    return {
        "events": len(corrections), "added_usd": sum((r["new"] - r["old"] for r in corrections), Decimal(0)),
        "by_kind": Counter(r["kind"] for r in corrections), "left": left, "report": report,
        "by_day": {str(day): sum((r["new"] - r["old"] for r in corrections if r["day"] == day), Decimal(0))
                   for day in sorted({r["day"] for r in corrections})},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="compute everything, write nothing")
    mode.add_argument("--apply", action="store_true", help="write the corrections")
    parser.add_argument("--before", required=True, type=datetime.fromisoformat,
                        help="UTC time the corrected pricing went live, e.g. 2026-12-27T16:30:00")
    parser.add_argument("--backup", help="with --apply: new file for the previous costs")
    args = parser.parse_args()
    if args.apply and not args.backup:
        parser.error("--apply needs --backup")
    from shared.db.mysql import get_engine

    result = run(get_engine(), before=args.before, apply=args.apply, backup=args.backup)
    print(f"{'APPLIED' if args.apply else 'DRY RUN - nothing written'}")
    print(f"events to correct: {result['events']} {dict(result['by_kind'])}, added {result['added_usd']} USD")
    for name in ("by_day", "report", "left"):
        print(f"{name}:")
        for key, value in result[name].items():
            print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
