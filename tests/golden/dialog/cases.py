"""Conversation inputs in milliseconds from call start."""
from dataclasses import dataclass, field

from voice_runtime.identity_confirmation import identity_reask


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
                 end=None, greeting=None, steps=(), closing_token=None, **setup):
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
    if end is None:
        end = events[-1][0] + 2600
    if closing_token is not None:
        events = [*events, (events[-1][0] + 1600, "closing_played", {"token": closing_token})]
    return Case(name, events, end,
                bot=bot, streams=streams, setup=setup)


def announced_transfer(request, later):
    """A transfer request whose announcement plays out (the transport's
    receipt for fence 1), then the caller speaks again."""
    return [final(0, request), (850, "bot_start", {}), (2250, "bot_stop", {}),
            (2260, "closing_played", {"token": 1}), final(4200, later)]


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
                 intents=[{"name": "operator", "route": "handoff"}], decisions=[dict(ANSWER, intent="operator")] * 2,
                 events=announced_transfer("अधिकारी से बात करनी है", "दूसरे अधिकारी से बात करनी है")),
    conversation("repeat_request", ["कृपया फिर से बोलिए"]),
    conversation("do_not_call", ["मुझे दोबारा कॉल मत करना"], closing_token=1),
    conversation("goal_goodbye", ["Nahi, main Gaurav nahi hoon."], decisions=[WRONG], goal_policy=SURVEY, closing_token=1),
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
                 customer=VERIFIED, decisions=[PAID], execute=[(300, GOOD)], closing_token=1),
    conversation("collections_tool_failed", [CLAIM], bot="collections", intents=[PAYMENT],
                 customer=VERIFIED, decisions=[PAID], execute=[(300, FAILED)]),
    conversation("collections_ask_amount", ["हाँ, मैं बोल रहा हूँ", "कितना payment करना है?"], greeting=IDENTITY, bot="collections",
                 intents=[ACCOUNT], customer=VERIFIED, decisions=[QUESTION],
                 execute=[(220, {"ok": True, "status": "ok", "mapped": {"overdue_amount": 5370}})] * 2),
    conversation("collections_reference", [CLAIM, "एक दो तीन चार पांच छह सात आठ नौ शून्य एक दो"],
                 bot="collections", customer=VERIFIED, intents=[PAYMENT],
                 decisions=[PAID, ANSWER], execute=[(80, FAILED), (120, GOOD)], closing_token=1),
    conversation("collections_model_down", ["हाँ, मैं बोल रहा हूँ", CLAIM], bot="collections",
                 greeting=IDENTITY, decisions=[None] * 4),
    conversation("policy_off_goal", ["मुझे एक चुटकुला सुनाओ"], decisions=[OFF_GOAL],
                 bot="collections", customer=VERIFIED),
    conversation("policy_agent_offer", ["जी हाँ"], greeting="क्या मैं आपको हमारे agent से connect कर दूँ?",
                 decisions=[dict(ANSWER, signal="affirm")], bot="collections", customer=VERIFIED),
    conversation("policy_wrong_party", ["नहीं, मेरा नाम सुरेश है, गलत नंबर है"], greeting=IDENTITY,
                 bot="collections", decisions=[dict(CONFIRMED, decision="denied", signal="wrong_person")], closing_token=1),
    workflow("workflow_entered"),
    workflow("workflow_completed", ["कल के लिए"], [step(CLOSED, done=True)]),
    workflow("workflow_closing_ack", ["कल के लिए", "ठीक है धन्यवाद"], [step(CLOSED, done=True)]),
    workflow("workflow_off_script", [DETAILS], [step("", offScript=True, trace=[], nodePrompt=DATE_ASK)],
             decisions=[CONTINUE, dict(CONTINUE, signal="question")], replies=[FEES]),
    workflow("workflow_service_error", ["कल के लिए"], [step("", status="error", trace=[])]),
    workflow("workflow_service_raises", ["कल के लिए"], [{"raise": "workflow unavailable"}]),
    workflow("workflow_dnc_declared", ["मुझे दोबारा कॉल मत करना"], [step(CLOSED, done=True)],
             call_control_target=[(10, "declined")]),
    workflow("workflow_dnc_default", ["मुझे दोबारा कॉल मत करना"], closing_token=1),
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
    ("goal_close", "मेरी बात सुनिए", WRONG, {"goal_policy": SURVEY, "closing_token": 1}),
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
                 pending_without_reference=True, closing_token=1),
    conversation("policy_clarify_after_verification", ["हाँ, मैं बोल रहा हूँ", "hm"],
                 bot="collections", greeting=IDENTITY, decisions=[None, None]),
    conversation("classified_hangup", ["आप इस बातचीत को समाप्त कर दीजिए"],
                 intents=[{"name": "end_survey", "route": "hangup"}], decisions=[dict(ANSWER, intent="end_survey")], closing_token=1),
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

# Boundaries left indistinguishable by the first conversations.
CHECK = {"name": "ticket_status", "route": "tool:status"}
CASUAL = {"name": "conversation", "route": "", "samples": ["feedback dena hai"]}
TICKET = dict(ANSWER, intent="ticket_status")
STATUS = {"ok": True, "status": "ok", "mapped": {"ticket": "ready"}}
SPEECH = {"enabled": True, "filler_words": True, "tool_ack_probability": 1.,
          "self_correction": True, "self_correction_probability": 1.}
VOICEMAIL = "Please leave a message after the beep."
ENTRY = dict(ANSWER, intent="conversation", signal="affirm")
ENTRY_OPTS = {"intents": [{**OPEN_INTENT, "fallback_behavior": "chat"}, CASUAL],
              "config": {"greeting": "Can we discuss the booking?"}}
