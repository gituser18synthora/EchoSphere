# Scripted reply replay

Mutation IDs and lines refer to the tree after the second merge of `voice-improvements` (`f7fdb744`, 2026-12-05). Rows were paired by position with the rows before it and carry their previous outcomes.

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

The 134 cases include provider deadlines and cuts at KB search, token delivery, client acknowledgement and the pending workflow question. Workflow state and earlier bot utterances can be supplied as the state of a decided turn. For compliance-policy cases, the guardrail engine emits the same `guardrail_trigger` fields the voice session sends to the recorder. Approval expiry uses the virtual wall clock. The eager transcript cases let the real prefetch decision show whether the caller could already have heard the opening question.

## Method coverage

`record --entered` found 27 of the 29 methods. Both omitted prompt builders belong to the off-script branch of `_handle_workflow`, which chooses the instruction before calling `_generate_reply`. The decided reply entries receive that choice from their caller.

| Method | First case |
|---|---|
| `_generate_reply` | `plain_stream` |
| `_stream_llm_tokens` | `plain_stream` |
| `_generation_messages` | `plain_stream` |
| `_record_llm_usage` | `plain_stream` |
| `_say` | `deadlines_fallback` |
| `_spoken_form` | `deadlines_fallback` |
| `_record_bot_text` | `deadlines_fallback` |
| `_push_reply_marker` | `plain_stream` |
| `_reply_prompt` | `plain_stream` |
| `_language_instruction` | `plain_stream` |
| `_time_context_instruction` | `plain_stream` |
| `_call_context_instruction` | `plain_stream` |
| `_workflow_context_instruction` | Off-script workflow caller |
| `_context_response_instruction` | Off-script workflow caller |
| `_short_reply_rules` | `plain_stream` |
| `_scope_adherence_block` | `block_first_sentence` |
| `_placeholder_values` | `plain_stream` |
| `_begin_reply_tracking` | `rewind_workflow_on_early_barge` |
| `_on_reply_tts_complete` | `complete_before_stop` |
| `_mark_reply_heard` | `complete_before_stop` |
| `_on_reply_interrupted` | `start_before_request` |
| `_on_reply_tts_interrupted` | `cut_early` |
| `_note_unheard_reply` | `synthesis_failed` |
| `_reply_played_seconds` | `cut_early` |
| `_note_reply_playback_pause` | `paused_playback_cut` |
| `_deliver_grounded_workflow_reply` | `grounded_stream_accepted` |
| `_stream_grounded_rewrite` | `grounded_stream_accepted` |
| `_constrained_generate` | `pending_adapted` |
| `_adapt_scripted_ask` | `pending_adapted` |

## Mutation checks

Run the seed and focused checks from the repository root. The mutation tools use a disposable linked worktree.

```bash
suite=tests/golden/reply
tree=$(mktemp -d)
git worktree add --detach "$tree" HEAD
all="ConversationBrain:$(paste -sd, "$suite/corridor_methods.txt")"
focus="ConversationBrain:$(head -8 "$suite/corridor_methods.txt" | paste -sd, -)"
env/bin/python tests/golden/brain/mutation_check.py "$tree" --tests "$suite" \
    --target voice_runtime/brain.py --methods "$all"
env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests "$suite" \
    --target voice_runtime/brain.py --methods "$focus"
git worktree remove "$tree"
```

To rebuild the map, run each shard in a separate worktree at the same revision. Exit status 1 identifies surviving mutations in the report. Groups P, T and W have no closure requirement in Step 10.

```bash
reports=$(mktemp -d)
for i in {0..5}; do
    tree=$(mktemp -d)
    git worktree add --detach "$tree" HEAD || exit 2
    env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests "$suite" \
        --target voice_runtime/brain.py --methods "$all" --shard "$i/6" --report "$reports/$i.tsv"
    status=$?
    [[ $status -le 1 && -s "$reports/$i.tsv" ]] || exit 2
    git worktree remove "$tree" || exit 2
done
{ head -1 "$reports/0.tsv"; awk 'FNR>1' "$reports"/*.tsv | LC_ALL=C sort -t $'\t' -k3,3n -k1,1; } > "$suite/mutation_map.tsv"
env/bin/python -m tests.golden.assembly.mutation_table "$suite/mutation_map.tsv" --folder "$suite"
```

## Mutation map

| Method | Generated | Caught | Accepted | MISSED | Invalid |
|---|---:|---:|---:|---:|---:|
| `_generate_reply` | 148 | 142 | 6 | 0 | 0 |
| `_stream_llm_tokens` | 167 | 155 | 12 | 0 | 0 |
| `_generation_messages` | 23 | 23 | 0 | 0 | 0 |
| `_record_llm_usage` | 14 | 14 | 0 | 0 | 0 |
| `_say` | 26 | 26 | 0 | 0 | 0 |
| `_spoken_form` | 26 | 22 | 4 | 0 | 0 |
| `_record_bot_text` | 11 | 10 | 1 | 0 | 0 |
| `_push_reply_marker` | 13 | 13 | 0 | 0 | 0 |
| `_reply_prompt` | 37 | 20 | 0 | 17 | 0 |
| `_language_instruction` | 7 | 4 | 0 | 3 | 0 |
| `_time_context_instruction` | 3 | 3 | 0 | 0 | 0 |
| `_call_context_instruction` | 4 | 2 | 0 | 2 | 0 |
| `_workflow_context_instruction` | 9 | 0 | 0 | 9 | 0 |
| `_context_response_instruction` | 1 | 0 | 0 | 1 | 0 |
| `_short_reply_rules` | 11 | 7 | 0 | 4 | 0 |
| `_scope_adherence_block` | 12 | 9 | 0 | 3 | 0 |
| `_placeholder_values` | 1 | 1 | 0 | 0 | 0 |
| `_begin_reply_tracking` | 9 | 1 | 0 | 8 | 0 |
| `_on_reply_tts_complete` | 22 | 11 | 0 | 11 | 0 |
| `_mark_reply_heard` | 8 | 5 | 0 | 3 | 0 |
| `_on_reply_interrupted` | 26 | 15 | 0 | 11 | 0 |
| `_on_reply_tts_interrupted` | 51 | 35 | 0 | 16 | 0 |
| `_note_unheard_reply` | 11 | 5 | 0 | 6 | 0 |
| `_reply_played_seconds` | 7 | 5 | 0 | 2 | 0 |
| `_note_reply_playback_pause` | 7 | 7 | 0 | 0 | 0 |
| `_deliver_grounded_workflow_reply` | 48 | 36 | 0 | 12 | 0 |
| `_stream_grounded_rewrite` | 73 | 53 | 0 | 18 | 2 |
| `_constrained_generate` | 24 | 15 | 0 | 9 | 0 |
| `_adapt_scripted_ask` | 10 | 8 | 0 | 2 | 0 |
| **Total** | 809 | 647 | 23 | 137 | 2 |
