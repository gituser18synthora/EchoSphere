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


# Additional inputs exercise the effects left open by the first mutation run.
QUERY = "What are the opening hours?"
WAIVER = {"compliance": ["waiver"], "authorize_waiver": True}
IDENTITY_ASK = "क्या मेरी बात gaurav जी से हो रही है?"
IDENTITY = {"context": {"name": "gaurav"}, "prior_bot_asks": [IDENTITY_ASK]}
CORRECTION = {"naturalness": {"enabled": True, "self_correction": True, "self_correction_probability": 1.0},
              "state": ENGLISH}
# An eager affirmation can start a decision prefetch after a short greeting.
# The same affirmation over a long introduction is a pickup response.
EAGER = (frame(10, "bot_start"), frame(750, "start"), frame(760, "bot_stop"),
         frame(800, "eager", text="हाँ"), frame(820, "resumed"))
PREFETCH = {"decision_provider": True, "config": {"intents": [{"name": "hours"}]},
            "responses": [(100, '{"intent":"hours"}')]}
LONG_INTRO = "Welcome to the branch and thank you for taking the time to speak to us. Ready?"

CASES.extend([
    Case("chat_with_knowledge_available", setup={**knowledge(True, .9, [SOURCE]), "route": "chat"}),
    Case("knowledge_service_unavailable", setup={"route": "knowledge"}),
    Case("configured_knowledge_ids", setup=knowledge(True, .34, [dict(SOURCE, document_name=None, page_number=None)],
                                                    config={"kb_ids": ["hours"]}, decision={"intent": "hours"})),
    Case("knowledge_between_thresholds", setup=knowledge(True, .34, [SOURCE])),
    Case("knowledge_high_score_unanswerable", setup=knowledge(False, .9, [SOURCE])),
    Case("knowledge_high_score_no_sources", setup=knowledge(True, .9, [])),
    Case("knowledge_empty_context", setup=knowledge(False, 0, [], context={})),
    Case("knowledge_clock_context", setup=knowledge(False, 0, [], state={"_time_context_enabled": True})),
    Case("inflight_prefetch_match", setup=knowledge(True, .75, [SOURCE], prefetch=QUERY, prefetch_lead=20)),
    Case("inflight_prefetch_mismatch", setup=knowledge(True, .75, [SOURCE], prefetch="Yesterday", prefetch_lead=20)),
    Case("cancelled_prefetch_replaced", setup=knowledge(True, .75, [SOURCE], prefetch=QUERY),
         events=(frame(10, "cancel_prefetch"),)),
    Case("generation_cancelled_awaiting_prefetch", setup=knowledge(True, .75, [SOURCE], prefetch=QUERY),
         events=(frame(10, "cancel"),)),
    Case("latency_backfilled_on_playback", setup={"latency": True}, events=(frame(90, "bot_start"),)),
    Case("ready_speculation", setup={"state": {"_speculative_reply": True}, "speculation_lead": 100, "latency": True},
         events=(frame(210, "bot_start"),)),
    Case("outage_opens", streams=(((20, None),),) * 2, setup={"prior_failed_calls": 2, "error_category": "upstream"}),
    Case("outage_recovers", setup={"prior_failed_calls": 3}),
    Case("zero_latency_token", streams=tokens((0, "Hello."))),
    Case("plan_records_notice", streams=tokens((20, "This call may be recorded.")), setup={"collections": True}),
    fixed("fixed_notice", "This call may be recorded.", setup={"collections": True}),
    Case("locked_without_pending", args={"lock_workflow_question": True}),
    Case("empty_context_answer", streams=((),), args=RESUME),
    Case("pending_without_instruction", args={"pending_question": ASK}),
    Case("context_without_pending", args={"question_response": True}),
    Case("clarify_referent", args={**RESUME, "clarify_context_question": True}),
    Case("adapt_bot_default_indic_script", setup={"config": {"language": "ta-IN"}, "responses": [(10, "தொடரலாமா?")]},
         args=RESUME),
    Case("history_without_user", args=RESUME, setup={"state": {"_history": []}}),
    Case("history_ends_with_assistant", args=RESUME, setup={"state": {"_history": [{"role": "assistant", "content": "Hi."}]}}),
    Case("unknown_caller_language", setup={"state": {"_conversation_language": ""}}),
    Case("suppress_non_courtesy_prefix", streams=tokens((10, "The office is open, what would you like to say?")), args=LOCK),
    Case("locked_separate_tokens", streams=tokens((10, "Thank you. "), (70, "Is there anything else?")), args=LOCK),
    Case("locked_pause", streams=tokens((10, "Sorry, "), (900, "what would you like to say?")), args=LOCK),
    Case("internal_sentence_boundary", streams=tokens((10, "Yes. Next words"), (100, " overnight.")), setup=MEDICAL),
    Case("boundary_then_long_tail", streams=tokens((10, "Yes. " + "more " * 52 + "tail"), (100, ".")), setup=MEDICAL),
    Case("subthreshold_held_text", streams=tokens((10, "daily " * 30), (50, "hours.")), setup=MEDICAL),
    Case("long_unbroken_word", streams=tokens((10, "a" * 251), (100, ".")), setup=MEDICAL),
    Case("one_letter_before_break", streams=tokens((10, "a " + "b" * 250), (100, ".")), setup=MEDICAL),
    Case("stall_after_deadline", streams=tokens((20, "Open "), (4600, "today.")), end=4800),
    Case("literal_unclosed_bracket", streams=tokens((10, "Read [real prose. printed here"))),
    Case("one_character_remaining", streams=tokens((10, "abc"), (20, "d")), setup={"state": {"_llm_max_characters": 4}}),
    Case("first_word_is_one_letter", streams=tokens((20, "I can help")), setup={"state": {"_llm_max_characters": 4}}),
    Case("authorized_waiver_held_stall", streams=tokens((10, "We can waive the fee"), (1000, " today")), setup=WAIVER, end=1200),
    Case("authorized_waiver_force_at_cap", streams=tokens((10, "We can waive the fee"), (20, " later"), (20, ".")),
         setup={**WAIVER, "state": {"_llm_max_characters": len("We can waive the fee")}}),
    Case("authorized_waiver_word_cut", streams=tokens((10, "We can waive the fee now"), (10, ".")),
         setup={**WAIVER, "state": {"_llm_max_characters": len("We can waive the fee ")}}),
    Case("authorized_waiver_after_sentence", streams=tokens((20, "We can waive the fee."), (1300, " Fine.")),
         setup=WAIVER, end=1500),
    Case("unmarked_fixed_redaction", entry="_say", text="Please mask 4111 1111 1111 1111."),
    fixed("approved_wording", "Before we continue. {{wording:recovery_notice}}", setup={"compliance": ["wording"], "state": ENGLISH}),
    fixed("wording_named_context_without_policy", "Here is {{wording:notice}}.", setup={"context": {"wording_notice": "the message"}}),
    fixed("female_authored_grammar", "मैं समझ गया हूँ", setup={"config": {"tts": {"voice_gender": "female", "voice_name": "Ritu"}}}),
    fixed("rephrased_third_identity_ask", IDENTITY_ASK, setup={**IDENTITY, "prior_bot_asks": [IDENTITY_ASK] * 2}),
    Case("locked_identity_clause", streams=tokens((10, IDENTITY_ASK.rstrip("?") + "।")),
         args={"lock_workflow_question": True, "pending_question": IDENTITY_ASK},
         setup=IDENTITY),
    fixed("fixed_identity_then_opening", IDENTITY_ASK,
          setup={**IDENTITY, "config": {"greeting": IDENTITY_ASK}, "state": {"_pending_greeting": True}},
          events=(frame(80, "pipeline_start"),)),
    fixed("exempt_suppresses_decoration", "We can talk about the opening hours.",
          args={"authored": False, "guardrail_exempt": True},
          setup={**CORRECTION, "plan": {"preface": "Right.", "allow_self_correction": True}}),
    fixed("unplanned_plain_fixed", "Open today.", args={"authored": False}),
    fixed("self_correction_not_planned", "We can talk about the opening hours.", args={"authored": False},
          setup={**CORRECTION, "plan": {"allow_self_correction": False}}),
    Case("marked_pending_one_marker", args=RESUME, setup={"state": MARKED}),
    fixed("opening_acknowledged", "Hello {{name}}.", setup={**SCENE_CONTEXT, "opening": "Hello {{name}}."},
          events=(frame(20, "bot_start"), frame(50, "greeting", marker=1))),
    fixed("rendered_opening_interrupted_at_notice", "Hi.", setup={
        **SCENE_CONTEXT, **PREFETCH, "opening": LONG_INTRO, "notice_delay": {1: 1200},
        "state": {"_flow_answer_contract": True}}, events=EAGER),
    fixed("prepared_greeting_outside_opening", "Hi.", setup={**PREFETCH,
        "state": {"_flow_answer_contract": True, "_opening_greeting": dict(marker=None, text=LONG_INTRO, heard=False,
                                           audio_seen=False, interrupted=False, failed=False, played=0.,
                                           recovered=False, authored=True)}}, events=EAGER),
    Case("cut_report_while_resuming", args=RESUME, setup={"state": dict(MARKED,
         _reply_cut_report=None), "notice_delay": {1: 130}},
         events=(frame(10, "bot_start"), cut_report(20, [.8, 1, 2]), frame(100, "start"))),
])

