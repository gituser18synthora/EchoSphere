"""Conversation inputs in milliseconds from call start."""
from dataclasses import dataclass, field


@dataclass
class Case:
    name: str
    events: list
    end: int
    bot: str = "plain"
    streams: tuple = ()
    setup: dict = field(default_factory=dict)


ANSWER = {"scope": "in_scope", "confidence": .95, "next_action": "answer"}


def final(at, text):
    return at, "final", {"text": text}


CASES = [
    Case("plain_two_turns", [
        final(0, "दुकान कब खुलती है"), (2000, "bot_start", {}), (4000, "bot_stop", {}),
        final(6000, "और रविवार को"),
    ], 12000, streams=([(40, "नौ बजे "), (60, "खुलती है।")], [(40, "रविवार को बंद है।")]),
         setup={"responses": [(120, ANSWER), (120, ANSWER)]}),
]

CONTINUE = dict(ANSWER, next_action="continue_workflow")
QUESTION = dict(ANSWER, signal="question")
CONFIRMED = dict(CONTINUE, intent="identity_confirmation", decision="confirmed")
UNCLEAR = dict(ANSWER, intent="identity_confirmation", decision="ambiguous",
               next_action="ask_identity_confirmation")
PAID = dict(ANSWER, intent="already_paid", signal="already_paid")
OFF_GOAL = dict(ANSWER, scope="out_of_scope", next_action="redirect_to_goal")
WRONG = dict(OFF_GOAL, next_action="end_call", signal="wrong_person", decision="unrelated")
BOOK = {"name": "booking", "samples": ["कमरा बुक करना है"], "route": "workflow:booking"}
PAYMENT = {"name": "already_paid", "route": "tool:payment_status"}
ACCOUNT = {"name": "amount_query", "route": "tool:account_lookup"}
VERIFIED = {"customer_verified": True}
IDENTITY = "क्या मेरी बात Ramesh Kumar जी से हो रही है?"
BOOKING = "मुझे कमरा बुक करना है"
DATE_ASK = "किस तारीख के लिए?"
CLOSED = "आपका कमरा बुक हो गया। धन्यवाद।"
DETAILS = "पहले बताइए किराया कितना है"
CLAIM = "मैंने कल ही यूपीआई से payment कर दिया था"
GOOD = {"ok": True, "status": "ok", "mapped": {"payment_status": "paid"}}
FAILED = {"ok": False, "status": "error", "error": "lookup unavailable"}
FEES = "किराया दो हज़ार है।"
REPLY = "जी, मैं आपकी सहायता कर सकती हूँ।"
SPEC = {"llm": {"provider": "openai", "model": "test", "settings": {"speculative_reply": True}}}
SURVEY = {"endCall": {"enabled": True}, "goals": [{"id": "feedback", "description": "Collect feedback."}]}


def step(reply=DATE_ASK, done=False, **extra):
    return dict({"reply": reply, "done": done, "status": "done" if done else "collecting",
                 "offScript": False, "source": "definition", "workflowId": "wf-booking",
                 "trace": [{"node": "booking"}], "slots": {}, "signal": None,
                 "nodePrompt": "" if done else reply}, **extra)


def conversation(name, texts, *, decisions=None, replies=None, bot="plain", events=None,
                 end=None, greeting=None, steps=(), **setup):
    """Successive caller finals, with a playout interval between turns."""
    if decisions is None:
        decisions = [ANSWER] * len(texts)
    if replies is None:
        replies = [REPLY] * len(texts)
    start = 3200 if greeting else 0
    if events is None:
        events = []
        for index, text in enumerate(texts):
            at = start + 4200 * index
            events.append(final(at, text))
            if index < len(texts) - 1:
                events.extend([(at + 850, "bot_start", {}), (at + 2250, "bot_stop", {})])
    if greeting:
        setup["config"] = {**setup.get("config", {}), "greeting": greeting}
        events = [(0, "pipeline_start", {}), (10, "speak_greeting", {}),
                  (120, "bot_start", {}), (2900, "bot_stop", {}),
                  (2950, "greeting", {"marker": 1})] + events
    if steps:
        setup["handle_turn_detailed"] = [item if isinstance(item, tuple) else (80, item) for item in steps]
    if bot == "workflow":
        setup.setdefault("intents", [BOOK])
        setup.setdefault("call_control_target", [(20, None)])
    setup["responses"] = [item if isinstance(item, tuple) else (120, item) for item in decisions]
    streams = tuple([(40, reply)] if isinstance(reply, str) else reply for reply in replies)
    return Case(name, events, events[-1][0] + 2600 if end is None else end,
                bot=bot, streams=streams, setup=setup)


