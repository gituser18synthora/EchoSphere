# Turn assembly replay

Mutation IDs and lines refer to the tree after the second merge of `voice-improvements` (`f7fdb744`, 2026-12-05). Rows were paired by position with the rows before it and carry their previous outcomes.

Each case owns a fresh selector loop, a real ConversationBrain built with the held-segment unit fixture, and a clock starting at monotonic 1024 seconds and Unix time 1800000000. Input times and timer deadlines in the trace are elapsed milliseconds. The selector rejects blocking waits. Input events at an equal deadline normally follow timer completion. An event with `input_first=True` enters the ready queue before the timer callback.

The driver drains real tasks to quiescence after each input. Provider and generation barriers release only on scripted inputs. The log records method entry, the actual timer and task lifecycle with case-local ordinals, frame forwarding, recorder events and dispatch state. It records pending tasks after application cleanup, then cancels driver-owned work and checks the loop for pending tasks, handles and exceptions.

Recreate or compare the recording from the repository root:

```sh
env/bin/python -m tests.golden.assembly.record
env/bin/python -m tests.golden.assembly.record --check
env/bin/python -m pytest tests/golden/assembly -q
```

Each JSONL case starts with its name. Each following row gives virtual milliseconds, the operation, and its arguments. Method names come from Python's method-entry monitor. Task labels identify coroutine functions. The task and timer ordinals start over in every case. Dispatch includes the ContextVar audio anchor, endpoint owner, pending flags and recorder/history state. Workflow requests and responses capture that state on opposite sides of the wait. The final two snapshots bracket application cleanup.

The `recorded_interruption` snapshot field is the collections interruption flag in the recorder’s post-call payload. Brain cleanup copies it from `CollectionCallPolicy.call_state_updates`, and `SessionRecorder.finalize` reads that payload to persist the customer context after the pipeline ends. Replay stops after cleanup, so later frames cannot expose this write-back.

## Mutation and method map

The method selection comes from the 62 names in `tests/golden/assembly/corridor_methods.txt`. The seed check also targets two lifecycle callbacks that assembly calls. Run the mutation tools from the main checkout with a separate linked worktree as their positional argument.

```bash
methods="ConversationBrain:$(paste -sd, tests/golden/assembly/corridor_methods.txt)"
suite=tests/golden/assembly
target=voice_runtime/brain.py
tree=$(mktemp -d)
git worktree add --detach "$tree" HEAD
env/bin/python tests/golden/brain/mutation_check.py "$tree" --tests "$suite" --target "$target" \
  --methods "$methods,_cancel_generation,_arm_silence_timer"
env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests "$suite" --target "$target" \
  --methods "$methods" --verbose
git worktree remove "$tree"
```

Shard indices start at zero. Each worker needs a separate linked worktree and writes a TSV only after it completes. Exit 1 reports surviving mutations; exit 2 or a traceback requires investigation. A timed-out variant counts as caught after ten times that worker's passing baseline duration. Named selections disambiguate repeated source text using its occurrence in the entire target file, so the same mutation has one ID in both the dispatcher check and the corridor map.

Run the following from Bash with the variables above, choosing one directory for the shard reports. Each loop iteration can run on a separate worker with its own tree.

```bash
reports=$(mktemp -d)
for i in {0..5}; do
    tree=$(mktemp -d)
    git worktree add --detach "$tree" HEAD || exit 2
    env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests "$suite" --target "$target" \
        --methods "$methods" --shard "$i/6" --report "$reports/$i.tsv"
    status=$?
    [[ $status -le 1 && -s "$reports/$i.tsv" ]] || exit 2
    git worktree remove "$tree" || exit 2
done
env/bin/python tests/golden/brain/auto_mutations.py . --target "$target" --methods "$methods" --list > "$reports/list"
{ head -1 "$reports/0.tsv"; awk 'FNR>1' "$reports"/*.tsv | LC_ALL=C sort -t $'\t' -k3,3n -k1,1; } > "$suite/mutation_map.tsv"
diff <(awk '/ line [0-9]+:/ {print $1}' "$reports/list" | LC_ALL=C sort) \
     <(tail -n +2 "$suite/mutation_map.tsv" | cut -f1 | LC_ALL=C sort) || exit 2
env/bin/python -m tests.golden.assembly.mutation_table "$suite/mutation_map.tsv"
```

