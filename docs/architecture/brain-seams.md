# Brain seams and turn assembly proposal

Since Step 12, the 19 `_open_turn_*` roots are fields of `OpenTurn`.

Since Step 9, the line numbers and counts below refer to `ea143d63`, and the current corridor methods are listed in [corridor_methods.txt](../../tests/golden/assembly/corridor_methods.txt).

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

Total: **254 methods**, **94 async methods**, **333 await expressions**; **222 root members**, **208 shared within the class-method matrix**.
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

This matrix is the lexical inventory of `ConversationBrain` methods only.
For actual coupling to the already-extracted understanding module, union the
semantic U overlay below into each applicable row. The 208 shared roots are a
measurement of this class-method matrix, not a count of all runtime sharing.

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

### Existing understanding boundary: semantic U overlay

The adapter is itself outside `ConversationBrain`, so the preceding lexical
matrix cannot attribute its work to U. For actual group coupling, add the
following reads/writes to the corresponding matrix rows. The adapter table above
is the reproducible lexical source; module-specific mutable effects are stated
separately with their source evidence.

| Brain root | Additional U access | Evidence |
|---|---|---|
| `_active_workflow` | Read live | adapter `active_workflow`, brain.py:783 |
| `_workflow_ever_routed` | Read live | adapter `workflow_ever_routed`, brain.py:787 |
| `_conversation_language` | Read live | adapter `conversation_language`, brain.py:791 |
| `_last_turn_detected_language` | Read live | adapter `last_turn_detected_language`, brain.py:795 |
| `_pending_context_clarification` | Read live / assign at point of use | adapter brain.py:799,803; turn_understanding.py:629 clears after preceding awaits |
| `_history` | Read live / mutate same list | adapter brain.py:807; turn_understanding.py:308–309 append/delete |
| `_open_turn_text` | Assign at point of use | adapter brain.py:810; turn_understanding.py:312 |
| `_open_turn_record` | Assign at point of use | adapter brain.py:815; turn_understanding.py:312 |
| `_recorder` | Read current recorder / recording side effects | adapter brain.py:820,823,826; turn_understanding.py:301,313,318 add turn/event/flush |

Recorder API effects are semantic mutations of the shared collaborator, not
lexical replacement of `_recorder`. Likewise the constructor of
`UnderstandingCollaborators` in `_handle_turn` passes per-turn references to
`_router`, `_runtime_context`, `_guardrails`, `_goal_engine`, `_intent_pipeline`,
`_policy`, `_identity`, `_naturalness` into U (brain.py:7612–7616). Count these as U
views/API access in addition to their class-method groups, without treating them
as pure: `guardrails.begin_turn/check_user_input` and
`naturalness.set_turn_criticality` mutate collaborator state at
turn_understanding.py:288–296. Other opaque APIs can also have effects; the AST
read label is not a purity proof. The eight references can be reproduced by
inspecting the keyword values of that `UnderstandingCollaborators` constructor;
their source accesses are also in `methods[_handle_turn].accesses` in the report.

`UnderstandingInput` already captures `_hold_trust_decision` and
`_time_context_enabled`, along with the derived `completed_followup` local, at
its existing construction point (brain.py:7605–7610). These are the approved
Step 5 value captures consumed by U, not permission to copy any additional
assembly state across an await. Keep them, the collaborator reference captures,
and the adapter's live properties at exactly their current capture/read sites.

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
| `_finalize_task` | `_schedule_finalize:4166` creates `_finalize_after_grace(wait, ignore_open_turn)` after awaiting prior finalizer cancellation | `_cancel_finalize:4478` exchanges holder for `None`, then awaits `self.cancel_task(task)` if pending | `_finalize_after_grace:4488` clears holder after its optional sleep and before dispatch-related work. Cleanup explicitly awaits `_cancel_finalize` at 7217. Once the timer clears the holder, later work is the currently executing task rather than a retained finalizer. |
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


## Turn assembly extraction proposal

This is the proposal for Step 8 review, not a runtime implementation. The first
move is deliberately the frame-to-completed-turn corridor below. Conceptual A
includes additional quality/recovery helpers, which remain named collaborators
in that first move. This keeps their current effects and task ownership explicit.


Conceptual assembly is not identical to the first set of methods moved. `process_frame` is a mixed dispatcher: startup, greeting/playback acknowledgements, workflow close, billing and shutdown handlers precede speech/transcript processing (brain.py:1737–2266). It should move intact with its existing domain actions late-bound through explicit port operations; no branch reordering.

A conservative first extraction moves the 50 methods listed in the generated appendix below: `process_frame`; provenance, deduplication, buffering and held-segment handling; `_on_transcription`, interrupted re-read settlement, transcript quality recovery and rejection; endpoint scheduling; synchronous claims and rollback; clarification merge and identifier recovery; `_consume_pending_turn`. Keep the three speech functions from the contiguous source range (`_reply_cut_early`, `_supported_language_names`, `_speak_unsupported_language_notice`) behind callbacks in the reply/speech group.

In the method manifest above, conceptual A additionally contains the following 18 methods, which this first corridor leaves in the brain behind explicit operations: `_add_speaker_references`, `_apply_caller_level`, `_collect_speaker_segment`, `_discard_suspects`, `_gap_since_last_speech`, `_identifier_attempt`, `_missing_stt_pending_question`, `_missing_stt_repeat_prompt`, `_note_meaningful_input`, `_note_trusted_turn`, `_quiet_answer_repeated`, `_reask_after_quiet_answer`, `_recover_missing_stt_final`, `_resume_missing_stt_final`, `_score_speaker_segment`, `_seed_speaker_reference`, `_supersede_unheard_reply`, `_unheard_reply_merge_window_open`. They remain part of assembly conceptually; retaining them is an explicit proposal for the first physical extraction, not a claim they belong to another group.

Grouping rationale: `_say_quiet_reask` and unsupported-language notices render/speak; `_reply_cut_early` measures playback. `_record_speaker_turn_context` is a recorder/shadow diagnostic. `_short_answer_kind`, `_quiet_answer_question` and `_short_barge_in_context` supply interpretation/context rather than segment ownership. `_held_answer_window` can remain assembly: its purpose is eligibility of a held answer; it queries reply playback through a port.

### Module, input, output and port API

