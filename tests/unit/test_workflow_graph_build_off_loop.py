"""A workflow graph is built in a worker thread, once, and ahead of its first turn.

2026-12-03 (production load test, eight gateway processes behind a
balancer): the first workflow turn a process handled for a workflow version
built the graph ON the event loop — 0.6-0.9 s for a 755-node flow, logged
exactly once per process next to "workflow checkpoints: PostgreSQL". Every
call that process carried lost its audio for that long. The build of a
large flow now runs in a thread, callers that arrive meanwhile share it, and
the delivery layer's first-second ``flow_declarations`` lookup starts it
before the caller has answered the greeting. A small flow is built where it
always was: it takes a few milliseconds, and its first turn stays one
uninterrupted run of the event loop.

2026-12-04 (demo, four processes behind the balancer): on a call whose
greeting never ran, nothing had started that build, and the first workflow
turn compiled 35 of the flow's entity patterns on the event loop — 2.2 s
without audio. The worker-thread job now compiles the patterns too, the
graph is handed out only when they are ready, and the call starts the job
the moment it connects (``prewarm_flow``).
"""
import asyncio
import threading

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration import entity_extractor
from shared.orchestration import workflow_engine as wfe

DEFINITION = {
    "id": "wf_offloop", "version": 7, "name": "offloop",
    "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "hub", "kind": "intent", "text": "Did the technician visit?"},
        {"id": "ask", "kind": "ask", "config": {
            "variable": "recipient", "question": "Who took it?",
            "entity": {"dataType": "text", "synonymPatterns": {
                "mother": [r"\bm(?:aa|ummy)\b.{0,20}\bdiya\b"], "self": r"\bkhud\b"}},
        }},
        {"id": "end", "kind": "end"},
    ],
    "edges": [
        {"from": "start", "to": "hub"},
        {"from": "hub", "to": "ask", "label": "haan / yes"},
        {"from": "hub", "to": "end", "label": "nahi / no"},
        {"from": "ask", "to": "end"},
    ],
}


@pytest.fixture
def large(monkeypatch):
    """Treat the small fixture as a large flow: prepared in a worker thread."""
    monkeypatch.setattr(wfe, "_THREAD_BUILD_MIN_ELEMENTS", 0)


def _engine() -> wfe.WorkflowEngine:
    engine = wfe.WorkflowEngine()
    engine._checkpointer = MemorySaver()
    return engine


def _gated_build(monkeypatch, *, fail: int = 0, open_gate: bool = False):
    """Replace the build with one that waits for ``gate`` before it builds,
    and records the thread it ran on; the first ``fail`` builds raise.

    Nothing here depends on timing: a build that ran on the event loop would
    wait for a gate only the event loop can open, and fail after 20 s."""
    real = wfe.build_definition_graph
    runs: list[int] = []
    gate = threading.Event()
    if open_gate:
        gate.set()

    def build(definition, checkpointer):
        runs.append(threading.get_ident())
        assert gate.wait(20), "the build was never released: it ran on the event loop"
        if len(runs) <= fail:
            raise RuntimeError("build failed")
        return real(definition, checkpointer)

    monkeypatch.setattr(wfe, "build_definition_graph", build)
    return runs, gate


def _slow_build(monkeypatch, seconds: float = 0.0, fail: int = 0):
    """A build that is already released (for the cases that only count builds)."""
    runs, _gate = _gated_build(monkeypatch, fail=fail, open_gate=True)
    return runs


async def _until(condition, what: str) -> None:
    """Let the loop run until ``condition()`` holds (bounded, not timed)."""
    for _ in range(4000):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError(f"never happened: {what}")


async def _settle(engine: wfe.WorkflowEngine) -> None:
    await _until(lambda: not engine._background and not engine._graph_builds, "background work finished")


async def test_the_build_runs_in_a_thread_and_the_loop_keeps_running(monkeypatch, large):
    runs, gate = _gated_build(monkeypatch)
    engine = _engine()
    waiter = asyncio.ensure_future(engine._get_definition_graph(DEFINITION))
    await _until(lambda: runs, "the build started")
    ticks = 0
    for _ in range(50):                               # the loop is free while it builds
        await asyncio.sleep(0)
        ticks += 1
    assert ticks == 50 and not waiter.done()
    assert runs[0] != threading.get_ident()
    gate.set()
    graph = await waiter
    assert await engine._get_definition_graph(DEFINITION) is graph
    assert len(runs) == 1
    await _settle(engine)


