"""Edge-label classification is done once per distinct token per process.

2026-11 (Haier bot_450a4f7b4832, demo): the first call a process handled
after a restart or a workflow save spent 2.5-3.4 s inside
``build_definition_graph`` ON the event loop — ``_edge_meta`` classified each
of ~51,750 edge-label tokens (only ~2,870 distinct) with the full regex
table. Every call in that process froze for that long: the acknowledgement
cue stopped mid-word, the room sound went silent, and the recording grew by
the same amount (workflow_timing 2464-3424 ms on turn 1 of cv_479df7320d2d,
cv_b4cb8a4eeb66, cv_ba5c1be3c53b, cv_f33c84418bfc, cv_948773909cf9,
cv_4f364a6c43bd).

2026-12-03 (production load test): the memo lived for one graph build only,
and every workflow turn that paused at an intent hub classified that hub's
edge tokens again for the ``awaitingEdges`` it reports — 160-600 ms on the
event loop per turn on a hub with many option tokens, during which every
other call of the process lost its audio. The memo is now process-wide and
tied to the classifier table, so a signal pack registered later still takes
effect.
"""

import time

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration import signals
from shared.orchestration import workflow_engine as wfe
from shared.orchestration.router import classify_user_signal

ANSWERS = [
    "haan", "ha", "yes", "ji haan", "theek hai", "nahi", "no", "nahin", "abhi nahi",
    "baad mein", "later", "call back", "paisa de diya", "already paid", "galat number",
    "wrong number", "agent se baat", "kya", "kaun", "complaint", "service chahiye",
    "technician aaya", "visit hua", "installation ho gaya", "kal", "parso",
]


def _edges(count: int, per_label: int) -> list[dict]:
    edges = []
    for i in range(count):
        tokens = [ANSWERS[(i * 7 + j * 3) % len(ANSWERS)] for j in range(per_label)]
        label = " / ".join(tokens) if i % 5 else "else"
        edges.append({"from": f"n{i % 40}", "to": f"n{(i + 1) % 40}", "label": label})
    return edges


def _reference(edges):
    """The classification as it was: every token occurrence on its own."""
    meta = []
    for edge in edges:
        tokens = [t for t in wfe._edge_tokens(edge.get("label", "")) if t not in wfe._ELSE_LABELS]
        signals = {s for s in (classify_user_signal(t) for t in tokens) if s}
        meta.append((edge, tokens, signals))
    return meta


@pytest.fixture(autouse=True)
def _fresh_memo(monkeypatch):
    """Each test starts with an empty process memo (and leaves none behind)."""
    monkeypatch.setattr(wfe, "_TOKEN_SIGNALS", {})
    monkeypatch.setattr(wfe, "_TOKEN_SIGNALS_TABLE", None)


def _counting(monkeypatch) -> list[str]:
    calls: list[str] = []

    def counting(token, **kwargs):
        calls.append(token)
        return classify_user_signal(token, **kwargs)

    monkeypatch.setattr(wfe, "classify_user_signal", counting)
    return calls


def test_memoised_classification_is_identical_token_for_token():
    edges = _edges(400, 30)
    assert wfe._edge_meta(edges) == _reference(edges)
    assert wfe._edge_meta(edges) == _reference(edges)   # from the process memo
    assert wfe._edge_meta(edges, {}) == _reference(edges)
    # … and edge by edge with a shared memo, as a graph build calls it.
    memo: dict = {}
    assert [m for e in edges for m in wfe._edge_meta([e], memo)] == _reference(edges)


def test_each_distinct_token_is_classified_once_per_graph_build(monkeypatch):
    calls = _counting(monkeypatch)
    nodes = [{"id": "n0", "kind": "start"}] + [
        {"id": f"n{i}", "kind": "intent", "text": "?"} for i in range(1, 40)
    ]
    edges = _edges(400, 30)
    occurrences = sum(
        1 for e in edges for t in wfe._edge_tokens(e["label"]) if t not in wfe._ELSE_LABELS
    )
    wfe.build_definition_graph({"nodes": nodes, "edges": edges}, MemorySaver())
    distinct = {t for e in edges for t in wfe._edge_tokens(e["label"]) if t not in wfe._ELSE_LABELS}
    assert occurrences > 9000 and len(distinct) == len(ANSWERS)
    assert sorted(calls) == sorted(distinct)          # once each, not 9,000+ times