- Module `voice_runtime/turn_assembly.py`, class `TurnAssembler`. No import of `voice_runtime.brain`, and no captured `ConversationBrain` reference.
- Entry input `AssemblyFrameInput(frame: Frame, direction: FrameDirection)` can be a frozen dataclass containing only the handler's two original arguments. Keep the actual frame object and provider metadata; do not turn it into a lossy text DTO. Public helper methods keep their existing argument/return contracts, including `_claim_open_turn` returning its original identity-sensitive tuple.
- Output is `None`: assembly has effects through a port, including exactly one task handoff at the original site. Do not return a bag of changed state to apply later, and do not return a completed turn for the brain to schedule after `run` returns. Observational test output can be `TurnDispatch` records; that is not a production state/result API.
- One explicit typed `AssemblyPorts` object, implemented by `_BrainAssemblyPorts` in brain.py. State accessors enumerate the exact selected-state appendix, and callbacks enumerate the exact retained-operation appendix. No generic `brain`, `__getattr__`, `call(name)` or mutable cloned state bag. Facets for transcript buffers, reply/workflow views, diagnostics and framework operations can improve readability without broadening authority.
- `process_frame` must still execute `super().process_frame` first. Its port supplies `process_base_frame(frame, direction)` and `push_frame(frame, direction)` using the existing processor, preserving the processor/task-manager boundary.
- The framework port supplies `create_task(coro)` and awaited `cancel_task(task)`; do not replace FrameProcessor-managed tasks with bare `asyncio.create_task`. The two existing raw asyncio paths (`ensure_future` reread, loop-created detached continuation) keep their current distinct ownership.
- The sole production `_handle_turn` call remains the task creation at brain.py:4910. A synchronous `ports.dispatch_completed_turn(text, audio_start)` may contain exactly the original ContextVar set/try/create/reset plus generation done callback block (4908–4916), called at that same point after the original marker writes. It must use `brain._handle_turn` at the original task-construction boundary and keep FrameProcessor task registration. Task construction inherits that context; returning first or adding an await before creation loses ordering/onset. Do not eagerly bind the handler before earlier awaits.
- Keep every existing private brain method as a same-named compatibility delegate. Internal calls that tests replace on the brain must resolve through the port at call time; caching a bound method before an await is unsafe even when the owning object is stable.


The schematic public entry is:

```python
class TurnAssembler:
    async def process_frame(self, frame: Frame, direction: FrameDirection,
                            *, ports: AssemblyPorts) -> None: ...
```

The input wrapper is optional; retaining the two original arguments is preferable
unless the freeze shows a concrete need for a wrapper. Helper signatures and
return types stay as they are. `AssemblyPorts` is a typed protocol with named
properties for the state-root table below and named operations for the retained
callbacks. A property getter resolves the current brain field; a setter writes
at that statement; a mutable view returns the original object. The port exposes
neither a brain object nor a generic attribute-name API. The new module is
stateless between calls and captures no collaborators at construction.

`ConversationBrain.process_frame` and every private method in the move list stay
as delegates. Calls that tests can replace on the brain go through a late-bound
operation, even when their default target is another delegate in the assembly
module. Base-frame forwarding, `push_frame`, managed task creation and awaited
cancellation remain explicit framework operations. Arbitrary collaborator
methods are not assumed pure because the AST labels their receiver as a read.

There is no new snapshot of a brain attribute passed once across an await.
Existing local captures keep their original scope and identity: the frame and
direction, the joined text, the claimed `(text, record, workflow)` tuple, captured
reread/generation tasks, and the audio-start value passed to the synchronous
dispatch block. These are passed once *at the same capture point as today*.
Refetching these captured locals would also change behavior. The ContextVar
set/create/reset sequence and the generation completion callback stay contiguous
at the original handoff; scheduling does not wait for a returned result object.

### Boundary state and direction of access

Do not infer snapshot safety from a naming prefix or the fact an attribute was assigned in `__init__`. The safe initial proposal uses live access for **all 126 direct state roots** in the appendix. An input frame, helper parameter and already-captured local value cross once at exactly their original capture site; no brain state field is copied into the entry input. Read-only configuration can later become an explicitly proved per-call reference, but there is no need to introduce that optimization in a behavior-neutral move.

Each appendix row has independent R (read through port at original point), W (setter at original assignment), and M (same object, mutated in place). A root may require all three. The last column lists other production writing groups and is evidence for rejecting a frozen copy; even init-only roots remain live in the conservative interface to preserve instance/test replacement and nested mutable collaborators.

Additional alias/nested effects must be documented beyond a direct-attribute AST list:

- `_history` is the same list, not a clone; rollback deletes its suffix in place (brain.py:4655–4661), clarification merge pops it (4695–4700).
- `turns = ports.recorder.turns` is the actual recorder list. Rollback deletes its suffix (4655–4670); clarification merge pops user/bot records by object identity (4701–4706). A transcript-copy result cannot preserve these effects.
- Workflow rollback awaits a real collaborator (4632–4635), then reads the live `_open_turn_pending_*` snapshots and assigns the live active/pending workflow fields (4639–4647). Do not copy these at method entry or restore them only after the module returns.
- `_identity.confirmed`, `.denied`, `.confirmed_turn`, `_goal_session.identity_state`, recorder workflow slots/call state, runtime-context values and `_verified_runtime_context_block` are restored in place before workflow rollback (4598–4623). Treat these as explicit narrow rollback operations or same-object collaborator views, never as a frozen `UnderstandingInput`-like state object.
- `_claimed_audio_starts` and `_claimed_semantic_snapshots` key by `id(claimed)` (4559–4573), not text. Equal repeated `yes`/identifier values must retain separate claims/onsets. Harness output uses stable claim ordinals/identity booleans rather than Python addresses.
- `_last_buffered_final['caller_confirmed']`, `_opening_greeting` flags, `_speech_start_kinds`, `_held_multiword`, `_seen_finals`, `_interim_texts`, `_heard_nodes` and the detached task set are mutable shared objects. Preserve literal append/pop/clear/delete/assignment ordering.

### Cancellation and race obligations

- `process_frame(StartFrame)` can assign `_generation = create_task(_open_session())` (1752); `_consume_pending_turn` assigns generation to `_handle_turn` (4910). A generation attribute is not synonymous with a caller-reply task.
- Workflow played markers start `_workflow_close_task` only when the pending token matches and no close task exists (1802–1808). It is created by the assembly dispatcher but its body/policy remains lifecycle.
- Held text timer: `_start_held_continuation_timer` (2856) cancels prior task synchronously, then uses FrameProcessor `create_task`; `_cancel_held_continuation_timer` clears the attribute before bare `task.cancel()` (2864); watcher sleeps, clears the task slot, then reads live `_closing` and discards (2869). Preserve the difference between fire-and-forget cancel here and awaited finalize cancellation.
- Endpoint timer: `_schedule_finalize` reads `_closing`, awaits `_cancel_finalize`, then creates `_finalize_after_grace` and starts decision prefetch (4153–4177). `_cancel_finalize` atomically takes/clears the task before awaiting manager cancellation (4478). `_finalize_after_grace` clears its task slot after sleep, checks live closing/turn/physical-speech state, marks endpoint and consumes (4483–4507). A zero delay still creates a task; making it a direct synchronous dispatch changes ordering.
- `_on_transcription` plans a reread without awaiting for the common path, wraps only an actual reread in `ensure_future` and awaits `shield` (3290–3301). On CancelledError it schedules settlement and re-raises. Do not silently swallow cancellation or make every transcript yield.
- `_finish_interrupted_segment` cancels the reread if already closing; otherwise creates `finish()` with the raw running loop, adds it to `_detached_segment_tasks`, and installs `.discard` as done callback (3303–3326). The nested finish checks closing after reread, emits the resumed event, and settles. Nested task code belongs to the containing method in the seam script.
- Claims must precede cancellation awaits: frame barge-in branch (2035–2071), `_on_physical_speech_resumed` (4539–4543), and `_consume_pending_turn` (4799–4804). `_claim_open_turn` is intentionally synchronous (4545) and clears markers before returning. Test generation completion *inside* filler cancellation so normal completion cannot erase text before rollback.
- `_cancel_generation` remains lifecycle and clears `_generation` before awaiting filler cancellation (5196–5222), preserves markers only for `late_transcript_merge`, skips self-cancellation, then awaits manager cancellation. Assembly must call this original policy through a live port; do not duplicate it in a new component.
- Decision/classifier/KB/extraction/speculative jobs remain original collaborator-owned tasks/tuples; callers in assembly retain original start/discard points. Background speaker scoring/reference tasks remain their current helpers (2912,2939); quiet re-ask creates an unretained managed task (3221).
- `cleanup` marks closing before any await/callback can re-arm silence (7199), cancels detached tasks (7215–7216), finalize and prefetch slots, then generation. Preserve closing reads after every wait. A reply generation done callback still calls `_arm_silence_timer` (4916), whose closing check is lifecycle-owned.
- No lock should be introduced as part of extraction. Current correctness comes from synchronous sections around await boundaries; a new lock can serialize valid frame/generation progress and change cancellation order.

