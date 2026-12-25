"""What the API, the transcript document and analytics show of a transfer:
asked for is never shown as answered."""

from datetime import datetime, timedelta, timezone

import pytest

from shared import transfer_outcomes as outcomes
from shared.transfer_outcomes import transfer_view
from voice_runtime import freeswitch as fs

NOW = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)


def test_a_call_that_asked_for_no_transfer_has_none():
    assert transfer_view(None) is None
    assert transfer_view({}) is None
    assert transfer_view({"end_reason": "caller_hangup", "events": [{"kind": "handoff"}]}) is None


@pytest.mark.parametrize("outcome,connected", [
    ("connected", True), ("agent_busy", False), ("agent_rejected", False), ("no_answer", False),
    ("caller_hung_up", False), ("ended_before_answer", False), ("failed", False),
    ("unconfirmed", None), ("pending", None),
])
def test_only_a_bridge_is_connected(outcome, connected):
    view = transfer_view({"transfer": {"state": "x", "outcome": outcome, "updated_at": NOW}}, now=NOW)
    assert view["requested"] is True and view["outcome"] == outcome and view["connected"] is connected
    assert view["label"] == outcomes.LABELS[outcome]
    assert view["inProgress"] is (outcome == "pending")


def test_a_transfer_recorded_without_an_outcome_is_requested_not_connected():
    for doc in (
        {"end_reason": "transferred"},
        {"end_reason": "completed", "events": [{"kind": "transfer_requested"}]},
        {"channel": "vaani", "end_reason": "completed", "events": [{"kind": "handoff"}]},
    ):
        view = transfer_view(doc)
        assert view["outcome"] == "not_recorded" and view["connected"] is None
        assert view["label"] == "Outcome not recorded"


def test_the_reason_nobody_can_tell_is_shown_in_words():
    for reason in ("no_bridge_in_ring_window", "monitor_unavailable", "monitor_disconnected",
                   "monitor_timeout", "monitor_error", "not_taken_up"):
        view = transfer_view({"transfer": {"outcome": "unconfirmed", "outcome_reason": reason}})
        assert view["reason"] == reason and view["reasonLabel"] == outcomes.REASON_LABELS[reason]


def test_a_transfer_left_pending_by_a_stopped_process_is_not_in_progress_for_ever():
    stored = {"outcome": "pending", "updated_at": NOW - timedelta(hours=5)}
    view = transfer_view({"transfer": stored}, now=NOW)
    assert view["outcome"] == "unconfirmed" and view["inProgress"] is False
    fresh = {"outcome": "pending", "updated_at": (NOW - timedelta(minutes=2)).replace(tzinfo=None)}   # naive UTC from Mongo
    assert transfer_view({"transfer": fresh}, now=NOW)["inProgress"] is True


def test_telephony_details_are_passed_on_as_recorded():
    view = transfer_view({"transfer": {
        "outcome": "caller_hung_up", "hangup_cause": "NORMAL_CLEARING", "ended_by": "caller", "updated_at": NOW,
    }})
    assert view["hangupCause"] == "NORMAL_CLEARING" and view["endedBy"] == "caller"
    assert view["updatedAt"] == "2026-12-24T06:00:00Z"


def test_the_runtime_and_the_reports_use_one_vocabulary():
    written = {
        fs.TRANSFER_CONNECTED, fs.TRANSFER_AGENT_BUSY, fs.TRANSFER_AGENT_REJECTED, fs.TRANSFER_NO_ANSWER,
        fs.TRANSFER_CALLER_HUNG_UP, fs.TRANSFER_ENDED_BEFORE_ANSWER, fs.TRANSFER_FAILED,
        fs.TRANSFER_UNCONFIRMED, fs.TRANSFER_PENDING,
    }
    assert written <= set(outcomes.LABELS)
    reasons = {value for name, value in vars(fs).items() if name.startswith("REASON_")}
    assert reasons == set(outcomes.REASON_LABELS)
    summary = fs.transfer_summary(state="requested", outcome=fs.TRANSFER_UNCONFIRMED, reason=fs.REASON_MONITOR_TIMEOUT)
    assert transfer_view({"transfer": summary})["reasonLabel"] == outcomes.REASON_LABELS["monitor_timeout"]