for name, extras in [
    ("resume", {}), ("slot", {"slots": {"guest": {"status": "provided", "value": "Ana"}}}),
    ("tool", {"tool_request": "lookup"}), ("off_goal", {"scope": "out_of_scope"}),
    ("no_signal", {"signal": None}),
]:
    CASES.append(conversation("opening_confirmation_" + name, ["मेरी बात सुन लीजिए"],
                              decisions=[{**ENTRY, **extras}], **ENTRY_OPTS))
for name, decision in [
    ("moderate_confidence", dict(CONFIRMED, confidence=.7)),
    ("needs_clarification", dict(CONFIRMED, needs_clarification=True)),
    ("other_decision", dict(CONTINUE, decision="unrelated")),
    ("no_decision", None),
    ("unbound_deny", dict(CONFIRMED, decision="denied")),
    ("unbound_confirm", CONFIRMED),
]:
    CASES.append(conversation("workflow_identity_gate_" + name, [BOOKING, "मेरी बात ठीक से सुनिए"],
                 bot="workflow", steps=[step("एक बात और बताइए", awaitingAsk={
                     "kind": "choice", "confirmationRole": "identity", "options": ["हाँ", "नहीं"]}),
                     step("धन्यवाद।", identityGateEncountered=True)],
                 decisions=[CONTINUE, decision, ANSWER]))
for name, decision in [
    ("unrelated", dict(ANSWER, decision="unrelated", next_action="clarify")),
    ("needs_clarification", dict(ANSWER, decision="needs_clarification", next_action="clarify")),
    ("action_answer", dict(UNCLEAR, next_action="answer")),
    ("failed", None),
]:
    CASES.append(conversation("identity_question_" + name, ["सही से सुनिए मेरी बात"],
                              greeting=IDENTITY, decisions=[decision, ANSWER]))
CASES.extend([
    conversation("strict_identity_reask", ["बोलिए", "बोलिए जी", "जी बताइए", "हाँ बोलिए", "जी बोलिए"],
                 greeting=IDENTITY, identity_mode="strict", decisions=[UNCLEAR] * 6),
    conversation("identity_denial_outside_question", ["यह मेरा सवाल था"], decisions=[dict(CONFIRMED, decision="denied")]),
    conversation("identity_confirm_outside_question", ["यह मेरा सवाल था"], decisions=[CONFIRMED]),
    conversation("slow_generic_lookup", ["मुझे आवेदन की स्थिति बताइए"], intents=[CHECK], decisions=[TICKET],
                 execute=[(400, STATUS)], naturalness=SPEECH, speaker=True),
    conversation("speculation_generic_lookup", ["मुझे आवेदन की स्थिति बताइए"], intents=[CHECK], decisions=[TICKET],
                 execute=[(400, STATUS)], config=SPEC, replies=[REPLY, FEES], naturalness=SPEECH),
    conversation("generic_tool_on_financial_signal", ["कृपया मेरी बात सुनिए"], intents=[PAYMENT],
                 decisions=[dict(PAID, intent=None)], execute=[(150, GOOD)], naturalness=SPEECH),
    conversation("direct_uses_no_template_expansion", ["मुझे जवाब चाहिए"],
                 decisions=[dict(ANSWER, response_text="जी, मेरा नाम {{name}} है।")],
                 context={"name": "Mira"}, naturalness=SPEECH),
    conversation("classified_direct_intent", ["feedback dena hai"], intents=[CASUAL],
                 decisions=[dict(ANSWER, intent="conversation", response_text="जी, मेरा नाम {{name}} है।")],
                 context={"name": "Mira"}),
    conversation("caller_level_at_identity", ["हाँ जी मैं ही बोल रहा हूँ", "मेरी बात सुनिए"],
                 greeting=IDENTITY, bot="collections", audio_gate=True, caller_level=True, decisions=[ANSWER]),
    conversation("machine_after_verified_identity", ["हाँ जी मैं ही बोल रहा हूँ", VOICEMAIL],
                 greeting=IDENTITY, decisions=[CONFIRMED, ANSWER]),
    conversation("machine_in_active_workflow", [BOOKING, VOICEMAIL], bot="workflow",
                 steps=[step(), step()], decisions=[CONTINUE, CONTINUE]),
    conversation("machine_after_workflow", [BOOKING, "कल के लिए", VOICEMAIL], bot="workflow",
                 steps=[step(), step(CLOSED, done=True)], decisions=[CONTINUE, CONTINUE, QUESTION]),
    conversation("plain_without_context", ["कृपया मेरी बात सुनिए"], no_context=True),
    conversation("workflow_without_context", [BOOKING, OWN_FACT], bot="workflow", no_context=True,
                 steps=[step(), step()], decisions=[CONTINUE, QUESTION]),
    conversation("workflow_fact_without_verification", [BOOKING, OWN_FACT], bot="workflow",
                 context={"check_in_date": "2027-01-15"}, steps=[step(), step()], decisions=[CONTINUE, QUESTION]),
    conversation("verified_workflow_nonfact", [BOOKING, "मुझे इस विषय में जानकारी दीजिए"], bot="workflow",
                 context={"customer_verified": False}, steps=[VERIFY_STEP, step()], decisions=[CONTINUE, QUESTION]),
    conversation("verified_context_intent", [BOOKING, OWN_FACT], bot="workflow", intents=[BOOK, CASUAL],
                 context={"customer_verified": False}, steps=[VERIFY_STEP],
                 decisions=[CONTINUE, dict(QUESTION, intent="conversation")]),
    conversation("reopened_workflow_answers_again", [BOOKING, "कल के लिए", "दूसरे दिन के लिए बुक कीजिए"],
                 bot="workflow", steps=[ASK, DONE, step()], rollback_last_turn=[(20, True)],
                 decisions=[CONTINUE, dict(CONTINUE, option="no"), dict(CONTINUE, option="yes")]),
    conversation("completed_workflow_id_route", [BOOKING, "कल के लिए", "मेरी booking बताइए"], bot="workflow",
                 intents=[BOOK, {"name": "check_booking", "route": "workflow:wf-booking"}],
                 steps=[step(), step(CLOSED, done=True)], decisions=[CONTINUE, CONTINUE,
                     dict(QUESTION, intent="check_booking", next_action="answer_from_knowledge")]),
    conversation("terminal_correction_binds_tool", [BOOKING, "कल के लिए", CORRECT], bot="workflow",
                 intents=[BOOK, CHECK], steps=[step(), {**DONE, "turnSideEffects": True}],
                 decisions=[CONTINUE, CONTINUE, dict(CORRECTION, intent="ticket_status")]),
    conversation("terminal_reaffirm_with_contested_value", [BOOKING, "कल के लिए", CORRECT], bot="workflow",
                 steps=[ASK, DONE], decisions=[CONTINUE, dict(CONTINUE, option="no"), dict(CORRECTION, option="no")]),
    conversation("goal_close_during_workflow", [BOOKING, "मेरी बात सुनिए"], bot="workflow",
                 steps=[step(), step()], decisions=[CONTINUE, WRONG], goal_policy=SURVEY),
    conversation("goal_close_after_workflow", [BOOKING, "कल के लिए", "मेरी बात सुनिए"], bot="workflow",
                 steps=[step(), step(CLOSED, done=True)], decisions=[CONTINUE, CONTINUE, WRONG], goal_policy=SURVEY),
    conversation("goal_close_with_transfer_pending", ["मुझे ऑपरेटर से बात करनी है", "मेरी बात सुनिए"],
                 intents=[{"name": "operator", "route": "handoff"}], goal_policy=SURVEY,
                 decisions=[dict(ANSWER, intent="operator"), WRONG],
                 events=announced_transfer("मुझे ऑपरेटर से बात करनी है", "मेरी बात सुनिए")),
    conversation("goal_close_with_tool", ["मेरी बात सुनिए"], intents=[CHECK], goal_policy=SURVEY,
                 decisions=[dict(WRONG, intent="ticket_status", scope="in_scope")], naturalness=SPEECH, closing_token=1),
    conversation("goal_close_on_hold_is_deferred", ["एक मिनट रुकिए"], goal_policy={"endCall": {
        "enabled": True, "signals": ["wrong_person", "hold"]}},
        decisions=[dict(ANSWER, signal="hold", next_action="end_call")]),
    conversation("speculative_direct_answer", ["बहुत अच्छी लगी"], config=SPEC,
                 decisions=[dict(ANSWER, response_text="जी, बहुत अच्छा।")]),
    conversation("detected_language_differs", [], decisions=[ANSWER], replies=[REPLY],
                 events=[(0, "final", {"text": "Please listen to what I have to say", "language": "en-IN"})]),
    conversation("fallback_intent", ["मुझे जानकारी चाहिए"], intents=[CASUAL], decisions=[None,
                 {"intent": "conversation", "signal": "question", "confidence": .77}]),
    conversation("second_hold_request", ["एक मिनट रुकिए", "मुझे थोड़ा और समय दीजिए"],
                 decisions=[dict(ANSWER, signal="hold")] * 2, constructor={"hold_trust_decision": True}),
    conversation("hearing_probe_business_then_hello", [], greeting=DATE_ASK, decisions=[ANSWER] * 3,
                 replies=[REPLY, FEES], events=[final(19000, "दुकान कब खुलेगी"), (19950, "bot_start", {}),
                     (21000, "bot_stop", {}), final(23000, "हेलो")]),
    conversation("limit_conversation_history", [f"Please check booking for guest number {i}" for i in range(12)],
                 decisions=[dict(ANSWER, response_text="जी, देखती हूँ।")] * 12),
])