### Time sources, timers and deterministic driver

Selected direct time sites (full method/line list is in the generated appendix): `time.monotonic` for speech starts/stops, transcript provenance/final arrival, dedup windows, held-answer ages, episode reclaim, Smart Turn final age, settled grace, clarification expiry and last dispatch; `time.time` once in BotStoppedSpeaking's `bot_audio_end` event (2196); two `asyncio.sleep` sites (held continuation at2870, finalize at4487); three `asyncio.wait_for` sites (unsupported reread3654, short mislabel3867, identifier recovery4752). There is no direct `perf_counter` call in this 50-method corridor; retained helpers use it, so those modules/clocks must also be controlled. The exact counts from `time_calls`, filtered by the selected method manifest below, are 21 monotonic reads, one wall-clock read, two sleeps, three wait-for calls, and no perf-counter or timeout-context calls.

Indirect clocks to include: `TranscriptSpeechTiming.speech_started` when a frame omits timestamp; `TurnLatencyTracker` speech/endpoint marks; audio-gate `speech_snapshot`, `.last_speech_at()` and segment serial; `IdentifierCapture.hold_delay`/onset timing; decision prefetch measurements; cancellation's latency filler; lifecycle silence/backchannel timers and pending-workflow completion. These remain real collaborator behavior or scripted narrow stand-ins; no real network/device/DB.

Clock design for Step 8:

1. Fixed independent monotonic/perf-counter origin and wall-clock epoch; patch reads in the old brain and new assembly module plus touched helper modules. Advance monotonic/perf together; derive epoch wall time separately. Provider frame timestamps/`start_secs` remain case inputs rather than being replaced by `now`.
2. Bind the replay loop's `loop.time()` to the controllable monotonic value. Then original `asyncio.sleep` and `wait_for` timers use loop `call_later` deadlines; do not just monkeypatch `sleep` into immediate return, because that erases deadlines, timeouts and cancellation races.
3. Driver advances to a specified input event time or next scheduled timer, drains ready handles with zero-duration cooperative yields until quiescent, and uses explicit barriers for network/reread/generation/rollback completion. No positive wall-clock sleeps. Check liveness/bounded driver steps, not machine-speed timeouts.
4. Preserve real asyncio Task/cancel/shield/current-task behavior. Emit stable task ordinals and lifecycle transitions for assertions; do not serialize task reprs, addresses or random identifiers.
5. Record exact timer deadlines and fired/cancelled order. Simultaneous late-final/timer events require explicit actor-order variants, including final first vs timer first at the same virtual instant.
6. Flush/cancel all replay tasks at case end. Network/DB/provider attempts fail loudly; no `.env`, tenant config or production services.

### Step 8 case and recording contract

A Step 8 case is initial configuration/state plus an ordered sequence of `{at, actor, operation, payload}` entries. Operations include real Pipecat input frames; provider interim/final/eager-end/resumed/missing-final events with all result IDs and provenance; VAD timestamps; gate snapshots/serial changes; Smart Turn verdict/endpoint marks; scripted reply/playback markers; completion/rejection/timeout of batch reread or workflow rollback; state writes made while a particular await is suspended; and cancellation/release of the handler or generation. Do not invoke only `_handle_turn` or only return static tuples.

Use the real assembly path and narrow stand-ins for external I/O. `_handle_turn` is a controlled task that records the handoff before optionally waiting, recording a user/bot turn, updating open-turn/workflow markers, completing normally or being cancelled. These actions make the actual assembly races observable without an LLM, TTS provider or database.

Record: each completed caller turn's text; dispatch timing/end-point and ContextVar audio anchor; pending flags at handoff; method/callback ordering; forwarded frames/client notifications; rejected/held/merged/discarded/duplicate events with reasons; workflow rollback requests/results; history and recorder turn retractions; same-object/claim identity relations; live workflow/clarification/language state; cancellation/task/timer transitions; terminal state and absence of dangling tasks. Normalize only nondeterministic transport IDs/addresses; virtual times and relative deadlines are semantic and must remain in the golden.

Mandatory cases include: cumulative re-emission vs genuinely repeated digits/new provider turn; duplicate event replay before/after expiry; latest VAD episode final before/inside/after stop window; late final with/without new gate audio; 0/positive debounce and speech resumption; multiple ignored short held pieces vs reclaimed same-episode multiword; fresh reply making held words stale; whole-turn recording announcement assembled from accepted fragments; no-VAD orphan final; authoritative-EOT under bot audio; missing-final repeat/resume/hold; deadline vs final at identical time; generation completes inside awaited cancellation; workflow rollback succeeds/fails while state changes; repeated identical text with different audio onsets; unsupported/mislabel reread cancelled by the interruption it confirmed; closing during shielded reread; early-cut committed/uncommitted workflow with and without side effects; reply playback starts before/after late-final; completed-workflow greeting/closing fences; cleanup while each timer/tuple/detached task is pending.

Seed mutation checks for the freeze: claim after cancel; copy live pending/workflow/reply flags before await; delay writes/marker clears until helper returns; skip detached settlement/shield; count stale Smart Turn final from previous episode; dispatch held multiword at bot stop; strip repeated digits on timing-only cumulative guess; drop identity-key replay window; delete virtual timeout; create generation after ContextVar reset; zero-delay direct call; cancel the currently executing generation; callback re-arms silence after closing. Additions to tests should establish these before extraction; original understanding recordings remain fixed (later appended cases mechanically change first-300 proof to slicing only if needed).

### Existing tests and patch compatibility

