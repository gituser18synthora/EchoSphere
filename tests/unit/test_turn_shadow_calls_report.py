"""Offline public/private reports built exclusively from synthetic call documents."""

import csv
import json
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from scripts import turn_shadow_calls_report as reports


START = datetime(2030, 1, 1, tzinfo=timezone.utc)
MODE = "local_legacy_sarvam"


def event(kind, seconds=0, **fields):
    return {"kind": kind, "at": (START + timedelta(seconds=seconds)).isoformat(), **fields}


def interrupt(seconds, outcome, legacy_at=None):
    return dict(kind=reports.INTERRUPT, timestamp=round(seconds * 1e9), outcome=outcome,
                legacy="accept" if legacy_at is not None else "none",
                legacy_at_ns=round(legacy_at * 1e9) if legacy_at is not None else None,
                legacy_reason=None, candidate="accept", unknown=["veto_evidence"])


def endpoint(seconds, relation, extra=0):
    return dict(kind=reports.ENDPOINT, timestamp=round(seconds * 1e9), relation=relation, extra_ms=extra, reason="cue")


def call(call_id, decisions=(), events=(), counts=None):
    measured = Counter(r["kind"] for r in decisions)
    measured.update(counts or {})
    return dict(control_plane_id=call_id, started_at=(START - timedelta(seconds=60)).isoformat(), turns=[], events=[
        event("call_started"), event("turn_policy_admitted", policy="shadow", turn_mode=MODE), *events,
        event("turn_shadow_summary", 40, errors=0, dropped=0, decisions_dropped=0, open_comparisons=0,
              terminal_seen=True, decisions=list(decisions), counts=dict(measured)),
    ])


def test_call_health_missing_records_and_one_to_one_nearest_match():
    accepted = [
        interrupt(30, "agree_accept", t) for t in (4.75, 5.125, 6.5, 11.501)
    ]
    reason = "bot stopped during gated speech"
    docs = [
        call("synthetic-a", accepted, [event("barge_in", t, during_bot_audio=True) for t in (5, 5.2, 6, 11)]
             + [event("barge_in", 11.5, during_bot_audio=False), event("barge_in_confirmed", 15, reason=reason),
                event("barge_in_confirmed", 15, reason=reason), event("stt_final_missing"), event("hold_acknowledged")]),
        call("synthetic-b", [interrupt(1, "v2_only_accept")]),
        call("synthetic-c"),
    ]
    docs[1]["events"].pop(1)   # summary without admission
    docs[2]["events"].pop()    # admission without summary
    report, private = reports.build_report(docs, {})
    a, b, c = report["calls"]
    assert report["included_calls"] == 1 and not private
    assert (a["policy"], a["mode"], a["terminal_seen"], a["errors"], a["dropped"],
            a["open_comparisons"], a["decisions_dropped"]) == ("shadow", MODE, True, 0, 0, 0, 0)
    assert a["decision_counts"][reports.INTERRUPT] == 4
    assert b["summary_present"] and not b["admission_present"] and b["mode"] is None and not b["included"]
    assert c["admission_present"] and not c["summary_present"] and c["decision_counts"] is None and not c["included"]
    assert c["cross_checks"]["final_missing"] is None and c["cross_checks"]["cut_matching"] is None
    assert report["by_mode"][MODE]["interrupt_decision.outcome"] == {"agree_accept": 4}
    assert report["by_mode"][MODE]["unknown"] == {"veto_evidence": 4}
    x = a["cross_checks"]
    assert x["audible_cuts"] == 4 and x["confirmed_by_reason"] == {reason: 2}
    matching = x["cut_matching"]
    assert [(p["cut_s"], p["accept_s"]) for p in matching["matched"]] == [(5, 5.125), (5.2, 4.75), (6, 6.5)]
    assert matching["unmatched_cuts_s"] == [11] and matching["unmatched_accepts_s"] == [11.501]
    assert matching["clock_offset_s"] == .125
    assert (x["stt_final_missing"], x["final_missing"], x["hold_acknowledged"], x["guidance_hold"]) == (1, 0, 1, 0)
    assert x["mismatches"] == ["audible_cuts", "final_missing", "hold"]