def test_a_large_workflow_builds_without_stalling_the_event_loop():
    """Haier-sized: ~1,000 edges × ~50 tokens. Was ~2 s; the budget here is
    generous for a loaded CI box and still an order of magnitude below it."""
    edges = _edges(1050, 50)
    started = time.perf_counter()
    meta = wfe._edge_meta(edges, {})
    elapsed = time.perf_counter() - started
    assert len(meta) == 1050
    assert elapsed < 0.6, f"_edge_meta took {elapsed * 1000:.0f} ms"


def test_a_turn_at_a_hub_classifies_nothing_the_graph_build_already_did(monkeypatch):
    """``awaitingEdges`` is reported on every turn that pauses at an intent
    hub; with 30 option tokens on each of its edges it must not run the
    classifier again."""
    nodes = [{"id": "n0", "kind": "start"}] + [
        {"id": f"n{i}", "kind": "intent", "text": "?"} for i in range(1, 40)
    ]
    definition = {"nodes": nodes, "edges": _edges(400, 30)}
    wfe.build_definition_graph(definition, MemorySaver())
    calls = _counting(monkeypatch)
    hub = nodes[3]
    reported = wfe._awaiting_edges(definition, hub)
    signals_reported = wfe._awaiting_edge_signals(definition, hub)
    assert reported and calls == []
    # … and what it reports is what a fresh classification gives.
    own = [e for e in definition["edges"] if e["from"] == hub["id"]]
    assert reported == [
        {"tokens": tokens, "signals": sorted(found)}
        for _edge, tokens, found in _reference(own) if tokens
    ]
    assert signals_reported == sorted({s for _e, _t, found in _reference(own) for s in found})


def test_a_second_workflow_version_reuses_the_tokens_of_the_first(monkeypatch):
    nodes = [{"id": "n0", "kind": "start"}] + [
        {"id": f"n{i}", "kind": "intent", "text": "?"} for i in range(1, 40)
    ]
    wfe.build_definition_graph({"nodes": nodes, "edges": _edges(400, 30)}, MemorySaver())
    calls = _counting(monkeypatch)
    wfe.build_definition_graph({"nodes": nodes, "edges": _edges(380, 28)}, MemorySaver())
    assert calls == []


def test_a_signal_pack_registered_later_is_honoured():
    """The memo belongs to one classifier table: registering a pack replaces
    the table, and tokens are classified again with the new one."""
    edge = [{"from": "a", "to": "b", "label": "zzqaffirmword / kal"}]
    assert wfe._edge_meta(edge)[0][2] == set()
    assert "zzqaffirmword" in wfe._token_signals()
    name = "test-pack-registered-later"
    signals.register(signals.SignalPack(name=name, extends={"affirm": "zzqaffirmword"}))
    try:
        assert wfe._edge_meta(edge)[0][2] == {"affirm"}
        assert wfe._edge_meta(edge) == _reference(edge)
    finally:
        signals._REGISTRY.pop(name, None)
        signals._ORDER.remove(name)
        signals._cache.clear()
    assert wfe._edge_meta(edge)[0][2] == set()


def test_an_explicit_memo_is_still_private_to_its_caller():
    own: dict = {}
    wfe._edge_meta(_edges(10, 5), own)
    assert own and not wfe._token_signals()
    assert wfe._edge_meta.__defaults__ == (None,)


def test_the_process_memo_is_bounded(monkeypatch):
    monkeypatch.setattr(wfe, "_TOKEN_SIGNALS_MAX", 5)
    wfe._edge_meta(_edges(40, 30))
    assert len(wfe._token_signals()) <= len(ANSWERS)
    wfe._edge_meta([{"label": " / ".join(f"word{i}" for i in range(20))}])
    assert len(wfe._token_signals()) == 0          # dropped once over the bound
    assert wfe._edge_meta(_edges(40, 30)) == _reference(_edges(40, 30))