Each row counts the generated changes in one method. Caught includes variants whose pytest subprocess timed out. Accepted variants have individual proofs in `accepted_survivors.json`. A MISSED variant passed the goldens, and an invalid variant could not compile. A dash indicates a compatibility wrapper without a production caller. Frames reach the planner and the reread coroutine directly. The example column names the first recorded case that enters the method.

| Method | Example replay | Generated | Caught | Accepted | MISSED | Invalid |
|---|---|---:|---:|---:|---:|---:|
| `_append_segment` | `orphan_final` | 32 | 24 | 0 | 8 | 0 |
| `_attach_local_evidence` | `orphan_final` | 14 | 8 | 0 | 6 | 0 |
| `_cancel_finalize` | `orphan_final` | 5 | 4 | 0 | 1 | 0 |
| `_cancel_held_continuation_timer` | `hangup_during_bot_audio` | 5 | 4 | 0 | 1 | 0 |
| `_captured_during_bot_audio` | `orphan_final` | 6 | 6 | 0 | 0 | 0 |
| `_claim_open_turn` | `new_turn_cancels_generation` | 19 | 14 | 0 | 5 | 0 |
| `_confirmed_buffer_continuation` | `orphan_final` | 24 | 14 | 0 | 10 | 0 |
| `_consume_pending_turn` | `orphan_final` | 90 | 40 | 0 | 50 | 0 |
| `_discard_held_multiword` | `held_expires` | 7 | 5 | 0 | 2 | 0 |
| `_drop_filler_only_held_text` | `authoritative_during_reply` | 23 | 13 | 0 | 10 | 0 |
| `_drop_stale_held_short_text` | `authoritative_during_reply` | 49 | 26 | 0 | 23 | 0 |
| `_episode_final_in` | `adaptive_resume` | 16 | 10 | 0 | 6 | 0 |
| `_final_is_late` | `orphan_final` | 24 | 17 | 0 | 7 | 0 |
| `_final_provenance` | `orphan_final` | 18 | 15 | 0 | 3 | 0 |
| `_finalize_after_grace` | `orphan_final` | 21 | 13 | 0 | 8 | 0 |
| `_finalize_pending` | `orphan_final` | 4 | 3 | 0 | 1 | 0 |
| `_finish_interrupted_segment` | `reread_unsupported_cancel` | 12 | 8 | 0 | 4 | 0 |
| `_held_answer_window` | `held_short_question_age_400` | 12 | 7 | 0 | 5 | 0 |
| `_held_continuation_watch` | `held_expires` | 5 | 4 | 0 | 1 | 0 |
| `_hold_multiword_segment` | `held_expires` | 12 | 8 | 0 | 4 | 0 |
| `_interim_agreement` | `orphan_final` | 10 | 7 | 0 | 3 | 0 |
| `_is_duplicate_final` | `orphan_final` | 13 | 9 | 0 | 4 | 0 |
| `_maybe_recover_identifier` | `orphan_final` | 45 | 4 | 0 | 41 | 0 |
| `_merge_clarified_fragment` | `orphan_final` | 27 | 3 | 0 | 24 | 0 |
| `_on_physical_speech_resumed` | `adaptive_resume` | 18 | 15 | 0 | 3 | 0 |
| `_on_transcription` | `orphan_final` | 22 | 18 | 0 | 4 | 0 |
| `_plan_short_mislabel_reread` | `orphan_final` | 57 | 29 | 0 | 28 | 0 |
| `_plan_unsupported_reread` | `reread_unsupported_success` | 41 | 19 | 0 | 22 | 0 |
| `_proven_cumulative` | `cumulative_same_open_segment` | 23 | 12 | 0 | 11 | 0 |
| `_reclaim_held_for_confirmed_barge_in` | `late_held_reclaim_same` | 32 | 20 | 0 | 12 | 0 |
| `_recognizable_reply` | `recognizable_two_word_language_switch` | 9 | 5 | 0 | 4 | 0 |
| `_reject_segment` | `reread_unsupported_failure` | 33 | 13 | 0 | 20 | 0 |
| `_reread_short_mislabel` | `reread_mislabel_success` | 24 | 12 | 0 | 12 | 0 |
| `_reread_unsupported` | `reread_unsupported_success` | 22 | 13 | 0 | 9 | 0 |
| `_rescue_language` | `reread_unsupported_success` | 27 | 3 | 0 | 24 | 0 |
| `_retranscribe_short_mislabel` | — | 3 | 0 | 0 | 3 | 0 |
| `_retranscribe_unsupported` | — | 3 | 0 | 0 | 3 | 0 |
| `_rollback_open_turn` | `new_turn_cancels_generation` | 74 | 40 | 0 | 34 | 0 |
| `_schedule_finalize` | `orphan_final` | 7 | 7 | 0 | 0 | 0 |
| `_settle_transcription` | `orphan_final` | 133 | 87 | 0 | 46 | 0 |
| `_settled_grace` | `open_turn_mid_sentence_pause` | 6 | 4 | 0 | 2 | 0 |
| `_should_hold_multiword` | `orphan_final` | 10 | 9 | 0 | 1 | 0 |
| `_smart_turn_says_complete` | `empty_turn_then_late_final` | 17 | 9 | 0 | 8 | 0 |
| `_smart_turn_short_circuit` | `final_inside_vad_stop_window` | 26 | 11 | 0 | 15 | 0 |
| `_start_held_continuation_timer` | `held_expires` | 4 | 3 | 0 | 1 | 0 |
| `_strip_answered_prefix` | `orphan_final` | 21 | 18 | 0 | 3 | 0 |
| `_supersede_held_multiword` | `orphan_final` | 8 | 7 | 0 | 1 | 0 |
| `_tokens_casefold` | `open_turn_mid_sentence_pause` | 3 | 2 | 0 | 1 | 0 |
| `_unrecognized_latin_fragment` | `reread_mislabel_success` | 18 | 10 | 0 | 8 | 0 |
| `process_frame` | `orphan_final` | 55 | 55 | 0 | 0 | 0 |
| `_on_pipeline_start` | `cleanup_during_opening_session_setup` | 5 | 5 | 0 | 0 | 0 |
| `_on_interim_transcription` | `interim_eager_resume_and_final` | 10 | 10 | 0 | 0 | 0 |
| `_on_stt_eager_end_of_turn` | `interim_eager_resume_and_final` | 5 | 5 | 0 | 0 | 0 |
| `_on_greeting_played` | `greeting_and_completed_flow_fences` | 9 | 9 | 0 | 0 | 0 |
| `_on_workflow_closing_played` | `greeting_and_completed_flow_fences` | 7 | 7 | 0 | 0 | 0 |
| `_on_frame_while_closing` | `hangup_during_bot_audio` | 6 | 6 | 0 | 0 | 0 |
| `_on_vad_speech_started` | `adaptive_resume` | 9 | 9 | 0 | 0 | 0 |
| `_on_vad_speech_stopped` | `adaptive_resume` | 15 | 14 | 1 | 0 | 0 |
| `_on_user_started_speaking` | `empty_turn_then_late_final` | 139 | 133 | 6 | 0 | 0 |
| `_on_user_stopped_speaking` | `empty_turn_then_late_final` | 38 | 38 | 0 | 0 | 0 |
| `_on_bot_started_speaking` | `actual_barge_in_after_reply` | 36 | 35 | 1 | 0 | 0 |
| `_on_bot_stopped_speaking` | `actual_barge_in_after_reply` | 38 | 37 | 1 | 0 | 0 |
| **Total** | 60 of 62 entered | 1506 | 995 | 9 | 502 | 0 |

11 recordings still have a held-continuation watcher after the brain's own cleanup. The `held_cleanup` case shows its timer deadline, the pending task in the cleanup snapshot and the driver's subsequent cancellation. Every replay checks for zero remaining tasks and active deadlines after the final drain.

The dispatcher and its twelve frame handlers have zero MISSED variants. The other 49 corridor methods have 502 surviving variants. Their next behavioral changes require closing the corresponding gaps.