def workflow(name, texts=(), results=(), **options):
    decisions = options.pop("decisions", [CONTINUE] * (len(texts) + 1))
    return conversation(name, [BOOKING, *texts], decisions=decisions, bot="workflow",
                        steps=[step(), *results], **options)


CASES.extend([
    conversation("opening_then_turn", ["दुकान कब खुलती है"], greeting="नमस्ते। आप कैसे हैं?"),
    conversation("soft_hello_over_opening", [], config={"greeting": IDENTITY},
                 events=[(0, "pipeline_start", {}), (10, "speak_greeting", {}), final(300, "हेलो")]),
    conversation("answering_machine", ["Please leave a message after the beep."]),
    conversation("hold_and_return", ["दुकान कब खुलती है", "एक मिनट रुकिए", "हाँ", "रविवार को खुली है क्या"],
                 decisions=[ANSWER, dict(ANSWER, signal="hold"), ANSWER, QUESTION]),
    conversation("request_transfer", ["अधिकारी से बात करनी है", "दूसरे अधिकारी से बात करनी है"],
                 intents=[{"name": "operator", "route": "handoff"}], decisions=[dict(ANSWER, intent="operator")] * 2),
    conversation("repeat_request", ["कृपया फिर से बोलिए"]),
    conversation("do_not_call", ["मुझे दोबारा कॉल मत करना"]),
    conversation("goal_goodbye", ["Nahi, main Gaurav nahi hoon."], decisions=[WRONG], goal_policy=SURVEY),
    conversation("off_goal_question", ["एक गाना सुनाइए"], decisions=[OFF_GOAL]),
    conversation("direct_answer", ["दुकान कब खुलती है"], decisions=[dict(ANSWER, response_text="दुकान नौ बजे खुलती है।")]),
    conversation("plain_clarify", ["hmm"], decisions=[None, None]),
    conversation("plain_identity_confirm", ["अरे भाई मैं ही तो हूँ"], greeting=IDENTITY, decisions=[CONFIRMED]),
    conversation("plain_identity_deny", ["मेरी बात समझिए मैं सुरेश हूँ"], greeting=IDENTITY,
                 decisions=[dict(CONFIRMED, decision="denied")]),
    conversation("plain_identity_ladder", ["सुनिए कौन है उधर", "फिर बताइए", "कौन पूछ रहा है", "क्यों पूछ रहे हैं"],
                 greeting=IDENTITY, decisions=[UNCLEAR] * 4),
    conversation("guardrail_card_number", ["My card number is 4111 1111 1111 1111"]),
    conversation("collections_confirmed", ["हाँ, मैं बोल रहा हूँ", CLAIM], bot="collections",
                 greeting=IDENTITY, decisions=[PAID, PAID], replies=[FEES, "कृपया transaction number बताइए।"]),
    conversation("collections_tool_verified", [CLAIM], bot="collections", intents=[PAYMENT],
                 customer=VERIFIED, decisions=[PAID], execute=[(300, GOOD)]),
    conversation("collections_tool_failed", [CLAIM], bot="collections", intents=[PAYMENT],
                 customer=VERIFIED, decisions=[PAID], execute=[(300, FAILED)]),
    conversation("collections_ask_amount", ["हाँ, मैं बोल रहा हूँ", "कितना payment करना है?"], greeting=IDENTITY, bot="collections",
                 intents=[ACCOUNT], customer=VERIFIED, decisions=[QUESTION],
                 execute=[(220, {"ok": True, "status": "ok", "mapped": {"overdue_amount": 5370}})] * 2),
    conversation("collections_reference", [CLAIM, "एक दो तीन चार पांच छह सात आठ नौ शून्य एक दो"],
                 bot="collections", customer=VERIFIED, intents=[PAYMENT],
                 decisions=[PAID, ANSWER], execute=[(80, FAILED), (120, GOOD)]),
    conversation("collections_model_down", ["हाँ, मैं बोल रहा हूँ", CLAIM], bot="collections",
                 greeting=IDENTITY, decisions=[None] * 4),
    conversation("policy_off_goal", ["मुझे एक चुटकुला सुनाओ"], decisions=[OFF_GOAL],
                 bot="collections", customer=VERIFIED),
    conversation("policy_agent_offer", ["जी हाँ"], greeting="क्या मैं आपको हमारे agent से connect कर दूँ?",
                 decisions=[dict(ANSWER, signal="affirm")], bot="collections", customer=VERIFIED),
    conversation("policy_wrong_party", ["नहीं, मेरा नाम सुरेश है, गलत नंबर है"], greeting=IDENTITY,
                 bot="collections", decisions=[dict(CONFIRMED, decision="denied", signal="wrong_person")]),
    workflow("workflow_entered"),
    workflow("workflow_completed", ["कल के लिए"], [step(CLOSED, done=True)]),
    workflow("workflow_closing_ack", ["कल के लिए", "ठीक है धन्यवाद"], [step(CLOSED, done=True)]),
    workflow("workflow_off_script", [DETAILS], [step("", offScript=True, trace=[], nodePrompt=DATE_ASK)],
             decisions=[CONTINUE, dict(CONTINUE, signal="question")], replies=[FEES]),
    workflow("workflow_service_error", ["कल के लिए"], [step("", status="error", trace=[])]),
    workflow("workflow_service_raises", ["कल के लिए"], [{"raise": "workflow unavailable"}]),
    workflow("workflow_dnc_declared", ["मुझे दोबारा कॉल मत करना"], [step(CLOSED, done=True)],
             call_control_target=[(10, "declined")]),
    workflow("workflow_dnc_default", ["मुझे दोबारा कॉल मत करना"]),
    conversation("cut_during_decision", [], decisions=[(300, ANSWER), ANSWER],
                 replies=[REPLY], events=[final(0, "दुकान कब"), (60, "start", {}),
                                         final(400, "खुलती है बताइए"), (420, "stop", {})]),
    conversation("cut_during_workflow", [], bot="workflow", decisions=[CONTINUE] * 4,
                 steps=[step(), (400, step(CLOSED, done=True)), step("परसों के लिए बुक हो गया।", done=True)],
                 rollback_last_turn=[(20, True)], events=[final(0, BOOKING), (1500, "bot_start", {}),
                     (3000, "bot_stop", {}), final(5000, "कल के"), (5300, "start", {}),
                     final(5700, "लिए नहीं परसों के लिए"), (5720, "stop", {})]),
    conversation("cut_during_tool", [], bot="collections", intents=[PAYMENT], customer=VERIFIED,
                 decisions=[PAID, PAID], replies=[REPLY], execute=[(500, GOOD), (80, FAILED)],
                 events=[final(0, CLAIM), (300, "start", {}), final(550, "लेकिन रसीद नहीं मिली"), (570, "stop", {})]),
    conversation("cut_during_stream", [], decisions=[ANSWER] * 3, replies=[[(700, REPLY)], FEES],
                 events=[final(0, "बताइए आपकी दुकान कितने बजे"), (300, "start", {}), final(600, "खुलती है बताइए"), (620, "stop", {})]),
])

