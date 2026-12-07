"""Compare exported call summaries offline. Only the private labeling CSV contains speech."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile

INTERRUPT = "interrupt_decision"
ENDPOINT = "end_of_thought"
GUIDANCE = "guidance_opportunity"
RECOVERY = "recovery_decision"
FIELDS = {
    INTERRUPT: ("outcome", "legacy_reason", "candidate"),
    ENDPOINT: ("relation", "reason", "extra_ms_positive"),
    GUIDANCE: ("decision", "reason", "outcome"),
    RECOVERY: ("trigger", "outcome"),
}
# Only these machine categories and numeric arbiter templates can reach a public report.
CODES = {
    "policy": "legacy shadow enforce",
    "turn_mode": "local_legacy_sarvam local_sarvam_realtime_manual sarvam_realtime_native_vad deepgram_flux segmented",
    "outcome": ("agree_accept agree_continue legacy_accept_no_veto v2_only_accept legacy_accept_vetoed "
                "legacy_accept_overruled late_veto_ignored understood failure excluded agree both_prompt_candidate_prepends "
                "legacy_redelivers_candidate_prompts"),
    "candidate": "accept none expired vetoed overruled",
    "relation": "earlier same later",
    "decision": "deliver suppress",
    "reason": ("unknown_features identifier complete no_condition unknown_cadence unknown_base_pause cue opted_out "
               "not_eligible closing hold pending_final unknown_source budget single_failure cooldown"),
    "trigger": "missing_final_cut reply_still_playing notice_only provisional_released",
    "unknown": ("presented_readback short_word_class closing bot_speaking reply_audio_started identifier_capture_active "
                "ask_kind ask_presented reply_marker open_turn_has_text workflow_side_effects ask_options identifier_hold_delay "
                "episode turn_mode veto_evidence legacy_reason base_pause_ms cadence_ms endpoint_features word_count "
                "legacy_silence_ms candidate_total_ms relation"),
}
CODES = {key: set(values.split()) | {"unknown"} for key, values in CODES.items()}
BARGE_REASON = re.compile(
    r"bot stopped during gated speech|contextual short final \((?:answer|attention)\)|"
    r"transcript \(\d+ words >= \d+\)|sustained VAD speech >= \d+\.\d+s|"
    r"interim transcript \(\d+ words >= \d+, stable over \d+ updates, VAD \d+\.\d+s\)"
)
AGREED_INTERRUPT = {"agree_accept", "agree_continue", "legacy_accept_no_veto"}
CSV_FIELDS = ("id", "call", "split", "kind", "outcome", "time_s", "offset_source",
              "transcript_rows", "held_segments", "label")
DEFAULT_HOLDOUT_AFTER = datetime(2026, 12, 7, 9, 6, tzinfo=UTC)
SPLIT_RULE = ("A known started_at strictly after the UTC cutoff is eligible for the hash split. "
              "Eligible calls with int(sha256(control_plane_id.encode()).hexdigest(), 16) % 2 == 1 "
              "enter holdout. All other calls enter tuning.")


def utc_cutoff(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() != timedelta(0):
        raise argparse.ArgumentTypeError("Supply an ISO UTC timestamp with Z or +00:00")
    return stamp


def split_for(call_id, started_at, holdout_after):
    try:
        start = datetime.fromisoformat(started_at)
    except (TypeError, ValueError):
        return "tuning"
    if start.utcoffset() is None or start <= holdout_after:
        return "tuning"
    return "holdout" if int(hashlib.sha256(call_id.encode()).hexdigest(), 16) % 2 else "tuning"


def category(field, value):
    if field == "legacy_reason":
        return value if isinstance(value, str) and BARGE_REASON.fullmatch(value) else "unknown"
    return value if value in CODES[field] else "unknown"


def origin_of(events):
    return next((datetime.fromisoformat(e["at"]) for e in events if e["kind"] == "call_started"), None)


def event_seconds(event, origin):
    if origin is not None:
        return (datetime.fromisoformat(event["at"]) - origin).total_seconds()
    return None


def match_cuts(cut_times_s, accept_times_ns):
    # Visit cuts in time order. A tie goes to the earlier still-unmatched accept.
    remaining = sorted(t for t in accept_times_ns if t is not None)
    unmatched = [None] * cut_times_s.count(None)
    pairs = []
    for cut in sorted(round(t * 1_000_000_000) for t in cut_times_s if t is not None):
        nearest = min(remaining, key=lambda t: abs(t - cut), default=None)
        if nearest is None or abs(nearest - cut) > 500_000_000:
            unmatched.append(cut / 1e9)
            continue
        remaining.remove(nearest)
        pairs.append({"cut_s": cut / 1e9, "accept_s": nearest / 1e9, "offset_s": (nearest - cut) / 1e9})
    return {
        "matched": pairs, "unmatched_cuts_s": unmatched,
        "unmatched_accepts_s": [t / 1e9 for t in remaining] + [None] * accept_times_ns.count(None),
        "clock_offset_s": median(p["offset_s"] for p in pairs) if pairs else None,
    }


def cross_checks(events, summary, origin):
    cuts = [event_seconds(e, origin) for e in events if e["kind"] == "barge_in" and e.get("during_bot_audio") is True]
    confirmed = Counter(category("legacy_reason", e.get("reason")) for e in events if e["kind"] == "barge_in_confirmed")
    checks = dict(audible_cuts=len(cuts), confirmed_by_reason=confirmed,
                  stt_final_missing=sum(e["kind"] == "stt_final_missing" for e in events),
                  hold_acknowledged=sum(e["kind"] == "hold_acknowledged" for e in events),
                  final_missing=None, guidance_hold=None, cut_matching=None, mismatches=[])
    if summary is None:
        return checks
    records = summary["decisions"]
    accepts = [r.get("legacy_at_ns") for r in records if r["kind"] == INTERRUPT and r["legacy"] == "accept"]
    matching = match_cuts(cuts, accepts)
    checks.update(final_missing=summary["counts"].get("final_missing", 0),
                  guidance_hold=sum(r["kind"] == GUIDANCE and r.get("reason") == "hold" for r in records),
                  cut_matching=matching)
    if matching["unmatched_cuts_s"] or matching["unmatched_accepts_s"]:
        checks["mismatches"].append("audible_cuts")
    if checks["stt_final_missing"] != checks["final_missing"]:
        checks["mismatches"].append("final_missing")
    if checks["hold_acknowledged"] != checks["guidance_hold"]:
        checks["mismatches"].append("hold")
    return checks


def new_totals():
    counts = {f"{kind}.{field}": Counter() for kind, fields in FIELDS.items() for field in fields}
    counts["unknown"] = Counter()
    return counts


def count_record(totals, record):
    kind = record["kind"]
    for field in FIELDS[kind]:
        value = record.get(field)
        if field == "extra_ms_positive":
            extra = record.get("extra_ms")
            value = ("yes" if extra > 0 else "no") if extra is not None else "unknown"
        elif field == "legacy_reason" and value is None and record["legacy"] != "accept":
            value = "none"
        elif field == "reason" and value is None and kind == GUIDANCE and record.get("decision") == "deliver":
            value = "none"
        else:
            value = category(field, value)
        totals[f"{kind}.{field}"][value] += 1
    totals["unknown"].update(category("unknown", name) for name in record.get("unknown", ()))


def review_outcome(record):
    kind = record["kind"]
    if kind == INTERRUPT and record["outcome"] not in AGREED_INTERRUPT:
        return category("outcome", record["outcome"])
    if kind == ENDPOINT and ((record.get("extra_ms") or 0) > 0 or record["relation"] not in ("same", "unknown")):
        return category("relation", record["relation"])
    if kind == GUIDANCE and record["decision"] == "deliver":
        return "deliver"
    if kind == RECOVERY and record["outcome"] != "agree":
        return category("outcome", record["outcome"])
    return None


def context_window(doc, origin, time_s):
    transcript, held = [], []
    if origin is None or time_s is None:
        return transcript, held
    for turn in doc["turns"]:
        # A final may be recorded later than the onset it describes. Keep the row once.
        times = {k: turn[k] - origin.timestamp() for k in ("ts", "audioStartTs") if turn.get(k) is not None}
        if any(abs(t - time_s) <= 5 for t in times.values()):
            transcript.append({"role": turn["role"], "text": turn["text"], **{f"{k}_s": v for k, v in times.items()}})
    for e in doc["events"]:
        if e["kind"] == "stt_segment_held_during_bot_audio":
            at = event_seconds(e, origin)
            if abs(at - time_s) <= 5:
                held.append({"at_s": at, "text": e["text"]})
    return transcript, held


def read_labels(path):
    labels = {}
    if path is not None:
        with path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            if not {"id", "label"} <= set(reader.fieldnames or []):
                raise ValueError("Labels CSV requires id and label columns")
            for row in reader:
                if row["id"] in labels:
                    raise ValueError("Duplicate ID in supplied labels")
                labels[row["id"]] = row["label"].strip()
    return labels


def paired_class(kind, outcome, label):
    if kind == INTERRUPT and label not in {"genuine_interrupt", "backchannel", "background", "echo", "unclear", ""}:
        raise ValueError("Invalid interruption label")
    if kind == ENDPOINT and label not in {"complete", "incomplete", "unclear", ""}:
        raise ValueError("Invalid end-of-thought label")
    if outcome == "late_veto_ignored":
        return "informational"
    if not label or label == "unclear":
        return None
    if outcome == "v2_only_accept":
        return "candidate_stops_in_time" if label == "genuine_interrupt" else "candidate_false_cut"
    if outcome in ("legacy_accept_vetoed", "legacy_accept_overruled"):
        return "candidate_miss" if label == "genuine_interrupt" else "candidate_removes_false_cut"
    return {("earlier", "incomplete"): "candidate_premature", ("earlier", "complete"): "candidate_faster",
            ("later", "complete"): "candidate_slower", ("later", "incomplete"): "candidate_avoids_premature_end"}.get(
                (outcome, label))


def build_report(documents, labels, *, holdout_after=DEFAULT_HOLDOUT_AFTER):
    calls, pending = [], []
    by_mode = defaultdict(new_totals)
    for doc in sorted(documents, key=lambda d: d["control_plane_id"]):
        call_id = doc["control_plane_id"]
        events = doc["events"]
        admission = next((e for e in events if e["kind"] == "turn_policy_admitted"), None)
        summary = next((e for e in events if e["kind"] == "turn_shadow_summary"), None)
        origin = origin_of(events)
        checks = cross_checks(events, summary, origin)
        call = dict(call=call_id, split=split_for(call_id, doc.get("started_at"), holdout_after),
                    admission_present=admission is not None,
                    policy=category("policy", admission.get("policy")) if admission else None,
                    mode=category("turn_mode", admission.get("turn_mode")) if admission else None,
                    summary_present=summary is not None, included=admission is not None and summary is not None,
                    decision_counts={k: summary["counts"].get(k, 0) for k in FIELDS} if summary else None,
                    cross_checks=checks)
        for field in ("errors", "dropped", "terminal_seen", "open_comparisons", "decisions_dropped"):
            call[field] = summary.get(field) if summary else None
        calls.append(call)
        if call["included"]:
            totals = by_mode[call["mode"]]
            for record in summary["decisions"]:
                if record["kind"] in FIELDS:
                    count_record(totals, record)
                    outcome = review_outcome(record)
                    if outcome is not None:
                        pending.append((call, doc, origin, record, outcome))

    offsets = [c["cross_checks"]["cut_matching"]["clock_offset_s"] for c in calls if c["included"]]
    known = [s for s in offsets if s is not None]
    fallback = median(known) if known else None
    review = {s: {"by_class": Counter(), "label_status": Counter(labeled=0, unclear=0, unlabeled=0),
                  "paired": Counter()} for s in ("tuning", "holdout")}
    rows, ids = [], set()
    for call, doc, origin, record, outcome in pending:
        kind, stamp = record["kind"], record["timestamp"]
        row_id = f"{call['call']}:{kind}:{stamp}"
        if row_id in ids:
            raise ValueError("Selected decisions share a labeling ID")
        ids.add(row_id)
        offset = call["cross_checks"]["cut_matching"]["clock_offset_s"]
        source = "call"
        if offset is None:
            offset, source = fallback, "median_of_calls" if fallback is not None else "unknown"
        time_s = stamp / 1e9 - offset if offset is not None else None
        transcript, held = context_window(doc, origin, time_s)
        rows.append(dict(id=row_id, call=call["call"], split=call["split"], kind=kind, outcome=outcome,
                         time_s=time_s, offset_source=source, transcript_rows=json.dumps(transcript, ensure_ascii=False),
                         held_segments=json.dumps(held, ensure_ascii=False), label=""))
        group = review[call["split"]]
        group["by_class"][f"{kind}.{outcome}"] += 1
        label = labels.get(row_id, "")
        group["label_status"][("unclear" if label == "unclear" else "labeled") if label else "unlabeled"] += 1
        paired = paired_class(kind, outcome, label)
        if paired is not None:
            group["paired"][paired] += 1
    if labels.keys() - ids:
        raise ValueError("Supplied labels include an ID outside the selected decisions")
    report = dict(split_rule=SPLIT_RULE, holdout_after=holdout_after.isoformat().replace("+00:00", "Z"),
                  calls=calls, included_calls=sum(c["included"] for c in calls),
                  median_call_offset_s=fallback, by_mode=dict(by_mode), labeling=review)
    return report, rows


def counts_text(counts):
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "—"


def markdown(report):
    calls = report["calls"]
    included = [c["cross_checks"] for c in calls if c["included"]]
    lines = ["# Real-line shadow call report", "",
             f'{report["included_calls"]} of {len(calls)} exported calls have both admission and a summary. '
             "Mode totals count the decisions stored at call time. This report does not recompute their endpoints. "
             "Per-call decision counts come from the sink counters, including decisions omitted from retention.",
             "", "## Call health", "",
             "| Call | Split | Policy / mode | Summary | Included | Errors / dropped | Terminal | Open / omitted | "
             "Interrupt / endpoint / guidance / recovery |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]

    def show(value):
        return "unknown" if value is None else str(value)

    for c in calls:
        counts = c["decision_counts"]
        decisions = " / ".join(str(counts[k]) for k in FIELDS) if counts is not None else "unknown"
        admission = f'{c["policy"]} / {c["mode"]}' if c["admission_present"] else "missing"
        lines.append(f'| {c["call"]} | {c["split"]} | {admission} | {c["summary_present"]} | {c["included"]} | '
                     f'{show(c["errors"])} / {show(c["dropped"])} | {show(c["terminal_seen"])} | '
                     f'{show(c["open_comparisons"])} / {show(c["decisions_dropped"])} | {decisions} |')
    lines.extend(["", "## Decision totals", ""])
    for mode, totals in sorted(report["by_mode"].items()):
        lines.extend([f"### {mode}", "", "| Measure | Counts |", "| --- | --- |"])
        lines.extend(f"| {key} | {counts_text(counts)} |" for key, counts in totals.items())
        lines.append("")
    lines.extend(["## Legacy cross-checks", "",
                  f'Across included calls, {sum(len(x["cut_matching"]["matched"]) for x in included)} of '
                  f'{sum(x["audible_cuts"] for x in included)} audible cuts matched. '
                  f'STT missing-final events / shadow missing finals: {sum(x["stt_final_missing"] for x in included)} / '
                  f'{sum(x["final_missing"] for x in included)}. Hold acknowledgments / guidance hold records: '
                  f'{sum(x["hold_acknowledged"] for x in included)} / {sum(x["guidance_hold"] for x in included)}.',
                  "",
                  "Offsets are shadow accept minus audible cut, in seconds from the call-start event. "
                  "Each cut takes the nearest unused accept within 0.5 s. The JSON includes individual pairs and unmatched times.",
                  "", "| Call | Cuts | Pairs | Unmatched cuts / accepts | Median offset (s) | Confirmations by reason | "
                  "Missing finals (legacy / shadow) | Hold (legacy / shadow) | Mismatch |",
                  "| --- | ---: | ---: | --- | --- | --- | --- | --- | --- |"])
    for c in calls:
        x = c["cross_checks"]
        m = x["cut_matching"]
        unmatched = f'{len(m["unmatched_cuts_s"])} / {len(m["unmatched_accepts_s"])}' if m else "unknown"
        offset = m["clock_offset_s"] if m else None
        lines.append(f'| {c["call"]} | {x["audible_cuts"]} | {len(m["matched"]) if m else "unknown"} | {unmatched} | '
                     f'{round(offset, 6) if offset is not None else "unknown"} | {counts_text(x["confirmed_by_reason"])} | '
                     f'{x["stt_final_missing"]} / {show(x["final_missing"])} | '
                     f'{x["hold_acknowledged"]} / {show(x["guidance_hold"])} | '
                     f'{(", ".join(x["mismatches"]) or "none") if m else "unknown"} |')
    lines.extend(["", "## Labeling and paired counts", "",
                  f'Holdout cutoff `{report["holdout_after"]}`. {report["split_rule"]}',
                  "", "Private context uses transcript onset or record time and held-event time within ±5 s of the "
                  "offset-adjusted decision timestamp. The fallback is the median of included calls’ measured offsets. "
                  "With no offset anywhere, time and context are unavailable. Unclear and unlabeled rows remain separate. "
                  "A late veto is informational regardless of label. Guidance and recovery have no defined paired "
                  "class. No promotion margin is applied.",
                  "", "| Split | Calls (included / exported) | Selected rows | Classes | Label status | Paired classes |",
                  "| --- | --- | ---: | --- | --- | --- |"])
    for split, group in report["labeling"].items():
        subset = [c for c in calls if c["split"] == split]
        lines.append(f'| {split} | {sum(c["included"] for c in subset)} / {len(subset)} | '
                     f'{sum(group["by_class"].values())} | {counts_text(group["by_class"])} | '
                     f'{counts_text(group["label_status"])} | {counts_text(group["paired"])} |')
    return "\n".join(lines) + "\n"


def write_public_report(output_dir, report):
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    (output_dir / "report.md").write_text(markdown(report))


def write_reports(input_dir, output_dir, private_dir, labels_path=None, *, holdout_after=DEFAULT_HOLDOUT_AFTER):
    if private_dir.resolve().is_relative_to(output_dir.resolve()):
        raise ValueError("Use a private label directory outside the public report directory")
    todo = private_dir / "labels_todo.csv"
    if labels_path and labels_path.resolve() == todo.resolve():
        raise ValueError("Preserve the supplied labels by writing the blank worksheet to another private directory")
    if not input_dir.is_dir():
        raise ValueError("Input must be an export directory")
    documents = (json.loads(path.read_text()) for path in sorted(input_dir.glob("*.json")))
    report, rows = build_report(documents, read_labels(labels_path), holdout_after=holdout_after)
    private_dir.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=private_dir, encoding="utf-8", newline="", delete=False) as private:
        writer = csv.DictWriter(private, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    Path(private.name).replace(todo)
    write_public_report(output_dir, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--input", "--output-dir", "--private-dir"):
        parser.add_argument(flag, type=Path, required=True)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--holdout-after", type=utc_cutoff, default=DEFAULT_HOLDOUT_AFTER,
                        help="Only calls started strictly after this ISO UTC time can enter holdout (default: 2026-12-07T09:06:00Z)")
    args = parser.parse_args()
    write_reports(args.input, args.output_dir, args.private_dir, args.labels, holdout_after=args.holdout_after)


if __name__ == "__main__":
    main()