- `tests/unit/test_brain_late_merge_race.py:41` installs cancellation that releases the generation during the filler await; tests at75/113/139 verify claim-before-await through physical resume, consume, and process_frame. Rollback-without-claim contracts at192/204.
- `tests/unit/test_transcript_speech_timing.py:39` tests two equal-text claims before record creation; :63 real VAD onset vs final timestamp; :86 ContextVar anchor frozen before another episode; :112 bot audio end's separate wall-clock event.
- `tests/unit/test_segment_survives_interruption.py:47` verifies shielded reread survives handler cancellation; :76 failed reread keeps original segment; :104 uninterrupted behavior; :122 unknown/reaction fragment rules. Keep brain delegates and dynamic `_handle_turn` replacement.
- `tests/unit/test_late_final_and_episode_close.py` patches `_SMART_TURN_FINAL_WAIT_S` at78/124/141/156 and `_LATE_FINAL_WINDOW_S` at195/217/234.
- `tests/unit/test_bargein_latency_regressions.py:124` patches `_SEEN_FINALS_REPLAY_WINDOW`.
- `tests/unit/test_held_segment_guard.py:162` patches `_HELD_CONTINUATION_WINDOW_S`.
- `tests/unit/test_workflow_closing.py:34` patches string path `voice_runtime.brain._SMART_TURN_FINAL_WAIT_S`.
- Direct private-member callers include `test_brain_turn_taking.py:592` (`_finalize_after_grace`), `test_demo_call_runtime_regressions.py:148` (`_schedule_finalize`), `test_pickup_greeting_recovery.py:269/:335` consume/claim/rollback, `test_workflow_identity_coherence.py:290` claim+rollback, `test_context_clarification_runtime.py:175` claim+rollback, `test_deterministic_answers.py:333` and phase5:162 rollback with explicit tuple, `test_confirmed_barge_in_trailing_final.py`, `test_held_multiword_late_final_reclaim.py`, `test_prefetch_smart_turn.py:125/:138` physical resume.
- Patched constants must still resolve dynamically through the old `voice_runtime.brain` binding. Merely importing/re-exporting a constant aliases its current value: a later monkeypatch of brain's name will not change the new module's imported value. The adapter should provide these settings as live properties at each original read site (for all selected constants where sensible; the four known patched constants are mandatory), while the assembly module does not import brain.
- Production-only caller claim: `rg -n 'self\._handle_turn\(' voice_runtime/brain.py` returns only4910. Tests call/replace it directly extensively, so retaining its name and dynamic task-entry lookup matters.
- External state consumers visible in pipeline: `voice_runtime/pipeline.py:1364` calls `_note_reply_playback_pause`; :1412 passes bound `_short_barge_in_context`. These are reply/interpretation helpers retained behind the brain interface. `stt_events.py:74` mentions dedup in a comment, not an actual private-member access; the AST script should not count comments.

### Exact first-move method manifest

<!-- assembly-methods:start -->
| Method | Source line | Lines |
|---|---:|---:|
| `_append_segment` | 2465 | 59 |
| `_attach_local_evidence` | 2563 | 17 |
| `_cancel_finalize` | 4478 | 4 |
| `_cancel_held_continuation_timer` | 2864 | 4 |
| `_captured_during_bot_audio` | 2583 | 3 |
| `_claim_open_turn` | 4545 | 30 |
| `_confirmed_buffer_continuation` | 2386 | 37 |
| `_consume_pending_turn` | 4781 | 136 |
| `_discard_held_multiword` | 2842 | 13 |
| `_drop_filler_only_held_text` | 2587 | 31 |
| `_drop_stale_held_short_text` | 2652 | 81 |
| `_episode_final_in` | 4049 | 25 |
| `_final_is_late` | 4075 | 19 |
| `_final_provenance` | 2350 | 35 |
| `_finalize_after_grace` | 4483 | 25 |
| `_finalize_pending` | 4023 | 4 |
| `_finish_interrupted_segment` | 3303 | 24 |
| `_held_answer_window` | 2639 | 12 |
| `_held_continuation_watch` | 2869 | 6 |
| `_hold_multiword_segment` | 2743 | 31 |
| `_interim_agreement` | 2544 | 18 |
| `_is_duplicate_final` | 2525 | 18 |
| `_maybe_recover_identifier` | 4716 | 64 |
| `_merge_clarified_fragment` | 4680 | 35 |
| `_on_physical_speech_resumed` | 4509 | 35 |
| `_on_transcription` | 3246 | 56 |
| `_plan_short_mislabel_reread` | 3789 | 68 |
| `_plan_unsupported_reread` | 3589 | 54 |
| `_proven_cumulative` | 2424 | 40 |
| `_reclaim_held_for_confirmed_barge_in` | 2794 | 47 |
| `_recognizable_reply` | 3751 | 13 |
| `_reject_segment` | 3904 | 74 |
| `_reread_short_mislabel` | 3858 | 45 |
| `_reread_unsupported` | 3644 | 49 |
| `_rescue_language` | 3694 | 55 |
| `_retranscribe_short_mislabel` | 3784 | 4 |
| `_retranscribe_unsupported` | 3584 | 4 |
| `_rollback_open_turn` | 4576 | 103 |
| `_schedule_finalize` | 4153 | 25 |
| `_settle_transcription` | 3328 | 255 |
| `_settled_grace` | 4140 | 12 |
| `_should_hold_multiword` | 2734 | 8 |
| `_smart_turn_says_complete` | 4028 | 20 |
| `_smart_turn_short_circuit` | 4095 | 44 |
| `_start_held_continuation_timer` | 2856 | 7 |
| `_strip_answered_prefix` | 2314 | 35 |
| `_supersede_held_multiword` | 2775 | 18 |
| `_tokens_casefold` | 2311 | 2 |
| `_unrecognized_latin_fragment` | 3766 | 17 |
| `process_frame` | 1737 | 530 |
<!-- assembly-methods:end -->

### Retained operations

The selected methods call these existing brain operations/collaborators through
named late-bound port entries. `_batch_transcriber` is a callable collaborator,
not a class method. The direct `_handle_turn` scheduling operation is represented
by the synchronous `dispatch_completed_turn(text, audio_start)` boundary described
above; it does not introduce an awaited dispatch queue.

`_answer_pickup_hello`, `_apply_caller_level`, `_arm_latency_filler`, `_arm_silence_timer`, `_bare_yes_no_turn`, `_batch_transcriber`, `_begin_do_not_call`, `_begin_hangup`, `_begin_reply_tracking`, `_cancel_generation`, `_cancel_workflow_close`, `_closing_acknowledgement`, `_collect_speaker_segment`, `_disarm_silence_timer`, `_discard_decision_prefetch`, `_end_backchannel_window`, `_finish_workflow_close`, `_flush_pending_controls`, `_gap_since_last_speech`, `_generation_in_flight`, `_handle_turn`, `_interrupt_opening_greeting`, `_known_do_not_call_flow`, `_mark_reply_heard`, `_match_supported`, `_maybe_resume_interrupted_reply`, `_maybe_switch_language`, `_note_meaningful_input`, `_note_unheard_reply`, `_notify_client`, `_on_reply_interrupted`, `_on_reply_tts_complete`, `_on_reply_tts_interrupted`, `_open_session`, `_pending_ask`, `_pickup_hello_pending`, `_presence_check_only`, `_reask_after_quiet_answer`, `_recover_missing_stt_final`, `_reply_cut_early`, `_reply_played_seconds`, `_report_latency`, `_resume_missing_stt_final`, `_retain_completed_close`, `_speak_unsupported_language_notice`, `_start_backchannel_monitor`, `_start_decision_prefetch`, `_stop_backchannel_monitor`, `_supersede_unheard_reply`, `_supported_languages`, `_track_stt_usage`, `_unheard_reply_merge_window_open`

The inherited `create_task`, `cancel_task`, `push_frame` operations and base
`process_frame` are separate framework entries. Additional callback references
passed as values (not direct calls) also remain late-bound: the generation's
`_arm_silence_timer` completion callback and collection `.discard` callbacks are
listed by the AST report's access/lifecycle inventories.

