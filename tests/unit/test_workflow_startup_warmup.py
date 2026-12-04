"""A process prepares the workflows of recently called bots before it takes calls.

2026-12-04 (production, 8 freshly restarted gateway instances, 17 calls at
once): 48 of the 51 inbound audio gaps over 100 ms fell in the first ~10 s
of each instance's first calls, up to 370 ms each, while the instance built
the Haier flow and compiled its patterns in a worker thread that competed
with the event loop. A call that started on an instance that had already
done this had no gap at all. The voice worker's start-up (before uvicorn
opens the port) now does this work for every bot called in the last day.
"""
import asyncio
import inspect
import threading
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver

import voice_runtime.app as worker_app
from shared.orchestration import entity_extractor
from shared.orchestration import workflow_engine as wfe
from voice_runtime import workflow_warmup as warmup

DEFINITION = {
    "id": "wf_warm", "version": 3, "name": "warm",
    "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "hub", "kind": "intent", "text": "Did the technician visit?"},
        {"id": "ask", "kind": "ask", "config": {
            "variable": "recipient", "question": "Who took it?",
            "entity": {"dataType": "text", "synonymPatterns": {"self": r"\bkhud\b"}},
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


def _engine() -> wfe.WorkflowEngine:
    engine = wfe.WorkflowEngine()
    engine._checkpointer = MemorySaver()
    return engine


# --- the engine: warm_flow ---------------------------------------------------

@pytest.mark.parametrize("large", [True, False])
async def test_warm_flow_returns_with_graph_and_patterns_ready(monkeypatch, large):
    if large:
        monkeypatch.setattr(wfe, "_THREAD_BUILD_MIN_ELEMENTS", 0)
    asked: list[tuple] = []

    def load(*args):
        asked.append(args)
        return DEFINITION

    compiled: list[tuple] = []
    real = entity_extractor.compile_patterns
    monkeypatch.setattr(wfe, "load_workflow_definition", load)
    monkeypatch.setattr(entity_extractor, "compile_patterns",
                        lambda patterns: compiled.append(tuple(patterns)) or real(patterns))
    engine = _engine()
    assert await engine.warm_flow(tenant_id="tn", bot_id="bot", workflow_name="warm",
                                  pinned_versions={"wf_warm": 3}) is True
    assert "def:wf_warm:v3" in engine._graphs
    assert not engine._graph_builds
    assert compiled and r"\bkhud\b" in compiled[-1]
    assert asked == [("tn", "bot", "warm", {"wf_warm": 3})]


async def test_warm_flow_of_an_unknown_name_prepares_nothing(monkeypatch):
    monkeypatch.setattr(wfe, "load_workflow_definition", lambda *a: None)
    engine = _engine()
    assert await engine.warm_flow(tenant_id="tn", bot_id="bot", workflow_name="x") is False
    assert not engine._graphs


async def test_warm_flow_lets_a_failure_through(monkeypatch):
    def broken(*a):
        raise RuntimeError("db down")

    monkeypatch.setattr(wfe, "load_workflow_definition", broken)
    with pytest.raises(RuntimeError):
        await _engine().warm_flow(tenant_id="tn", bot_id="bot", workflow_name="warm")


# --- which flows a bot has ---------------------------------------------------

def test_workflow_actions_reads_routes_like_the_router():
    intents = [
        {"name": "confirm", "route": "workflow:wf_main", "samples": ["haan"]},
        {"name": "status", "workflow_id": "wf_status"},
        {"name": "again", "route": "workflow:wf_main"},
        {"name": "faq", "route": "knowledge"},
        {"name": "bye", "route": "hangup"},
        {"name": "empty", "route": "workflow:"},
        "not an intent",
    ]
    assert warmup.workflow_actions(intents) == ["wf_main", "wf_status"]
    assert warmup.workflow_actions(None) == []


# --- the start-up hook ---------------------------------------------------------

class _FakeEngine:
    def __init__(self, fail: set[str] = frozenset(), gate: asyncio.Event | None = None):
        self.calls: list[dict] = []
        self.fail = fail
        self.gate = gate

    async def warm_flow(self, **kwargs):
        self.calls.append(kwargs)
        if self.gate is not None:
            await self.gate.wait()
        if kwargs["workflow_name"] in self.fail:
            raise RuntimeError("broken flow")
        return kwargs["workflow_name"] != "unsaved"


def _wire(monkeypatch, engine, bots: list[str], configs: dict):
    import shared.bot_config as bot_config

    async def resolve(bot_id, *, require_published=True, use_cache=True):
        assert require_published is True
        config = configs[bot_id]
        if isinstance(config, Exception):
            raise config
        return config

    monkeypatch.setattr(warmup, "_recent_call_bots", lambda hours, limit: bots[:limit])
    monkeypatch.setattr(bot_config, "resolve_bot_config", resolve)
    monkeypatch.setattr(wfe, "get_workflow_engine", lambda: engine)


def _config(bot_id: str, *flows: str, pins: dict | None = None):
    return SimpleNamespace(
        tenant_id="tn_" + bot_id, bot_id=bot_id, workflow_pins=pins or {},
        intents=[{"name": f, "route": "workflow:" + f} for f in flows],
    )


async def test_every_flow_of_every_recent_bot_is_prepared(monkeypatch):
    monkeypatch.delenv("VOICE_WARM_WORKFLOWS_HOURS", raising=False)
    engine = _FakeEngine(fail={"broken"})
    _wire(monkeypatch, engine, ["bot_a", "bot_gone", "bot_b"], {
        "bot_a": _config("bot_a", "wf_main", "broken", "wf_side", pins={"wf_main": 9}),
        "bot_gone": LookupError("no published release"),
        "bot_b": _config("bot_b", "unsaved", "wf_b"),
    })
    await warmup.warm_recent_workflows()
    assert [(c["bot_id"], c["workflow_name"]) for c in engine.calls] == [
        ("bot_a", "wf_main"), ("bot_a", "broken"), ("bot_a", "wf_side"),
        ("bot_b", "unsaved"), ("bot_b", "wf_b"),
    ]
    assert engine.calls[0] == {"tenant_id": "tn_bot_a", "bot_id": "bot_a",
                               "workflow_name": "wf_main", "pinned_versions": {"wf_main": 9}}
    assert engine.calls[3]["pinned_versions"] is None


async def test_the_bot_limit_and_the_window_come_from_the_environment(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setenv("VOICE_WARM_WORKFLOWS_HOURS", "6")
    monkeypatch.setenv("VOICE_WARM_WORKFLOWS_MAX_BOTS", "2")
    _wire(monkeypatch, _FakeEngine(), [], {})
    monkeypatch.setattr(warmup, "_recent_call_bots", lambda hours, limit: seen.append((hours, limit)) or [])
    await warmup.warm_recent_workflows()
    assert seen == [(6.0, 2)]


@pytest.mark.parametrize("name,value", [("VOICE_WARM_WORKFLOWS_HOURS", "0"),
                                        ("VOICE_WARM_WORKFLOWS_MAX_BOTS", "0")])
async def test_zero_turns_the_warm_up_off(monkeypatch, name, value):
    monkeypatch.delenv("VOICE_WARM_WORKFLOWS_HOURS", raising=False)
    monkeypatch.setenv(name, value)

    def never(*a):
        raise AssertionError("the warm-up ran")

    monkeypatch.setattr(warmup, "_recent_call_bots", never)
    await warmup.warm_recent_workflows()


async def test_a_failing_bot_query_never_stops_start_up(monkeypatch):
    monkeypatch.delenv("VOICE_WARM_WORKFLOWS_HOURS", raising=False)

    def broken(*a):
        raise RuntimeError("mysql down")

    monkeypatch.setattr(warmup, "_recent_call_bots", broken)
    await warmup.warm_recent_workflows()   # returns, does not raise
    await asyncio.sleep(0)
    assert not warmup._running


async def test_start_up_stops_waiting_at_the_timeout_and_the_warm_up_goes_on(monkeypatch):
    monkeypatch.delenv("VOICE_WARM_WORKFLOWS_HOURS", raising=False)
    monkeypatch.setenv("VOICE_WARM_WORKFLOWS_TIMEOUT_S", "0.05")
    gate = asyncio.Event()
    engine = _FakeEngine(gate=gate)
    _wire(monkeypatch, engine, ["bot_a"], {"bot_a": _config("bot_a", "wf_main", "wf_side")})
    await warmup.warm_recent_workflows()
    assert [c["workflow_name"] for c in engine.calls] == ["wf_main"]
    assert len(warmup._running) == 1
    gate.set()
    for _ in range(200):
        if not warmup._running:
            break
        await asyncio.sleep(0.005)
    assert [c["workflow_name"] for c in engine.calls] == ["wf_main", "wf_side"]
    assert not warmup._running


def test_a_bad_number_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("VOICE_WARM_WORKFLOWS_TIMEOUT_S", "soon")
    assert warmup._env_number("VOICE_WARM_WORKFLOWS_TIMEOUT_S", 90) == 90


def test_the_worker_warms_up_before_it_serves():
    """uvicorn opens the port after the lifespan's start-up part, i.e. the
    code before ``yield``: that is where the warm-up has to be."""
    source = inspect.getsource(worker_app.lifespan)
    assert source.count("await warm_recent_workflows()") == 1
    assert source.index("await warm_recent_workflows()") < source.index("yield")


def test_the_recent_bot_query_is_valid_sql(monkeypatch):
    """The query compiles for MySQL (the platform database)."""
    from sqlalchemy.dialects import mysql

    captured = {}

    class _Session:
        def execute(self, statement):
            captured["sql"] = str(statement.compile(dialect=mysql.dialect()))
            return SimpleNamespace(all=lambda: [("bot_a", 5), (None, 1)])

        def close(self):
            captured["closed"] = True

    import shared.db.mysql as mysql_db

    monkeypatch.setattr(mysql_db, "get_sessionmaker", lambda: _Session)
    assert warmup._recent_call_bots(24, 8) == ["bot_a"]
    sql = captured["sql"].lower()
    assert "conversation_sessions" in sql and "group by" in sql and "limit" in sql
    assert captured["closed"]
