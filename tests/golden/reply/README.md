# Scripted reply replay

Run the recorder and the replay tests from the repository root.

```bash
env/bin/python -m tests.golden.reply.record
env/bin/python -m tests.golden.reply.record --check
env/bin/python -m tests.golden.reply.record --entered
env/bin/python -m pytest tests/golden/reply -q
```

Each case builds a fresh `ConversationBrain` with the held-segment unit fixture and schedules one decided reply in its generation slot. Provider delays, playback and client acknowledgements use the assembly virtual loop. The assembly isolation context guards file, network, database and real sleep boundaries. Reply settings provide only `retrieval_min_score` (0.45). Each brain uses a fresh `Random(7)` for naturalness, and its time-context prompt receives the virtual UTC timestamp through the existing `now` parameter.

The LLM peer records the actual request, including the full prompt. Each stream step carries a delay in milliseconds followed by a token or a provider failure. A nonstreamed response and each client notice can also carry a delay. Playback frames enter through the brain's frame dispatcher. The optional entry monitor includes construction, when the brain builds its static prompt.

Each JSONL case starts with its name. Its rows contain virtual milliseconds, the boundary name and its payload. `input` includes provider tokens, failures and results as well as transport input. `llm.request` contains the request ordinal, messages, system prompt, temperature and token cap. `llm.end` records stream termination. `kb.request` preserves retrieval filters. `push`, `notify` and `event` preserve delivery order. The final `end` row captures the task outcome, transcript, history, usage and delivery state before cleanup. The virtual loop checks its tasks, deadlines and exceptions after cleanup.

The replay constructs the configured guardrail engine and caller context before the brain builds its static prompt. Each case also gets a fresh process-health tracker whose UTC reads use the virtual clock. Provider failures and recoveries therefore count independently of earlier replays. Delivery reports use real frames. The playback pause input calls the same callback as the pipeline transport.

Four values in the end row preserve effects consumed outside a decided reply.

| Value | Production reader |
|---|---|
| `returned_transcript_index` | The clarify branch of `ConversationBrain._handle_turn` saves the record returned by `_say` for rollback. The index identifies the returned turn even when the transcript contains the same wording twice. |
| `turn_reply_queued` | After its reply returns, `ConversationBrain._handle_turn` uses this flag to keep a queued reply eligible for an unheard-turn merge before audio starts. |
| `llm_service_tiers` | `SessionRecorder.configured_models` serializes these per-tier request counts when the call is finalized. |
| `recording_notice_given` | `CollectionCallPolicy.turn_instruction` uses the flag to request the recording notice on a later decision. |