def test_call_and_equal_weight_call_median_offsets_and_five_second_windows():
    def calibrated(call_id, times, offset):
        return call(call_id, [interrupt(t + 1, "agree_accept", t + offset) for t in times] + [endpoint(10, "earlier")],
                    [event("barge_in", t, during_bot_audio=True) for t in times])

    a = calibrated("synthetic-a", (1, 3, 5), .25)
    b = calibrated("synthetic-b", (2,), -.125)
    c = call("synthetic-c", [endpoint(10, "later")])
    expected = 10 - .0625
    c["turns"] = [{"role": "user", "text": str(i), "ts": START.timestamp() + expected + gap}
                  for i, gap in enumerate((-5, 5, -5.01, 5.01))]
    c["turns"][3]["audioStartTs"] = START.timestamp() + expected
    c["events"].extend(event("stt_segment_held_during_bot_audio", expected + gap, text=str(gap))
                       for gap in (-5, 5, 5.01))
    report, rows = reports.build_report([c, b, a], {})
    assert report["median_call_offset_s"] == .0625
    assert [(r["offset_source"], r["time_s"]) for r in rows] == [("call", 9.75), ("call", 10.125),
                                                                 ("median_of_calls", expected)]
    assert [x["text"] for x in json.loads(rows[-1]["transcript_rows"])] == ["0", "1", "3"]
    assert [x["text"] for x in json.loads(rows[-1]["held_segments"])] == ["-5", "5"]
    _, (row,) = reports.build_report([c], {})
    assert (row["offset_source"], row["time_s"], row["transcript_rows"], row["held_segments"]) == (
        "unknown", None, "[]", "[]")


def test_cut_match_includes_exactly_half_a_second_and_excludes_one_more_nanosecond():
    result = reports.match_cuts([0.6, 2.6], [1_100_000_000, 3_100_000_001])
    assert result["matched"] == [{"cut_s": .6, "accept_s": 1.1, "offset_s": .5}]
    assert result["unmatched_cuts_s"] == [2.6]
    assert result["unmatched_accepts_s"] == [3.100000001]


def test_selects_every_review_class_and_pre_registers_the_split():
    decisions = [interrupt(i, outcome) for i, outcome in enumerate((
        "agree_accept", "agree_continue", "legacy_accept_no_veto", "v2_only_accept", "legacy_accept_vetoed",
        "late_veto_ignored"))]
    decisions += [endpoint(10, "same"), endpoint(11, "unknown"), endpoint(12, "same", 50),
                  endpoint(13, "earlier"), endpoint(14, "later"), endpoint(15, "unknown", 50)]
    for decision, reason in [("suppress", "hold"), ("deliver", None)]:
        decisions.append(dict(kind=reports.GUIDANCE, timestamp=len(decisions), decision=decision,
                              reason=reason, outcome="failure"))
    for outcome in ("agree", "unknown", "both_prompt_candidate_prepends", "legacy_redelivers_candidate_prompts"):
        decisions.append(dict(kind=reports.RECOVERY, timestamp=len(decisions), trigger="missing_final_cut", outcome=outcome))
    docs = [call(k, decisions, [event("hold_acknowledged"), event("stt_final_missing")], counts={"final_missing": 1})
            for k in ("synthetic-a", "synthetic-b")]
    report, rows = reports.build_report(docs, {})
    assert (report, rows) == reports.build_report(reversed(docs), {})
    for call_id, split in [("synthetic-a", "holdout"), ("synthetic-b", "tuning")]:
        selected = [r for r in rows if r["call"] == call_id]
        assert all(r["split"] == split and r["label"] == "" for r in selected)
        assert [(r["kind"], r["outcome"]) for r in selected] == [
            *((reports.INTERRUPT, o) for o in ("v2_only_accept", "legacy_accept_vetoed", "late_veto_ignored")),
            *((reports.ENDPOINT, o) for o in ("same", "earlier", "later", "unknown")),
            (reports.GUIDANCE, "deliver"),
            *((reports.RECOVERY, o) for o in ("unknown", "both_prompt_candidate_prepends",
                                              "legacy_redelivers_candidate_prompts")),
        ]
        assert selected[0]["id"] == f"{call_id}:interrupt_decision:3000000000"
        assert report["labeling"][split]["label_status"]["unlabeled"] == len(selected)
    totals = report["by_mode"][MODE]
    assert totals["end_of_thought.extra_ms_positive"] == {"yes": 4, "no": 8}
    assert totals["guidance_opportunity.reason"] == {"none": 2, "hold": 2}
    assert totals["recovery_decision.trigger"] == {"missing_final_cut": 8}
    assert all(c["cross_checks"]["mismatches"] == [] for c in report["calls"])


