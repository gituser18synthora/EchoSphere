"""Synthetic differential review (round 6, final): regressions against production 7489fd72 only."""
import inspect, json, os
from contextlib import nullcontext
import pytest
from tests.unit import test_language_bot_independent_review as base
from tests.unit import test_multilingual_platform_review_r4 as r
from tests.unit.test_language_bot_independent_review import booking_form
from tests.unit.test_multilingual_platform_review_r2 import YES, NO, OTP, ADDRESS
from tests.unit.test_latency_filler import make_brain, _FillerStub

bots = ['hi','en','mr','hi+en',*r.CALENDARS]
rows = []
for bot in bots:
    c = bot.split('+')[0]
    def add(kind,*texts):
        rows.extend((bot,kind,t) for t in dict.fromkeys(texts))
    add('date','tomorrow at 4:30 pm','कल 4 PM','उद्या ५ वाजता','kal 6 baje',
        'please schedule tomorrow at noon','17 March 2031 at 9 am','Friday at 11 am',
        'I need to come tomorrow','કાલે 6 pm','tomorrow शाम 5 बजे','tomorrow at 12 pm',
        'tomorrow 3:15 PM please','15/02/2031','कल सुबह दस बजे','tomorrow 7 pm నీలం')
    add('yes',YES.get(c,'होय'),NO.get(c,'नाही'),'yes please','नहीं जी','haan ji','no thanks','ஆம்','હા')
    add('menu','B5','B6 please','B5 paper','blue','blue please','नीला paper','green paper','yes','no','blue वाला')
    add('close','cobalt','jade')
    add('read',('en','ha ji','हाँ जी'),('en','nahi','नहीं'),('hi','हाँ','yes'),('en','okay','ठीक है'),('en','no','नहीं'))
    add('fill','blue paper please','कल 6 pm','CVV number','मेरा पता','उद्या','ನಾಳೆ','yes please','tomorrow morning','OTP')
    if c in r.CALENDARS:
        day=r.TOMORROW[c]
        add('date',r.EXCEPT[c]+' please',r.LIMIT[c].replace('5','7'),day+' at noon please',
            day+' noon and 6 pm',day+' '+r.EVENING[c]+' 12 '+r.HOUR[c],
            '19 '+r.DATE_NOUN[c]+' December','19 Smarch '+r.DATE_NOUN[c],day+'?',
            day+' 6:30 PM',day+' morning 10 AM',day+' 11 am please')
        add('fill',OTP[c]+' please',ADDRESS[c]+'?',day+' please',*(v[c]+'!' for v in r.INITIALS.values()))
        add('correct','please change it to '+r.THICK[c],r.THICK[c]+' '+r.PAPER[c]+' '+r.WANT[c]+'!')
        add('rescue',*((c,v[c]+punct,target) for target,v,_ in r.HINDI.values() for punct in ('!', '.', '।')))
        add('read',(c,YES[c],'yes'),(c,NO[c],'no'))
        add('menu',r.BLUE[c],r.BLUE[c]+' paper')

