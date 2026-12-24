"""One call from the first word to the report, replayed without a switch, a
recognizer, a model or a database.

Each part of the 2026-12-23 call review has its own tests (the opening and
the reply guard in test_call_review_regressions, machines in
test_automated_line, the flow in test_call_review_workflow_config, the switch
in test_transfer_outcome, the report words in test_transfer_view). These
tests join the parts end to end, the way a call passes through them:

    greeting → who is on the line → reason for the call → city →
    transfer request → what the switch reports → the stored call →
    the API, the document, the download and the dashboard number.

The flow is the sanitized structure of a lead-qualification bot
(tests/fixtures/workflows/city_confirmation_flow.json) with the proposed
configuration applied by its tool; switch events are scripted.
"""

import asyncio
from datetime import date, datetime

import pytest

from backend.reports.conversation_document import build_conversation_document, resolve_viewer_zone
from backend.routers.analytics import _transfer_kpis
from backend.serializers import serialize_conversation
from shared.models import ConversationSession
from shared.providers.stt.sarvam_keyterms import derive_keyterms
from shared.transfer_outcomes import transfer_view
from tests.unit.test_call_review_workflow_config import (
    CONTEXT_LINE, HANDOVER, call, graph, live, proposed, spoken, tool,  # noqa: F401 — fixtures
)
from tests.unit.test_freeswitch_transfer import _bridge, _hangup, _lua_transfer
from tests.unit.test_transfer_outcome import _Recorder, _run, switch  # noqa: F401 — fixture


def _stored_call(recorder) -> dict:
    """The transcript document as the recorder leaves it for the reports."""
    return {
        "session_id": "s-e2e", "control_plane_id": "cv_e2e", "channel": "voice",
        "end_reason": "transferred", "transfer": recorder.transfer,
        "events": [{"kind": kind} for kind, _ in recorder.events] + [{"kind": "transfer_requested"}],
    }


def _conversation() -> ConversationSession:
    return ConversationSession(
        id="cv_e2e", tenant_id="tn_test", bot_id="bot_test", channel="voice", caller_masked="+91 ••••0000",
        started_at=datetime(2026, 12, 23, 18, 30, 0), duration_sec=95, sentiment="neutral", contained=False,
        escalation_reason="handoff", language="hi-IN", disposition=None, cost_usd=0,
    )


# ── 1-3: the conversation ────────────────────────────────────────────────────

def test_the_whole_conversation_from_greeting_to_transfer_request(graph, proposed):
    # 1. The greeting: short, and it names the caller's enquiry, not a treatment.
    for language, greeting in tool.GREETING.items():
        assert len(greeting.split()) <= 18 and CONTEXT_LINE not in greeting, language

    # 2. The person confirms the enquiry is theirs; only then is the reason
    #    for the call (the dialer's sentence that names the treatment) spoken.
    turns = call(graph, "haan ji", "haan bataiye", "main Navi Mumbai se hoon")
    assert CONTEXT_LINE in turns[0]["reply"]
    assert CONTEXT_LINE not in turns[1]["reply"] and turns[1]["status"] != "handoff"
    # 3. The city the dialer knows is put as a question; the person names
    #    another place: that place is recorded and the call goes to a person
    #    with the ring limit the switch reads.
    assert "[city]" in turns[1]["reply"] and turns[1]["reply"].rstrip().endswith("?")
    last = turns[-1]
    assert last["status"] == "handoff" and HANDOVER in last["reply"]
    assert last["slots"]["patient_city"] == "Navi Mumbai"
    assert last["handoff_data"] == {"ring_timeout_seconds": str(tool.RING_TIMEOUT_SECONDS)}


def test_a_person_who_only_lets_the_bot_talk_never_hears_the_treatment(graph):
    for first in ("boliye", "haan boliye kaun", "kaun bol raha hai", "main unka bhai bol raha hoon", "nahi"):
        turns = call(graph, first)
        assert CONTEXT_LINE not in spoken(turns), first
        assert turns[-1]["status"] != "handoff", first


def test_no_reply_but_a_place_is_taken_for_the_city_and_none_transfers_by_default(graph):
    for said in ("mujhe call back kar dena", "aapki awaaz nahi aa rahi", "hmm", "mujhe treatment chahiye", "kya"):
        turns = call(graph, "haan ji", "haan", said)
        assert turns[-1]["status"] != "handoff", said
        assert not turns[-1]["slots"].get("patient_city"), said


# ── 4: what the recognizer is told to listen for ─────────────────────────────