FEMALE = {"tts": {"voice_gender": "female", "voice_name": "Ritu"}}
DIRECT = "मैं समझ गया हूँ।"
ID_DATA = {"customer_name": "Ramesh Kumar"}
ASK_ID = step(IDENTITY, awaitingAsk={"kind": "yes_no", "confirmationRole": "identity"})
BOOK_DECISION = dict(CONFIRMED, intent="booking")
STATUS_QUERY = "मुझे आवेदन की स्थिति बताइए"
SHORT = "hm"
for name, decision, greeting, text, kind, extra in [
    ("declared_at_entry", BOOK_DECISION, IDENTITY, "मेरी बात ठीक से सुनिए", "workflow", {}),
    ("policy_at_entry", BOOK_DECISION, IDENTITY, "मेरी बात ठीक से सुनिए", "collections", {"workflows": True}),
    ("without_service", BOOK_DECISION, IDENTITY, "मेरी बात ठीक से सुनिए", "plain", {}),
    ("off_route", CONFIRMED, IDENTITY, "मेरी बात ठीक से सुनिए", "workflow", {}),
    ("without_identity_ask", BOOK_DECISION, DATE_ASK, "मेरी बात ठीक से सुनिए", "workflow", {}),
    ("clarify_route", dict(UNCLEAR, next_action="clarify"), IDENTITY, "hm", "plain", {}),
    ("intent_route", UNCLEAR, IDENTITY, "feedback dena hai", "plain", {}),
]:
    CASES.append(conversation("identity_boundary_" + name, [text], greeting=greeting, decisions=[decision],
                 bot=kind, steps=[step("अगला प्रश्न")], context=ID_DATA, intents=[BOOK, CASUAL],
                 call_control_target=[(20, None)], **extra))

for name, reply in [("translated", "Veuillez confirmer votre nom."), ("unavailable", "")]:
    CASES.append(conversation("identity_reask_" + name, ["सही से सुनिए मेरी बात"], greeting=IDENTITY,
                              context=ID_DATA, config={"language": "fr-FR", "languages": ["fr-FR"]},
                              decisions=[UNCLEAR, reply], replies=[REPLY]))
