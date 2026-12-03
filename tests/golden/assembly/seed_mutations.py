"""Behavior changes proposed in the Step 7 review; target methods in voice_runtime/brain.py."""


def replace_all(*pairs):
    def change(section):
        result = section
        for old, new in pairs:
            if result.count(old) != 1:
                return section
            result = result.replace(old, new)
        return result
    return change


MUTATIONS = [
    ("A01 claim only after generation cancellation during speech resume",
     '# the caller: rewind so the completed utterance runs once.\n'
     '            claimed = self._claim_open_turn()\n            await self._cancel_generation("late_transcript_merge")',
     '# the caller: rewind so the completed utterance runs once.\n'
     '            await self._cancel_generation("late_transcript_merge")\n            claimed = self._claim_open_turn()'),
    ("A02 copy the pending workflow question before awaiting rollback", "", replace_all(
        ("name, previous_active, turn_text = workflow_turn",
         "name, previous_active, turn_text = workflow_turn\n            cached_question = self._open_turn.pending_question"),
        ("self._pending_workflow_question = self._open_turn.pending_question",
         "self._pending_workflow_question = cached_question"))),
    ("A03 leave the generation marker live through the filler cancellation", "", replace_all(
        ("generation, self._generation = self._generation, None", "generation = self._generation"),
        ("await self._cancel_latency_filler(reason)", "await self._cancel_latency_filler(reason)\n        self._generation = None"))),
    ("A04 let the handler cancellation cancel its shielded reread",
     "outcome = await asyncio.shield(reread)", "outcome = await reread"),
    ("A05 count a previous episode's final at Smart Turn close",
     "if self._pending_segments and self._episode_final_in():", "if self._pending_segments:"),
    ("A06 dispatch held multiword text when bot playback stops",
     "            self._start_held_continuation_timer()\n        if (",
     '            self._pending_segments.extend(item["text"] for item in self._held_multiword)\n'
     "            self._held_multiword.clear()\n        if ("),
    ("A07 accept a timing-only cumulative guess for identifier digits",
     'if self._identifier_capture is not None and self._identifier_capture.is_dictation(\n',
     'if False and self._identifier_capture is not None and self._identifier_capture.is_dictation(\n'),
    ("A08 retain duplicate identities beyond their replay window",
     "seen_at is not None and now - seen_at <= _SEEN_FINALS_REPLAY_WINDOW", "seen_at is not None"),
    ("A09 remove the unsupported-language batch reread deadline",
     "self._batch_transcriber(audio, rate, language),\n                timeout=_LANGUAGE_RESCUE_TIMEOUT,",
     "self._batch_transcriber(audio, rate, language),\n                timeout=None,"),
    ("A10 create generation after resetting its audio anchor",
     "try:\n            self._generation = self.create_task(self._handle_turn(text))\n        finally:\n            self._turn_audio_start.reset(timing_token)",
     "self._turn_audio_start.reset(timing_token)\n        self._generation = self.create_task(self._handle_turn(text))"),
    ("A11 dispatch the zero-delay endpoint inline",
     "        self._finalize_task = self.create_task(",
     "        if wait == 0:\n            await self._finalize_after_grace(wait, ignore_open_turn)\n            return\n        self._finalize_task = self.create_task("),
    ("A12 cancel the currently executing generation",
     "if generation is asyncio.current_task():", "if False:"),
    ("A13 allow generation completion to arm silence after closing",
     "            self._closing\n            or self._transfer_requested",
     "            self._transfer_requested"),
]