def test_the_recognizer_gets_the_names_of_this_flow_and_no_everyday_words(proposed):
    terms = derive_keyterms(workflows=[proposed], intents=[], languages=["hi-IN", "en-IN"],
                            scope=tool.STT_SETTINGS["keyterms_auto_scope"])
    assert {"Navi Mumbai", "Delhi", "Jaipur"} <= set(terms)
    everyday = {"haan", "nahi", "chahiye", "call", "abhi", "boliye"}
    assert not everyday & {word.casefold() for term in terms for word in term.split()}


# ── 5: the transfer, from the switch to the report ───────────────────────────

SWITCH_REPLAYS = [
    # (name, switch events, outcome, connected, words in the report)
    ("an agent answered",
     [(0.01, _lua_transfer("initiated")), (6.0, _bridge()), (120.0, _hangup("NORMAL_CLEARING"))],
     "connected", True, "Agent connected"),
    ("the agent's line was busy",
     [(0.01, _lua_transfer("initiated")), (4.0, _hangup("USER_BUSY"))],
     "agent_busy", False, "Agent busy"),
    ("the agent refused the call",
     [(0.01, _lua_transfer("initiated")), (4.0, _hangup("CALL_REJECTED"))],
     "agent_rejected", False, "declined"),
    ("nobody answered",
     [(0.01, _lua_transfer("initiated")), (25.0, _hangup("NO_ANSWER"))],
     "no_answer", False, "did not answer"),
    ("the call ended before anyone answered",
     [(0.01, _lua_transfer("initiated")), (3.0, _hangup("NORMAL_CLEARING"))],
     "ended_before_answer", False, "before"),
    ("the bridge and the hangup arrive twice and out of order",
     [(0.01, _lua_transfer("initiated", seq=1)), (6.0, _hangup("NORMAL_CLEARING", seq=9)),
      (6.1, _bridge(seq=5)), (6.2, _bridge(seq=5)), (6.3, _hangup("NORMAL_CLEARING", seq=9))],
     "connected", True, "Agent connected"),
]


@pytest.mark.parametrize("name, events, outcome, connected, words", SWITCH_REPLAYS, ids=[r[0] for r in SWITCH_REPLAYS])
async def test_what_the_switch_reports_reaches_every_report(switch, name, events, outcome, connected, words):
    recorder = _Recorder()
    switch.events = events
    monitor = await _run(switch, recorder, "s-e2e")

    # runtime → the stored call
    assert monitor.outcome == outcome
    assert recorder.transfer["outcome"] == outcome
    doc = _stored_call(recorder)

    # the stored call → the view every reader shares
    view = transfer_view(doc)
    assert view["requested"] is True and view["outcome"] == outcome
    assert view["connected"] is connected and view["inProgress"] is False
    assert words.casefold() in view["label"].casefold(), view["label"]

    # → the API the page reads
    payload = serialize_conversation(_conversation(), bot_name="Lead bot", transfer=view)
    assert payload["transfer"] == view

    # → the downloaded document
    document = build_conversation_document(
        _conversation(), bot_name="Lead bot", turns=[], summary=None, zone=resolve_viewer_zone(),
        now=datetime(2026, 12, 24, 4, 0, 0), transfer=view)
    details = dict(document.details)
    assert view["label"] in details["Transfer to agent"]
    assert details["Started"] == "24-12-2026 12:00:00 AM"            # India time, the day after the UTC date

    # → the dashboard: a request is not an agent who answered
    day = date(2026, 12, 24)
    kpis = {k["label"]: k["value"] for k in _transfer_kpis(
        {day: {"requested": 1, "known": 1, "connected": int(connected)}}, [day])}
    assert kpis["Transfer requests"] == "1" and kpis["Agent connected"] == str(int(connected))


async def test_a_transfer_the_switch_never_reported_on_is_not_left_pending_and_not_called_connected(switch, monkeypatch):
    monkeypatch.setattr(switch, "events", [(0.01, _lua_transfer("initiated"))])       # then silence
    recorder = _Recorder()
    monitor = await _run(switch, recorder, "s-e2e")
    assert monitor.outcome == "unconfirmed"
    view = transfer_view(_stored_call(recorder))
    # Not known is not "no": the answer is neither true nor false.
    assert view["outcome"] == "unconfirmed" and view["connected"] is None and view["inProgress"] is False
    assert view["reasonLabel"]                                           # it says why nothing is known
    day = date(2026, 12, 24)
    kpis = {k["label"]: k["value"] for k in _transfer_kpis({day: {"requested": 1, "known": 0, "connected": 0}}, [day])}
    assert kpis["Transfer requests"] == "1" and kpis["Agent connected"] == "—"       # unknown, never "0"