The typed port also provides signature-preserving named calls for **all 46
selected helper targets used inside the selected corridor**, not only the
retained operations above. These calls resolve the current same-named method on
the brain, so a test replacing a selected helper still intercepts it. The default
brain delegate forwards into the assembler. Direct calls to a cached component
helper would bypass that replacement and are not the proposed contract.
The exact selected helper targets (`calls ∩ selected` from the AST report) are:

`_append_segment`, `_attach_local_evidence`, `_cancel_finalize`, `_cancel_held_continuation_timer`, `_captured_during_bot_audio`, `_claim_open_turn`, `_confirmed_buffer_continuation`, `_consume_pending_turn`, `_discard_held_multiword`, `_drop_filler_only_held_text`, `_drop_stale_held_short_text`, `_episode_final_in`, `_final_is_late`, `_final_provenance`, `_finalize_after_grace`, `_finalize_pending`, `_finish_interrupted_segment`, `_held_answer_window`, `_held_continuation_watch`, `_hold_multiword_segment`, `_interim_agreement`, `_is_duplicate_final`, `_maybe_recover_identifier`, `_merge_clarified_fragment`, `_on_physical_speech_resumed`, `_on_transcription`, `_plan_short_mislabel_reread`, `_plan_unsupported_reread`, `_proven_cumulative`, `_reclaim_held_for_confirmed_barge_in`, `_reject_segment`, `_reread_short_mislabel`, `_reread_unsupported`, `_rescue_language`, `_rollback_open_turn`, `_schedule_finalize`, `_settle_transcription`, `_settled_grace`, `_should_hold_multiword`, `_smart_turn_says_complete`, `_smart_turn_short_circuit`, `_start_held_continuation_timer`, `_strip_answered_prefix`, `_supersede_held_multiword`, `_tokens_casefold`, `_unrecognized_latin_fragment`

### Every state root crossing the proposed boundary

For each row, R means **brain → assembly, read live through the port**; W means
**assembly → brain, assignment through a setter at the original statement**;
M means **assembly → the same mutable object, in-place**, including conservative
alias candidates. The evidence column points to an original access. The “Other
writing groups” column shows production assignment/mutation outside the selected
methods, including setup/cleanup, and is a direct reason a copied result bag is
unsafe. This column uses the same class-method scope as the main matrix;
union the semantic U overlay above for actual writers outside the class,
especially the open-turn and pending-context setters. Even rows with no other
writer remain live to preserve test replacement and nested collaborator mutation.
No row is a new pass-once state snapshot.

