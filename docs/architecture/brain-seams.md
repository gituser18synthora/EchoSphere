# Brain seams and turn assembly proposal

Step 7, measured against `ea143d63` on `brain-refactor`. The runtime is the
approved Step 6 runtime. This document assigns a primary responsibility to every
method, identifies shared state, and proposes the first turn assembly extraction.
It authorizes no implementation before the Step 7 review.

## Reproduce the inventories

Run from the repository root; no application imports, settings, services or
credentials are required:

```bash
python3 scripts/brain_seam_map.py --json > /tmp/brain-seams.json
python3 scripts/brain_seam_map.py --json > /tmp/brain-seams-again.json
cmp /tmp/brain-seams.json /tmp/brain-seams-again.json
python3 scripts/brain_seam_map.py
```

Every method line, line count, async flag and await count below comes from
`methods` in that JSON. `attributes` supplies the read/assignment/mutation matrix;
`methods[].accesses` supplies each access's exact line, column and whether it is
after the first await. `port_accesses` and `external_accesses` supply the adapter
and external consumers. `create_task_sites`, `task_attributes`,
`task_lifecycle_sites`, `task_factory_delegations`, `time_calls`,
`time_call_counts` and `synchronization_sites` supply the task and clock numbers.
The repository path and source positions are stable; no timestamps, absolute
workspace path, object IDs or runtime measurements enter the output.

Analysis conventions:

- A method is a direct function definition in `ConversationBrain`; nested
  functions count toward their enclosing method. Line count includes the `def`
  line through its final statement, including intervening comments and blanks;
  decorator lines are excluded. Calls and data references remain separate.
- Read means a root `self` member is loaded. Assignment replaces/deletes that
  root member. In-place mutation includes subscript writes/deletes, known mutable
  collection methods and nested collaborator-property writes. Augmented assignment
  is both assignment and possible mutation. Alias-derived accesses are conservative
  candidates and retain their operation labels in JSON; arbitrary collaborator
  methods may mutate their object and require a live port even without a listed
  collection mutator.
- “After await” is a **source-position** marker, including nested functions, not a
  control-flow or scheduling proof. An awaited call's arguments can be marked even
  though they are evaluated before suspension. Conversely a later loop iteration
  can revisit a source line before the first await. The marker is a review aid;
  the extraction must preserve *all* live reads at their existing statements.
- Literal `getattr`/`setattr` and constant-string loop slots are resolved. Any
  unresolved dynamic access is printed, never silently treated as absent.
- Primary group describes responsibility, not exclusive ownership of every
  statement in a method. In particular `process_frame` also dispatches lifecycle,
  playback and dialog events, and `_handle_turn` coordinates the other groups.

## Method groups

| Code | Group | Responsibility |
|---|---|---|
| A | Turn assembly | Frame/transcript acceptance, provenance, buffering, turn closure and rewind |
| U | Turn understanding | Language, intent, pending-answer interpretation and decision inputs |
| D | Dialog control | Workflow/policy/tool progression and the completed-turn coordinator |
| R | Reply generation and speech | Reply content, prompt construction, playback, fillers and delivery |
| L | Call lifecycle | Startup, shutdown, cancellation, silence and terminal controls |
| O | Other | Usage, diagnostics and client notification infrastructure |

The method inventory is also the explicit group manifest. To reproduce the group
counts and every matrix cell below, join it to the AST report:

```bash
python3 - <<'PYCODE'
import collections, json
from pathlib import Path
report = json.loads(Path('/tmp/brain-seams.json').read_text())
text = Path('docs/architecture/brain-seams.md').read_text()
lines = text.splitlines()
section = lines[lines.index('<!-- method-inventory:start -->') + 1:lines.index('<!-- method-inventory:end -->')]
groups = {}
for line in section:
    if line.startswith('| `'):
        cells = [cell.strip() for cell in line.strip('|').split('|')]
        groups[cells[0].strip('`')] = cells[1]
assert set(groups) == {method['name'] for method in report['methods']}
print('methods', len(groups), dict(sorted(collections.Counter(groups.values()).items())))
shared = 0
for attribute in report['attributes']:
    modes = {mode: sorted({groups[name] for name in attribute[mode]}) for mode in ('reads', 'assignments', 'in_place')}
    after = {mode: sorted({groups[name] for name in attribute['after_first_await'][mode]}) for mode in modes}
    is_shared = len(set().union(*(set(value) for value in modes.values()))) > 1
    shared += is_shared
    print(attribute['name'], modes, 'SHARED' if is_shared else '-', 'AFTER', after)