@pytest.mark.parametrize('bot,kind,t',rows)
async def test_turn(bot,kind,t,monkeypatch,booking_form):
    c=bot.split('+')[0]
    langs=[x+'-IN' for x in bot.split('+')]
    loc=langs[0]
    if kind in ('read','rescue'):
        monkeypatch.setattr(base,'LOCALES',(['hi-IN',loc] if kind=='rescue' else langs))
        heard,calls,_=await base.reread('hi' if kind=='rescue' else c,*t)
        out=[heard,calls]
    elif kind=='fill':
        stub=_FillerStub()
        b=make_brain(stub,languages=langs,language=loc,human_speech=dict(latency_filler_ladder=True,latency_fillers=True,latency_cue_probability=1.,tool_ack_probability=1.,filler_words=True))
        try:
            b._caller_language_confirmed=True
            b._conversation_language=loc
            b._early_ack_ms=300
            await b._arm_latency_filler(t)
            a=stub.arms[0] if stub.arms else {}
            plan=b._naturalness.plan_turn
            pre=r.tool_preface(b,t) if 'caller_text' in inspect.signature(plan).parameters else plan(language=loc,identity=b._active_identity(),turn_index=4,route_kind='tool',critical=True,critical_reason='tool_result',allow_safe_tool_preface=True).has_preface
            out=[bool(a.get(k)) for k in ('acknowledgement','allow_voiced','allow_spoken')]+[pre]
        finally: await b.cleanup()
    elif kind=='close':
        monkeypatch.setattr(base,'LOCALES',langs)
        labels=['cobalt','jade','bronze']
        s=r.PaperSession(monkeypatch,r.paper(*labels,'else',config=r.authored_choices(labels)),loc)
        try:
            await s.turn('Start a poster order')
            await s.turn('cobalt',option='b0')
            st=await s.turn(t,option='b0' if t=='cobalt' else 'b1')
            out=[st['trace'][-1],st['status'],'workflow_reopened_after_closing' in s.brain._recorder.event_kinds()]
        finally: await s.finish()
    else:
        flow=booking_form
        if kind=='menu':flow=r.paper('B5/paper','B6/paper','blue','green','else')
        if kind=='yes':flow=r.paper('yes','no','else')
        if kind=='correct':flow=r.paper('yes','no','correction','else',config=r.correction(c))
        ctx=nullcontext()
        if hasattr(base.workflow,'_visit_calendar'):
            ctx=base.workflow._visit_calendar.configured_languages(langs)
        with ctx:
            st=await r.answer(flow,loc,t,signal=r.classify_user_signal(t) if kind=='yes' else None,judged=kind in ('menu','correct'))
        out=[st.get('trace',[])[-1:],st.get('awaiting'),st.get('slots'),st.get('node_retries')]
    if kind=='rescue':
        state=await r.answer(r.paper('yes','no','else'),'hi-IN',heard[0],
                             signal=r.classify_user_signal(heard[0]),judged=False)
        assert state['trace'][-1]==('p1' if t[2]=='नहीं' else 'p0')
    elif bot not in r.CALENDARS:
        key=(kind,t)
        assert out==OVERRIDES.get((bot,key),EXPECTED.get(key))
    elif kind=='close':
        assert out==(['p0','done',False] if t=='cobalt' else ['p1','done',True])
    elif kind=='date':
        if t in (r.EXCEPT[c]+' please',r.LIMIT[c].replace('5','7'),r.TOMORROW[c]+' noon and 6 pm'):
            assert not out[2].get('iso')
        elif ('date',t) in EXPECTED and EXPECTED['date',t][2].get('iso'):
            assert out[2].get('iso')==EXPECTED['date',t][2]['iso']
        else:
            assert out[2].get('time') in (None,'','18:00','12:00','18:30','10:00','11:00') or out==EXPECTED.get(('date',t))
    elif kind=='correct':
        assert out[0]==['p2'] and out[2].get('style')=='thick'
    elif kind=='fill':
        if t in ('CVV number','OTP'): assert not out[1] and not out[2]
        else: assert len(out)==4
    elif kind=='yes':
        assert out[0]==(['p1'] if t in (NO[c],'नहीं जी','no thanks') else ['p0'])
    elif kind=='menu' and t in ('B5','B6 please','B5 paper','blue','blue please','blue वाला'):
        assert out[0]==(['p1'] if t.startswith('B6') else ['p0'] if t.startswith('B5') else ['p2'])
    elif kind=='read':
        assert heard[0] in t[1:]
    else:
        assert out[0] and (out[0][0]=='slot' or out[0][0].startswith('p'))

