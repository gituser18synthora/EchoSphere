"""A call starts preparing its opening workflow the moment it connects.

2026-12-04 (demo): the speech-to-text connection of one call took 5 s, the
caller said hello before the pipeline was up, the greeting was dropped — and
with it the opening's lookup, the only thing that started the workflow's
build. The first workflow turn then prepared the flow itself and the event
loop stood still for 2.2 s. The call now asks for the build right after its
pipeline is constructed, before any provider has connected.
"""
import inspect
from types import SimpleNamespace

from voice_runtime import app as voice_app
from voice_runtime.brain import ConversationBrain


class _Engine:
    def __init__(self):
        self.asked: list[dict] = []

    def prewarm_flow(self, **lookup):
        self.asked.append(lookup)


def _brain(engine, *, flow="rejected_work_order", pins=None):
    """Only what ``prewarm_opening_flow`` reads: the engine, the bot and the
    flow the call would enter on its opening."""
    return SimpleNamespace(
        _workflows=engine,
        _config=SimpleNamespace(tenant_id="tn_1", bot_id="bot_1", workflow_pins=pins),
        _do_not_call_flow_name=lambda: flow,
    )


def test_the_opening_flow_is_asked_for_with_the_calls_own_lookup():
    engine = _Engine()
    ConversationBrain.prewarm_opening_flow(_brain(engine))
    assert engine.asked == [{"tenant_id": "tn_1", "bot_id": "bot_1",
                             "workflow_name": "rejected_work_order", "pinned_versions": None}]


def test_a_pinned_release_prepares_its_pinned_version():
    engine = _Engine()
    ConversationBrain.prewarm_opening_flow(_brain(engine, pins={"rejected_work_order": 97}))
    assert engine.asked[0]["pinned_versions"] == {"rejected_work_order": 97}


def test_a_call_without_an_opening_flow_asks_for_nothing():
    engine = _Engine()
    ConversationBrain.prewarm_opening_flow(_brain(engine, flow=None))
    assert engine.asked == []


def test_an_engine_that_cannot_prewarm_is_left_alone():
    ConversationBrain.prewarm_opening_flow(_brain(None))
    ConversationBrain.prewarm_opening_flow(_brain(SimpleNamespace()))   # an older or stub engine


def test_a_failing_warm_up_never_costs_the_call():
    class Broken:
        def prewarm_flow(self, **lookup):
            raise RuntimeError("engine is shutting down")

    ConversationBrain.prewarm_opening_flow(_brain(Broken()))             # no exception

    def no_name():
        raise RuntimeError("router not ready")

    brain = _brain(_Engine())
    brain._do_not_call_flow_name = no_name
    ConversationBrain.prewarm_opening_flow(brain)                        # no exception


def test_the_call_asks_as_soon_as_its_pipeline_is_built():
    """Before the FreeSWITCH hooks, the recording and the pipeline run: the
    build has the whole provider start-up as a head start."""
    source = inspect.getsource(voice_app._run_call)
    built = source.index("build_voice_pipeline(")
    asked = source.index("brain.prewarm_opening_flow()")
    assert built < asked < source.index("start_transfer_monitor")
    assert source.count("brain.prewarm_opening_flow()") == 1