async def test_turns_that_arrive_during_a_build_share_it(monkeypatch, large):
    runs, gate = _gated_build(monkeypatch)
    engine = _engine()
    turns = [asyncio.ensure_future(engine._get_definition_graph(DEFINITION)) for _ in range(5)]
    await _until(lambda: runs, "the build started")
    for _ in range(20):
        await asyncio.sleep(0)                        # all five are waiting on it now
    gate.set()
    graphs = await asyncio.gather(*turns)
    assert len(runs) == 1 and all(g is graphs[0] for g in graphs)
    await _settle(engine)


async def test_a_new_version_is_a_new_build(monkeypatch, large):
    runs = _slow_build(monkeypatch)
    engine = _engine()
    first = await engine._get_definition_graph(DEFINITION)
    second = await engine._get_definition_graph({**DEFINITION, "version": 8})
    assert first is not second and len(runs) == 2
    await _settle(engine)


async def test_a_cancelled_turn_leaves_the_build_for_the_next_one(monkeypatch, large):
    """A barge-in or a turn timeout cancels the waiting turn, not the build."""
    runs, gate = _gated_build(monkeypatch)
    engine = _engine()
    turn = asyncio.ensure_future(engine._get_definition_graph(DEFINITION))
    await _until(lambda: runs, "the build started")
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn
    assert "def:wf_offloop:v7" in engine._graph_builds     # still building
    next_turn = asyncio.ensure_future(engine._get_definition_graph(DEFINITION))
    await asyncio.sleep(0)
    gate.set()
    assert await next_turn is not None and len(runs) == 1
    await _settle(engine)


async def test_a_failed_build_reaches_its_waiters_and_is_tried_again(monkeypatch, large):
    runs = _slow_build(monkeypatch, fail=1)
    engine = _engine()
    with pytest.raises(RuntimeError):
        await engine._get_definition_graph(DEFINITION)
    await _settle(engine)
    assert not engine._graph_builds and not engine._graphs
    assert await engine._get_definition_graph(DEFINITION) is not None
    assert len(runs) == 2
    await _settle(engine)


async def test_prewarm_returns_at_once_and_the_first_turn_finds_the_graph(monkeypatch, large):
    runs, gate = _gated_build(monkeypatch)
    engine = _engine()
    engine.prewarm_definition(DEFINITION)             # returns with the build not even started
    assert runs == [] and len(engine._background) == 1
    await _until(lambda: runs, "the build started")
    engine.prewarm_definition(DEFINITION)             # already building: nothing new
    assert len(engine._background) == 1
    gate.set()
    await _settle(engine)
    assert len(runs) == 1
    assert await engine._get_definition_graph(DEFINITION) is not None and len(runs) == 1


def test_prewarm_without_a_running_loop_does_nothing(large):
    engine = _engine()
    engine.prewarm_definition(DEFINITION)             # no loop: no task, no warning
    assert not engine._graph_builds and not engine._background


def test_a_build_left_by_a_closed_loop_is_not_waited_for(monkeypatch, large):
    """The engine is one object per process; a build whose loop is gone (a
    test loop, a restarted server loop) must not hang the next caller."""
    runs = _slow_build(monkeypatch)
    engine = _engine()
    gone = asyncio.new_event_loop()
    stale = gone.create_future()                      # never resolved
    gone.close()
    engine._graph_builds["def:wf_offloop:v7"] = stale

    async def next_caller():
        graph = await asyncio.wait_for(engine._get_definition_graph(DEFINITION), 20)
        await _settle(engine)
        return graph

    assert asyncio.run(next_caller()) is not None
    assert len(runs) == 1 and "def:wf_offloop:v7" in engine._graphs
    assert engine._graph_builds.get("def:wf_offloop:v7") is not stale


async def test_prewarm_ignores_what_is_not_a_saved_definition(large):
    engine = _engine()
    for bad in (None, {}, {"id": "x"}, "name"):
        engine.prewarm_definition(bad)
    assert not engine._graph_builds and not engine._background


async def test_a_failed_prewarm_never_raises_and_the_turn_builds_again(monkeypatch, large):
    runs = _slow_build(monkeypatch, fail=1)
    engine = _engine()
    engine.prewarm_definition(DEFINITION)
    await _settle(engine)
    assert not engine._graphs
    assert await engine._get_definition_graph(DEFINITION) is not None and len(runs) == 2
    await _settle(engine)