print('root members', len(report['attributes']), 'shared', shared, 'bindings', report['attribute_counts'])
print('tasks', len(report['create_task_sites']), [(row['name'], row['storage']) for row in report['task_attributes']])
print('clocks', report['time_call_counts'], 'synchronization', len(report['synchronization_sites']))
PYCODE
```

<!-- summary:start -->
| Group | Methods |
|---|---:|
| A | 68 |
| U | 35 |
| D | 37 |
| R | 81 |
| L | 26 |
| O | 7 |

Total: **254 methods**, **94 async methods**, **333 await expressions**; **222 root members**, **208 shared**.
The roots comprise 214 assigned instance attributes, five class-constant references
and three inherited processor API references (`attribute_counts` / `binding_kind`).
No unresolved dynamic self-member or external brain-member accesses were found.
<!-- summary:end -->

### Complete method inventory

<!-- method-inventory:start -->
| Method | Group | Source line | Lines | Async | Awaits |
|---|---|---:|---:|---|---:|
| `__init__` | L | 886 | 804 | no | 0 |
| `_acknowledge_hold` | D | 5489 | 35 | yes | 1 |
| `_active_identity` | R | 6696 | 2 | no | 0 |
| `_active_tts_engine` | R | 6699 | 10 | no | 0 |
| `_adapt_scripted_ask` | R | 10039 | 31 | yes | 1 |
| `_add_speaker_references` | A | 2943 | 9 | yes | 1 |
| `_answer_closing_followup_bounded` | D | 6334 | 80 | yes | 3 |
| `_answer_context_clarification` | R | 10767 | 35 | yes | 1 |
| `_answer_hearing_probe` | D | 6577 | 42 | yes | 3 |
| `_answer_option_inputs` | U | 8551 | 48 | yes | 1 |
| `_answer_pickup_hello` | R | 7498 | 53 | yes | 4 |
| `_answer_workflow_closing_followup` | D | 6259 | 74 | yes | 3 |
| `_answering_machine_prompt` | D | 5887 | 25 | no | 0 |
| `_append_segment` | A | 2465 | 59 | no | 0 |
| `_apply_caller_level` | A | 3024 | 150 | yes | 0 |
| `_apply_classification` | U | 9079 | 110 | no | 0 |
| `_arm_latency_filler` | R | 6906 | 72 | yes | 1 |
| `_arm_silence_timer` | L | 5348 | 24 | no | 0 |
| `_attach_local_evidence` | A | 2563 | 17 | no | 0 |
| `_attention_only_turn` | D | 5757 | 11 | no | 0 |
| `_attention_reaction` | D | 5769 | 8 | no | 0 |
| `_backchannel_monitor` | R | 6733 | 50 | yes | 2 |
| `_bare_yes_no_turn` | D | 5932 | 30 | no | 0 |
| `_begin_do_not_call` | L | 6052 | 40 | yes | 6 |
| `_begin_hangup` | L | 6012 | 39 | yes | 6 |
| `_begin_reply_tracking` | R | 5527 | 11 | no | 0 |
| `_build_orchestration_llm` | L | 1710 | 24 | no | 0 |
| `_call_context_instruction` | R | 10409 | 30 | no | 0 |
| `_cancel_finalize` | A | 4478 | 4 | yes | 1 |
| `_cancel_generation` | L | 5196 | 27 | yes | 2 |
| `_cancel_held_continuation_timer` | A | 2864 | 4 | no | 0 |
| `_cancel_latency_filler` | R | 7004 | 13 | yes | 1 |
| `_cancel_workflow_close` | L | 6249 | 9 | no | 0 |
| `_captured_during_bot_audio` | A | 2583 | 3 | no | 0 |
| `_claim_open_turn` | A | 4545 | 30 | no | 0 |
| `_classify_turn` | U | 9032 | 46 | yes | 2 |
| `_close_answering_machine` | L | 5913 | 18 | yes | 3 |
| `_close_call_by_decision` | L | 6659 | 13 | yes | 1 |
| `_close_call_completed` | L | 6189 | 32 | yes | 2 |
| `_close_with_flow_do_not_call` | D | 6159 | 29 | yes | 2 |
| `_close_workflow_completed` | L | 6222 | 26 | yes | 1 |
| `_closing_acknowledgement` | D | 5828 | 21 | no | 0 |
| `_closing_reanswer_option` | D | 6421 | 15 | no | 0 |
| `_collect_speaker_segment` | A | 2879 | 36 | no | 0 |
| `_confirmed_buffer_continuation` | A | 2386 | 37 | no | 0 |
| `_constrained_generate` | R | 10071 | 53 | yes | 1 |
| `_consume_pending_turn` | A | 4781 | 136 | yes | 12 |
| `_consume_speech_preface` | R | 7338 | 7 | no | 0 |
| `_context_response_instruction` | R | 10548 | 3 | no | 0 |
| `_conversation_stage` | D | 8385 | 9 | no | 0 |
| `_conversation_uses_other_indic_script` | R | 8911 | 6 | no | 0 |
| `_decide_turn` | U | 8668 | 63 | yes | 1 |
| `_decision_text_matches_language` | R | 8918 | 17 | no | 0 |
| `_decision_writes_reply_text` | L | 1691 | 18 | no | 0 |
| `_deliver_grounded_workflow_reply` | R | 10125 | 99 | yes | 5 |
| `_deterministic_answer` | U | 8462 | 73 | no | 0 |
| `_deterministic_answer_decision` | U | 8600 | 11 | no | 0 |
| `_deterministic_fast_path` | U | 8395 | 35 | no | 0 |
| `_direct_reply_text` | R | 8936 | 49 | no | 0 |
| `_disarm_silence_timer` | L | 5343 | 4 | no | 0 |
| `_discard_decision_prefetch` | U | 4425 | 19 | no | 0 |
| `_discard_extraction_ahead` | D | 9488 | 20 | no | 0 |
| `_discard_held_multiword` | A | 2842 | 13 | yes | 0 |
| `_discard_kb_prefetch` | R | 4473 | 4 | no | 0 |
| `_discard_speculation` | R | 4370 | 22 | no | 0 |
| `_discard_suspects` | A | 3012 | 11 | no | 0 |
| `_do_not_call_flow` | D | 6149 | 9 | yes | 1 |
| `_do_not_call_flow_name` | D | 6093 | 8 | no | 0 |
| `_drop_filler_only_held_text` | A | 2587 | 31 | no | 0 |
| `_drop_stale_held_short_text` | A | 2652 | 81 | no | 0 |
| `_early_ack_allowed` | R | 7077 | 15 | no | 0 |
| `_early_ack_context` | R | 7043 | 33 | no | 0 |
| `_end_backchannel_window` | R | 6812 | 4 | no | 0 |
| `_end_call_no_response` | L | 5418 | 26 | yes | 5 |
| `_end_hold` | D | 5454 | 9 | no | 0 |
| `_end_identifier_capture` | D | 10013 | 25 | no | 0 |
| `_ensure_session_setup` | L | 11539 | 14 | yes | 3 |
| `_episode_final_in` | A | 4049 | 25 | no | 0 |
| `_final_is_late` | A | 4075 | 19 | no | 0 |
| `_final_provenance` | A | 2350 | 35 | no | 0 |
| `_finalize_after_grace` | A | 4483 | 25 | yes | 2 |
| `_finalize_pending` | A | 4023 | 4 | no | 0 |
| `_finish_interrupted_segment` | A | 3303 | 24 | no | 2 |
| `_finish_workflow_close` | L | 6620 | 38 | yes | 3 |
| `_flush_pending_controls` | L | 6677 | 6 | yes | 1 |
| `_gap_since_last_speech` | A | 8337 | 5 | no | 0 |
| `_generate_reply` | R | 10803 | 273 | yes | 15 |
| `_generation_in_flight` | L | 6693 | 2 | no | 0 |
| `_generation_messages` | R | 11103 | 47 | no | 0 |
| `_goal_policy_redirect_instruction` | R | 9016 | 15 | no | 0 |
| `_greeting_question_heard_after` | R | 7413 | 12 | no | 0 |
| `_handle_call_control` | D | 9406 | 19 | yes | 5 |
| `_handle_handoff` | D | 9426 | 17 | yes | 2 |
| `_handle_turn` | D | 7552 | 776 | yes | 50 |
| `_handle_workflow` | D | 9509 | 459 | yes | 11 |
| `_held_answer_window` | A | 2639 | 12 | no | 0 |
| `_held_continuation_watch` | A | 2869 | 6 | yes | 2 |
| `_heuristic_options` | U | 10650 | 13 | no | 0 |
| `_hmm_affirm` | U | 10630 | 6 | no | 0 |
| `_hold_ack_reply` | D | 5464 | 24 | no | 0 |
| `_hold_active` | D | 5445 | 8 | no | 0 |
| `_hold_multiword_segment` | A | 2743 | 31 | yes | 0 |
| `_identifier_attempt` | A | 4944 | 9 | no | 0 |
| `_identifier_confirmation_answer` | U | 4954 | 5 | no | 0 |
| `_identifier_payload` | U | 4932 | 11 | no | 0 |
| `_identity_fast_path` | U | 8431 | 23 | no | 0 |
| `_identity_reply_note` | U | 8612 | 23 | no | 0 |
| `_identity_rule_decision` | U | 8636 | 9 | no | 0 |
| `_identity_subject_name` | U | 8646 | 21 | no | 0 |
| `_interim_agreement` | A | 2544 | 18 | no | 0 |
| `_interrupt_opening_greeting` | R | 7453 | 11 | no | 0 |
| `_is_duplicate_final` | A | 2525 | 18 | no | 0 |
| `_kb_answer_for_workflow_turn` | R | 10467 | 47 | yes | 2 |
| `_knowledge_intent_in_turn` | R | 10440 | 26 | no | 0 |
| `_known_do_not_call_flow` | D | 6102 | 7 | no | 0 |
| `_language_instruction` | R | 10379 | 15 | no | 0 |
| `_latency_cue_context` | R | 6832 | 37 | no | 0 |
| `_latency_cue_engine` | R | 6979 | 24 | no | 0 |
| `_learn_do_not_call_target` | D | 6122 | 26 | yes | 2 |
| `_mark_reply_heard` | R | 5610 | 8 | no | 0 |
| `_match_supported` | U | 4921 | 10 | no | 0 |
| `_maybe_recover_identifier` | A | 4716 | 64 | yes | 1 |
| `_maybe_resume_interrupted_reply` | R | 5975 | 36 | yes | 3 |
| `_maybe_switch_language` | U | 4960 | 222 | yes | 4 |
| `_merge_clarified_fragment` | A | 4680 | 35 | yes | 1 |
| `_missing_stt_pending_question` | A | 5322 | 6 | no | 0 |
| `_missing_stt_repeat_prompt` | A | 5329 | 13 | no | 0 |
| `_naturalness_critical_reason` | R | 7357 | 36 | no | 0 |
| `_note_llm_call` | O | 11579 | 20 | no | 0 |
| `_note_meaningful_input` | A | 5226 | 18 | no | 0 |
| `_note_provider_outcome` | O | 11632 | 17 | no | 0 |
| `_note_reply_playback_pause` | R | 5539 | 9 | no | 0 |
| `_note_trusted_turn` | A | 2976 | 35 | no | 0 |
| `_note_unheard_reply` | R | 5721 | 17 | no | 0 |
| `_notify_client` | O | 7280 | 20 | yes | 1 |
| `_observe_language_candidate` | U | 5183 | 8 | no | 0 |
| `_offered_answer_option` | U | 8536 | 14 | no | 0 |
| `_on_latency_ack_played` | R | 7020 | 13 | no | 0 |
| `_on_latency_cue_played` | R | 7034 | 8 | no | 0 |
| `_on_physical_speech_resumed` | A | 4509 | 35 | yes | 3 |
| `_on_reply_interrupted` | R | 5619 | 38 | no | 0 |
| `_on_reply_tts_complete` | R | 5578 | 31 | no | 0 |
| `_on_reply_tts_interrupted` | R | 5658 | 62 | no | 0 |
| `_on_silence_timeout` | L | 5378 | 39 | yes | 2 |
| `_on_transcription` | A | 3246 | 56 | yes | 2 |
| `_open_session` | L | 11512 | 26 | yes | 3 |
| `_orchestration_state` | U | 8732 | 164 | no | 0 |
| `_pending_ask` | U | 10594 | 35 | no | 0 |
| `_pending_ask_from_last_reply` | U | 10637 | 11 | no | 0 |
| `_pending_opening_question` | U | 10664 | 9 | no | 0 |
| `_pickup_hello_only` | R | 7395 | 7 | no | 0 |
| `_pickup_hello_pending` | R | 7403 | 8 | no | 0 |
| `_pickup_response_before_question` | R | 7426 | 26 | no | 0 |
| `_placeholder_values` | R | 10405 | 3 | no | 0 |
| `_plan_early_ack` | R | 7093 | 74 | no | 0 |
| `_plan_latency_cue` | R | 6870 | 35 | no | 0 |
| `_plan_short_mislabel_reread` | A | 3789 | 68 | no | 0 |
| `_plan_unsupported_reread` | A | 3589 | 54 | no | 0 |
| `_play_backchannel` | R | 6784 | 27 | yes | 1 |
| `_prefetch_decision_ready` | R | 6819 | 12 | no | 0 |
| `_prefetch_reusable` | U | 4268 | 19 | no | 0 |
| `_prepare_opening_greeting` | R | 7484 | 13 | no | 0 |
| `_presence_check_only` | D | 6555 | 21 | no | 0 |
| `_proven_cumulative` | A | 2424 | 40 | no | 0 |
| `_push_reply_marker` | R | 5558 | 19 | yes | 1 |
| `_queue_control` | L | 6673 | 3 | no | 0 |
| `_quiet_answer_question` | U | 3182 | 6 | no | 0 |
| `_quiet_answer_repeated` | A | 3189 | 9 | no | 0 |
| `_reask_after_quiet_answer` | A | 3199 | 26 | no | 0 |
| `_reclaim_held_for_confirmed_barge_in` | A | 2794 | 47 | yes | 1 |
| `_recognizable_reply` | A | 3751 | 13 | no | 0 |
| `_record_bot_text` | R | 11491 | 20 | yes | 1 |
| `_record_late_workflow_correction` | D | 6483 | 70 | no | 0 |
| `_record_llm_request_options` | O | 11555 | 23 | no | 0 |
| `_record_llm_usage` | R | 11077 | 25 | no | 0 |
| `_record_speaker_turn_context` | O | 2953 | 22 | no | 0 |
| `_recover_missing_stt_final` | A | 5245 | 21 | yes | 1 |
| `_redirect_off_goal` | R | 8986 | 29 | yes | 2 |
| `_refresh_account_amounts` | D | 9271 | 51 | yes | 1 |
| `_reject_segment` | A | 3904 | 74 | yes | 3 |
| `_reopen_completed_workflow` | D | 6437 | 45 | yes | 1 |
| `_repeat_unheard_reply` | R | 5963 | 11 | yes | 1 |
| `_reply_cut_early` | R | 2619 | 19 | no | 0 |
| `_reply_played_seconds` | R | 5549 | 8 | no | 0 |
| `_reply_prompt` | R | 10674 | 83 | no | 0 |
| `_report_latency` | O | 7301 | 36 | yes | 0 |
| `_reread_short_mislabel` | A | 3858 | 45 | yes | 1 |
| `_reread_unsupported` | A | 3644 | 49 | yes | 1 |
| `_rescue_language` | A | 3694 | 55 | no | 0 |
| `_reset_language_candidate` | U | 5192 | 3 | no | 0 |
| `_resume_missing_stt_final` | A | 5267 | 54 | yes | 2 |
| `_retain_completed_close` | D | 5850 | 35 | yes | 3 |
| `_retranscribe_short_mislabel` | A | 3784 | 4 | yes | 1 |
| `_retranscribe_unsupported` | A | 3584 | 4 | yes | 1 |
| `_rollback_open_turn` | A | 4576 | 103 | yes | 2 |
| `_run_decision_warmup` | L | 11612 | 19 | yes | 1 |
| `_run_intent_tool` | D | 9190 | 80 | yes | 2 |
| `_say` | R | 11392 | 49 | yes | 6 |
| `_say_opening_greeting` | R | 7465 | 18 | yes | 3 |
| `_say_quiet_reask` | R | 3226 | 19 | yes | 3 |
| `_schedule_finalize` | A | 4153 | 25 | yes | 1 |
| `_scope_adherence_block` | R | 10349 | 29 | no | 0 |
| `_score_speaker_segment` | A | 2916 | 10 | yes | 1 |
| `_seed_speaker_reference` | A | 2927 | 15 | no | 0 |
| `_settle_transcription` | A | 3328 | 255 | yes | 15 |
| `_settled_grace` | A | 4140 | 12 | no | 0 |
| `_short_answer_kind` | U | 3176 | 5 | no | 0 |
| `_short_barge_in_context` | U | 5778 | 49 | no | 0 |
| `_short_reply_rules` | R | 10577 | 16 | no | 0 |
| `_should_hold_multiword` | A | 2734 | 8 | no | 0 |
| `_silence_watch` | L | 5373 | 4 | yes | 2 |
| `_smart_turn_says_complete` | A | 4028 | 20 | no | 0 |
| `_smart_turn_short_circuit` | A | 4095 | 44 | yes | 2 |
| `_snapshot_context_clarification` | U | 10758 | 8 | no | 0 |
| `_speak_memory_greeting` | R | 11650 | 80 | yes | 2 |
| `_speak_preface` | R | 7346 | 10 | yes | 1 |
| `_speak_transient` | R | 7168 | 18 | yes | 3 |
| `_speak_unsupported_language_notice` | R | 3998 | 22 | yes | 1 |
| `_speculative_classification` | U | 4288 | 19 | yes | 1 |
| `_spoken_form` | R | 11442 | 48 | no | 0 |
| `_start_backchannel_monitor` | R | 6710 | 13 | no | 0 |
| `_start_decision_prefetch` | U | 4179 | 87 | no | 0 |
| `_start_decision_warmup` | L | 11600 | 11 | no | 0 |
| `_start_do_not_call_lookup` | D | 6110 | 11 | no | 0 |
| `_start_extraction_ahead` | D | 9454 | 33 | no | 0 |
| `_start_held_continuation_timer` | A | 2856 | 7 | no | 0 |
| `_start_kb_prefetch` | R | 4445 | 27 | no | 0 |
| `_start_speculative_reply` | R | 4308 | 36 | no | 0 |
| `_stop_backchannel_monitor` | R | 6724 | 8 | yes | 1 |
| `_stream_grounded_rewrite` | R | 10225 | 121 | yes | 10 |
| `_stream_llm_tokens` | R | 11151 | 240 | yes | 18 |
| `_strip_answered_prefix` | A | 2314 | 35 | no | 0 |
| `_supersede_held_multiword` | A | 2775 | 18 | yes | 1 |
| `_supersede_unheard_reply` | A | 8343 | 41 | no | 0 |
| `_supported_language_names` | R | 3979 | 18 | no | 0 |
| `_supported_languages` | U | 4918 | 2 | no | 0 |
| `_sync_identifier_capture` | D | 9969 | 43 | no | 0 |
| `_take_decision` | U | 4393 | 31 | yes | 2 |
| `_take_speculation` | R | 4345 | 24 | no | 0 |
| `_take_unheard_reply` | R | 5739 | 16 | no | 0 |
| `_terminal_turn_reanswerable` | D | 6415 | 5 | no | 0 |
| `_time_context_instruction` | R | 10395 | 9 | no | 0 |
| `_tokens_casefold` | A | 2311 | 2 | no | 0 |
| `_track_stt_usage` | O | 2268 | 34 | no | 0 |
| `_unheard_reply_merge_window_open` | A | 8329 | 7 | no | 0 |
| `_unrecognized_latin_fragment` | A | 3766 | 17 | no | 0 |
| `_verify_payment_reference` | D | 9323 | 82 | yes | 1 |
| `_workflow_context_instruction` | R | 10515 | 31 | no | 0 |
| `_workflow_identity_pending` | U | 8455 | 6 | no | 0 |
| `_workflow_turn_inputs` | D | 9444 | 9 | no | 0 |
| `begin_shutdown` | L | 7187 | 11 | no | 0 |
| `cleanup` | L | 7199 | 78 | yes | 6 |
| `process_frame` | A | 1737 | 530 | yes | 32 |
| `speak_greeting` | R | 11731 | 5 | yes | 1 |
<!-- method-inventory:end -->

### Every root member and its groups

`R` = read, `W` = assignment/replacement, `M` = in-place mutation/candidate.
“Shared” means the union of groups in these three columns has more than one
member, including construction and cleanup in L. This deliberately includes
lifetime-only sharing; it does not claim that every shared member has concurrent
writers. The final column lists groups and modes touched lexically after an await.
Inherited `create_task`, `cancel_task` and `push_frame` are callable API entries,
not mutable application state, and are retained in the inventory as such.

<!-- attribute-inventory:start -->
| Root member | Read groups | Assign groups | In-place groups | Shared | After await (group:modes) |
|---|---|---|---|---|---|
| `_ANSWERED_PREFIX_MIN_WORDS` | A | — | — | no | — |
| `_ANSWERED_PREFIX_WINDOW` | A | — | — | no | — |
| `_DIRECT_SPEAK_DECISION_ACTIONS` | R | — | — | no | — |
| `_DIRECT_SPEAK_PLAN_ACTIONS` | R | — | — | no | — |
| `_SHORT_REPLY_RULES` | R | — | — | no | — |
| `_account_tool` | D, L | L | — | yes | D:R |
| `_active_workflow` | A, D, R, U | A, D, L | D | yes | A:RW; D:RWM; R:R; U:R |
| `_allowed_stt_languages` | A | L | — | yes | A:R |
| `_announcement_in_turn` | A | A, L | — | yes | A:RW |
| `_audio_gate` | A, D, L, R, U | L | — | yes | D:R; L:R; R:R |
| `_authoritative_eot` | A | L | — | yes | A:R |
| `_backchannel_active` | A | L, R | — | yes | A:R |
| `_backchannel_task` | R | L, R | — | yes | — |
| `_batch_transcriber` | A, D | L | — | yes | A:R |
| `_bot_speaking` | A, L, R, U | A, L | — | yes | A:RW; L:R; R:R |
| `_call_context` | D, L, R | L | D, L | yes | D:RM; L:RM |
| `_caller_language_confirmed` | A | L, U | — | yes | U:W |
| `_caller_level` | A, U | L | — | yes | — |
| `_claimed_audio_starts` | A | L | A | yes | — |
| `_claimed_semantic_snapshots` | A | L | A | yes | — |
| `_clarify_rollback` | A | A, D, L | — | yes | A:R; D:W; L:W |
| `_classify_prefetch` | L, U | L, U | — | yes | L:RW; U:R |
| `_client_info` | L | L | — | no | L:R |
| `_closing` | A, D, L, R, U | L | — | yes | A:R; D:R; L:RW; R:R |
| `_closing_followup_limit` | A, D, L | D, L | — | yes | A:R; D:RW |
| `_closing_followups` | D, L | D, L | D | yes | — |
| `_complete_endpoint` | A | L | — | yes | A:R |
| `_completed_workflow` | A, D, R, U | D, L | D | yes | A:R; D:RWM; R:R |
| `_completed_workflow_id` | D | D, L | — | yes | D:RW |
| `_config` | A, D, L, R, U | L | D, R | yes | D:RM; L:R; R:R; U:R |
| `_continuation_gap_s` | A | L | — | yes | A:R |
| `_conversation_language` | A, D, L, R, U | L, U | D, R, U | yes | A:R; D:RM; L:R; R:R; U:RW |
| `_decision_engine` | L, U | L | — | yes | U:R |
| `_decision_prefetch` | L, R, U | L, U | — | yes | L:RW; U:R |
| `_decision_warmup_task` | L | L | — | no | L:RW |
| `_delivery_instruction` | L | L | — | no | — |
| `_detached_segment_tasks` | A, L | L | A | yes | L:R |
| `_deterministic_answers` | U | L | — | yes | — |
| `_dnc` | L | D, L | — | yes | D:W; L:R |
| `_early_ack_ms` | R | L | — | yes | — |
| `_early_ack_spoken_turn` | D | L, R | — | yes | D:R |
| `_early_cut_turn` | A | A, L | — | yes | A:RW |
| `_extraction_ahead` | D | D, L | D | yes | D:RM |
| `_farewell_cut_played` | D | D, L, R | — | yes | D:RW |
| `_farewell_replayed` | D | D, L | — | yes | D:RW |
| `_finalize_grace` | A | L | — | yes | A:R |
| `_finalize_settle` | A | L | — | yes | — |
| `_finalize_task` | A | A, L | — | yes | A:W |
| `_flow_answer_contract` | A, R | D, L | — | yes | A:R; D:W |
| `_flow_dnc_lookups` | D | L | D | yes | D:RM |
| `_flow_dnc_targets` | D | L | D | yes | D:RM |
| `_generation` | A, D, L, U | A, D, L | — | yes | A:RW; D:W; L:R |
| `_goal_engine` | D, L, U | L | D, U | yes | D:RM; L:R; U:RM |
| `_goal_policy` | D, L, R, U | L | D, R, U | yes | D:R |
| `_goal_session` | A, D, R, U | L | A, R | yes | D:R |
| `_guardrails` | D, L, R | L | D | yes | D:RM; R:R |
| `_heard_nodes` | A, D, R, U | L, R | A, D, R | yes | A:RM; D:RM |
| `_hearing_probe_pending` | A, D, L, R, U | A, D, L | — | yes | D:RW |
| `_held_continuation_task` | A | A, L | — | yes | A:W |
| `_held_multiword` | A, L | A, L | A, L | yes | A:R |
| `_held_segment_guard` | A | L | — | yes | A:R |
| `_history` | A, D, L, R, U | L | A, D, L, R | yes | A:RM; D:RM; L:RM; R:RM; U:R |
| `_hold_acknowledged_at` | D | D, L | — | yes | — |
| `_hold_episode_started_at` | D | D, L | — | yes | — |
| `_hold_requested_at` | D, L | D, L | — | yes | — |
| `_hold_trust_decision` | D | L | D | yes | D:RM |
| `_identifier_capture` | A, D, R, U | D, L | A | yes | A:R; D:R; R:R |
| `_identifier_pause_window` | D | L | — | yes | — |
| `_identity` | A, D, R, U | L | A, D | yes | D:RM; R:R |
| `_intent_pipeline` | D, U | L | D, U | yes | D:RM; U:RM |
| `_interim_texts` | A, L | L | A, L | yes | A:RM; L:RM |
| `_interrupted_reply` | A, R | A, D, L, R | — | yes | A:W; D:W |
| `_kb_prefetch` | R | L, R | R | yes | R:R |
| `_knowledge` | D, R | L | R | yes | D:R; R:R |
| `_language_candidate` | U | L, U | — | yes | — |
| `_language_candidate_count` | U | L, U | U | yes | U:R |
| `_language_instruction_cache` | L, R | L | L, R | yes | L:RM |
| `_last_bot_reply` | A, D, L, R, U | A, L, R | R | yes | A:RW; D:R; L:W; R:RW; U:R |
| `_last_buffered_final` | A | A, L | A | yes | A:RWM; L:W |
| `_last_dispatched_turn` | A | A, L | — | yes | A:W |
| `_last_final_at` | A | A, L | — | yes | A:RW |
| `_last_gate_snapshot` | A | A, L | — | yes | — |
| `_last_missing_stt_generation` | A | A, L | — | yes | — |
| `_last_speaker_attribution` | O | A, L | — | yes | A:W |
| `_last_turn_closed_at` | A | A, L | — | yes | A:W |
| `_last_turn_detected_language` | A, D | L, U | — | yes | D:R |
| `_last_vad_speech_s` | A | A, L | — | yes | A:W |
| `_last_vad_started_at` | A, R | A, L | — | yes | A:W |
| `_last_vad_stop_secs` | A | A, L | — | yes | A:W |
| `_last_vad_stopped_at` | A, L | A, L | — | yes | A:RW; L:R |
| `_latency` | A, D, L, O, R, U | L | D, L, O, R | yes | A:R; D:RM; R:R; U:R |
| `_latency_cue_plan` | R | L, R | — | yes | — |
| `_latency_filler` | D, R | L | — | yes | D:R; R:R |
| `_latency_filler_turn_id` | R | L, R | — | yes | R:R |
| `_latest_caller_signal` | R | A, D, L | — | yes | A:W; D:W; R:R |
| `_llm` | D, R | L | D | yes | D:RM; R:R |
| `_llm_max_characters` | L, R | L | R | yes | R:R |
| `_llm_max_retries` | R | L | — | yes | R:R |
| `_llm_max_tokens` | R | L | — | yes | R:R |
| `_llm_temperature` | R | L | — | yes | R:R |
| `_naturalness` | D, L, R | L | D | yes | D:RM; L:R; R:R |
| `_naturalness_ms` | D | D, L | — | yes | D:RW |
| `_notified_unsupported_languages` | A, U | L | A, U | yes | A:RM |
| `_open_turn_audio` | A, O | A, L | — | yes | A:W |
| `_open_turn_audio_start` | A | A, L | — | yes | A:W |
| `_open_turn_completed_at` | A | A, D, L, R | — | yes | A:W; D:W; R:W |
| `_open_turn_level_samples` | A | A, L | — | yes | A:W |
| `_open_turn_pending_ask_shape` | A | D, L | — | yes | A:R |
| `_open_turn_pending_exact_ahead` | A, D | D, L | — | yes | A:R; D:R |
| `_open_turn_pending_hub_edges` | A, D | D, L | — | yes | A:R; D:R |
| `_open_turn_pending_hub_options` | A, D | D, L | — | yes | A:R; D:R |
| `_open_turn_pending_hub_plain_yes` | A, D | D, L | — | yes | A:R; D:R |
| `_open_turn_pending_hub_signals` | A, D | D, L | — | yes | A:R; D:R |
| `_open_turn_pending_identifier_confirmation` | A | D, L | — | yes | A:R |
| `_open_turn_pending_question` | A, D, O | D, L | — | yes | A:R; D:R |
| `_open_turn_record` | A, D | A, D, L, R | — | yes | A:RW; D:RW; L:W; R:W |
| `_open_turn_semantic_snapshot` | A, D, U | A, D, L, R, U | D, U | yes | A:RW; D:W |
| `_open_turn_text` | A, D | A, D, L, R | — | yes | A:RW; D:RW; L:W; R:W |
| `_open_turn_vad_episode` | R | A, L | — | yes | A:W |
| `_open_turn_workflow` | A | A, D, L | — | yes | A:RW; L:W |
| `_open_turn_workflow_committed` | A | A, D, L | — | yes | A:RW; D:W |
| `_open_turn_workflow_side_effects` | A | D, L | — | yes | A:R; D:W |
| `_opening_greeting` | A, R | A, D, L, R | A, R | yes | A:RM; D:W; R:RW |
| `_opening_locale_ready` | L | L | — | no | L:RW |
| `_parallel_extraction` | D, R | L | — | yes | — |
| `_payment_tool` | D, L, R | L | — | yes | D:R |
| `_pending_ask_shape` | D, U | A, D, L | — | yes | A:W; D:W |
| `_pending_context_clarification` | A, D, R, U | A, D, L, R | D, R | yes | D:RWM; R:RWM |
| `_pending_controls` | L | L | L | no | — |
| `_pending_exact_ahead` | D, R | A, D, L | — | yes | A:W; D:W |
| `_pending_greeting` | A | A, L, R | — | yes | A:RW |
| `_pending_hub_edges` | D, U | A, D, L | — | yes | A:W; D:W |
| `_pending_hub_options` | A, D, U | A, D, L | — | yes | A:W; D:RW; U:R |
| `_pending_hub_plain_yes` | D, U | A, D, L | — | yes | A:W; D:W |
| `_pending_hub_signals` | D, U | A, D, L | — | yes | A:W; D:W |
| `_pending_identifier_confirmation` | A, D, U | A, D, L | — | yes | A:W; D:W |
| `_pending_language` | A | A, D, L | — | yes | A:RW; D:W |
| `_pending_latency_record` | O | L, O, R | O | yes | L:W; R:W |
| `_pending_level_samples` | A, D | L | A, D | yes | A:RM; D:RM |
| `_pending_missing_stt_generation` | A | A, L | — | yes | A:W |
| `_pending_newest_final_at` | A | A, L | — | yes | — |
| `_pending_newest_spoken_at` | A | A, L | — | yes | — |
| `_pending_segments` | A, L, R, U | A, L | A, L | yes | A:RM; L:RM; R:R |
| `_pending_turn_audio` | A, D | L | A, D | yes | A:RM; D:RM |
| `_pending_workflow_close` | A, L | L | — | yes | A:R; L:RW |
| `_pending_workflow_question` | A, D, U | A, D, L | — | yes | A:W; D:RW; U:R |
| `_physical_speech_active` | A, L, R, U | A, L | — | yes | A:RW; L:R |
| `_pipeline_started` | R | A, L | — | yes | A:W |
| `_policy` | A, D, L, R, U | L | A, D, L, U | yes | A:RM; D:RM; L:RM; R:R; U:RM |
| `_previous_memory` | L, R, U | L | — | yes | L:R; R:R |
| `_queuing_opening_greeting` | R | L, R | — | yes | R:W |
| `_quiet_reask` | A, R | A, L | — | yes | R:R |
| `_quiet_suspect_holds` | A | A, L | A | yes | — |
| `_recorder` | A, D, L, O, R, U | L | A, D, L, O, R, U | yes | A:RM; D:RM; L:RM; R:RM; U:RM |
| `_reply_audio_started` | A, D, R, U | A, L | — | yes | A:RW; D:R; R:R |
| `_reply_audio_started_at` | A, R | A, L, R | — | yes | A:RW |
| `_reply_cut` | R | L, R | — | yes | — |
| `_reply_cut_report` | R | L, R | — | yes | — |
| `_reply_heard` | R, U | L, R | — | yes | — |
| `_reply_marker` | A, R | L, R | R | yes | A:R; R:R |
| `_reply_marker_pushed` | R | L, R | — | yes | — |
| `_reply_nodes` | A, D, L, R, U | D, L, R | — | yes | A:R; D:RW; R:W |
| `_reply_pause_started_at` | R | L, R | — | yes | — |
| `_reply_paused_seconds` | R | L, R | R | yes | — |
| `_reply_text` | A, R | D, L, R | — | yes | D:W; R:W |
| `_reply_tts_complete` | A | L, R | — | yes | A:R |
| `_router` | D, R, U | L | D | yes | D:RM |
| `_runtime_context` | A, D, L, R, U | L | A, D | yes | D:RM; R:R |
| `_scope_instruction` | L | L | — | no | — |
| `_seen_finals` | A, L | L | A, L | yes | L:RM |
| `_session_config_sent` | L | L | — | no | L:W |
| `_short_reply_endpoint` | A | L | — | yes | A:R |
| `_silence_policy` | D, L | L | — | yes | L:R |
| `_silence_prompts` | L | A, L | L | yes | L:R |
| `_silence_task` | L | L | — | no | L:RW |
| `_smart_turn_active` | A, U | L | — | yes | A:R |
| `_smart_turn_closed` | A | A, L | — | yes | A:RW |
| `_smart_turn_threshold` | A | L | — | yes | A:R |
| `_speaker` | A, O | L | — | yes | A:R |
| `_speaker_tap` | A | L | — | yes | — |
| `_speaker_tasks` | A | L | A | yes | — |
| `_speculation` | D, R | L, R | — | yes | D:R |
| `_speculative_reply` | R | L | — | yes | — |
| `_speech_start_at` | A | A, L | — | yes | A:RW |
| `_speech_start_kinds` | A | A, L | A | yes | A:RWM |
| `_speech_start_open` | A | A, L | — | yes | A:RW |
| `_speech_start_serial` | A | A, L | A | yes | A:RWM |
| `_static_system` | R | L | R | yes | L:W |
| `_stt_repeat_prompts` | A | A, L | A | yes | A:R |
| `_suspect_in_turn` | A | A, L | — | yes | A:RW |
| `_suspect_segments` | A | L | A | yes | A:R |
| `_suspects_held_during_bot_audio` | A | A, L | A | yes | A:RW |
| `_terminal_farewell_tail` | D, L | L | — | yes | D:R |
| `_terminal_outcome_slots` | D, U | D, L | D | yes | D:RW |
| `_terminal_turn` | D, U | D, L | D | yes | D:RWM |
| `_time_context_enabled` | D, R | L | D | yes | D:RM; R:R |
| `_tools` | D | L | — | yes | D:R |
| `_transcript_timing` | A, L | L | A | yes | A:R; L:R |
| `_transfer_requested` | D, L | D, L | — | yes | D:RW; L:R |
| `_turn_active` | A, L, R | A, L | — | yes | A:RW; L:R; R:R |
| `_turn_audio_start` | A, D | L | D | yes | A:R; D:RM |
| `_turn_counter` | A, D, O, R, U | D, L, R | D, R | yes | D:RWM |
| `_turn_reply_queued` | D, R | D, L, R | — | yes | D:RW; R:RW |
| `_turn_speech_plan` | D, R | D, L, R | R | yes | D:RW; R:R |
| `_unheard_repeated` | D, R | D, L, R | — | yes | D:RW |
| `_unheard_reply` | R | A, D, L, R | R | yes | A:W; D:W |
| `_unheard_reply_guard` | A, R | L | — | yes | — |
| `_unsupported_notice_spoken` | R | L, R | — | yes | — |
| `_unsupported_streak` | A | A, L | A | yes | A:RWM |
| `_vad_episode` | A, R | A, L | A | yes | A:RWM |
| `_vad_started_at` | A | A, L | — | yes | A:RW |
| `_verified_runtime_context_block` | R | A, D, L | R | yes | D:W |
| `_voice_context` | L, R | L, U | L | yes | L:RM; U:W |
| `_workflow_close_serial` | L | L | L | no | — |
| `_workflow_close_task` | A, L | A, L | — | yes | A:RW; L:W |
| `_workflow_ever_routed` | D, R, U | D, L | — | yes | D:RW |
| `_workflow_farewell_active` | A, D, R | D, L | — | yes | A:R; D:RW |
| `_workflow_farewell_text` | D, R | L | — | yes | D:R; R:R |
| `_workflows` | A, D, U | L | D | yes | A:R; D:RM |
| `cancel_task` | A, L, R | — | — | yes | A:R; L:R; R:R |
| `create_task` | A, D, L, R, U | — | — | yes | A:R; D:R |
| `push_frame` | A, L, O, R, U | — | — | yes | A:R; L:R; O:R; R:R; U:R |
<!-- attribute-inventory:end -->

### Understanding adapter and other runtime consumers

The existing `_BrainUnderstandingPorts` remains the template for live state and
late-bound callbacks. Its brain accesses, including method references, are:

<!-- port-inventory:start -->
| Brain member reached | Adapter methods | Modes | Source lines |
|---|---|---|---|
| `_active_workflow` | `active_workflow` | READ | 783 |
| `_apply_classification` | `apply_classification` | READ | 870 |
| `_classify_turn` | `classify_turn` | READ | 865 |
| `_conversation_language` | `conversation_language` | READ | 791 |
| `_deterministic_answer` | `deterministic_answer` | READ | 844 |
| `_deterministic_answer_decision` | `deterministic_answer_decision` | READ | 847 |
| `_deterministic_fast_path` | `deterministic_fast_path` | READ | 841 |
| `_discard_decision_prefetch` | `discard_decision_prefetch` | READ | 838 |
| `_history` | `history` | READ | 807 |
| `_hmm_affirm` | `hmm_affirm` | READ | 873 |
| `_identifier_confirmation_answer` | `identifier_confirmation_answer` | READ | 835 |
| `_identifier_payload` | `identifier_payload` | READ | 832 |
| `_identity_rule_decision` | `identity_rule_decision` | READ | 850 |
| `_last_turn_detected_language` | `last_turn_detected_language` | READ | 795 |
| `_open_turn_record` | `_set_open_turn_record` | ASSIGN | 815 |
| `_open_turn_text` | `_set_open_turn_text` | ASSIGN | 810 |
| `_pending_ask` | `pending_ask` | READ | 829 |
| `_pending_context_clarification` | `pending_context_clarification` | ASSIGN, READ | 799, 803 |
| `_presence_check_only` | `presence_check_only` | READ | 876 |
| `_recorder` | `add_event`, `add_turn`, `flush_event_soon` | READ | 820, 823, 826 |
| `_say` | `say` | READ | 882 |
| `_snapshot_context_clarification` | `snapshot_context_clarification` | READ | 879 |
| `_start_extraction_ahead` | `start_extraction_ahead` | READ | 856 |
| `_start_kb_prefetch` | `start_kb_prefetch` | READ | 853 |
| `_start_speculative_reply` | `start_speculative_reply` | READ | 859 |
| `_take_decision` | `take_decision` | READ | 862 |
| `_workflow_ever_routed` | `workflow_ever_routed` | READ | 787 |
<!-- port-inventory:end -->

External matching is syntactic, for `brain._name`, `self.brain._name` and
`self._brain._name`, across every Python module under `voice_runtime/` and
`shared/`, excluding the analyzed brain source itself. Every matching AST access:

<!-- external-inventory:start -->
| Module:line | Receiver | Member | Access |
|---|---|---|---|
| `voice_runtime/pipeline.py:1364` | `brain` | `_note_reply_playback_pause` | READ |
| `voice_runtime/pipeline.py:1412` | `brain` | `_short_barge_in_context` | READ |
<!-- external-inventory:end -->

`voice_runtime/stt_events.py:74` mentions `brain._is_duplicate_final` in a comment;
it contains no matching AST access. Comments in `pipeline.py` also do not count.
This is the reason the measured consumer list is smaller than the review's
“at least pipeline.py and stt_events.py” hint. Keep the two actual brain callback
names working after extraction, and keep all same-named methods used by tests.

## Tasks and synchronization

<!-- task-inventory:start -->
An `ast.parse` traversal restricted to direct `ConversationBrain` methods, including their nested functions, finds:

| Count | Meaning |
|---:|---|
| 254 | Methods, all represented exactly once in the method manifest above |
| 18 | Direct calls whose function attribute is `create_task`: 17 `self.create_task` and one `asyncio.get_running_loop().create_task` |
| 3 | Direct `asyncio.ensure_future` sites, additional to the 18 |
| 7 | Attributes holding a task directly |
| 4 | Attributes holding a task in a tuple |
| 2 | Attributes holding task sets |
| 3 | `create_task` sites with no task handle retained in a brain attribute |
| 1 | Further delegated `create_task` site inside `SpeculativeReply.__init__` using the brain's injected factory |
| 1 | Further delegated `ensure_future` site creating `PreparedExtraction.task` inside `WorkflowEngine.start_extraction` |
| 23 | Calls spelled `.cancel` inside brain methods: 21 actual Task cancellations plus `speculation.cancel()` and `filler.cancel(reason)` |
| 4 | Calls spelled `self.cancel_task`, which await task cancellation |
| 0 | Lock/RLock construction calls in the class |

The 18 direct creation sites partition as 8 creations for 7 direct task attributes, 4 creations for tuple-held tasks, 3 creations for task sets, and 3 with no retained brain attribute. The extra direct site for task attributes is `_generation`, created for both opening and caller turns. The extra site for task sets is `_speaker_tasks`, populated by two methods.

A reproducible lightweight AST count command, importing no application code:

```bash
python3 - <<'PY'
import ast
from collections import Counter
from pathlib import Path
root = ast.parse(Path('voice_runtime/brain.py').read_text())
brain = next(n for n in root.body if isinstance(n, ast.ClassDef) and n.name == 'ConversationBrain')
methods = [n for n in brain.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
calls = Counter(n.func.attr for method in methods for n in ast.walk(method)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in {'create_task', 'ensure_future', 'cancel', 'cancel_task'})
print(len(methods), dict(calls))
for method in methods:
    for node in sorted(ast.walk(method), key=lambda n: (getattr(n, 'lineno', 0), getattr(n, 'col_offset', 0))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {'create_task', 'ensure_future', 'cancel', 'cancel_task'}:
            print(method.name, node.lineno, ast.unparse(node))
PY
```

Expected counts: `254 {'create_task': 18, 'cancel': 23, 'ensure_future': 3, 'cancel_task': 4}`. This spelling count deliberately includes delegated-object `cancel` calls; the holder tables identify their actual ownership.

## Seven direct task attributes

| Holder | Creator and coroutine | Cancellation owner | Completion / teardown behavior |
|---|---|---|---|
| `_generation` | `process_frame:1752` creates `_open_session()` for pending greeting; `_consume_pending_turn:4910` creates `_handle_turn(text)` | `_cancel_generation:5196` exchanges holder for `None`, discards KB/speculation/extraction ahead, awaits filler cancellation, then `await self.cancel_task(generation)` at 5217 unless absent/done/current task | Caller-turn creation installs done callback `_arm_silence_timer` at 4916. Holder can retain a done task until replaced/cancelled. Generation must not cancel itself when delivering a goodbye. Cleanup calls `_cancel_generation('cleanup')` at 7228 after closing is latched. |
| `_finalize_task` | `_schedule_finalize:4166` creates `_finalize_after_grace(wait, ignore_open_turn)` after awaiting prior finalizer cancellation | `_cancel_finalize:4478` exchanges holder for `None`, then awaits `self.cancel_task(task)` if pending | `_finalize_after_grace:4489` clears holder after its optional sleep and before dispatch-related work. Cleanup explicitly awaits `_cancel_finalize` at 7217. Once the timer clears the holder, later work is the currently executing task rather than a retained finalizer. |
| `_held_continuation_task` | `_start_held_continuation_timer:2860` creates `_held_continuation_watch(_HELD_CONTINUATION_WINDOW_S)` | `_cancel_held_continuation_timer:2864` exchanges holder for `None`, requests `task.cancel()` synchronously if pending | Watcher clears holder after sleeping, then returns if closing. Cancelled on replacement and held-buffer discard; close/no-response paths also call cancellation. `cleanup` itself contains no explicit cancellation/join for this holder. |
| `_silence_task` | `_arm_silence_timer:5371` creates `_silence_watch(delay)` after disarming prior timer | `_disarm_silence_timer:5343` clears holder and synchronously cancels pending task; `cleanup:7207–7212` separately captures and awaits `self.cancel_task`, with synchronous `.cancel()` fallback | Watcher clears holder before `_on_silence_timeout`. This prevents later disarm from cancelling a timeout callback by the old holder. Cleanup uses awaited cancellation intentionally; ordinary disarm does not join. |
| `_workflow_close_task` | `process_frame:1806` creates `_finish_workflow_close(pending)` upon matching `WorkflowClosingPlayedFrame`, only if holder is `None` | `_cancel_workflow_close:6249` clears pending token and task holder, synchronously cancels pending task; called by `_cancel_generation`, interruption/changed-answer paths, and `begin_shutdown` | `_finish_workflow_close:6645` clears holder when committing the close, after grace and live state checks. Cancellation is requested without an explicit join. Cleanup latches closing via `begin_shutdown` first. |
| `_backchannel_task` | `_start_backchannel_monitor:6720` creates `_backchannel_monitor()` | `_stop_backchannel_monitor:6724` clears holder and awaits `self.cancel_task(task)`; used by turn/interruption/close and cleanup | Monitor loops until cancelled; awaited cancellation preserves its speech response boundaries before the next turn. Cleanup awaits it at 7213, then ends the backchannel window. |
| `_decision_warmup_task` | `_start_decision_warmup:11610` creates `_run_decision_warmup()` once per call | `cleanup:7225–7227` clears holder and synchronously cancels if pending | Done holder remains, preventing repeated warm-up. `_run_decision_warmup` re-raises cancellation and absorbs ordinary exceptions. Cleanup requests cancellation without joining this task. `GoalEngine.warm_up` is awaited; it does not create another task itself. |

## Four tuple-held task attributes

| Holder and task position | Creator | Consumer / cancellation owner | Teardown |
|---|---|---|---|
| `_decision_prefetch = (text, task)`, index 1 | `_start_decision_prefetch:4250` creates `_decide_turn(text, mark=False)`; old task cancelled at 4248 if text differs or task unusable | `_take_decision:4400` clears holder, awaits matching task; mismatched task cancelled at 4422. `_discard_decision_prefetch:4432–4439` clears both understanding prefetch slots and cancels pending tasks | Cleanup clears both slots and cancels their tasks at 7220–7224. Cancellation while awaiting a matching task propagates to it, and generation cancellation is re-raised by consumer. No explicit join in discard/cleanup. |
| `_classify_prefetch = (text, task)`, index 1 | `_start_decision_prefetch:4264` creates `_speculative_classification(text)`; old task cancelled at 4262 | `_classify_turn:9046` clears holder, awaits matching task; mismatched task cancelled at 9061. Same shared `_discard_decision_prefetch` method | Same cleanup loop. At most one decision/classifier prefetch applies for the configured engine path. |
| `_kb_prefetch = (text, task)`, index 1 | `_start_kb_prefetch:4463` creates `_knowledge.search(...)`; previous differing/completed holder cancelled at 4460 | `_generate_reply:10842` clears holder, cancels mismatched task at 10844, awaits matching task. `_discard_kb_prefetch:4473` clears holder and cancels pending task | `_cancel_generation` calls `_discard_kb_prefetch`, including cleanup's `_cancel_generation('cleanup')`. No explicit join for discarded prefetch. |
| `_extraction_ahead = (text, workflow_name, task)`, index 2 | `_start_extraction_ahead:9474` creates `engine.start_extraction(...)`; replaces prior work via `_discard_extraction_ahead` | `_handle_workflow:9544` clears holder and passes matching task to `handle_turn_detailed(extraction_ahead=...)`; mismatch restores then discards. `_discard_extraction_ahead:9488` cancels outer task, adding `_cancel_prepared` done callback if pending; ready result's inner `prepared.task` is cancelled | `_cancel_generation` and `cleanup` both discard unconsumed holder. Once transferred to workflow engine, ownership is local to `handle_turn_detailed`, not this attribute. Outer and inner cancellations in discard are synchronous. |

The slot-string loops use `getattr(self, slot)` and `setattr(self, slot, None)` for decision/classifier slots. An attribute-only scanner must resolve or explicitly report those dynamic accesses. `_pending_workflow_close` is a token/workflow tuple, not a task tuple; `_flow_dnc_lookups` contains workflow name strings, not tasks.

## Two task sets

| Holder | Creation / membership | Cancellation and completion |
|---|---|---|
| `_speaker_tasks` (initialized at 1468) | `_collect_speaker_segment:2912` creates `_score_speaker_segment(entry, context)`; `_seed_speaker_reference:2939` creates `_add_speaker_references(samples, reason)`; both add task and register `self._speaker_tasks.discard` done callback | No explicit cancellation or join of this set anywhere in `ConversationBrain`, including cleanup. Child coroutines await `asyncio.to_thread` scoring/reference calls. Callback removes completed tasks; underlying thread work is not task cancellation-aware by itself. |
| `_detached_segment_tasks` (initialized at 1640) | `_finish_interrupted_segment:3324` uses raw running-loop `create_task(finish())`, adds task at 3325 and registers discard callback at 3326 | `cleanup:7215–7216` cancels each snapshot member without joining. Nested `finish()` awaits the shielded reread task without shield, so cancelling `finish` propagates to an in-progress reread. It checks closing before settling the recovered segment. These tasks are outside the brain's injected pipecat task factory. |

## Creation sites without a retained brain task handle

| Site | Work | Existing cleanup boundary |
|---|---|---|
| `_reask_after_quiet_answer:3221` | `self.create_task(self._say_quiet_reask(question))` | No retained task attribute and no explicit cancellation by cleanup. Coroutine waits for current caller activity up to a deadline, waits another 0.15s, then rechecks closing, speech, pending text, generation and same pending question before speaking. It uses the pipecat task factory. |
| `_start_do_not_call_lookup:6118` | `self.create_task(self._do_not_call_flow())` | No task handle; `_flow_dnc_lookups` is only a set of names to suppress duplicate lookups. No explicit cancellation/join by cleanup. Definition discovery may finish and update `_flow_dnc_targets`/`_flow_answer_contract`. |
| `_handle_workflow:9598` | `self.create_task(self._learn_do_not_call_target(workflow_name))` | Same lookup-name bookkeeping and no retained task handle or explicit per-task cancellation/join. |

Do not state that `super().cleanup()` cancels all these tasks: in the locally installed pipecat, `FrameProcessor.cleanup` explicitly says it cancels internal input/process tasks only; `BaseObject.cleanup` waits for tracked event handlers, not arbitrary `create_task` tasks. `BaseObject.create_task` delegates to the task manager, and `BaseObject.cancel_task` defaults to a one-second cancellation wait. These package facts are evidence about this checkout's installed dependency, not a proposed runtime contract or change.

## Three direct ensure_future sites, not retained in attributes

1. `_on_transcription:3295`: `reread = asyncio.ensure_future(plan)`, awaited through `asyncio.shield`. If the handler is cancelled, `_finish_interrupted_segment` either immediately cancels `reread` when closing, or starts the detached completion task described above. Ordinary completion settles inline. The task handle starts local, then lives in the detached coroutine closure if transferred.
2. `_stream_llm_tokens:11293`: initial `pending = asyncio.ensure_future(anext(stream))`.
3. `_stream_llm_tokens:11377`: next-token `pending = asyncio.ensure_future(anext(stream))` after a token is handled. A single local pending-token handle is reused, rather than a collection of overlapping pending token tasks. The first-token deadline cancels at 11307; cancellation and output-guardrail exceptions cancel pending work at 11380 and 11384. Those `.cancel()` requests are not joined here. `asyncio.wait({pending}, ...)` waits for the existing task; it does not create another one.

The class also has five `asyncio.wait_for` calls (3654, 3867, 4752, 10087, 11685), which can internally schedule passed coroutines, plus the module-level `_drain_llm_stream` call at 431. These are additional scheduling boundaries beyond explicit `create_task`/`ensure_future` sites, not additional named task attributes. Direct `await asyncio.to_thread(...)` schedules executor work, not an additional explicitly named brain task.

## Delegated object ownership

### Speculative reply

- Brain `_start_speculative_reply:4335` stores a `SpeculativeReply` object in `_speculation`, passing `create_task=self.create_task` at 4342.
- `voice_runtime/speculative_reply.py:55` creates and stores its `_task`, the buffered LLM stream. This is a nineteenth reachable `create_task` creation site, but is outside the 18 direct brain sites.
- Brain `_discard_speculation:4371–4375` clears the object holder and calls `speculation.cancel()`; replacement, prompt mismatch, generation cancellation and cleanup all reach it.
- Brain `_take_speculation:4358` transfers the matching object out of the holder into `_stream_llm_tokens` local state. `SpeculativeReply.replay` has a `finally` that calls `cancel()` at 101, and `cancel` requests `_task.cancel()` if not done at 105.
- The object's cancellation is synchronous; no explicit join is performed by those methods. `_speculation` is an indirect task owner, not one of the seven direct task attributes.

### Prepared semantic extraction

- Outer task in `_extraction_ahead[2]` runs `WorkflowEngine.start_extraction`; that coroutine resolves the definition/state and returns `PreparedExtraction(key, task)`.
- `shared/orchestration/workflow_engine.py:2751` creates the inner task with `asyncio.ensure_future(provider.extract(...))`; `PreparedExtraction.task` is declared at 504. This is distinct from the outer task.
- Brain `_discard_extraction_ahead` cancels outer work if unfinished, and its done callback cancels an already-created inner task when the outer completed successfully. This avoids treating outer completion as completion of semantic extraction.
- On matching handoff, `WorkflowEngine.handle_turn_detailed:2933–2956` awaits the outer task, validates extraction key, awaits a matching prepared task, or cancels a prepared task not used. Cancellation while awaiting the matching inner task propagates to it.
- Current disposal is implemented at those explicit branches, not by a universal `finally` around the whole workflow method. The method has earlier return paths (unknown workflow at 2831, unhandled call control at 2840, paused context question at 2872), and earlier awaits before it consumes `extraction_ahead`. Those paths do not explicitly dispose that parameter. Likewise an exception before the explicit unused-result cancellation can bypass that later statement. This describes existing ownership limits; no failure or leak is asserted without an execution showing that a prepared task exists on such a path.
- `to_thread_abandonable` in `shared/orchestration/async_tools.py:27` also creates a shielded executor task internally; on cancellation it installs `_reap` and abandons its result while thread work continues. That helper is used by workflow definition discovery and other orchestration operations. It is not a new brain task attribute or one of the 18 sites.

## Cleanup ordering and live-state implications

`cleanup` first latches `_closing` via `begin_shutdown`, cancelling workflow-close intent before any callbacks can re-arm work. It captures and awaits silence cancellation; awaits backchannel cancellation; requests cancellation of detached segments; awaits finalizer cancellation; discards speculation and extraction; clears/cancels both understanding prefetch slots; clears/cancels warm-up; and awaits generation cancellation. That final operation also discards KB/speculation/extraction and cancels the latency filler. It then clears retained call data and calls the base cleanup.

The distinction between awaited cancellation and synchronous cancellation must survive extraction. So must clearing a holder before an await, retaining the local captured task across that await, and live reads made after it. Task-created callbacks, closures holding a reread, dictionary/list references used by speaker evidence, and the generation's context-variable snapshot are not equivalent to passing one initial value into an isolated assembly object.

Current explicit cleanup gaps are: no cleanup cancellation/join of `_speaker_tasks`; no explicit cleanup cancellation/join of `_held_continuation_task`; no retained handles for the three listed fire-and-forget tasks; synchronous cancellation without joins for several prefetch/auxiliary tasks; and delegated extraction disposal only in explicit reached branches. This step must document those boundaries and preserve them, rather than silently fixing them.
<!-- task-inventory:end -->

## Clock inventory

<!-- clock-inventory:start -->
Whole-file call sites (not observed runtime executions), including module helpers:

| Clock/timer API | Sites |
|---|---:|
| `asyncio.sleep` | 9 |
| `asyncio.timeout` | 1 |
| `asyncio.wait_for` | 6 |
| `time.monotonic` | 45 |
| `time.perf_counter` | 14 |
| `time.time` | 5 |

The asynchronous stream also uses `asyncio.ensure_future`, `asyncio.wait` and
`asyncio.shield`; those are listed in `task_lifecycle_sites`, not hidden in the
sleep count. The clock API table includes the module-level stream-drain helper;
select `method != None` in `time_calls` for class-only counts.

Exact sites, including method ownership:

| API | Method | Source line |
|---|---|---:|
| `asyncio.wait_for` | `(module helper)` | 431 |
| `time.monotonic` | `process_frame` | 1838 |
| `time.monotonic` | `process_frame` | 1848 |
| `time.monotonic` | `process_frame` | 1854 |
| `time.monotonic` | `process_frame` | 1877 |
| `time.monotonic` | `process_frame` | 2088 |
| `time.monotonic` | `process_frame` | 2183 |
| `time.time` | `process_frame` | 2196 |
| `time.monotonic` | `_strip_answered_prefix` | 2328 |
| `time.monotonic` | `_final_provenance` | 2383 |
| `time.monotonic` | `_append_segment` | 2486 |
| `time.monotonic` | `_is_duplicate_final` | 2535 |
| `time.monotonic` | `_drop_stale_held_short_text` | 2675 |
| `time.monotonic` | `_drop_stale_held_short_text` | 2686 |
| `time.monotonic` | `_hold_multiword_segment` | 2752 |
| `time.monotonic` | `_reclaim_held_for_confirmed_barge_in` | 2802 |
| `asyncio.sleep` | `_held_continuation_watch` | 2870 |
| `time.monotonic` | `_apply_caller_level` | 3159 |
| `time.monotonic` | `_quiet_answer_repeated` | 3191 |
| `time.monotonic` | `_reask_after_quiet_answer` | 3218 |
| `time.monotonic` | `_say_quiet_reask` | 3228 |
| `time.monotonic` | `_say_quiet_reask` | 3229 |
| `asyncio.sleep` | `_say_quiet_reask` | 3230 |
| `asyncio.sleep` | `_say_quiet_reask` | 3231 |
| `time.monotonic` | `_settle_transcription` | 3382 |
| `time.monotonic` | `_settle_transcription` | 3443 |
| `asyncio.wait_for` | `_reread_unsupported` | 3654 |
| `asyncio.wait_for` | `_reread_short_mislabel` | 3867 |
| `time.monotonic` | `_smart_turn_short_circuit` | 4110 |
| `time.monotonic` | `_smart_turn_short_circuit` | 4117 |
| `time.monotonic` | `_settled_grace` | 4149 |
| `time.monotonic` | `_take_speculation` | 4359 |
| `time.monotonic` | `_discard_speculation` | 4388 |
| `asyncio.sleep` | `_finalize_after_grace` | 4487 |
| `time.monotonic` | `_merge_clarified_fragment` | 4693 |
| `asyncio.wait_for` | `_maybe_recover_identifier` | 4752 |
| `time.monotonic` | `_consume_pending_turn` | 4886 |
| `time.monotonic` | `_arm_silence_timer` | 5366 |
| `asyncio.sleep` | `_silence_watch` | 5374 |
| `time.monotonic` | `_hold_active` | 5450 |
| `time.monotonic` | `_hold_ack_reply` | 5477 |
| `time.monotonic` | `_acknowledge_hold` | 5500 |
| `time.monotonic` | `_note_reply_playback_pause` | 5541 |
| `time.monotonic` | `_reply_played_seconds` | 5552 |
| `time.time` | `_answer_hearing_probe` | 6604 |
| `time.monotonic` | `_answer_hearing_probe` | 6618 |
| `asyncio.sleep` | `_finish_workflow_close` | 6621 |
| `time.monotonic` | `_finish_workflow_close` | 6632 |
| `asyncio.sleep` | `_finish_workflow_close` | 6637 |
| `time.monotonic` | `_backchannel_monitor` | 6745 |
| `asyncio.sleep` | `_backchannel_monitor` | 6749 |
| `time.monotonic` | `_backchannel_monitor` | 6754 |
| `time.time` | `_answer_pickup_hello` | 7515 |
| `time.monotonic` | `_answer_pickup_hello` | 7550 |
| `time.perf_counter` | `_handle_turn` | 7553 |
| `time.time` | `_handle_turn` | 7554 |
| `time.perf_counter` | `_handle_turn` | 7826 |
| `time.perf_counter` | `_handle_turn` | 7852 |
| `time.monotonic` | `_handle_turn` | 8142 |
| `time.monotonic` | `_handle_turn` | 8325 |
| `time.monotonic` | `_unheard_reply_merge_window_open` | 8334 |
| `time.monotonic` | `_gap_since_last_speech` | 8341 |
| `time.perf_counter` | `_answer_option_inputs` | 8574 |
| `time.perf_counter` | `_answer_option_inputs` | 8596 |
| `time.perf_counter` | `_handle_workflow` | 9560 |
| `time.perf_counter` | `_handle_workflow` | 9642 |
| `asyncio.wait_for` | `_constrained_generate` | 10087 |
| `time.perf_counter` | `_deliver_grounded_workflow_reply` | 10181 |
| `time.perf_counter` | `_deliver_grounded_workflow_reply` | 10183 |
| `time.perf_counter` | `_stream_grounded_rewrite` | 10249 |
| `time.perf_counter` | `_stream_grounded_rewrite` | 10263 |
| `asyncio.timeout` | `_stream_grounded_rewrite` | 10274 |
| `time.perf_counter` | `_stream_grounded_rewrite` | 10327 |
| `time.time` | `_generate_reply` | 11030 |
| `time.perf_counter` | `_generate_reply` | 11051 |
| `time.monotonic` | `_stream_llm_tokens` | 11286 |
| `time.monotonic` | `_stream_llm_tokens` | 11302 |
| `time.perf_counter` | `_stream_llm_tokens` | 11340 |
| `asyncio.sleep` | `_stream_llm_tokens` | 11390 |
| `asyncio.wait_for` | `_speak_memory_greeting` | 11685 |
<!-- clock-inventory:end -->