# Production outcomes for isolated bots, with locale-specific differences.
EXPECTED = {
    ('date', 'tomorrow at 4:30 pm'): [['p0'], None, {'day': 'tomorrow', 'clock': '4:30 pm', 'iso': '2031-01-03', 'time': '16:30'}, {}],
    ('date', 'कल 4 PM'): [['p0'], None, {'day': 'कल', 'clock': '4 PM', 'iso': '2031-01-03', 'time': '16:00'}, {}],
    ('date', 'उद्या ५ वाजता'): [['slot'], 'slot', {}, {'slot': 1}],
    ('date', 'kal 6 baje'): [['slot'], 'slot', {'day': 'kal', 'clock_pending': '6 baje'}, {'slot': 1}],
    ('date', 'please schedule tomorrow at noon'): [['p0'], None, {'day': 'tomorrow', 'iso': '2031-01-03', 'time': ''}, {}],
    ('date', '17 March 2031 at 9 am'): [['p0'], None, {'day': '17 March 2031', 'clock': '9 am', 'iso': '2031-03-17', 'time': '09:00'}, {}],
    ('date', 'Friday at 11 am'): [['p0'], None, {'day': 'Friday', 'clock': '11 am', 'iso': '2031-01-03', 'time': '11:00'}, {}],
    ('date', 'I need to come tomorrow'): [['p0'], None, {'day': 'tomorrow', 'iso': '2031-01-03', 'time': ''}, {}],
    ('date', 'કાલે 6 pm'): [['slot'], 'slot', {'clock': '6 pm'}, {}],
    ('date', 'tomorrow शाम 5 बजे'): [['p0'], None, {'day': 'tomorrow', 'clock': 'शाम 5 बजे', 'iso': '2031-01-03', 'time': '17:00'}, {}],
    ('date', 'tomorrow at 12 pm'): [['p0'], None, {'day': 'tomorrow', 'clock': '12 pm', 'iso': '2031-01-03', 'time': '12:00'}, {}],
    ('date', 'tomorrow 3:15 PM please'): [['p0'], None, {'day': 'tomorrow', 'clock': '3:15 PM', 'iso': '2031-01-03', 'time': '15:15'}, {}],
    ('date', '15/02/2031'): [['p0'], None, {'day': '15/02/2031', 'iso': '2031-02-15', 'time': ''}, {}],
    ('date', 'कल सुबह दस बजे'): [['p0'], None, {'day': 'कल', 'clock': 'सुबह दस बजे', 'iso': '2031-01-03', 'time': '10:00'}, {}],
    ('date', 'tomorrow 7 pm నీలం'): [['p0'], None, {'day': 'tomorrow', 'clock': '7 pm', 'iso': '2031-01-03', 'time': '19:00'}, {}],
    ('yes', 'हाँ'): [['p0'], None, {}, {}],
    ('yes', 'नहीं'): [['p1'], None, {}, {}],
    ('yes', 'yes please'): [['p0'], None, {}, {}],
    ('yes', 'नहीं जी'): [['p1'], None, {}, {}],
    ('yes', 'haan ji'): [['p0'], None, {}, {}],
    ('yes', 'no thanks'): [['p1'], None, {}, {}],
    ('yes', 'ஆம்'): [['p0'], None, {}, {}],
    ('yes', 'હા'): [['p0'], None, {}, {}],
    ('menu', 'B5'): [['p0'], None, {}, {}],
    ('menu', 'B6 please'): [['p1'], None, {}, {}],
    ('menu', 'B5 paper'): [['p0'], None, {}, {}],
    ('menu', 'blue'): [['p2'], None, {}, {}],
    ('menu', 'blue please'): [['p2'], None, {}, {}],
    ('menu', 'नीला paper'): [['p0'], None, {}, {}],
    ('menu', 'green paper'): [['p0'], None, {}, {}],
    ('menu', 'yes'): [['slot'], 'slot', {}, {'slot': 1}],
    ('menu', 'no'): [['slot'], 'slot', {}, {'slot': 1}],
    ('menu', 'blue वाला'): [['p2'], None, {}, {}],
    ('close', 'cobalt'): ['p0', 'done', False],
    ('close', 'jade'): ['p1', 'done', True],
    ('read', ('en', 'ha ji', 'हाँ जी')): [['हाँ जी'], ['hi-IN']],
    ('read', ('en', 'nahi', 'नहीं')): [['nahi'], []],
    ('read', ('hi', 'हाँ', 'yes')): [['हाँ'], []],
    ('read', ('en', 'okay', 'ठीक है')): [['okay'], []],
    ('read', ('en', 'no', 'नहीं')): [['no'], []],
    ('fill', 'blue paper please'): [True, True, True, True],
    ('fill', 'कल 6 pm'): [True, True, True, True],
    ('fill', 'CVV number'): [False, False, False, True],
    ('fill', 'मेरा पता'): [False, False, False, True],
    ('fill', 'उद्या'): [False, True, True, True],
    ('fill', 'ನಾಳೆ'): [False, True, True, True],
    ('fill', 'yes please'): [True, True, True, True],
    ('fill', 'tomorrow morning'): [False, True, True, True],
    ('fill', 'OTP'): [False, False, False, True],
    ('yes', 'yes'): [['p0'], None, {}, {}],
    ('yes', 'no'): [['p1'], None, {}, {}],
    ('yes', 'होय'): [['p0'], None, {}, {}],
    ('yes', 'नाही'): [['p1'], None, {}, {}],
}
OVERRIDES = {
    ('en', ('read', ('en', 'ha ji', 'हाँ जी'))): [['ha ji'], []],
    ('mr', ('read', ('en', 'ha ji', 'हाँ जी'))): [['हाँ जी'], ['mr-IN']],
}