for name, reply in [("translated", "Can we discuss your booking?"), ("unavailable", "")]:
    CASES.append(conversation("entry_resume_" + name, [], intents=ENTRY_OPTS["intents"],
                              config={"greeting": "क्या हम आपकी बुकिंग पर बात कर सकते हैं?",
                                      "languages": ["hi-IN", "en-IN"]},
                              events=[(0, "final", {"text": "I am here and you have my attention", "language": "en-IN"})],
                              decisions=[ENTRY, reply], replies=[REPLY]))
for name, text, decision, opts in [
    ("intent", "feedback dena hai", dict(ANSWER, signal="hold", intent="conversation"), {"intents": [CASUAL]}),
    ("tool", "status dekhna hai", dict(TICKET, signal="hold"), {"intents": [
        {**CHECK, "samples": ["status dekhna hai"]}], "execute": [(100, STATUS)]}),
    ("knowledge", "office hours kya hain", dict(ANSWER, signal="hold"), {"intents": [
        {"name": "hours", "samples": ["office hours kya hain"], "route": "knowledge"}],
        "config": {"kb_ids": ["hours"]}, "search": [(100, KB)]}),
    ("clarify", SHORT, dict(ANSWER, signal="hold"), {}),
    ("active_workflow", "मुझे थोड़ा समय दीजिए", dict(CONTINUE, signal="hold"), {"bot": "workflow"}),
]:
    active = name == "active_workflow"
    CASES.append(conversation("hold_route_" + name, ([BOOKING] if active else []) + [text],
                 decisions=([CONTINUE] if active else []) + [decision], steps=[step()] if active else [],
                 constructor={"hold_trust_decision": True}, **opts))
for name, second, policy in [("instruction", None, True), ("force", "question", True), ("plain", None, False)]:
    first = ["हाँ जी मैं बोल रहा हूँ"] if policy else []
    CASES.append(conversation("authored_gender_" + name, first + ["मैं आपसे बात करना चाहता हूँ"],
                 bot="collections" if policy else "plain", greeting=IDENTITY if policy else None,
                 decisions=[dict(ANSWER, signal=second, response_text=DIRECT)], config=FEMALE))
CASES.extend([
    conversation("authored_gender_script", ["हाँ जी मैं बोल रहा हूँ", CLAIM], greeting=IDENTITY,
                 bot="collections", config=FEMALE, decisions=[dict(PAID, next_action="request_slot_value",
                 response_text="मैं समझ गया हूँ। कृपया नंबर बताइए।")]),
    conversation("audible_check_before_lookup", [STATUS_QUERY], intents=[CHECK], decisions=[TICKET],
                 execute=[(400, STATUS)], naturalness=SPEECH, config=FEMALE),
    conversation("audible_check_before_refresh", ["हाँ जी मैं बोल रहा हूँ", "कितना payment करना है?"],
                 greeting=IDENTITY, bot="collections", intents=[ACCOUNT], decisions=[QUESTION], config=FEMALE,
                 naturalness=SPEECH, execute=[(400, STATUS)]),
    conversation("strict_opening_go_ahead", ["हाँ जी बोलिए।"], greeting=IDENTITY, context=ID_DATA,
                 identity_mode="strict", intents=ENTRY_OPTS["intents"]),
    conversation("nonworkflow_account_dispute", ["हाँ जी मैं बोल रहा हूँ", "मैं यह payment नहीं करूंगा"],
                 intents=[BOOK], bot="collections", workflows=True, greeting=IDENTITY,
                 decisions=[dict(ANSWER, signal="refusal")]),
    conversation("tool_by_signal_after_regular_turn", ["मेरी बात सुनिए"], bot="collections",
                 intents=[PAYMENT], decisions=[ANSWER]),
    conversation("active_workflow_account_question", [BOOKING, "हाँ जी मैं बोल रहा हूँ", "कितना payment करना है?"],
                 bot="collections", intents=[BOOK, ACCOUNT], workflows=True, steps=[ASK_ID, step(), step()],
                 decisions=[CONTINUE, CONFIRMED, QUESTION], call_control_target=[(10, None)]),
    conversation("unverified_baseline_stays_untrusted", ["मुझे यह समझाइए"], bot="collections",
                 audio_gate=True, caller_level=True, decisions=[QUESTION]),
    conversation("terminal_followup_then_thanks", [BOOKING, "कल के लिए", "मेरी request का क्या हुआ?", "धन्यवाद"],
                 bot="workflow", steps=[step(), step(CLOSED, done=True)], decisions=[CONTINUE, CONTINUE, QUESTION, ANSWER],
                 replies=["क्या और जानकारी चाहिए?", REPLY]),
    conversation("reopen_then_new_business_turn", [BOOKING, "कल के लिए", "अब service चाहिए", "शुक्रवार के लिए"],
                 bot="workflow", steps=[ASK, DONE, step(), step()], rollback_last_turn=[(20, True)],
                 decisions=[CONTINUE, dict(CONTINUE, option="no"), dict(CONTINUE, option="yes"), CONTINUE]),
    conversation("ambiguous_workflow_tool_classification", [BOOKING, STATUS_QUERY], bot="workflow",
                 intents=[BOOK, CHECK], steps=[step()], decisions=[CONTINUE, dict(AMBIGUOUS, intent="ticket_status")]),
    conversation("unclear_while_no_question_spoken", [BOOKING, "Possibly next week"], bot="workflow",
                 steps=[step("आपकी बुकिंग तैयार है।", nodePrompt="")], decisions=[CONTINUE, AMBIGUOUS]),
    conversation("unclear_after_implicit_question", [BOOKING, "Possibly next week"], bot="workflow",
                 steps=[step("आप कब जा रहे हैं?", nodePrompt="")], decisions=[CONTINUE, AMBIGUOUS]),
    conversation("goal_close_instead_of_retrieval", ["What are the office opening hours?"], goal_policy=SURVEY,
                 intents=[{"name": "hours", "samples": ["What are the office opening hours?"], "route": "knowledge"}],
                 config={"kb_ids": ["hours"]}, search=[(1400, KB)], decisions=[WRONG], closing_token=1),
    conversation("heard_while_workflow_reply_waits_for_client", [], bot="workflow", decisions=[CONTINUE],
                 steps=[step()], notice_delay={3: 500}, events=[final(0, BOOKING), (280, "bot_start", {})]),
    conversation("closing_fence_then_speech", [], bot="workflow", decisions=[CONTINUE, CONTINUE],
                 steps=[step(), step(CLOSED, done=True)], events=[final(0, BOOKING), (1000, "bot_start", {}),
                     (2500, "bot_stop", {}), final(4000, "कल के लिए"), (5000, "bot_start", {}),
                     (6200, "bot_stop", {}), (6250, "closing_played", {"token": 1}), final(10000, "धन्यवाद")]),
])
for name, text, decision, opts in [
    ("generic_lookup", STATUS_QUERY, TICKET, {"intents": [CHECK], "execute": [(50, STATUS)]}),
    ("account_refresh", "कितना payment करना है?", QUESTION, {"intents": [ACCOUNT], "execute": [(50, STATUS)]}),
    ("payment_reference", "मैंने कल ही 123456789012 से payment किया", PAID,
     {"intents": [PAYMENT], "execute": [(50, FAILED), (40, GOOD)]}),
]:
    account = name == "account_refresh"
    start = 7700 if account else 0
    events = [final(3200, "हाँ जी मैं बोल रहा हूँ"), (4150, "bot_start", {}), (5600, "bot_stop", {})] if account else []
    CASES.append(conversation("hangup_during_" + name, [], bot="plain" if name == "generic_lookup" else "collections",
                 greeting=IDENTITY if account else None, decisions=[(320, decision)], replies=[REPLY, FEES],
                 events=events + [final(start, text), final(start + 175, "call kaat do")],
                 filler_cancel={"hangup": 800}, closing_token=1, **opts))

