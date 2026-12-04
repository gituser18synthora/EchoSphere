"""Use fabricated calls to check the report without access to the demo export."""

from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json

from scripts import precedence_evidence as evidence


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def event(t, kind, **fields):
    return {"kind": kind, "at": stamp(t), **fields}


def fabricated(tmp_path):
    events = []
    turns = []
    readings = [
        ("decision_engine", {"kind": "orchestration_decision", "signal": "question"}),
        ("fallback_classifier", {"kind": "intent_classified", "source": "llm"}),
        ("fallback_classifier", {"kind": "intent_classified", "source": "phrase"}),
        ("deterministic_answer", {"kind": "decision_skipped_deterministic",
                                  "resolver": "yes_no_lexicon", "signal": "affirm"}),
        ("fallback_classifier", {"kind": "intent_classified", "source": "llm", "signal": "hold"}),
    ]
    for t, (stage, reading) in enumerate(readings, 1):
        if t != 2:  # the interim turn was withdrawn
            turns.append(dict(role="user", text=f"word-{t}", ts=t, route="chat"))
        events.append(event(t, **reading))
        overruled = []
        if t == 5:
            events.append(event(t, "hold_label_rejected", source="classifier"))
            overruled = [dict(stage=stage, by="hold_reconciliation", what="signal")]
        events.extend([event(t, "turn_understanding", understood_by=stage, overruled=overruled,
                             route_decided_by="route", stages=[], decision_latency_ms=None,
                             classifier_latency_ms=None),
                       event(t, "route_decision", route="chat", reason="example", signal=None)])
        if t != 3:
            events.append(event(t, "orchestration_turn", transcript_chars=10 if t == 2 else 6))
    # Neither this older same-route turn of the wrong length nor a future
    # matching-length turn may supply text for the withdrawn trace.
    turns.insert(0, dict(role="user", text="older", ts=0, route="chat"))
    turns.insert(0, dict(role="user", text="other", ts=0, route="pickup_greeting"))
    turns.append(dict(role="user", text="0123456789", ts=8, route="chat"))
    path = tmp_path / "example.jsonl"
    path.write_text(json.dumps(dict(session_id="fiction", language="en-IN", bot_id="bot", bot_name="Example",
                                    turns=turns, events=events)) + "\n")
    return evidence.load(path)


def test_join_and_readers(tmp_path):
    calls, cases, unmatched = fabricated(tmp_path)
    assert [c.index for c in cases] == [2, None, 3, 4, 5]
    assert unmatched == {"pickup_greeting": 1, "chat": 2}
    assert cases[2].orchestration is None
    assert list(cases[2].readings) == ["intent_classified"]
    assert list(evidence.bot_rows(calls, cases)) == [["bot", "Example", 1, 5, 1, 2, 1, 1, 0]]
    assert list(evidence.kinds(cases[-1])) == ["fallback_classifier → hold_reconciliation (signal)"]
    assert "model reading: not recorded" in evidence.describe(cases[3])
    output = evidence.render(calls, cases, unmatched)
    assert "Call languages: en-IN 1." in output
    assert "| fallback_classifier | hold_reconciliation | signal | 1 | 0 | 1/0 |" in output


def test_sampling_order_and_call_cap(tmp_path):
    _, cases, _ = fabricated(tmp_path)
    seed = cases[2]
    pool = [replace(seed, call={**seed.call, "session_id": session},
                    trace={**seed.trace, "at": stamp(t)})
            for session in ("aaa", "bbb", "ccc", "ddd") for t in range(1, 7)]
    kind = "classifier / phrase"
    expected = sorted(pool, key=lambda c: sha256(
        f"{c.call['session_id']}|{c.trace['at']}".encode("utf-8")).digest())
    # Independently take the first three hashes per session, then merge those shortlists.
    sessions = {c.call["session_id"] for c in pool}
    eligible_ids = {c.digest for session in sessions
                    for c in [item for item in expected if item.call["session_id"] == session][:3]}
    eligible = [c for c in expected if c.digest in eligible_ids]
    selected = evidence.sample([*reversed(pool), replace(seed, index=None)])[kind]
    assert selected == eligible[:10]
    assert max(Counter(c.call["session_id"] for c in selected).values()) == 3
    assert evidence.sample(pool[:6])[kind] == [c for c in expected if c in pool[:6]]


def test_excerpt_removes_sensitive_spans_before_truncation():
    assert evidence.excerpt("Hi Example, phone number as one, two, three. Item ७.") == (
        "Hi [name], phone number as [phone]. Item #.")
    assert evidence.excerpt("a" * 170) == "a" * 159 + "…"


def test_number_word_sequences_in_each_script():
    for words in (
        "six three one eight five zero two nine four seven",
        "तीन नौ सात दो शून्य पाँच चार एक छह आठ",
        "वन सिक्स एट फोर ज़ीरो सेवन टू फाइव नाइन थ्री",
        "eight-पाँच-वन ४",
    ):
        assert evidence.excerpt(f"Parcel {words}.") == "Parcel [identifier]."
    # The number word inside an unrelated longer word must not be consumed.
    assert evidence.excerpt("redone two three") == "redone two three"


def test_name_mask_follows_a_call_across_turns_and_scripts(tmp_path):
    calls, _, _ = fabricated(tmp_path)
    call = calls[0]
    call["turns"].insert(0, dict(role="bot", text="Hello Vela Mirel, this is Tovin from Orbit.", ts=0))
    call["turns"].insert(1, dict(role="bot", text="क्या मेरी बात नीलिमा जी से हो रही है?", ts=0))
    call["turns"][4]["text"] = "MIREL!"
    call["events"][0]["reason"] = "Vela asked Tovin."
    case = evidence.join(call)[0][0]
    assert case.context()[1] == "MIREL!"
    samples, _ = evidence.sample_tables([case])
    assert "| [name]! |" in samples
    assert set(case.names) == {"vela", "mirel", "tovin", "नीलिमा"}
    assert evidence.excerpt("Okay, vela. Neelima? Tovin!", case.names) == "Okay, [name]. [name]? [name]!"
    assert evidence.excerpt("वेला और नीलिमा", case.names) == "[name] और [name]"
    assert "reason=[name] asked [name]." in evidence.describe(case)
    assert evidence.excerpt("A different call mentions Mirel.", ()) == "A different call mentions Mirel."


def test_engine_actions_and_sample_lookup(tmp_path):
    _, cases, _ = fabricated(tmp_path)
    base = cases[0]
    route = {**base.route, "reason": "pending:wf_dummy", "route": "workflow"}

    def engine(action, t, index):
        return replace(base, trace={**base.trace, "at": stamp(t)}, route=route, index=index,
                       readings={"orchestration_decision": {"next_action": action}})

    combined = [engine("clarify", 11, base.index), engine("clarify", 12, None),
                engine("continue_workflow", 13, base.index), cases[-1]]
    stats = evidence.overrides(combined, ["bot"])
    assert "| clarify | workflow | pending | 2 | 1 | 2/1 |" in stats
    assert "| continue_workflow | workflow | pending | 1 | 0 | 1/0 |" in stats
    assert list(evidence.sample(combined)) == [
        "fallback_classifier → hold_reconciliation (signal)", "engine action / clarify / pending",
    ]
    samples, lookup = evidence.sample_tables(combined)
    assert "### engine action / clarify / pending (1 of 1 joined)" in samples
    assert lookup.splitlines()[2:] == [
        f"| S01-01 | fiction | {cases[-1].trace['at']} |", f"| S02-01 | fiction | {stamp(11)} |",
    ]
