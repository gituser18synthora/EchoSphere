"""Replay inputs. Times are milliseconds relative to the start of each case."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    at: int
    actor: str
    op: str
    payload: dict = field(default_factory=dict)
    input_first: bool = False


@dataclass(frozen=True)
class Case:
    name: str
    events: tuple[Event, ...]
    end: int
    initial: dict = field(default_factory=dict)


def frame(at, op, **payload):
    return Event(at, "transport", op, payload)


CASES = [
    Case("orphan_final", (frame(0, "final", text="please help with my booking"),), 100),
]


def final(at, text, **data):
    return frame(at, "final", text=text, **data)


def peer(at, op, **payload):
    return Event(at, "peer", op, payload)


def add(name, *events, end=None, **initial):
    CASES.append(Case(name, events, events[-1].at + 100 if end is None else end, initial))


FIRST = "अरे, आपको बार-बार।"
TAIL = "कॉल करते हैं।"
HELD = "यहां पर ग्रीन कोऑर्डिनेट कर रहे हैं"
OVERLAP = peer(1, "gate", during_bot=True)
BOT = frame(0, "bot_start")
START = frame(0, "start")


def turn_pair():
    add("empty_turn_then_late_final", START, frame(10, "stop"), final(80, "हाँ बोलिए"))
    add("open_turn_mid_sentence_pause", START, final(10, "नहीं, मेरे पास"),
        final(90, "अभी पैसा नहीं है"), frame(100, "stop"))
    for first in (True, False):
        tail = Event(50, "transport", "final", {"text": "then call tomorrow"}, input_first=first)
        add("deadline_" + ("input_first" if first else "timer_first"),
            final(0, "please check the booking"), tail)
    add("zero_grace_dispatch", final(0, "please check the booking"), state={"_finalize_grace": 0})
    add("new_turn_cancels_generation", final(0, "पेमेंट कब तक करना है"), frame(60, "start"),
        final(70, "रुको एक मिनट"), frame(80, "stop"), generation="blocked")
    add("actual_barge_in_after_reply", final(0, "पेमेंट कब तक करना है"), frame(60, "bot_start"),
        frame(75, "interrupt"), frame(76, "start"), final(90, "रुको एक मिनट"),
        frame(95, "bot_stop"), frame(100, "stop"), generation="blocked")
    add("adaptive_resume", frame(0, "vad_start"), frame(1, "start"), frame(20, "vad_stop"),
        final(25, "मैं प्रोडक्ट तो डिलीवर कर दिया।"), frame(110, "vad_start"),
        final(500, "उसे कॉल भी दिया था।"), frame(510, "vad_stop"), frame(515, "stop"),
        state={"_complete_endpoint": .3})
    add("first_vad_preserves_debounce", final(0, "हाँ"), frame(20, "vad_start"))
    add("interim_eager_resume_and_final", frame(0, "interim", text="I have"),
        frame(10, "eager", text="I have"), frame(11, "resumed"), final(20, "I have a question"))
    for first, second in (("start", "interrupt"), ("interrupt", "start")):
        add(f"same_start_{first}_first", BOT, frame(10, first), frame(10, second),
            final(30, "stop please I have another question"), frame(40, "bot_stop"), frame(50, "stop"))
    add("generation_cancels_itself", final(0, "please close the booking"), generation="self_cancel")
    add("cleanup_blocked_generation", final(0, "please help"), peer(80, "cleanup"), generation="blocked")
    add("cleanup_endpoint_pending", final(0, "please help"), peer(15, "cleanup"))
    add("cleanup_provider_tuples", peer(0, "preload_tasks"), peer(10, "cleanup"))
    add("announcement_from_two_finals", START, final(1, "Call is now being"),
        final(15, "recorded"), frame(22, "stop"), state={"_interrupted_reply": "Please confirm."})
    add("hangup_during_bot_audio", BOT, final(10, "फोन काट दो"),
        frame(11, "start"), frame(12, "interrupt"), frame(13, "stop"), final(30, "फिर से बोलिए"),
        frame(1000, "bot_stop"), frame(1010, "closing_played", token=1), end=2000)
    add("hangup_during_bot_audio_without_start", BOT, final(10, "फोन काट दो"), final(30, "फिर से बोलिए"),
        frame(1000, "bot_stop"), frame(1010, "closing_played", token=1), end=2000)
    add("negated_hangup", final(0, "फोन मत काटो मुझे आपसे बात करनी है"))


def provenance():
    add("cumulative_same_open_segment", START, final(10, "मैं कल पेमेंट"),
        final(20, "मैं कल पेमेंट कर दूंगा"), frame(30, "stop"))
    for label, i in (("same", 1), ("new", 2)):
        add(f"dictated_digits_{label}_provider_turn", START,
            frame(10, "flux", text="zero", turn_index=1),
            frame(20, "flux", text="zero two", turn_index=i), frame(30, "stop"),
            end=2500, identifier=True)
    add("digit_chunks_without_turn_id", START, final(5, "zero"), final(10, "zero two"),
        frame(20, "stop"), end=2500, identifier=True)
    add("duplicate_before_and_after_expiry", final(0, "हाँ जी", metrics={}),
        final(100, "हाँ जी", metrics={}), final(12500, "हाँ जी", metrics={}))
    add("strict_answered_prefix_and_genuine_repeat",
        frame(0, "flux", text="नहीं नहीं करूँगा ना बोल दिया", turn_index=1),
        frame(80, "flux", text="नहीं नहीं करूँगा ना बोल दिया Hello", turn_index=2),
        frame(160, "flux", text="Hello", turn_index=3), state={"_authoritative_eot": True})
    add("authoritative_during_reply", BOT, frame(10, "flux", text="हाँ", turn_index=1),
        frame(25, "bot_stop"), state={"_authoritative_eot": True})
    for name, at in (("before", 40), ("inside", 260), ("after", 325)):
        speech = [frame(0, "vad_start"), frame(1, "start"), frame(300, "vad_stop", stop_secs=.20),
                  final(at, "दो की रख लो।"), peer(350, "verdict"), frame(351, "stop")]
        add("final_" + name + "_vad_stop_window", *sorted(speech, key=lambda e: e.at), end=2000)
    for tail in (True, False):
        events = [frame(0, "vad_start"), frame(1, "start"), frame(20, "vad_stop"),
                  final(30, "call"), frame(100, "vad_start"), frame(120, "vad_stop"),
                  peer(125, "verdict"), frame(130, "stop")]
        if tail:
            events.append(final(160, "करके बहुत उल्टा सीधा बोला।"))
        add("previous_episode_" + ("tail" if tail else "timeout"), *events, end=1800)
    for with_audio in (False, True):
        events = [START, frame(10, "stop")]
        if with_audio:
            events.append(peer(1500, "gate", new_burst=True))
        add("late_final_" + ("new_audio" if with_audio else "no_audio"), *events, final(2000, "मेरी बात सुनिए"))


def held():
    for name, following in {
        "expires": [], "new_reply": [frame(120, "bot_start")],
        "clean_supersedes": [peer(120, "gate"), final(125, "पेमेंट कल हो जाएगा")],
        "cleanup": [peer(120, "cleanup")],
    }.items():
        add("held_" + name, BOT, OVERLAP, final(10, HELD), frame(30, "bot_stop"),
            *following, end=5200 if name == "expires" else 300)
    add("held_guard_off", BOT, OVERLAP, final(10, HELD), frame(30, "bot_stop"), guard=False)
    add("two_short_held_fillers", BOT, OVERLAP, final(10, "तो"), final(40, "उम"),
        frame(250, "bot_stop"))
    add("two_unconfirmed_multiword_pieces", BOT, OVERLAP, final(10, HELD),
        final(50, "please speak to them tomorrow"), frame(100, "bot_stop"))
    add("short_answer_after_question", BOT, OVERLAP, final(50, "हाँ जी"),
        frame(100, "bot_stop"), state={"_pending_workflow_question": "क्या आप तैयार हैं?"})
    for age in (400, 6000):
        add(f"held_short_question_age_{age}", BOT, OVERLAP, final(100, "हाँ"),
            peer(110, "set", _reply_text="Please listen. Are you available?",
                 _reply_nodes=["available"], _pending_hub_options=["yes", "no"]),
            frame(100 + age, "bot_stop"), state={"_unheard_reply_guard": True,
                "_active_workflow": "booking", "_pending_workflow_question": "Are you available?"})
    for boundary in ("same", "later", "new_burst"):
        sequence = [BOT, OVERLAP, frame(5, "vad_start"), frame(20, "vad_stop"), final(25, HELD)]
        if boundary == "new_burst":
            sequence.append(frame(35, "vad_start"))
        at = 1600 if boundary == "later" else 40
        add("late_held_reclaim_" + boundary, *sequence, frame(at, "start"),
            final(at+10, TAIL), frame(at+20, "bot_stop"), frame(at+30, "stop"))
    for boundary in ("none", "held_first", "new_vad", "new_user", "new_gate", "reply", "expiry",
                     "connection", "provider_turn"):
        events = [BOT, OVERLAP, frame(3, "vad_start")]
        head = final(8, FIRST, turn_index=1)
        events.extend([head, frame(9, "start")] if boundary == "held_first" else [frame(5, "start"), head])
        events += [frame(15, "bot_stop"), frame(20, "vad_stop", stop_secs=0),
                   peer(25, "verdict"), frame(30, "stop")]
        changes = {"new_vad": [frame(35, "vad_start"), frame(40, "vad_stop")],
                   "new_user": [frame(35, "start"), frame(40, "stop")],
                   "new_gate": [peer(40, "gate", during_bot=True, new_burst=True)],
                   "reply": [frame(35, "bot_start"), frame(40, "bot_stop")]}
        events += changes.get(boundary, [])
        add("confirmed_trailing_final_" + boundary, *events,
            final(2100 if boundary == "expiry" else 45, TAIL,
                  request_id="second" if boundary == "connection" else "conn-1",
                  turn_index=2 if boundary == "provider_turn" else 1))


def collaboration():
    for path in ("start", "vad_start", "final"):
        for result in (True, False, "error"):
            action = final(85, TAIL) if path == "final" else frame(85, path)
            add(f"rollback_{path}_{result}", final(0, FIRST), peer(65, "set", _turn_active=path=="vad_start"),
                action, peer(180, "set", **{"_open_turn.pending_question": "updated while suspended",
                                    "_open_turn.pending_ask_shape": "question", "_pending_context_clarification": {"live": True}}),
                peer(190, "release", name="rollback", result=result), end=300,
                generation="workflow", finish_during_cancel=True)
    add("equal_text_claims_before_record_creation",
        peer(0, "claim", text="yes", onset=1800000010), peer(1, "claim", text="yes", onset=1800000030),
        peer(2, "rewind", index=0), peer(3, "rewind", index=1))
    for committed in (True, False):
        for side_effects in (True, False):
            add(f"early_cut_committed_{committed}_side_effects_{side_effects}", final(0, FIRST),
                peer(60, "set", **{"_open_turn.workflow_committed": committed,
                            "_open_turn.workflow_side_effects": side_effects}),
                frame(65, "bot_start"), frame(90, "start"), peer(110, "release", name="rollback"),
                generation="workflow", state={"_flow_answer_contract": True, "_active_workflow": "booking"})
    for op in ("repeat", "deferred", "resume", "hold", "during_reply"):
        setup = {"resume": {"_interrupted_reply": "Can you confirm your booking?"},
                 "hold": {"_hold_requested_at": 1024.0}, "repeat": {"_pending_workflow_question": "Booking date?"}}
        events = {"deferred": [START], "during_reply": [BOT]}.get(op, [])
        add("missing_final_" + op, *events, frame(5, "missing", generation=4),
            frame(15, "missing", generation=4), frame(20, "stop"), state=setup.get(op, {}))
    opening = {"marker": 8, "audio_seen": True, "interrupted": False, "failed": False, "heard": False}
    add("greeting_and_completed_flow_fences", frame(0, "greeting", marker=7),
        frame(2, "greeting", marker=8), frame(5, "closing_played", token=10),
        frame(8, "closing_played", token=11), frame(10, "closing_played", token=11),
        end=2000, state={"_opening_greeting": opening, "_completed_workflow": "booking",
                          "_pending_workflow_close": (11, "booking")})
    add("cleanup_closing_fence", frame(0, "closing_played", token=11), peer(10, "cleanup"),
        state={"_pending_workflow_close": (11, "booking")})
    for label, text, language, answer in (
        ("unsupported", "ઘાટ કો સભા થતો.", "gu-IN", "गार्ड को सौंप दिया था।"),
        ("mislabel", "In law", "en-IN", "ഇല്ല"),
    ):
        for outcome in ("success", "cancel", "failure", "timeout", "closing", "detached_cleanup"):
            events = [final(0, text, language=language, language_code=language, language_probability=.76)]
            if outcome in ("cancel", "failure", "detached_cleanup"):
                events.append(peer(5, "cancel", actor="transport"))
            if outcome in ("closing", "detached_cleanup"):
                events.append(peer(10, "cleanup"))
            if outcome not in ("timeout", "detached_cleanup"):
                events.append(peer(20, "release", name="batch", result="error" if outcome == "failure" else answer))
            add("reread_" + label + "_" + outcome, *events,
                end=4200 if outcome == "timeout" else 200, batch=label)


turn_pair()
provenance()
held()
collaboration()


def barge_in():
    for name, events, config in (
        ("quiet_vad", [frame(5, "vad_start"), final(15, FIRST)], {}),
        ("quiet_orphan", [final(5, FIRST)], {}),
        ("reset_on_stop", [BOT, frame(5, "bot_stop"), frame(10, "vad_start")], {}),
        ("gated_until_stop", [BOT, frame(5, "vad_start"), frame(15, "bot_stop")], {}),
        ("quiet_short", [BOT, final(50, "हाँ")], {}),
        ("blank", [BOT, final(30, "   ")], {}),
        ("ordinary_words", [BOT, final(50, "एक मिनट रुकिए")], {}),
        ("announcement", [BOT, final(20, "Call is now being recorded."),
                          final(40, "This call may be recorded for quality purposes."),
                          final(100, "एक मिनट रुकिए")], {}),
        ("stable_interim", [BOT, frame(1, "interim", text="please stop"), frame(10, "vad_start"),
                            frame(420, "interim", text="please stop"), frame(460, "interim", text="please stop now")], {}),
        ("unstable_interim", [BOT, frame(10, "vad_start"), frame(420, "interim", text="please stop"),
                              frame(460, "interim", text="other words")], {}),
        ("short_ignored", [BOT, frame(10, "vad_start"), final(30, "जी"), final(40, "हम्म"),
                           final(50, "अच्छा")], {"require_transcript": True}),
        ("short_heard", [BOT, frame(10, "vad_start"), final(310, "हाँ")], {"short_context": "answer"}),
        ("short_after_vad_stop", [BOT, frame(10, "vad_start"), frame(305, "vad_stop"), final(330, "हाँ")],
         {"short_context": "answer"}),
        ("reset_duration", [BOT, frame(5, "vad_start"), frame(90, "vad_stop"), frame(100, "vad_start"),
                            frame(150, "vad_start")], {"vad_fallback_secs": .11}),
        ("words_before_fallback", [BOT, frame(5, "vad_start"), final(100, "please stop")],
         {"vad_fallback_secs": .25}),
        ("provisional_resumes", [BOT, frame(5, "vad_start"), frame(110, "vad_stop")],
         {"provisional_duck": True}),
        ("provisional_commits", [BOT, frame(5, "vad_start"), frame(350, "vad_start")],
         {"provisional_duck": True, "commit_secs": .25}),
    ):
        add("barge_" + name, *events, strategy=config)
    for classifier, enforce in (("caller", True), ("background_suspect", False), ("background_suspect", True)):
        add(f"barge_level_{classifier}_enforce_{enforce}", BOT, frame(5, "vad_start"),
            frame(90, "vad_start"), frame(95, "vad_start"), final(105, HELD),
            strategy={"classifier": classifier, "enforce_background": enforce, "vad_fallback_secs": .05})


barge_in()
add("separate_held_filler_drops", BOT, OVERLAP, final(10, "तो"), frame(50, "bot_stop"),
    frame(100, "bot_start"), final(125, "aur"), frame(160, "bot_stop"),
    state={"_last_bot_reply": "क्या आपको service की ज़रूरत है?"})
add("held_multiword_plus_ack", BOT, OVERLAP, final(20, HELD), final(35, "हाँ"), frame(55, "bot_stop"))
add("reply_begins_after_trailing_final", final(0, FIRST), final(80, TAIL),
    frame(190, "bot_start"), generation="blocked")
add("reply_begins_before_trailing_final", final(0, FIRST), frame(75, "bot_start"),
    final(80, TAIL), frame(180, "bot_stop"), generation="blocked")
add("recognizable_two_word_language_switch", final(0, "yes speaking", language="en-IN",
    language_code="en-IN", language_probability=.95), languages=["hi-IN", "en-IN"])
add("cleanup_during_opening_session_setup", peer(0, "wait_for_opening"), frame(1, "pipeline_start"),
    peer(20, "cleanup"), state={"_pending_greeting": True})
add("cleanup_during_backchannel_watch", START, peer(260, "cleanup"),
    state={"_pipeline_started": True}, backchannel=True)
add("cleanup_during_speculative_stream", peer(0, "speculate"), peer(20, "cleanup"))
add("rollback_unclaimed_empty", peer(0, "rewind_unclaimed"))
add("rollback_unclaimed_workflow", peer(0, "rewind_unclaimed"),
    peer(10, "release", name="rollback"), generation="workflow",
    state={"_open_turn.text": FIRST, "_open_turn.workflow": ("booking", None, FIRST)})


def frame_boundaries():
    add("transport_end_and_tts_fences", frame(0, "tts_cut", marker=3),
        frame(1, "tts_complete", marker=3), frame(2, "transport_end"))
    add("connect_after_pipeline_start", peer(0, "wait_for_opening"), frame(1, "pipeline_start"),
        peer(2, "speak_greeting"), peer(3, "cleanup"))
    add("pending_greeting_consumed_once", peer(0, "wait_for_opening"), peer(1, "speak_greeting"),
        frame(2, "pipeline_start"), frame(3, "pipeline_start"), peer(4, "cleanup"))
    add("empty_and_closing_partials", frame(0, "interim", text=""), frame(1, "eager", text=""),
        frame(2, "bot_start"), frame(3, "eager", text="during reply"),
        frame(4, "bot_stop"), peer(5, "set", _closing=True),
        frame(6, "eager", text="after goodbye"), frame(7, "interim", text="after goodbye"),
        frame(8, "start"), frame(9, "transport_end"))
    for count in (1, 9):
        partials = [frame(i, "interim", text="flight booking" if i == 0 else "different words")
                    for i in range(count)]
        add(f"rejected_final_after_{count}_partials", *partials,
            final(15, "flight booking", language="gu-IN", language_code="gu-IN", language_probability=.99))
    add("greeting_and_close_without_pending", frame(0, "greeting", marker=7),
        frame(1, "closing_played", token=7))
    add("close_marker_during_disconnect", frame(0, "closing_played", token=7),
        state={"_pending_workflow_close": (7, "booking"), "_closing": True})
    for label, marker, interrupted, failed in (("matching", 7, False, False),
            ("different", 8, False, False), ("interrupted", 7, True, False),
            ("failed", 7, False, True)):
        opening = dict(marker=7, audio_seen=False, heard=False, interrupted=interrupted, failed=failed)
        add("opening_playback_" + label, frame(0, "greeting", marker=7), BOT,
            frame(10, "greeting", marker=7),
            state={"_reply_marker": marker, "_opening_greeting": opening})
    for op in ("start", "vad_start"):
        add("pending_missing_cleared_on_" + op, frame(0, op),
            state={"_pending_missing_stt_generation": 7})
    for label, gap in (("within", 900), ("outside", 1500)):
        add("complementary_starts_" + label, START, frame(gap, "interrupt"), frame(gap + 1, "interrupt"))
    add("complementary_start_after_stop", START, frame(1, "stop"), frame(2, "interrupt"))
    add("two_stops_one_vad_measurement", frame(0, "vad_start"), frame(100, "vad_stop"),
        frame(300, "vad_stop"), peer(310, "gate"), final(320, FIRST))
    add("latency_for_answer_after_bot_stops", BOT, frame(20, "bot_stop"), frame(100, "vad_start"),
        frame(130, "vad_stop"), final(135, FIRST), frame(250, "bot_start"))
    add("collection_barge_in_recorded", BOT, frame(20, "start"), collections=True)
    add("tts_finishes_before_playout", BOT, frame(1, "tts_complete", marker=2), frame(20, "bot_stop"),
        state={"_reply_marker": 2, "_reply_nodes": ["question"]})


def reply_interruptions():
    # The late continuation and early playback sequences follow test_brain_unheard_reply.
    workflow = ("booking", "booking", FIRST)
    for label, gap, extra in (
            ("ordinary_long", 3000, {}), ("ordinary_inside", 900, {}),
            ("uncommitted", 3000, {"_active_workflow": "booking"}),
            ("committed", 3000, {"_active_workflow": "booking", "_flow_answer_contract": True,
                                  "_open_turn.workflow_committed": True}),
            ("without_contract", 3000, {"_open_turn.workflow_committed": True}),
            ("side_effect", 3000, {"_open_turn.workflow_committed": True, "_flow_answer_contract": True,
                                     "_open_turn.workflow_side_effects": True}),
            ("completed", 100, {"_completed_workflow": "booking"}),
            ("closing_followup", 100, {"_completed_workflow": "booking", "_closing_followup_limit": 2})):
        started = {"_open_turn.text": FIRST, "_last_vad_stopped_at": 1024.0,
                   "_open_turn.completed_at": 1024 + gap / 1000, "_continuation_gap_s": 1.2, **extra}
        if label in ("uncommitted", "committed", "without_contract", "side_effect"):
            started["_open_turn.workflow"] = workflow
        add("unheard_resume_" + label, frame(gap, "start"), peer(gap + 1, "release", name="rollback"),
            generation="workflow", state=started)
    for label, extra in (("before", {}), ("completed", {"_completed_workflow": "booking"}),
            ("no_workflow", {"_open_turn.workflow": None}), ("no_text", {"_open_turn.text": None})):
        started = {"_open_turn.text": FIRST, "_open_turn.workflow": workflow,
                   "_open_turn.workflow_committed": True, "_flow_answer_contract": True,
                   "_reply_nodes": ["booking"], "_heard_nodes": ["booking"],
                   "_open_turn.semantic_snapshot": {"text": FIRST, "context_clarification": {"question": "When?"}},
                   "_last_vad_stopped_at": 1020, **extra}
        add("barge_after_queued_reply_" + label, BOT, frame(80, "vad_start"), frame(2350, "start"),
            peer(2351, "release", name="rollback"), generation="workflow", state=started)
    add("interrupt_before_confirming_start", BOT, frame(100, "interrupt"), frame(1500, "start"),
        state={"_open_turn.text": FIRST, "_open_turn.workflow": workflow, "_flow_answer_contract": True,
               "_open_turn.workflow_committed": True})
    for op in ("interrupt", "start"):
        add("inaudible_reply_" + op, frame(10, op),
            state={"_open_turn.text": FIRST, "_open_turn.completed_at": 1024.0})
    add("start_during_backchannel", BOT, frame(1, "start"), frame(2, "bot_stop"),
        state={"_backchannel_active": True})
    add("backchannel_turns_into_reply", final(0, FIRST), peer(70, "set", _backchannel_active=True),
        frame(80, "bot_start"), generation="blocked")
    add("barge_in_then_resume_unheard_words", BOT, frame(1, "interrupt"), frame(2, "bot_stop"),
        frame(10, "start"), peer(11, "set", _announcement_in_turn=True), frame(12, "stop"),
        state={"_last_bot_reply": "Please confirm your booking."})
    add("fresh_reply_clears_interrupted_words", BOT, frame(1, "bot_stop"), frame(2, "stop"),
        state={"_interrupted_reply": "Old question", "_announcement_in_turn": True})


def turn_closures():
    for name in ("suspect", "announcement"):
        field = "_" + name + "_in_turn"
        add("repeat_stop_during_" + name + "_resume", frame(1, "stop"), frame(2, "stop"),
            peer(3, "release", name="notify"), slow_notify=True,
            state={field: True, "_interrupted_reply": "Please confirm."})
        add("noise_followed_by_accepted_" + name, frame(0, "stop"), frame(1, "bot_stop"),
            frame(300, "stop"), state={field: True, "_pending_segments": [FIRST], "_turn_active": True})
    for smart in (False, True):
        for active, speaking in ((True, True), (False, False), (False, True)):
            events = [peer(0, "verdict")] if smart else []
            add(f"buffered_stop_smart_{smart}_active_{active}_playback_{speaking}", *events, frame(1, "stop"),
                state={"_pending_segments": [FIRST], "_bot_speaking": speaking, "_turn_active": active})
    add("smart_stop_after_rejected_final", peer(0, "verdict"), frame(1, "stop"),
        state={"_last_final_at": 1024.0})
    quiet = {"_active_workflow": "booking", "_pending_workflow_question": "Is this correct?",
             "_pending_hub_options": ["yes", "no"]}
    for label, entries in (("quiet_answer", [{"text": "yes", "during_bot_audio": True}]),
                           ("since_quiet", [{"text": "yes", "during_bot_audio": False}]),
                           ("discarded", [])):
        add("background_playback_stop_" + label, frame(0, "bot_stop"), frame(10, "bot_stop"),
            state={**quiet, "_suspects_held_during_bot_audio": 1, "_suspect_segments": entries})
    add("stale_one_word_at_bot_stop", frame(5000, "bot_stop"),
        state={"_pending_segments": ["जी"], "_pending_newest_final_at": 1024.0,
               "_pending_newest_spoken_at": 1024.0})


frame_boundaries()
reply_interruptions()
turn_closures()


def queued_workflow_edges():
    workflow = ("booking", "booking", FIRST)
    marks = {"_open_turn.text": FIRST, "_open_turn.workflow": workflow,
             "_open_turn.workflow_committed": True, "_flow_answer_contract": True}
    add("greeting_ack_after_audible_interruption", BOT, frame(20, "interrupt"),
        frame(30, "greeting", marker=4),
        state={"_reply_marker": 4, "_opening_greeting": dict(marker=4, audio_seen=False,
               heard=False, interrupted=False, failed=False)})
    for label, first, stop in (("vad", "vad_start", "vad_stop"), ("soft", "start", "stop")):
        add("anchored_final_after_" + label + "_stop", frame(1, first), frame(20, stop),
            frame(200, "start"), final(225, "please confirm my booking"),
            frame(250, "stop"), end=2500)
    add("second_soft_start_retains_initial_onset", frame(10, "start"), frame(200, "start"),
        final(225, "please confirm my booking"), frame(250, "stop"), end=2500)
    add("physical_episode_survives_soft_stop", frame(5, "vad_start"), frame(10, "start"),
        frame(15, "stop"), final(100, FIRST), final(500, TAIL), end=2600)
    add("backchannel_blocks_eager_prefetch", BOT, frame(1, "eager", text=FIRST),
        state={"_backchannel_active": True})
    add("confirmed_start_while_audio_paused", frame(0, "interrupt"),
        state={"_reply_audio_started": True, "_bot_speaking": False})
    add("confirmed_start_as_replacement_turn_opens", frame(0, "interrupt"),
        state={"_reply_audio_started": False, "_bot_speaking": True})
    add("turn_uncommitted_before_short_pause", frame(10, "start"), peer(11, "release", name="rollback"),
        generation="workflow", state={"_open_turn.text": FIRST, "_active_workflow": "booking",
                                      "_open_turn.completed_at": 1024.0})
    for label, changes in (("uncommitted", {"_open_turn.workflow_committed": False}),
            ("committed", {}), ("no_workflow", {"_open_turn.workflow": None}),
            ("complete", {"_completed_workflow": "booking", "_closing_followup_limit": 1})):
        add("long_pause_workflow_" + label, frame(5000, "start"),
            peer(5010, "release", name="rollback"), generation="workflow",
            state={**marks, "_open_turn.completed_at": 1028.0, "_last_vad_stopped_at": 1024.0, **changes})
    for label, committed in (("uncommitted", False), ("committed", True)):
        add("interruption_without_confirmed_start_" + label, frame(20, "interrupt"),
            state={**marks, "_last_vad_stopped_at": 1014, "_active_workflow": "booking",
                   "_open_turn.workflow_committed": committed})
    # The playback callback kept an older turn. Meanwhile its generation
    # finished or a fresh turn installed its own text and rollback snapshot.
    for label, change in (("snapshot_cleared", {"_open_turn.semantic_snapshot": None}),
            ("newer_text", {"_open_turn.text": TAIL, "_open_turn.workflow": workflow}),
            ("newer_snapshot", {"_open_turn.semantic_snapshot": {"text": FIRST, "context_clarification": {"question": "Which date?"}}})):
        add("early_playback_" + label, BOT, peer(20, "set", **change), frame(40, "start"),
            peer(45, "release", name="rollback"), generation="workflow",
            state={**marks, "_open_turn.semantic_snapshot": {"text": FIRST, "context_clarification": {"question": "Which booking?"}}})
    add("early_cut_without_workflow_markers", frame(5, "start"),
        state={**marks, "_reply_audio_started": True, "_reply_audio_started_at": 1024.0,
               "_open_turn.workflow": None})
    add("early_cut_after_text_retracted", frame(5, "start"),
        state={**marks, "_reply_audio_started": True, "_reply_audio_started_at": 1024.0,
               "_open_turn.text": None})
    add("audible_reply_releases_queued_workflow", BOT, peer(2, "rewind_unclaimed"),
        peer(3, "release", name="rollback"), generation="workflow", state=marks)
    add("early_cut_text_then_new_workflow_reply", BOT, frame(1, "start"),
        peer(3, "release", name="rollback"), frame(5, "bot_stop"),
        peer(6, "set", _reply_nodes=["booking"], _pending_workflow_question="Is this correct?",
             _pending_ask_shape={"kind": "yes_no"}, _active_workflow="booking"),
        frame(10, "bot_start"), frame(12, "vad_start"), final(50, "हाँ"),
        generation="workflow", strategy={}, state={**marks, "_reply_nodes": ["booking"],
                                                  "_heard_nodes": ["booking"]})


queued_workflow_edges()


def competing_callbacks():
    workflow = ("booking", "booking", FIRST)
    add("contract_discovered_after_bot_audio_start", BOT, peer(2, "set", _flow_answer_contract=True),
        frame(5, "start"), peer(10, "release", name="rollback"), generation="workflow",
        state={"_open_turn.text": FIRST, "_open_turn.workflow": workflow,
               "_open_turn.workflow_committed": True})
    for label, text, route in (("text_only", FIRST, None), ("workflow_only", None, workflow)):
        add("filler_cancel_during_" + label + "_interruption", BOT, frame(2, "start"),
            peer(5, "inspect"), peer(6, "rewind_unclaimed"), peer(8, "release", name="rollback"),
            peer(9, "release", name="filler"), generation="workflow", hold_filler_cancel=True,
            state={"_flow_answer_contract": True, "_open_turn.text": text, "_open_turn.workflow": route})
    # While the presence-answer transcript is being delivered, the caller starts
    # speaking. Only a reply that is still queued can be merged into this answer.
    add("presence_answer_after_queued_audio_played", BOT, frame(10, "bot_stop"),
        peer(15, "hearing_probe_answer", text="hello"), frame(20, "start"),
        peer(25, "release", name="transcript"), slow_transcript=True,
        state={"_open_turn.completed_at": 1024.0, "_hearing_probe_pending": {"question": "Hello?"}})


competing_callbacks()