CASES.extend([
    conversation("discard_unused_workflow_extraction", [BOOKING, OWN_FACT], bot="workflow",
                 steps=[VERIFY_STEP], context={"customer_verified": False}, decisions=[CONTINUE, QUESTION],
                 config={"llm": {"settings": {"parallel_extraction": True}}},
                 start_extraction=[(15, "booking-dates")]),
    conversation("hearing_probe_answer_rewound", [], greeting=DATE_ASK, decisions=[(700, ANSWER), ANSWER],
                 replies=[FEES], events=[final(19000, "मेरी बात ठीक से सुनिए"), (19290, "start", {}),
                     final(19600, "आप सुन रहे हैं"), (19620, "stop", {})]),
    conversation("business_over_greeting_then_hello", ["पहले मुझे अपना परिचय दीजिए", "हेलो जी"], greeting=IDENTITY),
    conversation("classified_hold_over_kb_route", ["pause one moment please"], config={"kb_ids": ["hours"]},
                 intents=[{"name": "hours", "samples": ["pause one moment please"], "route": "knowledge"}],
                 search=[(90, KB)], decisions=[dict(ANSWER, signal="hold", confidence=1)],
                 constructor={"hold_trust_decision": True}),
    conversation("serious_signal_on_later_audio_gap", ["मेरी बात सुनिए", "एक सवाल और पूछना है"],
                 decisions=[dict(ANSWER, signal="complaint"), QUESTION], filler_cancel={}),
    conversation("reset_serious_signal_on_next_turn", ["मेरी बात सुनिए", "फिर मेरी बात सुनिए", "कुछ और बताइए"],
                 decisions=[dict(ANSWER, signal="complaint"), ANSWER, QUESTION], filler_cancel={}),
    conversation("dnc_flow_receives_other_control", [BOOKING, "यह बातचीत समाप्त कर दीजिए"],
                 bot="workflow", steps=[step(), step()], intents=[BOOK, {"name": "finish", "route": "hangup"}],
                 decisions=[CONTINUE, dict(ANSWER, intent="finish")], call_control_target=[(20, "stop-calling")]),
    conversation("gate_report_without_retention", ["दुकान कब खुलेगी"], audio_gate=True),
    conversation("goal_engine_disabled", ["मेरी बात सुनिए"],
                 config={"llm": {"settings": {"goal_engine_enabled": False}}}, decisions=[ANSWER]),
    conversation("context_question_without_ambiguity", [BOOKING, DETAILS], bot="workflow",
                 steps=[step(), OFF_SCRIPT], decisions=[CONTINUE, dict(QUESTION, context_question=True)]),
    conversation("policy_identity_plan_closes_off_goal", ["दूसरी बार कॉल करना", "किसकी बात हो रही है",
                 "यह क्या पूछ रहे हैं", "किसको ढूंढ रहे हैं", "फिर बताइए मेरी बात समझिए"],
                 bot="collections", decisions=[dict(ANSWER, signal="callback"), UNCLEAR, UNCLEAR, UNCLEAR,
                 dict(OFF_GOAL, signal="wrong_person")], replies=[IDENTITY, REPLY], closing_token=1),
    conversation("real_workflow_checkpoint_before_pickup", [BOOKING, "हेलो", "मेरी बात सुनिए"],
                 bot="workflow", steps=[step(), step(), step()], decisions=[CONTINUE] * 3),
])