async def test_the_call_start_lookup_starts_the_build(monkeypatch, large):
    """``flow_declarations`` is what the voice brain asks in the call's first
    second; its answer is unchanged and the graph is ready for turn one."""
    runs = _slow_build(monkeypatch)
    monkeypatch.setattr(wfe, "load_workflow_definition", lambda *a, **k: DEFINITION)
    engine = _engine()
    declared = await engine.flow_declarations(
        tenant_id="tn", bot_id="bot", workflow_name="offloop")
    assert set(declared) >= {"doNotCallNode", "answerContract"}
    await _settle(engine)
    assert len(runs) == 1 and "def:wf_offloop:v7" in engine._graphs


async def test_an_unknown_flow_starts_nothing(monkeypatch, large):
    monkeypatch.setattr(wfe, "load_workflow_definition", lambda *a, **k: None)
    engine = _engine()
    assert await engine.flow_declarations(tenant_id="tn", bot_id="bot", workflow_name="x") == {}
    assert not engine._graph_builds and not engine._background


async def test_the_graph_is_handed_out_only_with_its_patterns_compiled(monkeypatch, large):
    """The turn waits for the compile with the loop free, and then compiles
    nothing itself."""
    seen: list[tuple[int, int]] = []
    started, gate = threading.Event(), threading.Event()
    real = entity_extractor.compile_patterns

    def gated(patterns):
        started.set()
        assert gate.wait(20), "the compile was never released: it ran on the event loop"
        count = real(patterns)
        seen.append((threading.get_ident(), count))
        return count

    monkeypatch.setattr(entity_extractor, "compile_patterns", gated)
    entity_extractor._compiled.cache_clear()
    engine = _engine()
    turn = asyncio.ensure_future(engine._get_definition_graph(DEFINITION))
    await _until(started.is_set, "the compile started")
    for _ in range(50):                               # the loop is free while it compiles
        await asyncio.sleep(0)
    assert not turn.done() and "def:wf_offloop:v7" not in engine._graphs
    gate.set()
    assert await turn is not None
    assert seen == [(seen[0][0], 2)] and seen[0][0] != threading.get_ident()
    before = entity_extractor._compiled.cache_info()
    assert entity_extractor.extract_entity(
        "mummy ko de diya", {"name": "recipient", **DEFINITION["nodes"][2]["config"]["entity"]}
    )["value"] == "mother"
    after = entity_extractor._compiled.cache_info()
    assert after.misses == before.misses          # the turn compiled nothing
    # once per version, also when the graph is asked for again
    await engine._get_definition_graph(DEFINITION)
    await _settle(engine)
    assert len(seen) == 1


async def test_a_failed_pattern_compile_still_hands_out_the_graph(monkeypatch, large):
    """A turn then compiles what it needs itself, as it always did."""
    def broken(patterns):
        raise RuntimeError("compile failed")

    monkeypatch.setattr(entity_extractor, "compile_patterns", broken)
    engine = _engine()
    graph = await engine._get_definition_graph(DEFINITION)
    assert graph is not None and engine._graphs["def:wf_offloop:v7"] is graph
    await _settle(engine)


async def test_a_connecting_call_starts_the_build_without_waiting(monkeypatch, large):
    """``prewarm_flow`` is what a call asks the moment it connects: it
    returns at once, and the work runs while the providers connect."""
    runs, gate = _gated_build(monkeypatch)
    lookups: list[tuple] = []

    def load(*args, **kwargs):
        lookups.append(args)
        return DEFINITION

    monkeypatch.setattr(wfe, "load_workflow_definition", load)
    engine = _engine()
    engine.prewarm_flow(tenant_id="tn", bot_id="bot", workflow_name="offloop")
    assert runs == [] and lookups == [] and len(engine._background) == 1
    await _until(lambda: runs, "the build started")
    assert lookups == [("tn", "bot", "offloop")]
    first_turn = asyncio.ensure_future(engine._get_definition_graph(DEFINITION))
    await asyncio.sleep(0)
    gate.set()
    assert await first_turn is not None and len(runs) == 1   # the turn shared that build
    await _settle(engine)


async def test_a_connecting_call_with_pinned_versions_looks_those_up(monkeypatch, large):
    lookups: list[tuple] = []

    def load(*args, **kwargs):
        lookups.append(args)
        return DEFINITION

    monkeypatch.setattr(wfe, "load_workflow_definition", load)
    engine = _engine()
    engine.prewarm_flow(tenant_id="tn", bot_id="bot", workflow_name="offloop",
                        pinned_versions={"offloop": 7})
    await _settle(engine)
    assert lookups == [("tn", "bot", "offloop", {"offloop": 7})]
    assert "def:wf_offloop:v7" in engine._graphs