for name, text, decision, options in [
    ("keep", "बहुत अच्छी लगी", ANSWER, {}),
    ("scope", "एक गाना सुनाओ", OFF_GOAL, {}),
    ("hold", "मुझे थोड़ा समय चाहिए", dict(ANSWER, signal="hold"), {}),
    ("route", "मुझे जानकारी चाहिए", dict(ANSWER, intent="booking", next_action="continue_workflow"),
     {"bot": "workflow", "steps": [step()]}),
    ("goal_close", "मेरी बात सुनिए", WRONG, {"goal_policy": SURVEY}),
]:
    CASES.append(conversation("speculation_" + name, [text], decisions=[decision],
                              config=SPEC, replies=[REPLY, FEES], **options))

for name, text in [("presence", "हाँ सुन रहा हूँ"), ("business", "दुकान कब खुलेगी")]:
    CASES.append(conversation("hearing_probe_" + name, [], greeting=DATE_ASK,
                              decisions=[ANSWER], replies=[REPLY], events=[final(19000, text)]))

OPTIONS = [{"id": "yes", "meaning": "needs service"}, {"id": "no", "meaning": "does not need service"}]
ASK = step("क्या आपको service की requirement है?", awaitingOptions=OPTIONS,
           awaitingSignals=["affirm", "refusal"], awaitingEdges=[])
DONE = step("आपकी service request cancel हो गई। समय देने के लिए धन्यवाद।", done=True,
            slots={"outcome": "cancel_no_service"}, terminalSetSlots=["outcome"],
            answeredOption="no", turnSideEffects=False, closingFollowups=2)