CASES.extend([
    Case("prefetched_different_answer_already_complete", setup=knowledge(True, .75, [SOURCE],
         prefetch="Yesterday", prefetch_lead=75)),
    Case("finished_unbroken_release", streams=tokens((30, "a" * 260)), setup=MEDICAL),
    Case("authorization_expires_during_stall", streams=tokens((10, "We can waive the fee"), (1000, " tomorrow")),
         setup={**WAIVER, "waiver_duration_ms": 200}, end=1250),
    Case("generated_identity_then_opening", streams=tokens((30, IDENTITY_ASK)), setup={
        **IDENTITY, "config": {"greeting": IDENTITY_ASK}, "state": {"_pending_greeting": True}},
         events=(frame(80, "pipeline_start"),)),
    fixed("stale_measurement_before_marker", VOUCHER, setup={"state": MARKED, "notice_delay": {1: 200}},
          events=(cut_report(50, [.8, 1, 2]), frame(250, "bot_start"), frame(400, "start"))),
    Case("queued_opening_uses_rendered_text", setup={
        **PREFETCH, "opening": LONG_INTRO, "state": {"_last_bot_reply": "Hi.", "_flow_answer_contract": True}},
         events=EAGER),
    fixed("opening_setup_already_consumed", "Open today.", setup={"state": {
        "_queuing_opening_greeting": True, "_opening_greeting": None, "_reply_marker_pushed": True}}),
])

CASES.append(Case("rewind_workflow_on_early_barge", setup={
    "state": {**MARKED, "_flow_answer_contract": True, "_open_turn.text": QUERY,
              "_open_turn.workflow": ("booking", None, QUERY), "_open_turn.workflow_committed": True}},
    events=(frame(10, "bot_start"), frame(20, "start"))))
