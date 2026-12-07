"""Overruled outcomes and the prospective holdout boundary on synthetic exports."""

import csv
import json
import sys

import pytest

from scripts import turn_shadow_calls_report as reports
from tests.unit.test_turn_shadow_calls_report import MODE, call, interrupt


@pytest.mark.parametrize(("label", "paired"), [
    ("genuine_interrupt", "candidate_miss"), ("backchannel", "candidate_removes_false_cut"),
    ("background", "candidate_removes_false_cut"), ("echo", "candidate_removes_false_cut"),
    ("unclear", None), ("", None),
])
def test_overruled_decision_reaches_totals_labeling_and_pairs(label, paired):
    record = interrupt(1, "legacy_accept_overruled", 1)
    record.update(candidate="overruled", legacy_reason="contextual short final (attention)")
    doc = call("synthetic-a", [record])
    row_id = "synthetic-a:interrupt_decision:1000000000"
    report, (row,) = reports.build_report([doc], {row_id: label})
    totals = report["by_mode"][MODE]
    assert totals["interrupt_decision.outcome"] == {"legacy_accept_overruled": 1}
    assert totals["interrupt_decision.candidate"] == {"overruled": 1}
    assert (row["id"], row["outcome"]) == (row_id, "legacy_accept_overruled")
    group = report["labeling"]["holdout"]
    assert group["by_class"] == {"interrupt_decision.legacy_accept_overruled": 1}
    assert group["paired"] == ({paired: 1} if paired else {})


@pytest.mark.parametrize(("started", "expected"), [
    ("2026-12-07T09:05:59.999999Z", "tuning"), ("2026-12-07T09:06:00Z", "tuning"),
    ("2026-12-07T14:36:00.000001+05:30", "holdout"), (None, "tuning"), ("missing", "tuning"),
])
def test_start_time_cutoff_before_hash_split(started, expected):
    # The event origin in both documents is 2030. Only exported started_at gates the split.
    a, b = call("synthetic-a"), call("synthetic-b")
    a["started_at"] = b["started_at"] = started
    report, _ = reports.build_report([a, b], {})
    assert [c["split"] for c in report["calls"]] == [expected, "tuning"]
    assert report["holdout_after"] == "2026-12-07T09:06:00Z"
    assert report["holdout_after"] in reports.markdown(report)


def test_holdout_after_cli_controls_both_reports_and_selected_rows(tmp_path, monkeypatch):
    source, public, private = (tmp_path / name for name in ("export", "public", "private"))
    source.mkdir()
    (source / "one.json").write_text(json.dumps(call("synthetic-a", [interrupt(1, "v2_only_accept")])))
    cutoff = "2031-01-02T03:04:05Z"
    monkeypatch.setattr(sys, "argv", ["report", "--input", str(source), "--output-dir", str(public),
                                      "--private-dir", str(private), "--holdout-after", cutoff])
    reports.main()
    report = json.loads((public / "report.json").read_text())
    assert report["holdout_after"] == cutoff and cutoff in (public / "report.md").read_text()
    assert report["calls"][0]["split"] == "tuning"
    with (private / "labels_todo.csv").open() as f:
        row, = csv.DictReader(f)
    assert row["split"] == "tuning"