for name, text, answer, result, rollback in [
    ("reaffirm", "haan nahi chahiye ab", dict(CONTINUE, option="no"), [], []),
    ("reopen", "नहीं नहीं, cancel मत करो, मुझे service चाहिए", dict(CONTINUE, option="yes"), [step()], [(40, True)]),
    ("rollback_refused", "नहीं नहीं, cancel मत करो, मुझे service चाहिए", dict(CONTINUE, option="yes"), [], [(40, False)]),
    ("outcome_question", "अब मेरी request का क्या होगा?", QUESTION, [], []),
    ("same_intent", BOOKING, dict(CONTINUE, intent="booking"), [], []),
]:
    CASES.append(conversation("terminal_" + name, [BOOKING, "service नहीं चाहिए", text], bot="workflow",
                              steps=[ASK, DONE, *result], rollback_last_turn=rollback,
                              decisions=[CONTINUE, dict(CONTINUE, option="no"), answer],
                              replies=["आपकी request cancel हो गई है।", REPLY]))

OFF_SCRIPT = step("", offScript=True, trace=[], nodePrompt=DATE_ASK)
OWN_FACT = "What is my check-in date?"
VERIFY_STEP = step("What else can I help you with?", slots={"customer_verified": True,
                                                           "check_in_date": "2027-01-15"})
AMBIGUOUS = dict(CONTINUE, needs_clarification=True, decision="ambiguous")
OPEN_INTENT = {"name": "opening_confirmation", "samples": ["haan"], "route": "workflow:booking",
               "confidence_threshold": .7, "fallback_behavior": "clarify"}
CONTEXT_ASK = dict(QUESTION, context_question=True, needs_clarification=True)
KB = {"used_knowledge_base": True, "answerable": True, "confidence": .9,
      "kb_ids": ["hours"], "sources": [{"kb_id": "hours", "document_id": "hours-doc",
      "document_name": "Office hours", "chunk_index": 0, "chunk_id": "open", "score": .9, "text": FEES}]}

CASES.extend([
    conversation("verified_facts_during_workflow", [BOOKING, OWN_FACT], bot="workflow",
                 steps=[VERIFY_STEP], context={"customer_verified": False}, decisions=[CONTINUE, QUESTION]),
    conversation("context_question_clarified", [BOOKING, "उसका क्या मतलब है?", "मैं check-in की तारीख पूछ रहा हूँ"],
                 bot="workflow", steps=[step(), OFF_SCRIPT, OFF_SCRIPT],
                 decisions=[CONTINUE, CONTEXT_ASK, dict(QUESTION, context_question=True)],
                 replies=["आप किस तारीख की बात कर रहे हैं?", "आपका check-in शुक्रवार को है।"]),
    workflow("workflow_knowledge_question", [DETAILS], [OFF_SCRIPT], config={"kb_ids": ["hours"]},
             decisions=[CONTINUE, QUESTION], search=[(30, KB)] * 3, replies=[FEES]),
    conversation("workflow_ambiguous_answer", [BOOKING, "Possibly sometime next week"], bot="workflow",
                 steps=[step(awaitingAsk={"kind": "date", "options": []}), step()],
                 decisions=[CONTINUE, AMBIGUOUS]),
    conversation("terminal_new_workflow", [BOOKING, "कल के लिए", "टिकट वापस करना है"], bot="workflow",
                 intents=[BOOK, {"name": "refund", "route": "workflow:refund"}],
                 steps=[step(), step(CLOSED, done=True), step("किस टिकट को वापस करना है?")],
                 decisions=[CONTINUE, CONTINUE, dict(CONTINUE, intent="refund")],
                 call_control_target=[(10, None)] * 2),
    conversation("opening_needs_reprompt", ["I was in the kitchen"], bot="workflow",
                 greeting="Are you available for a brief survey?", intents=[OPEN_INTENT],
                 decisions=[ANSWER], steps=[step()]),
    conversation("opening_resume", ["मेरी बात सुन लीजिए"], config={"greeting": "Can we discuss the booking?"},
                 intents=[{**OPEN_INTENT, "fallback_behavior": "chat"}], decisions=[dict(ANSWER, signal="affirm")]),
    conversation("identifier_starts_and_ends", [BOOKING, "seven zero zero one zero zero two"],
                 bot="workflow", steps=[step("Please say your order number.", awaitingIdentifier={
                     "node": "reference", "variable": "order_ref", "entity": {"name": "order_ref", "dataType": "text", "regexPattern": r"([0-9]{7})"}}),
                     step("Thank you.", slots={"order_ref": "7001002"})], decisions=[CONTINUE, CONTINUE],
                 audio_gate=True),
    conversation("audible_before_next_final", [], decisions=[ANSWER] * 3, replies=[REPLY, FEES],
                 events=[final(0, "बताइए आपकी दुकान कितने बजे"), (400, "bot_start", {}), (1300, "bot_stop", {}),
                         final(1600, "खुलती है बताइए")]),
    conversation("queued_before_next_final", [], decisions=[ANSWER] * 3, replies=[REPLY, FEES],
                 events=[final(0, "बताइए आपकी दुकान कितने बजे"), (420, "start", {}),
                         final(600, "खुलती है बताइए"), (620, "stop", {})]),
    conversation("too_short_with_policy", ["हम्म"], bot="collections", decisions=[None, None]),
])
for name, accepted in [("yes", "confirmed"), ("no", "denied")]:
    CASES.append(conversation("workflow_identity_" + name, [BOOKING, "मेरी बात सुन रहे हैं"],
                 bot="workflow", steps=[step(IDENTITY, awaitingAsk={"kind": "options", "confirmationRole": "identity", "options": []}),
                     step("धन्यवाद।", identityConfirmation={"outcome": accepted, "node": "who",
                                                          "variable": "customer_verified"})],
                 decisions=[CONTINUE, dict(CONFIRMED, decision=accepted)]))
