"""Legacy recovery bodies for ConversationBrain._resume_missing_stt_final and _maybe_resume_interrupted_reply."""


async def resume_missing_stt_final(brain) -> bool:
    if brain._pending_missing_stt_generation is None:
        return False
    if (
        brain._closing or brain._physical_speech_active or brain._pending_segments
        or brain._generation_in_flight()
    ):
        brain._pending_missing_stt_generation = None
        return False
    if brain._bot_speaking or brain._turn_active:
        return False
    generation = brain._pending_missing_stt_generation
    brain._pending_missing_stt_generation = None
    if brain._hold_active():
        # The caller asked for time and is doing something else (talking
        # to someone, turning pages). Speech that produced no transcript
        # is not a failed answer: asking the waiting question again two
        # seconds after "I am on the line" (DEMO cv_9b2f1839a044) is the
        # opposite of waiting.
        brain._recorder.add_event(
            "stt_final_missing_ignored", generation=generation,
            reason="hold_active",
        )
        brain._arm_silence_timer()
        return False
    if brain._stt_repeat_prompts >= 2:
        return False
    brain._cancel_workflow_close("stt_final_missing")
    brain._stt_repeat_prompts += 1
    brain._disarm_silence_timer()
    if brain._interrupted_reply:
        # The lost speech's audio cut a reply the caller never heard out
        # (DEMO cv_c337303f00bb: the docket confirmation was cut after
        # 1.15 s and replaced by a generic clarification; the caller then
        # asked whether the ticket had been raised). Nothing was
        # understood, so the cut reply is what the caller still needs.
        brain._recorder.flush_event_soon(
            "stt_repeat_requested", attempt=brain._stt_repeat_prompts,
            action="resume_interrupted_reply",
        )
        await brain._maybe_resume_interrupted_reply()
        return True
    brain._recorder.flush_event_soon(
        "stt_repeat_requested", attempt=brain._stt_repeat_prompts,
        action="reask_pending_question" if brain._missing_stt_pending_question()
        else "ask_repeat",
    )
    await brain._say(brain._missing_stt_repeat_prompt())
    return True


async def maybe_resume_interrupted_reply(brain) -> None:
    reply = brain._interrupted_reply
    if not reply:
        return
    if (
        brain._closing
        or brain._bot_speaking
        or brain._turn_active
        or brain._pending_segments
        or brain._generation_in_flight()
    ):
        return
    brain._interrupted_reply = None
    brain._recorder.add_event(
        "bot_reply_resumed_after_announcement", chars=len(reply)
    )
    # The browser client drops all audio after an `interruption` event
    # until the next reply announces itself (bot_text or
    # bot_speaking_started, src/services/voiceClient.ts). A re-spoken
    # reply is delivery-only (no bot_text: it is already in the
    # transcript), so it must lift that gate itself or the caller hears
    # nothing (2026-09-24 runtime test: the whole resumed greeting was
    # discarded client-side).
    await brain._notify_client({"type": "event", "name": "bot_speaking_started"})
    # Delivery-only: the reply is already in history and the transcript.
    await brain._speak_transient(reply)
    if brain._completed_workflow is not None and reply == brain._workflow_farewell_text:
        await brain._close_workflow_completed(brain._completed_workflow)