<!-- assembly-state:start -->
| State root | Modes | Original evidence | Other writing groups |
|---|---|---|---|
| `_ANSWERED_PREFIX_MIN_WORDS` | R | `_strip_answered_prefix:2335` | — |
| `_ANSWERED_PREFIX_WINDOW` | R | `_strip_answered_prefix:2328` | — |
| `_active_workflow` | R/W | `process_frame:1992` | D, L |
| `_allowed_stt_languages` | R | `_on_transcription:3265` | L |
| `_announcement_in_turn` | R/W | `process_frame:2097` | L |
| `_audio_gate` | R | `_final_provenance:2367` | L |
| `_authoritative_eot` | R | `_settle_transcription:3485` | L |
| `_backchannel_active` | R | `process_frame:2045` | L, R |
| `_batch_transcriber` | R | `_plan_unsupported_reread:3610` | L |
| `_bot_speaking` | R/W | `process_frame:1776` | L |
| `_caller_language_confirmed` | R | `_plan_short_mislabel_reread:3827` | L, U |
| `_claimed_audio_starts` | R/M | `_claim_open_turn:4570` | A, L |
| `_claimed_semantic_snapshots` | R/M | `_claim_open_turn:4565` | L |
| `_clarify_rollback` | R/W | `_merge_clarified_fragment:4689` | D, L |
| `_closing` | R | `process_frame:1762` | L |
| `_closing_followup_limit` | R | `process_frame:1970` | D, L |
| `_complete_endpoint` | R | `_settle_transcription:3537` | L |
| `_completed_workflow` | R | `process_frame:1943` | D, L |
| `_config` | R | `_on_transcription:3261` | D, L, R |
| `_continuation_gap_s` | R | `process_frame:1983` | L |
| `_conversation_language` | R | `_rescue_language:3722` | D, L, R, U |
| `_detached_segment_tasks` | R/M | `_finish_interrupted_segment:3325` | L |
| `_early_cut_turn` | R/W | `process_frame:1941` | L |
| `_finalize_grace` | R | `_settle_transcription:3580` | L |
| `_finalize_settle` | R | `_settled_grace:4149` | L |
| `_finalize_task` | R/W | `_finalize_pending:4025` | L |
| `_flow_answer_contract` | R | `process_frame:1943` | D, L |
| `_generation` | R/W | `process_frame:1752` | D, L |
| `_goal_session` | R/M | `_rollback_open_turn:4601` | L, R |
| `_heard_nodes` | R/M | `process_frame:2033` | D, L, R |
| `_hearing_probe_pending` | R/W | `_drop_filler_only_held_text:2599` | D, L |
| `_held_continuation_task` | R/W | `_start_held_continuation_timer:2860` | L |
| `_held_multiword` | R/W/M | `process_frame:1904` | L |
| `_held_segment_guard` | R | `process_frame:2247` | L |
| `_history` | R/M | `_rollback_open_turn:4655` | A, D, L, R |
| `_identifier_capture` | R/M | `_proven_cumulative:2452` | D, L |
| `_identity` | R/M | `_rollback_open_turn:4598` | D, L |
| `_interim_texts` | R/M | `process_frame:1764` | A, L |
| `_interrupted_reply` | W | `process_frame:2054` | D, L, R |
| `_last_bot_reply` | R/W | `process_frame:2054` | A, L, R |
| `_last_buffered_final` | R/W/M | `process_frame:2174` | L |
| `_last_dispatched_turn` | R/W | `_strip_answered_prefix:2326` | L |
| `_last_final_at` | R/W | `_settle_transcription:3382` | L |
| `_last_gate_snapshot` | R/W | `_attach_local_evidence:2566` | L |
| `_last_turn_closed_at` | R/W | `process_frame:2088` | L |
| `_last_turn_detected_language` | R | `_rescue_language:3733` | L, U |
| `_last_vad_speech_s` | W | `process_frame:1853` | L |
| `_last_vad_started_at` | R/W | `process_frame:1839` | L |
| `_last_vad_stop_secs` | R/W | `process_frame:1849` | L |
| `_last_vad_stopped_at` | R/W | `process_frame:1848` | L |
| `_latency` | R | `process_frame:1889` | D, L, O, R |
| `_latest_caller_signal` | W | `_settle_transcription:3460` | D, L |
| `_notified_unsupported_languages` | R/M | `_reject_segment:3964` | L, U |
| `_open_turn_audio` | W | `_consume_pending_turn:4832` | A, L |
| `_open_turn_audio_start` | R/W | `_claim_open_turn:4570` | L |
| `_open_turn_completed_at` | W | `process_frame:2157` | D, L, R |
| `_open_turn_level_samples` | W | `_consume_pending_turn:4830` | A, L |
| `_open_turn_pending_ask_shape` | R | `_rollback_open_turn:4641` | D, L |
| `_open_turn_pending_exact_ahead` | R | `_rollback_open_turn:4647` | D, L |
| `_open_turn_pending_hub_edges` | R | `_rollback_open_turn:4644` | D, L |
| `_open_turn_pending_hub_options` | R | `_rollback_open_turn:4645` | D, L |
| `_open_turn_pending_hub_plain_yes` | R | `_rollback_open_turn:4646` | D, L |
| `_open_turn_pending_hub_signals` | R | `_rollback_open_turn:4643` | D, L |
| `_open_turn_pending_identifier_confirmation` | R | `_rollback_open_turn:4642` | D, L |
| `_open_turn_pending_question` | R | `_rollback_open_turn:4640` | D, L |
| `_open_turn_record` | R/W | `process_frame:1947` | D, L, R |
| `_open_turn_semantic_snapshot` | R/W | `process_frame:1949` | D, L, R, U |
| `_open_turn_text` | R/W | `process_frame:1946` | D, L, R |
| `_open_turn_vad_episode` | W | `_consume_pending_turn:4894` | L |
| `_open_turn_workflow` | R/W | `process_frame:1948` | D, L |
| `_open_turn_workflow_committed` | R/W | `process_frame:1954` | D, L |
| `_open_turn_workflow_side_effects` | R | `process_frame:1955` | D, L |
| `_opening_greeting` | R/W/M | `process_frame:1794` | D, L, R |
| `_pending_ask_shape` | W | `_rollback_open_turn:4641` | D, L |
| `_pending_context_clarification` | W | `_rollback_open_turn:4606` | D, L, R |
| `_pending_exact_ahead` | W | `_rollback_open_turn:4647` | D, L |
| `_pending_greeting` | R/W | `process_frame:1750` | L, R |
| `_pending_hub_edges` | W | `_rollback_open_turn:4644` | D, L |
| `_pending_hub_options` | R/W | `_drop_stale_held_short_text:2677` | D, L |
| `_pending_hub_plain_yes` | W | `_rollback_open_turn:4646` | D, L |
| `_pending_hub_signals` | W | `_rollback_open_turn:4643` | D, L |
| `_pending_identifier_confirmation` | W | `_rollback_open_turn:4642` | D, L |
| `_pending_language` | R/W | `_drop_filler_only_held_text:2614` | D, L |
| `_pending_level_samples` | R/M | `_drop_filler_only_held_text:2612` | A, D, L |
| `_pending_missing_stt_generation` | W | `process_frame:1834` | A, L |
| `_pending_newest_final_at` | R/W | `_append_segment:2486` | L |
| `_pending_newest_spoken_at` | R/W | `_append_segment:2491` | L |
| `_pending_segments` | R/W/M | `process_frame:1857` | L |
| `_pending_turn_audio` | R/M | `_drop_filler_only_held_text:2613` | A, D, L |
| `_pending_workflow_close` | R | `process_frame:1803` | L |
| `_pending_workflow_question` | W | `_rollback_open_turn:4640` | D, L |
| `_physical_speech_active` | R/W | `process_frame:1836` | L |
| `_pipeline_started` | W | `process_frame:1748` | L |
| `_policy` | R/M | `process_frame:2051` | D, L, U |
| `_recorder` | R/M | `process_frame:1799` | A, D, L, O, R, U |
| `_reply_audio_started` | R/W | `process_frame:1940` | L |
| `_reply_audio_started_at` | R/W | `process_frame:2182` | L, R |
| `_reply_marker` | R | `process_frame:2185` | L, R |
| `_reply_nodes` | R | `process_frame:2032` | D, L, R |
| `_reply_text` | R | `_held_answer_window:2644` | D, L, R |
| `_reply_tts_complete` | R | `process_frame:2202` | L, R |
| `_runtime_context` | R/M | `_rollback_open_turn:4620` | D, L |
| `_seen_finals` | R/M | `_is_duplicate_final:2536` | L |
| `_short_reply_endpoint` | R | `_settle_transcription:3535` | L |
| `_smart_turn_active` | R | `_on_physical_speech_resumed:4529` | L |
| `_smart_turn_closed` | R/W | `process_frame:1840` | L |
| `_smart_turn_threshold` | R | `_smart_turn_says_complete:4042` | L |
| `_speech_start_at` | R/W | `process_frame:1881` | L |
| `_speech_start_kinds` | R/W/M | `process_frame:1882` | L |
| `_speech_start_open` | R/W | `process_frame:1880` | L |
| `_speech_start_serial` | R/W/M | `process_frame:1887` | L |
| `_suspect_in_turn` | R/W | `process_frame:2097` | A, L |
| `_suspect_segments` | R | `process_frame:2232` | A, L |
| `_suspects_held_during_bot_audio` | R/W | `process_frame:2217` | A, L |
| `_transcript_timing` | R/M | `process_frame:1835` | L |
| `_turn_active` | R/W | `process_frame:1857` | L |
| `_turn_audio_start` | R | `_consume_pending_turn:4908` | D, L |
| `_unheard_reply` | W | `_rollback_open_turn:4651` | D, L, R |
| `_unheard_reply_guard` | R | `_drop_stale_held_short_text:2692` | L |
| `_unsupported_streak` | R/W/M | `_settle_transcription:3389` | L |
| `_vad_episode` | R/W/M | `process_frame:1837` | L |
| `_vad_started_at` | R/W | `process_frame:1838` | L |
| `_verified_runtime_context_block` | W | `_rollback_open_turn:4623` | D, L, R |
| `_workflow_close_task` | R/W | `process_frame:1805` | L |
| `_workflow_farewell_active` | R | `_consume_pending_turn:4838` | D, L |
| `_workflows` | R | `_rollback_open_turn:4625` | D, L |
<!-- assembly-state:end -->

The following command produces the selected-method/state/time numbers and every
state-table mode from the same AST report and the explicit manifest:

```bash
python3 - <<'PYCODE'
import collections, json
from pathlib import Path
report = json.loads(Path('/tmp/brain-seams.json').read_text())
lines = Path('docs/architecture/brain-seams.md').read_text().splitlines()
section = lines[lines.index('<!-- assembly-methods:start -->') + 1:lines.index('<!-- assembly-methods:end -->')]
selected = {line.split('|')[1].strip().strip('`') for line in section if line.startswith('| `')}
roots = collections.defaultdict(set)
for method in report['methods']:
    if method['name'] not in selected: continue
    for site in method['accesses']:
        if site['attribute'] not in {'create_task', 'cancel_task', 'push_frame'}:
            roots[site['attribute']].add(site['mode'])
print('selected methods', len(selected), 'state roots', len(roots))
print('selected helper port targets', sorted({name for method in report['methods'] if method['name'] in selected for name in method['calls'] if name in selected}))
for name in sorted(roots): print(name, sorted(roots[name]))
print('clocks', dict(sorted(collections.Counter(site['function'] for site in report['time_calls'] if site['method'] in selected).items())))
PYCODE
```

### Constants and compatibility

Keep all existing constant names in `voice_runtime.brain`. The assembly adapter
resolves each value from that module when the original statement would read it;
copying it into the new module at import or construction would break patches.
The direct selected corridor references these symbolic names (including imported
regexes/rule keys), all of which must retain their current lookup behavior:

`CORRECTION_STATE_KEY`, `_CUMULATIVE_REEMIT_WINDOW`, `_FAREWELL_SENTENCE_SPLIT`, `_GENUINE_UNSUPPORTED_MIN_PROBABILITY`, `_HELD_CONTINUATION_WINDOW_S`, `_HELD_MULTIWORD_MIN_WORDS`, `_HELD_RECLAIM_LATE_FINAL_S`, `_HELD_SHORT_MAX_AGE_S`, `_IDENTIFIER_RECOVERY_TIMEOUT`, `_LANGUAGE_RESCUE_MIN_AUDIO_SECONDS`, `_LANGUAGE_RESCUE_TIMEOUT`, `_LATE_FINAL_WINDOW_S`, `_MIN_SWITCH_WORDS`, `_RESCUE_CROSS_FAMILY_MAX_WORDS`, `_SEEN_FINALS_MAX`, `_SEEN_FINALS_REPLAY_WINDOW`, `_SHORT_MISLABEL_MAX_WORDS`, `_SMART_TURN_FINAL_WAIT_S`, `_SPEECH_START_DEDUP_WINDOW`, `_SUSPECT_BUFFER_MAX`, `_UNSUPPORTED_NOTIFY_CONFIRMATIONS`

The class constants `_ANSWERED_PREFIX_WINDOW` and `_ANSWERED_PREFIX_MIN_WORDS`
remain separately visible in the state-root table and resolve through the current
brain instance/class at the point of use. The four known patched module constants
are `_SMART_TURN_FINAL_WAIT_S`, `_LATE_FINAL_WINDOW_S`,
`_SEEN_FINALS_REPLAY_WINDOW`, and `_HELD_CONTINUATION_WINDOW_S`; the test references
above give their current patch sites. Keep regex/global helper behavior unchanged.
Do not migrate an imported name speculatively just because it appears in the list.


### Complete conservative test-reference index

The following **125 test/support files** contain same-named attribute accesses or
literal lookup/patch strings for the selected 50 methods and 126 state roots.
This includes golden harness/support, integration and performance files as well
as unit tests; it is a compatibility index, not a claim that this step runs those
extra suites. Receiver names are deliberately unrestricted, so references on an
unrelated object can be false positives. Computed strings/reflection are outside
this static index. Preserve existing fixtures, delegates and monkeypatch behavior;
use the named race/turn-taking tests above as the behavioral contracts.

This command reproduces the full matching line list and constant-patch inventory:

```bash
python3 - <<'PYINDEX'
"""Conservative member-name index, not runtime coverage or receiver-type proof."""
import ast
from pathlib import Path

root=Path.cwd()
brain=ast.parse((root/'voice_runtime/brain.py').read_text())
cls=next(n for n in brain.body if isinstance(n,ast.ClassDef) and n.name=='ConversationBrain')
methods={n.name:n for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
lines = Path('docs/architecture/brain-seams.md').read_text().splitlines()
section = lines[lines.index('<!-- assembly-methods:start -->') + 1:lines.index('<!-- assembly-methods:end -->')]
selected_names = {line.split('|')[1].strip().strip('`') for line in section if line.startswith('| `')}
selected = {name: methods[name] for name in selected_names}
state={n.attr for m in selected.values() for n in ast.walk(m) if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='self' and n.attr not in methods and n.attr not in {'push_frame','create_task','cancel_task'}}
members=set(selected)|state
constants={n.id for m in selected.values() for n in ast.walk(m) if isinstance(n,ast.Name) and n.id.isupper()}
files={}; patches=[]
for path in sorted((root/'tests').rglob('*.py')):
 tree=ast.parse(path.read_text(encoding='utf-8'),filename=str(path))
 hits=[]
 for n in ast.walk(tree):
  if isinstance(n,ast.Attribute) and n.attr in members:
   hits.append({'line':n.lineno,'member':n.attr,'form':'attribute','expression':ast.unparse(n)})
  if isinstance(n,ast.Call):
   f=ast.unparse(n.func)
   if f.rsplit('.',1)[-1] in {'getattr','setattr','hasattr','delattr','object','patch'}:
    for arg in n.args[:2]:
     if isinstance(arg,ast.Constant) and isinstance(arg.value,str):
      name=arg.value.rsplit('.',1)[-1]
      if name in members:
       hits.append({'line':n.lineno,'member':name,'form':'literal lookup/patch','expression':ast.unparse(n)})
      if name in constants and f.rsplit('.',1)[-1] in {'setattr','object','patch'}:
       patches.append({'file':path.relative_to(root).as_posix(),'line':n.lineno,'constant':name,'expression':ast.unparse(n)})
 if hits:files[path.relative_to(root).as_posix()]=sorted(hits,key=lambda h:(h['line'],h['member'],h['form']))
result={'semantics':'Conservative AST member-name index across tests/**/*.py; all receivers match, so a same-named member on another class is a possible false positive. Literal lookup/patch strings are included. No runtime coverage claim; computed strings and reflection are not resolved.', 'selected_method_count':len(selected),'selected_state_count':len(state),'file_count':len(files),'files':files,'constant_patch_sites':sorted(patches,key=lambda p:(p['file'],p['line'],p['constant']))}
print('METHODS',len(selected),'STATE',len(state),'FILES',len(files))
for name,hits in files.items():
 print(name+':'+','.join(str(line) for line in sorted({hit['line'] for hit in hits})))
print('CONSTANT PATCH SITES')
for row in result['constant_patch_sites']:print(row)
PYINDEX
```

