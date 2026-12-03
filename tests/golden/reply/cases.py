"""One decided reply and the transport inputs which accompany it."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Case:
    name: str
    entry: str = "_generate_reply"
    text: str = "What are the opening hours?"
    streams: tuple = (((40, "Nine to six."),),)
    args: dict = field(default_factory=dict)
    setup: dict = field(default_factory=dict)
    events: tuple = ()
    end: int = 1000


CASES = [Case("plain_stream", streams=(((40, "Nine "), (80, "to six.")),))]


def tokens(*steps):
    """One provider attempt. Delays are relative to the previous token."""
    return (steps,)


MEDICAL = {"guard_rules": [dict(code="medical_advice_boundary", name="Medical advice boundary",
                                action="block", category="Safety")]}
ASK = "Is there anything else I can help you with today?"
VOUCHER = "Done! I've emailed your booking voucher. " + ASK
LOCK = dict(lock_workflow_question=True, pending_question=ASK)
RESUME = dict(question_response=True, pending_question=ASK)
ENGLISH = {"_conversation_language": "en-IN"}
MARKED = {"_unheard_reply_guard": True, "_reply_nodes": ["voucher", "next_question"], "_reply_text": VOUCHER}
SCENE_CONTEXT = {"context": {"name": "Mira"}}
SOURCE = dict(kb_id="hours", document_id="hours-guide", document_name="Hours",
              chunk_index=0, chunk_id="hours-1", page_number=2, score=.75, text="Open nine to six.")


def knowledge(answerable, score, sources, **extra):
    result = dict(answerable=answerable, confidence=score, sources=sources)
    return dict(route="knowledge", kb={"result": result}, **extra)


def fixed(name, text, **kwargs):
    return Case(name, entry="_say", text=text, **kwargs)


def frame(at, kind, **fields):
    return at, kind, fields


CASES.extend([
    Case("two_stalls", streams=tokens((20, "First "), (1500, "then "), (1400, "last.")), end=3100),
    Case("first_deadline_retry", streams=(((5000, "Too late"),), ((90, "Recovered."),)), end=4100),
    Case("deadlines_fallback", streams=(((5000, "Late"),),) * 2,
         args={"fallback_text": "We can try again."}, end=7600),
    Case("deadlines_exhausted", streams=(((5000, "Late"),),) * 2, end=7600),
    Case("error_before_first", streams=(((10, None),), ((40, "Open today."),))),
    Case("error_after_first", streams=tokens((20, "Already spoken. "), (30, None)),
         args={"fallback_text": "Only before audio."}),
    Case("limit_sentence", streams=tokens((10, "First. Second. Third."), (30, "Drained")),
         setup={"state": {"_llm_max_characters": 14}}),
    Case("limit_word", streams=tokens((10, "One two three four")), setup={"state": {"_llm_max_characters": 11}}),
    Case("limit_exact_then_token", streams=tokens((10, "Three"), (20, " more"), (30, "drained")),
         setup={"state": {"_llm_max_characters": 5}}),
    Case("resolved_and_unknown", streams=tokens((40, "Hi {{name}} from {{branch}} today.")), setup=SCENE_CONTEXT),
    Case("split_placeholder", streams=tokens((10, "Hi {{na"), (40, "me}}.")), setup=SCENE_CONTEXT),
    Case("block_first_sentence", streams=tokens((10, "You should take 500 mg"), (40, " of the tablet.")), setup=MEDICAL),
    Case("block_later_sentence", streams=tokens((10, "Your appointment is on Monday. "), (40, "You should take 500 mg.")), setup=MEDICAL),
    Case("block_across_release", streams=tokens((20, "The amount was 500 "), (720, "mg.")), setup=MEDICAL),
    Case("hold_long_sentence", streams=tokens((10, "safe word " * 26 + "left"), (100, " over.")), setup=MEDICAL),
    Case("hold_during_stall", streams=tokens((15, "Your next appointment"), (1400, " is on Monday.")), setup=MEDICAL, end=1600),
    Case("redact_stored_card", streams=tokens((10, "The number is 4111 1111 1111 1111."))),
    fixed("blocked_fixed", "You should take 500 mg.", setup=MEDICAL),
    fixed("exempt_fixed", "You should take 500 mg.", setup=MEDICAL, args={"guardrail_exempt": True}),
    Case("lock_question", streams=tokens((10, "What would you like to say?")), args=LOCK),
    Case("lock_courtesy", streams=tokens((10, "Sorry, what would you like to say?")), args=LOCK),
    Case("lock_while_closing", streams=tokens((10, "Thank you.")), args=LOCK, setup={"state": {"_closing": True}}),
    Case("pending_after_answer", args=RESUME),
    Case("pending_already_asked", args=RESUME, streams=tokens((10, ASK))),
    Case("pending_adapted", args=RESUME, setup={"state": ENGLISH, "responses": [(30, "Can I help with anything else?")]}),
    Case("pending_adaptation_rejected", args=RESUME, setup={"state": ENGLISH, "responses": [(30, "Please wait.")]}),
    Case("knowledge_grounded", setup=knowledge(True, .75, [SOURCE])),
    Case("knowledge_below_gate", setup=knowledge(True, .10, [SOURCE])),
    Case("knowledge_miss_context", setup=knowledge(False, 0, [], **SCENE_CONTEXT)),
    Case("knowledge_miss_canned", setup=knowledge(False, 0, [])),
    Case("prefetch_matches", setup=knowledge(True, .75, [SOURCE], prefetch="What are the opening hours?")),
    Case("prefetch_differs", setup=knowledge(True, .75, [SOURCE], prefetch="Where is the branch?")),
    Case("caller_language_note", setup={"state": ENGLISH}),
    Case("speech_preface", setup={"plan": {"preface": "Achha…"}}),
    Case("empty_stream", streams=((),)),
    Case("reported_usage", setup={"usage": dict(input_tokens=18, output_tokens=12, cached_tokens=4, reasoning_tokens=3),
                                 "response_meta": {"service_tier": "priority"}}),
    fixed("authored_placeholder", "Hello {{name}}.", setup=SCENE_CONTEXT),
    fixed("authored_no_decoration", "We can talk about the opening hours.",
          setup={"plan": {"preface": "One moment."}}),
    fixed("planned_self_correction", "We can talk about the opening hours.", args={"authored": False},
          setup={"naturalness": {"enabled": True, "self_correction": True, "self_correction_probability": 1.0},
                 "state": ENGLISH, "plan": {"preface": "Right.", "allow_self_correction": True}}),
    fixed("empty_fixed", "{{missing}}"),
])


def cut_cases():
    situations = [
        ("before_request", 20, dict(setup=knowledge(True, .75, [SOURCE]))),
        ("before_token", 20, {}),
        ("between_tokens", 50, dict(streams=tokens((20, "Open "), (100, "today.")))),
        ("during_notice", 80, dict(setup={"notice_delay": {1: 300}})),
        ("after_record", 100, {}),
        ("during_pending", 120, dict(args=RESUME, setup={"notice_delay": {2: 300}})),
    ]
    for point, at, options in situations:
        for kind in ("cancel", "start"):
            events = (frame(at, kind),)
            if kind == "start":
                events = (frame(5, "bot_start"), *events)
            yield Case(f"{kind}_{point}", events=events, **options)


def tracked(name, *events):
    return fixed(name, VOUCHER, setup={"state": MARKED}, events=(frame(10, "bot_start"), *events),
                 end=events[-1][0] + 100)


def cut_report(at, seconds):
    texts = ["The voucher is ready.", "I have emailed it.", ASK][:len(seconds)]
    return frame(at, "tts_cut", marker=1, sentences=[(len(text), duration) for text, duration in zip(texts, seconds)], texts=texts)


CASES.extend(cut_cases())
CASES.extend([
    tracked("complete_before_stop", frame(300, "tts_complete", marker=1), frame(400, "bot_stop")),
    tracked("complete_after_stop", frame(400, "bot_stop"), frame(500, "tts_complete", marker=1)),
    tracked("synthesis_failed", frame(400, "tts_complete", marker=1, failed=True)),
    tracked("cut_early", frame(450, "start"), cut_report(470, [1])),
    tracked("cut_before_closing_question", frame(2300, "start"), cut_report(2320, [1, 3, 2])),
    tracked("cut_after_content", frame(2600, "start"), cut_report(2610, [.8, 1, 2])),
    tracked("report_before_interrupt", cut_report(500, [.8, 1, 2]), frame(2600, "start")),
    tracked("paused_playback_cut", frame(300, "playback_pause", active=True),
            frame(1300, "playback_pause", active=False), frame(2500, "start")),
    Case("completed_audio_while_entry_pending", args=RESUME, setup={"state": MARKED, "notice_delay": {2: 400}},
         events=(frame(50, "bot_start"), frame(90, "tts_complete", marker=1), frame(110, "bot_stop"), frame(130, "start"))),
])


def grounded(name, *, parallel, answer):
    result = {"reply": VOUCHER, "nodePrompt": ASK, "responseMustInclude": ["voucher"],
              "responseDirectives": ["Tell the caller the voucher email succeeded."]}
    setup = {"state": dict(ENGLISH, _parallel_extraction=parallel, **MARKED)}
    if parallel:
        streams = tokens((25, answer))
    else:
        streams = ()
        setup["responses"] = [(25, answer)]
    return Case(name, entry="_deliver_grounded_workflow_reply", setup=setup,
                args={"result": result}, streams=streams)


for mode, parallel in (("stream", True), ("completion", False)):
    CASES.append(grounded(f"grounded_{mode}_accepted", parallel=parallel,
                          answer="Your voucher is on its way to your email. Can I help with anything else?"))
    CASES.append(grounded(f"grounded_{mode}_rejected", parallel=parallel, answer="Please wait."))
CASES.append(Case("grounded_informational", entry="_deliver_grounded_workflow_reply",
                  args={"result": {"reply": "Opening hours are nine to six."}}))