REQUIRE_ID = {"identity": {"requireConfirmation": True}}
PAYMENT_QUESTION = "कितना payment करना है?"
NOTICED = "यह कॉल रिकॉर्ड की जा रही है। " + IDENTITY
CASES.extend([
    conversation("workflow_context_response_prompt", [BOOKING, DETAILS], bot="workflow",
                 steps=[step(), dict(OFF_SCRIPT, contextResponse=True)], decisions=[CONTINUE, CONTEXT_ASK]),
    conversation("workflow_identity_deferred_to_graph", [BOOKING, "मेरी बात ठीक से सुनिए"], bot="workflow",
                 steps=[ASK_ID, step(identityGateEncountered=True)], decisions=[CONTINUE, CONFIRMED],
                 goal_policy=REQUIRE_ID),
    conversation("generic_goal_identity_required", ["मेरी बात ठीक से सुनिए"], greeting=IDENTITY,
                 decisions=[CONFIRMED], goal_policy=REQUIRE_ID),
    conversation("generic_goal_identity_with_no_workflow", ["मेरी बात ठीक से सुनिए"], bot="workflow",
                 greeting=IDENTITY, decisions=[CONFIRMED], goal_policy=REQUIRE_ID),
    conversation("verified_after_workflow_completed", [BOOKING, OWN_FACT], bot="workflow",
                 steps=[step(CLOSED, done=True, slots={"customer_verified": True, "check_in_date": "2027-01-15"})],
                 context={"customer_verified": False}, decisions=[CONTINUE, QUESTION]),
    conversation("rollback_completed_before_playout", [], bot="workflow", decisions=[CONTINUE] * 4, replies=[REPLY],
                 rollback_last_turn=[(30, True)], steps=[step(), step(CLOSED, done=True), step()],
                 events=[final(0, BOOKING), (1000, "bot_start", {}), (2400, "bot_stop", {}),
                         final(4200, "कल के लिए बुक कीजिए"), (4480, "start", {}),
                         final(4700, "नहीं परसों के लिए"), (4710, "stop", {})]),
    conversation("identity_ambiguous_after_workflow_ask", [BOOKING, "सही से सुनिए मेरी बात"],
                 bot="workflow", steps=[ASK_ID], decisions=[CONTINUE, UNCLEAR]),
    conversation("semantic_out_of_scope_before_policy_close", ["मैं कल वापस बात करूंगा"],
                 bot="collections", decisions=[dict(OFF_GOAL, signal="callback")]),
    conversation("classified_payment_opener_with_notice", ["हाँ मैं बोल रहा हूँ"],
                 bot="collections", greeting=NOTICED),
    conversation("policy_opened_then_workflow_owns_refusal", ["हाँ मैं बोल रहा हूँ", BOOKING, "बाद में देखेंगे"],
                 bot="collections", workflows=True, greeting=IDENTITY, intents=[BOOK],
                 steps=[step(), step()], call_control_target=[(20, None)],
                 decisions=[dict(CONTINUE, intent="booking"), dict(CONTINUE, signal="refusal")]),
    conversation("collection_enters_flow_on_refusal", ["हाँ मैं बोल रहा हूँ", BOOKING], bot="collections",
                 workflows=True, greeting=IDENTITY, intents=[BOOK], steps=[step()], call_control_target=[(20, None)],
                 decisions=[dict(CONTINUE, intent="booking", signal="refusal")]),
    conversation("absent_workflow_on_refusal", ["हाँ मैं बोल रहा हूँ", BOOKING], bot="collections",
                 greeting=IDENTITY, intents=[BOOK], decisions=[dict(CONTINUE, intent="booking", signal="refusal")]),
    conversation("correction_after_reanswerable_question", [BOOKING, "कल के लिए", CORRECT], bot="workflow",
                 steps=[ASK, DONE], decisions=[CONTINUE, dict(CONTINUE, option="no"), CORRECTION]),
    conversation("followup_without_closing_farewell", [BOOKING, "कल के लिए", "मुझे कुछ समझ नहीं आया", "धन्यवाद"],
                 bot="workflow", steps=[step(), DONE], decisions=[CONTINUE, CONTINUE,
                     dict(QUESTION, needs_clarification=True), ANSWER]),
    conversation("context_question_needs_no_clarification", [BOOKING, DETAILS], bot="workflow",
                 steps=[step(), OFF_SCRIPT], decisions=[CONTINUE, dict(QUESTION, context_question=True)]),
    conversation("prompt_tool_floor", ["हाँ मैं बोल रहा हूँ", CLAIM], bot="collections", greeting=IDENTITY,
                 intents=[PAYMENT], execute=[(80, FAILED)], decisions=[PAID]),
    conversation("closing_behind_pending_reply", [], bot="workflow", steps=[step()],
                 decisions=[CONTINUE], notice_delay={2: 650},
                 events=[final(0, BOOKING), (280, "bot_start", {})]),
    conversation("classification_fallback_on_entry", [BOOKING, "कल के लिए", BOOKING], bot="workflow",
                 steps=[step(), step(CLOSED, done=True)], decisions=[CONTINUE, CONTINUE, None, None]),
    conversation("held_by_declared_control", [], intents=[OPEN_INTENT, {"name": "finish", "route": "hangup"}],
                 bot="workflow", greeting=DATE_ASK, call_control_target=[(20, "stop-calling")],
                 events=[final(3200, "कृपया यह बातचीत समाप्त कीजिए")], decisions=[dict(ANSWER, intent="finish")], closing_token=1),
    conversation("decision_fails_then_fast_identity", ["सही से सुनिए मेरी बात", "हाँ मैं ही बोल रहा हूँ"],
                 greeting=IDENTITY, context=ID_DATA, decisions=[None, ANSWER], replies=[IDENTITY, REPLY]),
    conversation("verified_context_without_classification", [BOOKING, OWN_FACT], bot="workflow",
                 context={"customer_verified": False}, steps=[VERIFY_STEP], decisions=[CONTINUE, None, None]),
])



def previously_asked_identity(locale):
    # Authored call scripts can contain several sentences. The ladder counts
    # each identity question separately, including repetitions in one greeting.
    return " ".join(identity_reask(rung, locale, "Ramesh Kumar") for rung in range(3) for _ in range(2))