<!-- test-reference-index:start -->
| Test/support file |First matching line |
|---|---|
| `tests/background_replay.py` | 52 |
| `tests/golden/brain/harness.py` | 213 |
| `tests/golden/brain/test_history_bound.py` | 23 |
| `tests/golden/brain/test_understanding_contract.py` | 50 |
| `tests/golden/brain/test_understanding_trace.py` | 43 |
| `tests/integration/test_delivery_pause.py` | 65 |
| `tests/integration/test_tts_router.py` | 50 |
| `tests/integration/test_voice_pipeline.py` | 42 |
| `tests/perf/test_performance.py` | 222 |
| `tests/perf/test_turn_latency.py` | 133 |
| `tests/unit/test_ack_history_isolation.py` | 131 |
| `tests/unit/test_adaptive_latency_cues.py` | 80 |
| `tests/unit/test_agentic_orchestration.py` | 121 |
| `tests/unit/test_answer_option_second_reading.py` | 69 |
| `tests/unit/test_background_ambience.py` | 666 |
| `tests/unit/test_background_opt_in.py` | 33 |
| `tests/unit/test_background_speech_guard.py` | 112 |
| `tests/unit/test_barge_in.py` | 40 |
| `tests/unit/test_barge_in_background.py` | 53 |
| `tests/unit/test_barge_in_hybrid.py` | 70 |
| `tests/unit/test_barge_in_interims.py` | 70 |
| `tests/unit/test_barge_in_short_finals.py` | 52 |
| `tests/unit/test_bargein_latency_regressions.py` | 113 |
| `tests/unit/test_brain_call_session.py` | 116 |
| `tests/unit/test_brain_collection_policy.py` | 143 |
| `tests/unit/test_brain_goal_end_call.py` | 41 |
| `tests/unit/test_brain_guardrails.py` | 83 |
| `tests/unit/test_brain_hybrid_intents.py` | 163 |
| `tests/unit/test_brain_language.py` | 92 |
| `tests/unit/test_brain_late_merge_race.py` | 59 |
| `tests/unit/test_brain_previous_memory.py` | 122 |
| `tests/unit/test_brain_response_modes.py` | 132 |
| `tests/unit/test_brain_silence_policy.py` | 117 |
| `tests/unit/test_brain_telephony_control.py` | 88 |
| `tests/unit/test_brain_turn_dedup.py` | 106 |
| `tests/unit/test_brain_turn_taking.py` | 142 |
| `tests/unit/test_brain_unheard_reply.py` | 60 |
| `tests/unit/test_brain_workflow_routing.py` | 184 |
| `tests/unit/test_breathing_filler_matrix.py` | 166 |
| `tests/unit/test_call_lifecycle_stability.py` | 98 |
| `tests/unit/test_call_recording_wire.py` | 628 |
| `tests/unit/test_caller_audio_gate.py` | 78 |
| `tests/unit/test_classifier_prefetch.py` | 127 |
| `tests/unit/test_confirmed_barge_in_trailing_final.py` | 40 |
| `tests/unit/test_context_clarification_runtime.py` | 33 |
| `tests/unit/test_context_question_clarification_contract.py` | 169 |
| `tests/unit/test_context_questions.py` | 74 |
| `tests/unit/test_costing_capture.py` | 87 |
| `tests/unit/test_decision_engine_refresh.py` | 234 |
| `tests/unit/test_decision_runtime_guards.py` | 51 |
| `tests/unit/test_decision_warmup.py` | 32 |
| `tests/unit/test_deepgram_flux_stt.py` | 134 |
| `tests/unit/test_demo_call_readback_replay.py` | 146 |
| `tests/unit/test_demo_call_runtime_regressions.py` | 32 |
| `tests/unit/test_deterministic_answers.py` | 193 |
| `tests/unit/test_deterministic_answers_phase5.py` | 120 |
| `tests/unit/test_deterministic_fast_paths.py` | 72 |
| `tests/unit/test_early_ack.py` | 43 |
| `tests/unit/test_echo_reference.py` | 267 |
| `tests/unit/test_everyday_speech.py` | 38 |
| `tests/unit/test_filler_buffer_cleanup.py` | 173 |
| `tests/unit/test_filler_interruption.py` | 25 |
| `tests/unit/test_filler_interruption_pipeline.py` | 123 |
| `tests/unit/test_filler_only_held_text.py` | 27 |
| `tests/unit/test_filler_rotation_isolation.py` | 58 |
| `tests/unit/test_first_turn_cold_analyzer.py` | 105 |
| `tests/unit/test_flow_do_not_call_closing.py` | 33 |
| `tests/unit/test_freeswitch_hangup.py` | 410 |
| `tests/unit/test_generated_question_ownership.py` | 57 |
| `tests/unit/test_held_multiword_late_final_reclaim.py` | 34 |
| `tests/unit/test_held_segment_guard.py` | 84 |
| `tests/unit/test_hold_wait_handling.py` | 74 |
| `tests/unit/test_identifier_capture_runtime.py` | 218 |
| `tests/unit/test_identifier_hold_runtime.py` | 21 |
| `tests/unit/test_identity_confirmation.py` | 225 |
| `tests/unit/test_identity_confirmation_setting.py` | 84 |
| `tests/unit/test_language_switch_guard.py` | 35 |
| `tests/unit/test_late_final_and_episode_close.py` | 55 |
| `tests/unit/test_latency_filler.py` | 386 |
| `tests/unit/test_latency_filler_readiness.py` | 58 |
| `tests/unit/test_midday_call_review_runtime.py` | 108 |
| `tests/unit/test_ml_ta_deterministic.py` | 133 |
| `tests/unit/test_naturalness_runtime.py` | 150 |
| `tests/unit/test_nov23_semantic_turn_recovery.py` | 39 |
| `tests/unit/test_number_language_separation.py` | 29 |
| `tests/unit/test_opening_affirm_and_language_rescue.py` | 205 |
| `tests/unit/test_parallel_extraction.py` | 232 |
| `tests/unit/test_pending_ask.py` | 97 |
| `tests/unit/test_phase3_metrics_fields.py` | 34 |
| `tests/unit/test_pickup_greeting_pipeline.py` | 80 |
| `tests/unit/test_pickup_greeting_recovery.py` | 37 |
| `tests/unit/test_pickup_response_before_question.py` | 24 |
| `tests/unit/test_playback_duck.py` | 51 |
| `tests/unit/test_playback_pause_transport.py` | 91 |
| `tests/unit/test_prefetch_smart_turn.py` | 44 |
| `tests/unit/test_provider_health.py` | 150 |
| `tests/unit/test_recovery_flow.py` | 160 |
| `tests/unit/test_recovery_priority_ladder.py` | 237 |
| `tests/unit/test_remaining_runtime_corrections.py` | 60 |
| `tests/unit/test_sarvam_realtime_echo_guard.py` | 126 |
| `tests/unit/test_sarvam_realtime_stt.py` | 245 |
| `tests/unit/test_sarvam_tts_warm_spare.py` | 170 |
| `tests/unit/test_segment_survives_interruption.py` | 31 |
| `tests/unit/test_smart_turn.py` | 225 |
| `tests/unit/test_smart_turn_short_circuit.py` | 91 |
| `tests/unit/test_speaker_consistency.py` | 169 |
| `tests/unit/test_speculative_reply.py` | 159 |
| `tests/unit/test_stale_held_short_text.py` | 41 |
| `tests/unit/test_stt_finalization_latency.py` | 87 |
| `tests/unit/test_telephony_ingress_evidence.py` | 110 |
| `tests/unit/test_time_context.py` | 189 |
| `tests/unit/test_transcript_gate.py` | 487 |
| `tests/unit/test_transcript_playout.py` | 61 |
| `tests/unit/test_transcript_speech_timing.py` | 45 |
| `tests/unit/test_transfer_and_speech_guards.py` | 45 |
| `tests/unit/test_tts_router_flush_finals.py` | 244 |
| `tests/unit/test_turn_endpointing.py` | 266 |
| `tests/unit/test_turn_metrics_ownership.py` | 128 |
| `tests/unit/test_voice_consistency.py` | 220 |
| `tests/unit/test_voiced_cue_handoff.py` | 48 |
| `tests/unit/test_workflow_ask_adaptation.py` | 160 |
| `tests/unit/test_workflow_closing.py` | 42 |
| `tests/unit/test_workflow_closing_bounded.py` | 38 |
| `tests/unit/test_workflow_closing_pipeline.py` | 106 |
| `tests/unit/test_workflow_identity_coherence.py` | 181 |
<!-- test-reference-index:end -->

Exactly four selected module constants have literal patches at ten sites in this
index. In addition, `tests/unit/test_stale_held_short_text.py:134,176,179,182`
reads/asserts `brain_module._HELD_SHORT_MAX_AGE_S`, so its old binding must also
remain importable. `CORRECTION_STATE_KEY` is imported from its existing shared
module; the move preserves that source and semantics.