def test_the_transcript_document_says_how_the_transfer_ended():
    from zoneinfo import ZoneInfo

    from backend.reports.conversation_document import build_conversation_document
    from tests.unit.test_conversation_document import _conversation

    view = transfer_view({"transfer": {"outcome": "unconfirmed", "outcome_reason": "monitor_disconnected"}})
    document = build_conversation_document(
        _conversation(), bot_name="Bot", turns=[], summary=None, zone=ZoneInfo("Asia/Kolkata"), transfer=view,
    )
    assert ("Transfer to agent",
            "Outcome not confirmed (The telephony event feed was lost during the transfer)") in document.details
    plain = build_conversation_document(
        _conversation(), bot_name="Bot", turns=[], summary=None, zone=ZoneInfo("Asia/Kolkata"),
    )
    assert "Transfer to agent" not in dict(plain.details)


# ── the conversations export ────────────────────────────────────────────────


class _Found:
    def __init__(self, docs):
        self.docs, self.queries = docs, []

    def find(self, query, projection, **kwargs):
        self.queries.append(query)
        ids = set(query["$and"][0]["$or"][0]["session_id"]["$in"])
        return [doc for doc in self.docs if {doc.get("session_id"), doc.get("control_plane_id")} & ids]


def test_the_export_column_says_how_each_transfer_ended(monkeypatch):
    from backend.core import transcripts

    found = _Found([
        {"session_id": "vs_1", "control_plane_id": "cv_1", "transfer": {"outcome": "connected"}},
        {"session_id": "vs_2", "control_plane_id": "cv_2",
         "transfer": {"outcome": "unconfirmed", "outcome_reason": "monitor_timeout"}},
        {"session_id": "cv_3", "end_reason": "transferred"},            # before outcomes were kept
        {"session_id": "vs_4", "control_plane_id": "cv_4", "end_reason": "caller_hangup",
         "events": [{"kind": "handoff"}], "channel": "browser"},        # no transfer went out
    ])
    monkeypatch.setattr(transcripts, "_sync_transcripts", lambda: found)
    labels = transcripts.transfer_labels("tn_1", ["cv_1", "cv_2", "cv_3", "cv_4", "cv_5"])
    assert labels == {
        "cv_1": "Agent connected",
        "cv_2": "Outcome not confirmed (Nothing was reported before monitoring ended)",
        "cv_3": "Outcome not recorded",
    }
    assert found.queries[0]["tenant_id"] == "tn_1"


def test_the_export_is_still_produced_when_the_transcripts_cannot_be_read(monkeypatch):
    from backend.core import transcripts

    def down():
        raise RuntimeError("document store down")

    monkeypatch.setattr(transcripts, "_sync_transcripts", down)
    assert transcripts.transfer_labels("tn_1", ["cv_1"]) == {}


# ── a hand-over that was taken back before it left ───────────────────────────

def test_a_hand_over_taken_back_is_neither_a_transfer_nor_an_escalation():
    from shared.transfer_outcomes import handoff_stands

    kinds = lambda *names: [{"kind": name} for name in names]  # noqa: E731
    assert handoff_stands(kinds("handoff")) is True
    assert handoff_stands(kinds("handoff", "transfer_held", "transfer_confirmation_asked")) is True
    for taken_back in ("transfer_withdrawn", "transfer_not_sent"):
        assert handoff_stands(kinds("handoff", taken_back)) is False
        # Decided again later in the same call: that one stands.
        assert handoff_stands(kinds("handoff", taken_back, "handoff")) is True
    assert handoff_stands([]) is False and handoff_stands(None) is False
    # A telephony side without transfer outcomes shows a transfer only while the decision stood.
    vaani = {"channel": "vaani", "end_reason": "completed"}
    assert transfer_view({**vaani, "events": kinds("handoff")})["requested"] is True
    assert transfer_view({**vaani, "events": kinds("handoff", "transfer_withdrawn")}) is None