CASES.extend([
    conversation("evidence_gate_has_no_retention_api", ["मेरी बात सुनिए"], audio_gate="evidence_only"),
    conversation("goal_explained_before_clarify_reask", ["कृपया मेरी बात समझिए"], greeting=IDENTITY,
                 intents=[OPEN_INTENT], decisions=[dict(UNCLEAR, intent=None)], context=ID_DATA),
    conversation("identity_gate_does_not_change_tool_reason", ["status dekhna hai"], greeting=IDENTITY,
                 intents=[{**CHECK, "samples": ["status dekhna hai"]}], decisions=[UNCLEAR],
                 execute=[(30, STATUS)], context=ID_DATA),
    conversation("identity_entry_needs_clarification", ["मेरी बात ठीक से सुनिए"], greeting=IDENTITY,
                 bot="workflow", intents=[BOOK], steps=[step()], decisions=[dict(BOOK_DECISION, needs_clarification=True)]),
    conversation("collections_workflow_identity_owned_by_policy", [BOOKING, "मेरी बात ठीक से सुनिए"],
                 bot="collections", intents=[BOOK], workflows=True, steps=[ASK_ID, step()],
                 call_control_target=[(20, None)], decisions=[CONTINUE, CONFIRMED]),
    conversation("goal_workflow_reopen_route_argument", [BOOKING, "कल के लिए", "नहीं नहीं मुझे service चाहिए"],
                 bot="workflow", steps=[ASK, DONE, step()], rollback_last_turn=[(20, True)], speaker=True,
                 decisions=[CONTINUE, dict(CONTINUE, option="no"), dict(CONTINUE, option="yes")]),
    conversation("unbound_correction_before_workflow", ["मेरी बात समझिए"], decisions=[CORRECTION]),
    conversation("identity_ladder_previously_spoken", ["किससे बात करनी थी"], greeting=previously_asked_identity("hi"),
                 context=ID_DATA, decisions=[UNCLEAR]),
    conversation("identity_ladder_previously_spoken_untranslated", ["Please explain who is calling"],
                 greeting=previously_asked_identity("en"), config={"language": "fr-FR", "languages": ["fr-FR"]},
                 context=ID_DATA, decisions=[UNCLEAR], replies=[REPLY]),
    conversation("terminal_at_late_dispatch", [], bot="workflow", decisions=[CONTINUE, ANSWER, CONTINUE, ANSWER],
                 filler_cancel={}, filler_arm={2: 1300}, steps=[step(), step(CLOSED, done=True), step()],
                 rollback_last_turn=[(10, True)], replies=[REPLY, FEES], events=[final(0, BOOKING),
                    (900, "bot_start", {}), (2200, "bot_stop", {}), final(4100, "धन्यवाद"),
                    final(4500, "कमरा शुक्रवार के लिए बुक कीजिए")]),
    conversation("closing_policy_with_unresolved_followup", [BOOKING, "कल के लिए", "दूसरा खाता देखिए"],
                 bot="collections", workflows=True, intents=[BOOK], call_control_target=[(10, None)],
                 steps=[step(), step(CLOSED, done=True)], decisions=[CONTINUE, CONTINUE,
                    dict(ANSWER, signal="wrong_person")], closing_token=1),
    conversation("context_question_and_ambiguous_gate", [BOOKING, DETAILS], bot="workflow",
                 steps=[step(), OFF_SCRIPT], decisions=[CONTINUE, dict(QUESTION, needs_clarification=True)],
                 intents=[BOOK, {"name": "purpose", "samples": [DETAILS], "context_question": True}]),
    conversation("generated_unspoken_tool_preface", [STATUS_QUERY], intents=[CHECK], decisions=[TICKET],
                 naturalness=SPEECH, config=FEMALE, execute=[(100, STATUS)], notice_delay={2: 200}),
])

CASES.extend([
    conversation("hold_wording_with_sensitive_input", ["hold on my OTP is 123456"]),
    conversation("name_mismatch_on_off_goal_turn", ["my name is Suresh"], bot="collections",
                 decisions=[OFF_GOAL], closing_token=1),
    conversation("policy_opener_with_successful_lookup", ["अरे भाई मैं ही तो हूँ"], bot="collections",
                 greeting=IDENTITY, customer={"recording_notice_required": False}, intents=[CHECK],
                 decisions=[dict(CONFIRMED, intent="ticket_status")], execute=[(70, STATUS)]),
    conversation("verified_policy_before_workflow_identity", ["हाँ मैं बोल रहा हूँ", BOOKING, "मेरी बात ठीक से सुनिए"],
                 bot="collections", greeting=IDENTITY, intents=[BOOK], workflows=True, steps=[ASK_ID, step()],
                 call_control_target=[(10, None)], decisions=[dict(CONTINUE, intent="booking"), CONFIRMED]),
    conversation("goal_close_on_context_fact_in_active_workflow", [BOOKING, OWN_FACT], bot="workflow",
                 context={"customer_verified": False}, steps=[VERIFY_STEP, step()], goal_policy=SURVEY,
                 decisions=[CONTINUE, WRONG]),
    conversation("decision_reply_on_knowledge_route", ["What are the office opening hours?"],
                 intents=[{"name": "hours", "samples": ["What are the office opening hours?"], "route": "knowledge"}],
                 config={"kb_ids": ["hours"]}, search=[(100, KB)],
                 decisions=[dict(ANSWER, intent="hours", response_text="We open at nine.")]),
    conversation("client_wait_at_overlapping_dispatch", [], decisions=[(220, ANSWER), ANSWER, ANSWER, ANSWER, ANSWER],
                 filler_cancel={}, filler_arm={1: 650}, notice_delay={2: 800, 3: 1100}, replies=[FEES, REPLY, REPLY],
                 events=[final(0, BOOKING), final(400, "पहले मेरी बात ध्यान से सुनिए"), final(2500, DETAILS)]),
])