async def test_prewarming_an_unknown_or_unreadable_flow_is_silent(monkeypatch, large):
    def load(*args, **kwargs):
        raise RuntimeError("control-plane database is down")

    monkeypatch.setattr(wfe, "load_workflow_definition", load)
    engine = _engine()
    engine.prewarm_flow(tenant_id="tn", bot_id="bot", workflow_name="offloop")
    await _settle(engine)
    assert not engine._graphs and not engine._graph_builds


def test_prewarm_flow_without_a_running_loop_does_nothing(large):
    engine = _engine()
    engine.prewarm_flow(tenant_id="tn", bot_id="bot", workflow_name="offloop")
    assert not engine._background and not engine._graph_builds


async def test_a_real_turn_still_runs_on_the_thread_built_graph(large):
    """End to end on the real build: the flow starts and pauses at its hub."""
    engine = _engine()
    graph = await engine._get_definition_graph(DEFINITION)
    thread = {"configurable": {"thread_id": "s1:offloop"}}
    state = await graph.ainvoke({"user_text": "", "language": "en"}, thread)
    assert (state["awaiting"], state["trace"], state["status"]) == ("hub", ["start", "hub"], "collecting")
    state = await graph.ainvoke({"user_text": "haan", "language": "en"}, thread)
    assert state["awaiting"] == "ask" and state["trace"][-1] == "ask"
    await _settle(engine)


# ── small flows: exactly as before ──────────────────────────────────────────

async def test_a_small_flow_is_built_where_it_is_asked_for(monkeypatch):
    """No thread, no waiting, nothing left running: a turn on a small flow
    (and every test that drives one tick by tick) is one run of the loop."""
    runs = _slow_build(monkeypatch)
    engine = _engine()
    started = False

    async def other_task():
        nonlocal started
        started = True

    asyncio.ensure_future(other_task())
    graph = await engine._get_definition_graph(DEFINITION)
    assert not started                                # the loop was never yielded
    assert runs == [threading.get_ident()]
    assert not engine._graph_builds and not engine._background
    assert await engine._get_definition_graph(DEFINITION) is graph and len(runs) == 1


async def test_a_small_flow_is_not_prewarmed_and_starts_no_precompile(monkeypatch):
    runs = _slow_build(monkeypatch)
    monkeypatch.setattr(wfe, "load_workflow_definition", lambda *a, **k: DEFINITION)
    entity_extractor._compiled.cache_clear()
    engine = _engine()
    await engine.flow_declarations(tenant_id="tn", bot_id="bot", workflow_name="offloop")
    engine.prewarm_definition(DEFINITION)
    engine.prewarm_flow(tenant_id="tn", bot_id="bot", workflow_name="offloop")
    await _settle(engine)
    assert runs == [] and not engine._background and not engine._graph_builds
    await engine._get_definition_graph(DEFINITION)
    assert len(runs) == 1 and not engine._background  # few patterns: compiled on use
    assert entity_extractor._compiled.cache_info().currsize == 0


def test_what_counts_as_a_large_flow():
    nodes = [{"id": f"n{i}", "kind": "intent"} for i in range(60)]
    edges = [{"from": f"n{i}", "to": f"n{i + 1}", "label": "haan / yes"} for i in range(59)]
    assert not wfe._builds_in_thread({"nodes": nodes, "edges": edges})            # 119 elements
    assert wfe._builds_in_thread({"nodes": nodes, "edges": edges + edges[:31]})   # 150 elements
    wordy = [{"from": "a", "to": "b", "label": " / ".join(f"option {i}" for i in range(400))}]
    assert wfe._builds_in_thread({"nodes": nodes[:2], "edges": wordy})            # few edges, long labels
    assert not wfe._builds_in_thread({})
    assert not wfe._builds_in_thread({"nodes": None, "edges": [{"label": None}, "odd"]})
    # few nodes, but regex that takes long to compile
    heavy = {"id": "ask", "kind": "ask", "config": {"entity": {"synonymPatterns": {
        "x": [r"\b(?:" + "|".join(f"word{i}" for i in range(600)) + r")\b"]}}}}
    assert wfe._builds_in_thread({"nodes": [heavy], "edges": []})
    assert not wfe._builds_in_thread(DEFINITION)