@pytest.mark.parametrize(("kind", "outcome", "label", "expected"), [
    (reports.INTERRUPT, "v2_only_accept", "genuine_interrupt", "candidate_stops_in_time"),
    *((reports.INTERRUPT, "v2_only_accept", label, "candidate_false_cut") for label in ("backchannel", "echo", "background")),
    (reports.INTERRUPT, "legacy_accept_vetoed", "genuine_interrupt", "candidate_miss"),
    *((reports.INTERRUPT, "legacy_accept_vetoed", label, "candidate_removes_false_cut")
      for label in ("backchannel", "echo", "background")),
    (reports.INTERRUPT, "late_veto_ignored", "genuine_interrupt", "informational"),
    (reports.ENDPOINT, "earlier", "incomplete", "candidate_premature"),
    (reports.ENDPOINT, "earlier", "complete", "candidate_faster"),
    (reports.ENDPOINT, "later", "complete", "candidate_slower"),
    (reports.ENDPOINT, "later", "incomplete", "candidate_avoids_premature_end"),
])
def test_paired_outcomes_by_split(kind, outcome, label, expected):
    decision = interrupt(1, outcome) if kind == reports.INTERRUPT else endpoint(1, outcome)
    docs = [call(key, [decision]) for key in ("synthetic-a", "synthetic-b", "synthetic-c")]
    labels = {f"synthetic-a:{kind}:1000000000": label, f"synthetic-c:{kind}:1000000000": "unclear"}
    report, _ = reports.build_report(docs, labels)
    groups = report["labeling"]
    assert groups["holdout"]["paired"] == {expected: 1}
    assert groups["holdout"]["label_status"] == {"labeled": 1, "unlabeled": 0, "unclear": 0}
    assert groups["tuning"]["label_status"] == {"labeled": 0, "unlabeled": 1, "unclear": 1}
    assert groups["tuning"]["paired"] == ({"informational": 2} if outcome == "late_veto_ignored" else {})


def test_public_files_exclude_private_text_and_csv_labels_round_trip(tmp_path):
    marker = "synthetic_private_7419"
    doc = call("synthetic-a", [interrupt(4, "agree_accept", 3), interrupt(4.5, "v2_only_accept")],
               [event("barge_in", 3, during_bot_audio=True), event("barge_in_confirmed", 3, reason=marker),
                event("stt_segment_held_during_bot_audio", 4, text=marker)])
    doc["turns"].append({"role": "user", "ts": START.timestamp() + 4, "text": marker})
    source, public, private = (tmp_path / name for name in ("input", "public", "private"))
    source.mkdir()
    (source / "a.json").write_text(json.dumps(doc))
    labels = tmp_path / "labels.csv"
    labels.write_text("id,label\nsynthetic-a:interrupt_decision:4500000000,backchannel\n")
    reports.write_reports(source, public, private, labels)
    assert {p.name for p in public.iterdir()} == {"report.md", "report.json"}
    for path in public.iterdir():
        assert marker not in path.read_text()
    report = json.loads((public / "report.json").read_text())
    assert report["labeling"]["holdout"]["paired"] == {"candidate_false_cut": 1}
    with (private / "labels_todo.csv").open(newline="") as f:
        row, = csv.DictReader(f)
    assert row["label"] == "" and marker in row["transcript_rows"] and marker in row["held_segments"]