for name, text in [("yes", "हाँ"), ("no", "नहीं"), ("substantive", "मुझे शुक्रवार को जाना है")]:
    CASES.append(conversation("unheard_" + name, [], bot="workflow",
                 steps=[step(spokenNodes=["booking_date"]), step()], decisions=[CONTINUE] * 3,
                 constructor={"unheard_reply_guard": True}, rollback_last_turn=[(25, True)],
                 events=[final(0, BOOKING), (800, "bot_start", {}), (1000, "bot_stop", {}),
                         (1100, "tts_complete", {"marker": 1, "failed": True}), final(3200, text)]))
for name, signal, direct in [("instruction", None, False), ("instruction_direct", None, True),
                              ("force", "question", False), ("force_direct", "question", True)]:
    decision = dict(ANSWER, signal=signal)
    if direct:
        decision["response_text"] = "जी, बोलिए।"
    CASES.append(conversation("verified_" + name, ["हाँ, मैं बोल रहा हूँ", "मेरी बात सुनिए"],
                              bot="collections", greeting=IDENTITY, decisions=[decision]))
CASES.append(conversation("policy_script_direct", ["हाँ, मैं बोल रहा हूँ", CLAIM],
                          bot="collections", greeting=IDENTITY, decisions=[
                              dict(PAID, next_action="request_slot_value", response_text="कृपया नंबर बताइए।")]))


CASES.append(conversation("callback_pending_when_identity_ladder_ends",
    ["दूसरी बार कॉल करना", "किसकी बात हो रही है", "यह क्या पूछ रहे हैं", "किसको ढूंढ रहे हैं",
     "समझ नहीं आया फिर बताइए"], bot="collections",
    decisions=[dict(ANSWER, signal="callback"), *([UNCLEAR] * 4)], replies=[IDENTITY, REPLY]))

CORRECT = "यह booking मेरी नहीं थी"
CORRECTION = dict(ANSWER, correction={"evidence": CORRECT, "slots": ["outcome"]})
CASES.extend([
    conversation("policy_action_rejected", [CLAIM], bot="collections", decisions=[PAID],
                 pending_without_reference=True),
    conversation("policy_clarify_after_verification", ["हाँ, मैं बोल रहा हूँ", "hm"],
                 bot="collections", greeting=IDENTITY, decisions=[None, None]),
    conversation("classified_hangup", ["आप इस बातचीत को समाप्त कर दीजिए"],
                 intents=[{"name": "end_survey", "route": "hangup"}], decisions=[dict(ANSWER, intent="end_survey")]),
    conversation("terminal_correction_after_action", [BOOKING, "कल के लिए", CORRECT], bot="workflow",
                 steps=[step(), {**DONE, "turnSideEffects": True}],
                 decisions=[CONTINUE, CONTINUE, CORRECTION]),
    conversation("guardrail_blocks_before_decision", ["my card number is 4111 1111 1111 1111"],
                 guard_rules=[{"code": "payment_collection_restriction", "name": "Payment collection restriction",
                               "action": "block", "category": "Compliance"}]),
    conversation("pickup_after_playout", ["हेलो जी"], greeting=IDENTITY),
    conversation("pickup_after_cut", [], config={"greeting": IDENTITY}, decisions=[ANSWER], events=[
        (0, "pipeline_start", {}), (10, "speak_greeting", {}), (110, "bot_start", {}), (450, "start", {}),
        (500, "interrupt", {}), (520, "tts_cut", {"marker": 1}), (550, "bot_stop", {}),
        final(760, "हेलो जी"), (800, "stop", {})]),
    conversation("clarify_fragment_continues", [], decisions=[ANSWER] * 3, replies=[REPLY],
                 events=[final(0, "दुकान कब"), (260, "start", {}),
                         final(530, "खुलती है बताइए"), (550, "stop", {})]),
])
