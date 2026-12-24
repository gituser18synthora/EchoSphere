from tests.unit.test_automated_line import hear, ends,stub_turn_handler
from tests.unit.test_no_progress_and_language_requests import brain, say
from voice_runtime.brain import detect_do_not_call
import pytest
@pytest.mark.parametrize("text",["Can you please state your name and reason for calling?", "Your call was forwarded to me. How can I help?", "I'm her brother. I'll pass on your message. Please call tomorrow."])
async def test_live_caller(brain,text):
    stub_turn_handler(brain)
    await hear(brain,text)
    assert not ends(brain)
async def test_optout(brain):
    text="Do not call me again, I'll pass on your message."
    assert detect_do_not_call(text)
    await hear(brain,text)
    assert brain._dnc, (ends(brain),brain._recorder.disposition)
async def test_declined_language(brain):
    for text in ("I don't speak Kannada","No Kannada","Kannada nahi"):
        await say(brain,text)
    assert not brain._close_intent, brain._unsupported_language_requests
async def test_repeated_real_request(brain):
    stub_turn_handler(brain)
    for text in ["Can you please book an appointment for me tomorrow morning?", "Yes","Can you please book an appointment for me tomorrow morning?","Hello","Can you please book an appointment for me tomorrow morning?"]:
        await hear(brain,text)
    assert brain._automated_hold_task is None

@pytest.mark.parametrize('text',["I am busy","Call me tomorrow","I cannot hear you","I am from New Delhi","No, I'm from Jaipur"])
def test_city_proposal(text):
    import json,pathlib
    from tests.unit.test_else_answer_guard import definition,turn,MemorySaver,build_definition_graph
    doc=pathlib.Path("pristyn/proposals/2026-12-23_call_review_config.md").read_text()
    guard=json.JSONDecoder().raw_decode(doc.split('"elseAnswerGuard":',1)[1].lstrip())[0]
    g=build_definition_graph(definition(guard),MemorySaver())
    result=turn(g,text)
    if 'from' in text:
        assert result['status']=='handoff',result['audit']
    else:
        assert result['status']!='handoff',result['slots']
async def test_repeated_real_segment(brain):
    from voice_runtime.automated_line import on_segment
    request='Can you please book an appointment for me tomorrow morning?'
    for segment in [request,'Yes',request,'Hello',request]:
        assert not await on_segment(brain,segment)

from tests.unit.test_transfer_outcome import switch, _Recorder, _run, fs
from unittest.mock import AsyncMock

async def test_transfer_monitor_lost(switch):
    switch.next_event = AsyncMock(side_effect=fs.ProviderError('esl','upstream','disconnected'))
    recorder = _Recorder()
    await _run(switch,recorder,'review-disconnect')
    assert any(name=='transfer_monitor_disconnected' for name,_ in recorder.events)
    assert recorder.transfer['outcome'] != 'pending', recorder.transfer

async def test_monitor_expires_before_ring_window(switch,monkeypatch):
    monkeypatch.setattr(fs.get_settings(),'freeswitch_transfer_monitor_max_seconds',10)
    recorder = _Recorder()
    await _run(switch,recorder,'review-timeout')
    assert any(name=='transfer_monitor_timeout' for name,_ in recorder.events)
    assert recorder.transfer['outcome']!='pending', recorder.transfer

async def test_transfer_monitor_unavailable(switch,monkeypatch):
    from types import SimpleNamespace
    client = SimpleNamespace(connect=AsyncMock(side_effect=fs.ProviderError('esl','upstream','unavailable')),close=AsyncMock())
    monkeypatch.setattr(fs,'ESLClient',lambda:client)
    recorder = _Recorder()
    await _run(switch,recorder,'review-unavailable')
    assert any(name=='transfer_monitor_unavailable' for name,_ in recorder.events)
    assert getattr(recorder,'transfer',None) and recorder.transfer['outcome']!='pending'
