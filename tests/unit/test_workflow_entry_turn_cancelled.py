"""An interrupted workflow entry must still deliver the purpose and the first ask."""
import asyncio
import time

import pytest
from langgraph.checkpoint.memory import MemorySaver
from pipecat.frames.frames import TextFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame
from pipecat.processors.frame_processor import FrameDirection

from shared.orchestration import workflow_engine
from shared.orchestration.router import TurnRouter
from tests.unit.test_brain_workflow_routing import make_brain, transcript


FLOW = "copy_request"
PURPOSE = "I will help you order copies."
QUESTION = "How many copies would you like?"
DEFINITION = {
    "id": FLOW, "version": 1,
    "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "purpose", "kind": "message", "config": {"text": PURPOSE}},
        {"id": "quantity", "kind": "ask", "config": {
            "variable": "quantity", "question": QUESTION, "entity": {"dataType": "number"},
        }},
        {"id": "end", "kind": "end"},
    ],
    "edges": [
        {"from": "start", "to": "purpose"},
        {"from": "purpose", "to": "quantity"},
        {"from": "quantity", "to": "end"},
    ],
}
DOWN = FrameDirection.DOWNSTREAM


class EntrySaver(MemorySaver):
    def __init__(self):
        super().__init__()
        self.pause_on = None
        self.checkpoint_count = 0
        self.write_started = asyncio.Event()

    async def aput(self, config, checkpoint, metadata, new_versions):
        self.checkpoint_count += 1
        if self.checkpoint_count == self.pause_on:
            self.write_started.set()
            await asyncio.sleep(0.2)
        return await super().aput(config, checkpoint, metadata, new_versions)


@pytest.fixture
async def entry_call(monkeypatch):
    monkeypatch.setattr(workflow_engine, "load_workflow_definition", lambda *args: DEFINITION)
    saver = EntrySaver()
    engine = workflow_engine.WorkflowEngine()
    engine._checkpointer = saver
    brain = make_brain(workflow_engine=engine)
    brain._config.intents = [{"name": "accept", "route": f"workflow:{FLOW}", "samples": ["yes", "yes please"]}]
    brain._router = TurnRouter(intents=brain._config.intents, has_knowledge_bases=False)
    try:
        yield brain, saver
    finally:
        await brain.cleanup()


async def dispatch(brain, text):
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    if brain._finalize_task is not None:
        await asyncio.wait_for(brain._finalize_task, 3)
    return brain._generation


def assert_entry_reply(brain, user_text):
    reply = f"{PURPOSE} {QUESTION}"
    assert [(t.role, t.text) for t in brain._recorder.turns] == [("user", user_text), ("bot", reply)]
    assert [f.text for f in brain._pushed if type(f) is TextFrame] == [reply]
    assert brain._active_workflow == FLOW


@pytest.mark.parametrize("write", [1, 2])
async def test_new_speech_during_entry_rewinds_the_checkpoint_and_merges(entry_call, write):
    brain, saver = entry_call
    saver.pause_on = write
    entry = await dispatch(brain, "yes")
    await asyncio.wait_for(saver.write_started.wait(), 3)
    assert not entry.done() and brain._active_workflow is None
    assert brain._open_turn.workflow == (FLOW, None, "yes")
    assert not brain._open_turn.workflow_committed

    brain._last_vad_stopped_at = time.monotonic() - 4.7
    merged = await dispatch(brain, "yes please")
    await asyncio.wait_for(merged, 3)
    events = brain._recorder.events
    assert [data["workflow"] for kind, data in events if kind == "unheard_turn_merged_uncommitted"] == [FLOW]
    assert "unheard_reply_superseded" not in brain._recorder.event_kinds()
    assert_entry_reply(brain, "yes yes please")


async def test_uncancelled_entry_writes_checkpoints_and_delivers_the_whole_reply(entry_call):
    brain, saver = entry_call
    assert brain._active_workflow is None
    entry = await dispatch(brain, "yes")
    await asyncio.wait_for(entry, 3)
    assert saver.checkpoint_count >= 2
    assert_entry_reply(brain, "yes")