CASES.extend([
    conversation("policy_fast_identity_after_decision_failure", ["पहले मेरी बात सुनिए", "हाँ मैं बोल रहा हूँ"],
                 greeting=IDENTITY, bot="collections", decisions=[None, ANSWER], replies=[IDENTITY, REPLY]),
    conversation("decision_failure_during_client_delivery", [], decisions=[ANSWER, ANSWER, None, ANSWER],
                 filler_cancel={}, filler_arm={1: 650}, notice_delay={2: 1500, 3: 300}, replies=[FEES, REPLY],
                 events=[final(0, BOOKING), final(400, DETAILS)]),
    conversation("repeated_text_at_concurrent_dispatch", [], decisions=[ANSWER] * 5,
                 filler_cancel={}, filler_arm={1: 650}, notice_delay={2: 800, 3: 1100}, replies=[FEES, REPLY, REPLY],
                 events=[final(0, DETAILS), final(400, DETAILS), final(1460, "कोई और जानकारी है")]),
    conversation("close_decision_during_finished_workflow_followup",
                 ["हाँ मैं बोल रहा हूँ", BOOKING, "कल के लिए", "दूसरा खाता देखिए"], bot="collections",
                 greeting=IDENTITY, intents=[BOOK], workflows=True, steps=[step(), step(CLOSED, done=True)],
                 call_control_target=[(10, None)], decisions=[dict(CONTINUE, intent="booking"), CONTINUE,
                    dict(ANSWER, signal="wrong_person")]),
    conversation("workflow_results_return_out_of_dispatch_order", [], bot="workflow", decisions=[CONTINUE] * 7,
                 filler_cancel={}, filler_arm={2: 650}, steps=[step(), (700, step(CLOSED, done=True)),
                     (880, step()), step()], rollback_last_turn=[(10, True)], replies=[REPLY, FEES],
                 events=[final(0, BOOKING), (900, "bot_start", {}), (2200, "bot_stop", {}),
                         final(4100, "कमरा शुक्रवार के लिए बुक कीजिए"), final(4500, "पहले मेरी बात ठीक से सुनिए"),
                         (6200, "bot_start", {}), (7600, "bot_stop", {}), final(8800, "धन्यवाद")]),
])

CASES.extend([
    conversation("empty_account_binding_on_amount_question", ["हाँ मैं बोल रहा हूँ", "कितना payment करना है?"],
                 bot="collections", greeting=IDENTITY, intents=[dict(ACCOUNT, route="tool:")], decisions=[QUESTION]),
    conversation("audible_old_reply_during_new_decision", [], decisions=[ANSWER] * 4, replies=[FEES, REPLY],
                 filler_cancel={}, filler_arm={1: 650}, notice_delay={2: 800, 3: 1100},
                 events=[final(0, BOOKING), final(400, DETAILS), (1050, "bot_start", {})], end=1460),
    conversation("audible_same_words_during_new_reply", [], decisions=[ANSWER] * 4, replies=[FEES, REPLY],
                 filler_cancel={}, filler_arm={1: 650}, notice_delay={2: 800, 4: 1300},
                 events=[final(0, DETAILS), final(400, DETAILS), (1050, "bot_start", {})], end=1460),
])

CASES.extend([
    conversation("criticality_reset_when_decision_is_cut", [],
                 decisions=[dict(ANSWER, signal="hold"), (400, ANSWER)],
                 events=[final(0, "एक मिनट रुकिए"), (850, "bot_start", {}), (2250, "bot_stop", {}),
                         final(4200, "दुकान कब खुलती है"), (4350, "start", {})], end=5200),
    conversation("ambiguous_hold_during_clarification",
                 [BOOKING, "उसका क्या मतलब है?", "एक मिनट रुकिए"], bot="workflow",
                 steps=[step(), OFF_SCRIPT],
                 decisions=[CONTINUE, CONTEXT_ASK,
                            dict(CONTINUE, signal="hold", needs_clarification=True)],
                 replies=["आप किस तारीख की बात कर रहे हैं?"]),
])

SURVEY_ENTRY = {"bot": "workflow", "greeting": "Are you available for a brief survey?",
                "intents": [OPEN_INTENT]}
NAMED_ENTRY = {"bot": "workflow", "greeting": IDENTITY,
               "intents": [{"name": "opening_reply", "samples": ["haan"], "route": "workflow:booking"}]}
REASK_ENABLED = {"identity_reask_before_entry": True}
UNSURE_AFFIRM = dict(UNCLEAR, intent=None, signal="affirm")
ENTRY_CONFIRMED = dict(CONFIRMED, intent=None, signal="affirm")
NAMED_UNSURE = dict(UNCLEAR, intent="opening_reply")
NAMED_CONFIRMED = dict(CONFIRMED, intent="opening_reply")

CASES.extend([
    conversation("reask_before_entry_question_on", ["haan boliye", "haan"], **SURVEY_ENTRY,
                 constructor=REASK_ENABLED, steps=[step(), step()], decisions=[UNSURE_AFFIRM, ENTRY_CONFIRMED]),
    conversation("reask_before_entry_question_off", ["haan boliye", "haan"], **SURVEY_ENTRY,
                 steps=[step(), step()], decisions=[UNSURE_AFFIRM, ENTRY_CONFIRMED]),
    conversation("reask_before_entry_once", ["haan boliye", "haan boliye"], **SURVEY_ENTRY,
                 constructor=REASK_ENABLED, steps=[step(), step()], decisions=[UNSURE_AFFIRM, UNSURE_AFFIRM]),
    conversation("reask_before_entry_named_on", ["sorry", "haan"], **NAMED_ENTRY,
                 constructor=REASK_ENABLED, steps=[step(), step()], decisions=[NAMED_UNSURE, NAMED_CONFIRMED]),
    conversation("reask_before_entry_named_off", ["sorry", "haan"], **NAMED_ENTRY,
                 steps=[step(), step()], decisions=[NAMED_UNSURE, NAMED_CONFIRMED]),
])