import asyncio
from tests.unit.test_multilingual_platform_review_r2 import filler_planner
from tests.unit.test_multilingual_platform_review_r4 import PaperSession, paper, CALENDARS
@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("enabled", [True])
async def test_resumed_speech_owns_the_fragment_during_the_native_field_lookup(
    monkeypatch, code, enabled,
):
    """Stop at the first pending lookup or at generation if dispatch needs none."""
    import threading

    from pipecat.frames.frames import UserStartedSpeakingFrame
    from pipecat.processors.frame_processor import FrameDirection

    from shared.orchestration import workflow_engine
    from tests.unit.test_latency_filler import _FillerStub

    flow = paper("indigo", "red", "else")
    session = PaperSession(monkeypatch, flow, code + "-IN")
    brain = session.brain
    loop = asyncio.get_running_loop()
    blocked = asyncio.Event()
    release = threading.Event()
    dispatch = None
    try:
        assert (await session.turn("Design the invitation"))["awaiting"] == "slot"
        brain._naturalness = filler_planner(enabled)
        brain._latency_filler = _FillerStub()

        def load(*args, **kwargs):
            loop.call_soon_threadsafe(blocked.set)
            if not release.wait(timeout=6):
                raise TimeoutError("Synthetic definition lookup was not released")
            return flow

        # In the control paths the reply already owns the fragment. Let the
        # same user start arrive before this reply has made any sound.
        real_handler = brain._handle_turn

        async def handle(text):
            blocked.set()
            if not release.is_set():
                await asyncio.to_thread(release.wait, 6)
            await real_handler(text)

        monkeypatch.setattr(workflow_engine, "load_workflow_definition", load)
        monkeypatch.setattr(brain, "_handle_turn", handle)
        session.model._decisions = [dict(confidence=.99, next_action="continue_workflow", option="b0")]
        brain._pending_segments.append("indigo")
        await brain._schedule_finalize(0)
        dispatch = brain._finalize_task
        await asyncio.wait_for(blocked.wait(), timeout=3)
        await brain._on_user_started_speaking(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        release.set()
        await asyncio.wait_for(dispatch, timeout=3)
        generation = brain._generation
        if generation is not None and not generation.cancelled():
            await asyncio.wait_for(generation, timeout=3)
        state = await session.state()
        assert brain._turn_active
        assert state["awaiting"] == "slot" and state["status"] == "collecting"
        assert list(brain._pending_segments) == ["indigo"]
    finally:
        release.set()
        if dispatch is not None and not dispatch.done():
            dispatch.cancel()
            await asyncio.gather(dispatch, return_exceptions=True)
        await session.finish()

from tests.unit.test_multilingual_platform_review_r4 import accepted_single_language_input, PAPER
@pytest.mark.parametrize("code", ["hi", "en", "mr"])
@pytest.mark.parametrize("other", CALENDARS)
async def test_an_unavailable_script_cannot_enable_inference_on_a_single_language_bot(
    monkeypatch, code, other,
):
    session = PaperSession(monkeypatch, paper("blue/paper", "red/paper", "else"), code + "-IN")
    session.brain._config.languages = [code + "-IN"]
    try:
        await session.turn("Make a flyer")
        assert not session.brain._pending_hub_options
        seen = []
        generate = session.model.generate

        async def capture(messages, **kw):
            offered = "says: " in str(messages)
            seen.append(offered)
            session.model._decisions = [dict(
                confidence=.99, next_action="continue_workflow", option="b1" if offered else None,
            )]
            return await generate(messages, **kw)

        monkeypatch.setattr(session.model, "generate", capture)
        text = accepted_single_language_input(code + "-IN", "please select paper " + PAPER[other])
        await session.turn(text)
        assert seen and not any(seen)
    finally:
        await session.finish()


@pytest.mark.parametrize('active,other',r.permutations(CALENDARS,2))
@pytest.mark.parametrize('field',['account','security','date'])
async def test_pending(monkeypatch,active,other,field):
    text={'account':r.ACCOUNT[other], 'security':OTP[other], 'date':r.TOMORROW[other]}[field]+'!'
    b,stub=r.native_delay()
    try:
        b._conversation_language=active+'-IN'
        b._early_ack_ms=300
        await b._maybe_switch_language(text,other+'-IN')
        await b._arm_latency_filler(text)
        a=stub.arms[0] if stub.arms else {}
        plan=b._naturalness.plan_turn
        pre=r.tool_preface(b,text) if 'caller_text' in inspect.signature(plan).parameters else plan(language=b._conversation_language,identity=b._active_identity(),turn_index=4,route_kind='tool',critical=True,critical_reason='tool_result',allow_safe_tool_preface=True).has_preface
        result=[b._conversation_language, bool(a.get('acknowledgement')),bool(a.get('allow_voiced')),bool(a.get('allow_spoken')),pre]
        assert result[0].split('-')[0]==(other if field=='security' else active)
    finally:
        await b.cleanup()
