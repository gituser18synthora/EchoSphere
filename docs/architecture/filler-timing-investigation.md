# Filler timing investigation — Step 3

Recorded against `bd981ed6` on 2026-12-01. This is an evidence report and a fix
proposal; no existing test or runtime source is changed.

## Execution and evidence

The full unit/golden check and twenty sequential runs of the entire
`test_breathing_filler_matrix.py` use a fresh Python 3.14.4 virtualenv installed
from `requirements.txt` alone. The tracked source snapshot has no `.env` and
inherits no application settings; six disposable startup values are generated
in each child process environment. No provider keys or service jobs are supplied.
This work starts or configures no backing service. Unintended local MySQL
authentication attempts nevertheless occur in the unit tests described below;
the fresh run does not demonstrate service-free execution.

An external pytest observer reads completed failure traceback locals in
`pytest_runtest_makereport`. It does not wrap tested methods, patch clocks,
create tasks, add sleeps, or change assertions. For a matrix failure it records
the existing turn-6 write timestamps relative to `interrupted_at`, PCM labels,
and the already-recorded owner cancellation state at each write. Timing values
are inspected only after the test finishes. Final pytest/JUnit outcomes, not
the observer's exception presence, determine pass/fail/skip counts.

The twenty loaded matrix runs completed: **19/20 files passed, 1/20 failed**
(5% file/F1-case failure rate). Across all four parametrizations per run:
**79 passed, 1 failed, 0 skipped**. All twenty started and ended while the full
check was still running. Durations below include interpreter startup.

| Run | Passed cases | Failed cases | Wall seconds | Full check overlapped throughout |
|---|---:|---:|---:|---|
| 1 | 4 | 0 | 46.601 | yes |
| 2 | 4 | 0 | 47.888 | yes |
| 3 | 4 | 0 | 49.555 | yes |
| 4 | 4 | 0 | 50.445 | yes |
| 5 | 4 | 0 | 49.500 | yes |
| 6 | 4 | 0 | 48.968 | yes |
| 7 | 3 | 1 | 48.952 | yes |
| 8 | 4 | 0 | 48.630 | yes |
| 9 | 4 | 0 | 48.884 | yes |
| 10 | 4 | 0 | 47.391 | yes |
| 11 | 4 | 0 | 47.148 | yes |
| 12 | 4 | 0 | 47.734 | yes |
| 13 | 4 | 0 | 46.771 | yes |
| 14 | 4 | 0 | 46.514 | yes |
| 15 | 4 | 0 | 45.695 | yes |
| 16 | 4 | 0 | 46.377 | yes |
| 17 | 4 | 0 | 47.105 | yes |
| 18 | 4 | 0 | 44.904 | yes |
| 19 | 4 | 0 | 45.121 | yes |
| 20 | 4 | 0 | 45.729 | yes |

The sole failure was iteration 7, `[True-True]`, at line 404:

| Output sequence | Label | Write offset from interruption enqueue | Cancelled at write | Cancelled at failure inspection | Mixed PCM |
|---|---|---:|---|---|---|
| 140 | `hmm` | +1.847100 ms | false | true | false |

The preceding three `hmm` writes began at −62.551007, −41.007705 and
−19.353202 ms. No further post-marker write was recorded in the observation
window. The existing cancelled-owner assertion passed before line 404 failed.
This is actual filler PCM written after the test's barge-in enqueue marker,
not a rounding artifact. Whether the delay arose while the interruption
propagated or from owner-registration ordering remains unconfirmed; these
retrospective records cannot establish an output-arrival/cancellation timestamp.

See the fresh full-check outcome and isolated reruns below.


## Fresh full-check outcome and blocker

The completed full check returned **9,687 passed, 45 failed, 0 errors, 28 skipped**
(9,760 collected), in **1,228.06 s pytest / 1,236.934 s wall**. It was not cut short.
All 1,439 golden tests and both core-ratchet tests passed within that run. All four
full-run matrix cases passed; the F1 failure above occurred in the separate stress
iteration. No GitHub-hosted workflow run was performed.

| Group | Failed cases | Evidence |
|---|---:|---|
| Identifier confirmation | 37 | Real MySQL connection-metadata read, authentication error 1045. |
| Identifier partial recovery | 2 | Same MySQL error. |
| Zepto MDND definition | 3 | Same MySQL error. |
| Zepto OB deduction definition | 1 | Same MySQL error. |
| Sarvam default model | 1 | `test_default_model_is_still_saaras_v3`, line 181: observed `saaras:v4`, expected `saaras:v3`. |
| Browser ambience latency | 1 | Line 865: observed 52.036 ms, asserted `< 30 ms`. |

The workflow tests pass `mock_tool_results`, but still reach
`shared/orchestration/tool_executor.py::_load_connection_sync`, where
`query.all()` requests connection metadata from MySQL. The temporary user has
no database account, so authentication fails before the query executes. The
reviewed local result does not establish service-free unit-test isolation.
A CI service is explicitly outside this step, and no real credential is copied.

The Sarvam test supplies an empty model and expects v3. With no `.env`,
`shared/config.py` defaults `STT_MODEL` to v4 and `build_stt_service` uses that
setting. This is an expectation/configuration conflict requiring review, not
permission to silently change the accepted default or hide the assertion.

The six names needed for startup validation were `MYSQL_USER`, `MYSQL_PASSWORD`,
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `JWT_SECRET`, `SUPERADMIN_PASSWORD`.
The initial `.env`-free collection had two import errors without these names;
generating independent disposable values allowed all 9,760 tests to collect.
`pip check` passed. Those values suffice for collection, not real datastore
access. `STT_MODEL` additionally affects the model expectation above. No actual
root `.env` values were read or committed.

Several transitive package versions also differed from the workspace (for
example checkpoint 4.2.0 vs 4.3.2 and langchain-core 1.6.6 vs 1.8.5). The
tracebacks establish the database/configuration blockers above; this experiment
does not establish a dependency-version regression, and requirements are unchanged.

## Isolated rule-9 reruns

These ran sequentially after both the full check and all twenty matrix runs had
finished, in the same fresh environment, without the timing observer. Each row
is one failing node ID, not its entire file. Durations include interpreter startup.

| Node ID | Run 1 | Run 2 | Run 3 | Result |
|---|---|---|---|---|
| `tests/unit/test_background_ambience.py::TestTransportOn::test_browser_reply_starts_at_once_over_queued_room_audio` | pass (4.462 s) | pass (4.329 s) | pass (4.306 s) | intermittent; 3/3 isolated passes |
| `tests/unit/test_breathing_filler_matrix.py::test_each_family_sounds_only_when_its_own_switch_is_on[True-True]` | pass (13.949 s) | pass (13.887 s) | pass (13.919 s) | intermittent; 3/3 isolated passes |
| `tests/unit/test_identifier_confirmation.py::test_all_letter_ids_correct_and_reconfirm_without_treating_yes_as_a_new_id` | fail (5.253 s) | fail (4.731 s) | fail (4.608 s) | persistent MySQL 1045; 3/3 isolated failures |

The first two cases meet revised rule 9's intermittent procedure. The ambience
case is recorded as F3 in the plan; its specific 30 ms transport assertion is
separate from F1's interruption/ownership assertion. Neither test nor its runtime
code changed. The third case fails every isolated run with the same MySQL
exception. Rule 9 therefore stops the step. Remaining failing cases and the
separate fast commands were not rerun after that persistent blocker.

**Step 3 is BLOCKED:** the workflow is valid YAML and its generated-setting step
was executed locally, but the required fresh full check is not green. Next review
needs to authorize test isolation for connection-metadata reads and reconcile the
Sarvam model expectation. No MySQL service, real credentials, existing-test edit,
runtime fix, or dependency change is introduced to force a green result.

## Skip accounting

The fresh run's 28 skips are: 20 missing private recordings, four optional
PostgreSQL checkpoint cases, three opt-in model cases, and one unavailable local
model asset. All recorded-evidence replay cases still execute.

Private-recording IDs (same reason for each: `Private local recording asset
absent; evidence replay still runs`):

`incident_later`, `incident_now_1`, `incident_now_2`, `incident_identity`, `incident_yes`, `incident_tomorrow`, `incident_soft_ok`, `recent_normal_1`, `recent_normal_2`, `start_incident`, `start_quiet`, `start_hello`, `start_latest`, `soft_recent_1`, `soft_recent_2`, `soft_overlap`, `overlap_words`, `overlap_no`, `continuous_review_1`, `continuous_review_2`.

| Other skipped case | Reason |
|---|---|
| `tests.unit.test_mdnd_slots::test_real_model_semantic_regressions` | set RUN_LLM_TESTS=1 to call the configured model |
| `tests.unit.test_speaker_consistency.TestOnnxBackend::test_embeds_known_voices_and_separates_them` | local model asset not present |
| `tests.unit.test_workflow_checkpoint_reconnect.TestDroppedConnection::test_single_connection_never_recovers` | needs a PostgreSQL checkpoint database on this machine |
| `tests.unit.test_workflow_checkpoint_reconnect.TestDroppedConnection::test_pooled_saver_reads_again_after_the_connection_is_dropped` | needs a PostgreSQL checkpoint database on this machine |
| `tests.unit.test_workflow_checkpoint_reconnect.TestDroppedConnection::test_call_continues_after_the_connection_is_dropped` | needs a PostgreSQL checkpoint database on this machine |
| `tests.unit.test_workflow_checkpoint_reconnect.TestDroppedConnection::test_cancelled_turn_leaves_the_connection_usable` | needs a PostgreSQL checkpoint database on this machine |
| `tests.unit.test_zepto_mdnd_wording_llm::test_final_confirmation_wording_when_the_readout_was_heard` | set RUN_LLM_TESTS=1 to call the model |
| `tests.unit.test_zepto_mdnd_wording_llm::test_final_confirmation_keeps_the_recap_only_when_the_readout_was_not_heard` | set RUN_LLM_TESTS=1 to call the model |

## Failed node IDs from the fresh full check

- `tests/unit/test_background_ambience.py::TestTransportOn::test_browser_reply_starts_at_once_over_queued_room_audio`
- `tests/unit/test_identifier_confirmation.py::test_candidate_is_private_and_no_action_runs_until_yes`
- `tests/unit/test_identifier_confirmation.py::test_no_then_replacement_requires_new_confirmation`
- `tests/unit/test_identifier_confirmation.py::test_inline_correction_never_approves_old_candidate[no, 1132986A]`
- `tests/unit/test_identifier_confirmation.py::test_inline_correction_never_approves_old_candidate[yes, actually 1132986A]`
- `tests/unit/test_identifier_confirmation.py::test_inline_correction_never_approves_old_candidate[1132986A]`
- `tests/unit/test_identifier_confirmation.py::test_masked_phone_readback_does_not_export_raw_value`
- `tests/unit/test_identifier_confirmation.py::test_secondary_phone_capture_cannot_skip_confirmation`
- `tests/unit/test_identifier_confirmation.py::test_rollback_restores_pending_candidate_and_reset_discards_it`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[bookingId-metadata0]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[complaintID-metadata1]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[customerReferenceNumber-metadata2]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[ticketNo-metadata3]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[shipment-number-metadata4]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[shipping_id-metadata5]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[order_ref2-metadata6]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[registrationReference-metadata7]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[serialNumber-metadata8]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[customValue-metadata9]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[opaque-metadata10]`
- `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[opaque-metadata11]`
- `tests/unit/test_identifier_confirmation.py::test_all_letter_ids_correct_and_reconfirm_without_treating_yes_as_a_new_id`
- `tests/unit/test_identifier_confirmation.py::test_unavailable_outcomes_are_distinct_from_valid_all_letter_ids`
- `tests/unit/test_identifier_confirmation.py::test_configured_unavailable_values_do_not_depend_on_digit_content`
- `tests/unit/test_identifier_confirmation.py::test_control_like_prefix_is_preserved_inside_a_reference[NO-5678]`
- `tests/unit/test_identifier_confirmation.py::test_control_like_prefix_is_preserved_inside_a_reference[LAST-5678]`
- `tests/unit/test_identifier_confirmation.py::test_control_like_prefix_is_preserved_inside_a_reference[NOT-5678]`
- `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[ONE]`
- `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[DO]`
- `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[NA]`
- `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[NONE]`
- `tests/unit/test_identifier_confirmation.py::test_corrected_reference_at_an_intent_hub_cannot_bypass_confirmation`
- `tests/unit/test_identifier_confirmation.py::test_natural_confirmation_commits_original_candidate_once[Okay yes it's correct]`
- `tests/unit/test_identifier_confirmation.py::test_natural_confirmation_commits_original_candidate_once[It's correct]`
- `tests/unit/test_identifier_confirmation.py::test_natural_confirmation_commits_original_candidate_once[that's right]`
- `tests/unit/test_identifier_confirmation.py::test_suffix_continuation_amends_private_candidate_then_reconfirms[1132986-and B, B for boy-1132986B]`
- `tests/unit/test_identifier_confirmation.py::test_suffix_continuation_amends_private_candidate_then_reconfirms[4166725A-MM for mango-4166725M]`
- `tests/unit/test_identifier_confirmation.py::test_suffix_continuation_amends_private_candidate_then_reconfirms[1132986-\u092c\u0940 \u092b\u094b\u0930 \u092c\u0949\u092f-1132986B]`
- `tests/unit/test_identifier_partial_recovery.py::test_valid_chunk_accumulation_wins_when_both_fresh_and_combined_lengths_are_allowed`
- `tests/unit/test_identifier_partial_recovery.py::test_custom_structured_id_prefix_remains_appendable_when_not_yet_a_full_match`
- `tests/unit/test_sarvam_saaras_v4_keyterms.py::TestRealtimeAdapter::test_default_model_is_still_saaras_v3`
- `tests/unit/test_zepto_mdnd_definition.py::test_cv_3fc5b4c31fe0_question_at_grounded_verify_hub_reaches_the_llm`
- `tests/unit/test_zepto_mdnd_definition.py::test_cv_ee8fe14ab6d3_replay_correction_after_registration_is_applied`
- `tests/unit/test_zepto_mdnd_definition.py::test_correction_after_registration_wins_over_the_decline_edge`
- `tests/unit/test_zepto_ob_deduction_definition.py::TestCorrections::test_new_deduction_mentioned_at_the_end_is_a_new_concern`

## What F1 measures

The fixture stamps `interrupted_at` before queuing an `InterruptionFrame` at the
worker. Line 404 compares audio writes against that enqueue marker with zero
propagation allowance. The test output records the timestamp before its 20 ms
audio-write sleep. A positive offset therefore denotes an actual write beginning
after the test marker, not rounding of a displayed timestamp.

The output mixin cancels registered owners before forwarding interruption at
both `queue_frame` and `process_frame`. That is a later pipeline boundary than
the worker enqueue. The separate cancelled-owner assertion checks the state
captured at write time. An uncancelled post-marker write violates F1 but does
not by itself prove that a cancelled owner reached the wire. It also cannot
distinguish propagation delay from owner-registration ordering. Existing locals
do not contain output-interruption arrival or cancellation-transition timestamps.

## Timing inventory

All rows below refer to `tests/unit/test_latency_filler.py`; prefix that path
and append the section's class name and method with `::` for the pytest node ID. All
parametrizations are included. There are 65 methods with direct real-time waits,
the shared `caller_turn` wait, or a short watchdog. Two render-library methods
are settling-only observations and one broad-margin gate test is identified
explicitly; the remaining 62 have sub-500 ms deadline/observation budgets.

Numbers are nominal source-derived budgets, not measured scheduling guarantees.
`wait()` sleeps in real time, then yields three times; it does not await an
application event. Clips are padded to 40 ms, emitted in 20 ms chunks, and the
stub push completes immediately after the last chunk, without a final chunk
sleep. Nominal completion calculations use that last-push boundary. Actual
synthesis CPU time, timer wakeups, and subsequent event-loop work consume slack.

### `TestLatencyFillerProcessor`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_fires_after_the_delay_as_plain_output_audio`](../../tests/unit/test_latency_filler.py#L372) | 372 | 60 ms onset; 30 ms early sample leaves 30 ms. waited_ms permits only 140 ms lateness above nominal 60 ms (55–200 ms assertion). |
| [`test_reply_audio_before_the_deadline_means_no_filler`](../../tests/unit/test_latency_filler.py#L391) | 391 | Reply at 20 ms before a 60 ms onset: 40 ms early budget; 150 ms later observation after cancellation. |
| [`test_reply_audio_mid_filler_cuts_at_once_and_is_forwarded`](../../tests/unit/test_latency_filler.py#L403) | 403 | 20 ms onset, 600 ms clip; sample at 120 ms must already have at least three chunks and >50 ms playback: about 50 ms minimum positive slack. |
| [`test_pacing_has_no_filler_lookahead`](../../tests/unit/test_latency_filler.py#L425) | 425 | 10 ms onset, 20 ms chunks; 4–6 chunks at 110 ms permits only about 20 ms extra lateness before a seventh chunk. Final sample 560 ms vs last chunk about 390 ms. |
| [`test_clip_is_padded_to_whole_40ms`](../../tests/unit/test_latency_filler.py#L437) | 437 | 10 ms onset; 130 ms clip padded to 160 ms, last chunk about 150 ms; sample at 300 ms gives about 150 ms completion slack. |
| [`test_caller_speech_interruption_bot_audio_and_end_cut_playback`](../../tests/unit/test_latency_filler.py#L450) | 450 | 10 ms onset, 600 ms clip; playing sampled at 80 ms gives 70 ms onset slack; post-cancel negative observation is 100 ms. All four frame parametrizations. |
| [`test_cancel_disarms_a_pending_filler_silently`](../../tests/unit/test_latency_filler.py#L467) | 467 | Stable cancellation invariant sampled for 120 ms; that observation extends 80 ms beyond the cancelled 40 ms deadline. |
| [`test_bot_still_speaking_at_the_deadline_defers_to_its_silence`](../../tests/unit/test_latency_filler.py#L476) | 476 | 30 ms deadline; deferral sampled at 100 ms. Resume gap 30 ms is sampled after 10 ms (20 ms early budget), then after another 250 ms. |
| [`test_reply_audio_during_the_deferral_disarms_silently`](../../tests/unit/test_latency_filler.py#L499) | 499 | 10 ms deadline; reply after 50 ms gives 40 ms for deferral; 100 ms post-cancel observation. Cancellation should be awaited, not inferred from the sleep. |
| [`test_delay_counts_from_the_end_of_caller_speech`](../../tests/unit/test_latency_filler.py#L510) | 510 | 80 ms deadline with speech already 60 ms old: due about 20 ms after arm, sampled after 45 ms, only 25 ms positive slack. |
| [`test_stale_speech_stop_is_ignored`](../../tests/unit/test_latency_filler.py#L521) | 521 | 60 ms dispatch deadline; early sample at 30 ms leaves 30 ms; total 130 ms sample gives 70 ms positive onset slack. |
| [`test_rearming_replaces_the_pending_turn`](../../tests/unit/test_latency_filler.py#L530) | 530 | Rearm after 20 ms against a 40 ms deadline: 20 ms before the old turn could fire. Replacement sampled 250 ms later. |
| [`test_no_clip_available_is_recorded_not_raised`](../../tests/unit/test_latency_filler.py#L540) | 540 | 10 ms due; skipped-event sample at 60 ms gives 50 ms event-processing slack. |
| [`test_pipeline_setup_sets_the_output_rate`](../../tests/unit/test_latency_filler.py#L549) | 549 | 10 ms due; request/audio sample at 100 ms gives 90 ms onset slack. |
| [`test_real_synthesized_clip_streams_to_completion`](../../tests/unit/test_latency_filler.py#L568) | 568 | Female variant 0 is about 680.8 ms, padded to 720 ms; 10 ms onset and last chunk about 710 ms leave about 190 ms at the 900 ms completion sample, excluding synthesis CPU time. |

### `TestEscalationLadder`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_rungs_play_in_order_as_plain_audio_when_the_reply_stays_away`](../../tests/unit/test_latency_filler.py#L604) | 604 | Nominal breath 30–130 ms, hmm 140–200 ms, wait 210–270 ms (last-chunk times); 350 ms final sample leaves about 80 ms completion slack. |
| [`test_reply_audio_after_the_breath_cuts_the_ladder_and_is_not_unneeded`](../../tests/unit/test_latency_filler.py#L626) | 626 | 60 ms clip padded to 80 ms: completion about 90 ms; sample/reply at 150 ms, hmm due 250 ms. About 60 ms after completion and 100 ms before hmm. |
| [`test_reply_audio_mid_cue_cuts_without_adding_a_tail`](../../tests/unit/test_latency_filler.py#L640) | 640 | Default breath ends about 130 ms; 400 ms hmm starts about 140 ms. Sample at 160 ms leaves only about 20 ms onset slack. |
| [`test_spoken_rung_is_withheld_on_critical_turns`](../../tests/unit/test_latency_filler.py#L650) | 650 | Default hmm completes around 200 ms; wait is skipped immediately. 300 ms sample leaves about 100 ms for those events. |
| [`test_missing_cue_is_skipped_and_the_ladder_continues`](../../tests/unit/test_latency_filler.py#L661) | 661 | Missing hmm handled about 140 ms; wait due 150 ms and last chunk about 210 ms. Sample at 300 ms leaves about 90 ms completion slack. |
| [`test_voiced_cues_open_and_close_the_echo_shield_window`](../../tests/unit/test_latency_filler.py#L671) | 671 | First 75 ms sample precedes hmm around 140 ms by 65 ms. Final 325 ms sample follows wait completion around 270 ms by 55 ms. |
| [`test_tts_start_before_a_rung_keeps_it_eligible_until_reply_audio`](../../tests/unit/test_latency_filler.py#L681) | 681 | Breath completion about 90 ms, sampled at 150 ms: 60 ms slack. Hmm due 250 ms and sampled at 350 ms while its 400 ms clip is still playing. |
| [`test_tts_start_before_the_deadline_keeps_the_configured_threshold`](../../tests/unit/test_latency_filler.py#L699) | 699 | 100 ms deadline; early sample 40 ms (60 ms budget), playing sample 120 ms (20 ms slack), waited_ms must be 95–140 ms. Both acknowledgement parametrizations. |
| [`test_audio_without_a_complete_pcm_sample_does_not_signal_readiness`](../../tests/unit/test_latency_filler.py#L723) | 723 | 30 ms onset; playing sampled at 60 ms gives 30 ms onset slack. Four combinations of empty/partial PCM and acknowledgement flag. |
| [`test_tts_start_during_previous_reply_deferral_does_not_release_the_filler`](../../tests/unit/test_latency_filler.py#L743) | 743 | 20 ms deadline sampled after 40 ms: 20 ms slack. Resume gap 10 ms followed by 40 ms sample: 30 ms slack. |
| [`test_tts_start_during_a_playing_rung_lets_it_run_until_audio`](../../tests/unit/test_latency_filler.py#L759) | 759 | 10 ms onset, 400 ms clip; samples at 100/150 ms must fall during playback: about 90 ms from onset and at least 240 ms before the last chunk. |
| [`test_rung_start_is_noted_on_the_clip_library`](../../tests/unit/test_latency_filler.py#L772) | 772 | 30 ms onset; recently-played state sampled at 60 ms gives 30 ms onset slack. The 10 s history window itself is not narrow. |
| [`test_telephony_flush_marker_follows_each_completed_clip`](../../tests/unit/test_latency_filler.py#L782) | 782 | First completion about 90 ms, sampled 150 ms; third completion about 410 ms, sampled 450 ms: about 40 ms minimum completion slack. |
| [`test_a_cut_clip_sends_no_flush_marker`](../../tests/unit/test_latency_filler.py#L805) | 805 | 10 ms onset, last chunk about 110 ms; interruption at 50 ms gives 40 ms onset / 60 ms pre-completion budget. Negative marker observation after 20 ms. |
| [`test_browser_default_sends_no_flush_marker`](../../tests/unit/test_latency_filler.py#L815) | 815 | 10 ms onset, last chunk about 110 ms; 250 ms sample gives about 140 ms completion slack. |
| [`test_no_cue_library_means_breath_only`](../../tests/unit/test_latency_filler.py#L822) | 822 | 20 ms onset, last chunk about 120 ms; 200 ms complete/not-armed sample leaves about 80 ms. |
| [`test_rearm_after_the_early_ack_skips_the_breath_and_holds_the_cue`](../../tests/unit/test_latency_filler.py#L830) | 830 | F2: hmm held until about 100 ms; early sample 60 ms leaves 40 ms. Sample 180 ms must precede wait due 400 ms: 220 ms late-wakeup budget. |
| [`test_rearm_after_the_early_ack_without_a_ladder_arms_nothing`](../../tests/unit/test_latency_filler.py#L848) | 848 | Immediate no-ladder disarm is clock-independent; the extra no-audio observation lasts only 100 ms. Included as a bounded observation, not a measured timer boundary. |

### `TestVoicedCueLibrary`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_failed_render_is_remembered_and_yields_nothing`](../../tests/unit/test_latency_filler.py#L917) | 917 | Settling-only: 10 ms background flush after the awaited failed render. No narrow retry-deadline assertion is established by this test. |
| [`test_unsupported_language_never_renders`](../../tests/unit/test_latency_filler.py#L928) | 928 | Settling-only: 10 ms negative background observation; no timed operation should be scheduled. |

### `TestBrainWiring`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_dispatch_arms_the_filler_with_the_active_voice_gender`](../../tests/unit/test_latency_filler.py#L1034) | 1034 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_per_language_voice_gender_is_followed`](../../tests/unit/test_latency_filler.py#L1046) | 1046 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_cancellation_paths_disarm_the_filler`](../../tests/unit/test_latency_filler.py#L1057) | 1057 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_arm_carries_language_engine_and_spoken_permission`](../../tests/unit/test_latency_filler.py#L1066) | 1066 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_critical_caller_content_withholds_the_spoken_rung`](../../tests/unit/test_latency_filler.py#L1075) | 1075 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_dispatch_plans_ack_without_putting_it_in_the_reply_tts_queue`](../../tests/unit/test_latency_filler.py#L1081) | 1081 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_no_rearm_when_the_reply_already_speaks_or_is_done`](../../tests/unit/test_latency_filler.py#L1099) | 1099 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_brain_without_a_filler_dispatches_unchanged`](../../tests/unit/test_latency_filler.py#L1112) | 1112 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_arm_carries_the_bot_sound_selection_for_the_active_gender`](../../tests/unit/test_latency_filler.py#L1118) | 1118 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_default_config_arms_breath_without_a_clip_selection`](../../tests/unit/test_latency_filler.py#L1145) | 1145 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |
| [`test_dispatch_passes_the_plan_to_the_filler`](../../tests/unit/test_latency_filler.py#L1195) | 1195 | Shared caller_turn: finalize grace 20 ms, real wait 60 ms; nominal 40 ms dispatch slack. Subsequent assertions assume that dispatch has finished. |

### `TestDelayedAcknowledgement`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_ack_has_no_audio_lookahead`](../../tests/unit/test_latency_filler.py#L1323) | 1323 | 0 ms onset and 20 ms chunks; exactly one chunk after a 5 ms sleep gives 5 ms start budget / 15 ms before the second chunk. |
| [`test_ready_reply_before_threshold_skips_ack`](../../tests/unit/test_latency_filler.py#L1330) | 1330 | 100 ms threshold; reply after 20 ms leaves 80 ms. Final sample at 140 ms is only 40 ms beyond the cancelled deadline. |
| [`test_delayed_ack_is_cancelled_without_a_taper_ahead_of_ready_reply`](../../tests/unit/test_latency_filler.py#L1349) | 1349 | 60 ms onset; samples at 30 and 90 ms leave 30 ms on each side. Post-cancel observation lasts 80 ms. |
| [`test_cold_ack_falls_back_without_waiting_for_its_audio`](../../tests/unit/test_latency_filler.py#L1369) | 1369 | 20 ms onset; fallback sampled at 40 ms gives only 20 ms slack. |
| [`test_ack_playback_withholds_a_second_hmm_cue`](../../tests/unit/test_latency_filler.py#L1380) | 1380 | 20 ms onset, 40 ms acknowledgement with last chunk at 40 ms; terminal state sampled at 100 ms leaves about 60 ms. Hmm is skipped before its normal 1 s gap, so this does not wait for a second cue deadline. |
| [`test_pending_ack_render_never_blocks_playable_response`](../../tests/unit/test_latency_filler.py#L1389) | 1389 | Render-start settling budget 10 ms and reply-processing watchdog 100 ms; final no-resurrection observation is 80 ms. The render itself is event-controlled. |

### `TestProcessorHonoursTheBotSelection`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_default_arm_keeps_the_legacy_library_call`](../../tests/unit/test_latency_filler.py#L1557) | 1557 | 40 ms due; request sampled at 250 ms gives 210 ms onset slack. |
| [`test_selected_kind_and_clips_reach_the_library`](../../tests/unit/test_latency_filler.py#L1566) | 1566 | 40 ms due; selected-clip request sampled at 250 ms gives 210 ms onset slack. |
| [`test_unknown_kind_degrades_to_breath`](../../tests/unit/test_latency_filler.py#L1578) | 1578 | 40 ms due; fallback request sampled at 250 ms gives 210 ms onset slack. |
| [`test_reply_before_the_delay_plays_nothing_whatever_is_selected`](../../tests/unit/test_latency_filler.py#L1585) | 1585 | 200 ms due; reply after 50 ms leaves 150 ms. Final observation at 350 ms extends 150 ms beyond the cancelled deadline. |
| [`test_reply_audio_cuts_a_selected_clip_and_caller_speech_cancels_it`](../../tests/unit/test_latency_filler.py#L1596) | 1596 | 40 ms onset, 400 ms clip; each 150 ms playing sample gives 110 ms onset slack and about 270 ms before the last chunk. |
| [`test_cue_selection_is_passed_to_the_voiced_cue_library`](../../tests/unit/test_latency_filler.py#L1612) | 1612 | Normal 1 s inter-rung gaps: breath last chunk about 140 ms, hmm starts 1.14 s, wait starts 2.20 s. 2.60 s sample gives only about 400 ms for the asserted wait request. |

### `TestVoicedGate`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_voiced_withheld_keeps_the_breath_and_the_spoken_wait_rung`](../../tests/unit/test_latency_filler.py#L1629) | 1629 | Excluded from narrow-margin count: hmm skips before waiting; wait starts about 1.14 s. The 2.60 s sample leaves about 1.46 s onset / 1.40 s completion slack. |
| [`test_played_cue_is_remembered_for_the_next_plan`](../../tests/unit/test_latency_filler.py#L1641) | 1641 | Hmm starts around 1.14 s after the normal gap; last_cue_played updates at onset. Sample at 1.50 s leaves about 360 ms. |

### `TestBreathAndWordsIndependence`

| Method | Line | Deadline, observation window and narrow budget |
|---|---:|---|
| [`test_breath_off_still_plays_the_acknowledgement_and_the_cues`](../../tests/unit/test_latency_filler.py#L1703) | 1703 | Ack starts 30 ms, last chunk 50 ms; hmm is suppressed. First sample 120 ms must precede wait due 150 ms: only 30 ms. Second arm samples both cues at 300 ms against wait due 150 ms. |
| [`test_breath_off_and_cold_acknowledgement_plays_nothing_at_the_first_deadline`](../../tests/unit/test_latency_filler.py#L1729) | 1729 | Breath skipped immediately; hmm due 80 ms and sampled at 200 ms gives 120 ms onset slack. |
| [`test_words_off_plays_only_the_breath`](../../tests/unit/test_latency_filler.py#L1741) | 1741 | 30 ms onset, last chunk around 130 ms; complete/not-armed sample 250 ms gives about 120 ms. |
| [`test_only_a_real_breath_updates_the_recent_breath_clock`](../../tests/unit/test_latency_filler.py#L1751) | 1751 | Ack-only state sampled at 100 ms; second arm cue sampled after 200 ms. Final actual breath due after 20 ms and sampled after 60 ms gives 40 ms onset slack. |
| [`test_voiced_cue_reports_to_the_planner_hook`](../../tests/unit/test_latency_filler.py#L1771) | 1771 | Hmm due 40 ms; hook executes at onset. 150 ms sample gives 110 ms onset slack. |

### Matrix test

`tests/unit/test_breathing_filler_matrix.py::test_each_family_sounds_only_when_its_own_switch_is_on`
has three timing-sensitive cases: `[True-True]`, `[True-False]`, `[False-True]`.
`[False-False]` returns before those timing assertions and is the control case.

| Assertion | Line | Narrow budget |
|---|---:|---|
| First filler not before its deadline | 370 | 20 ms early tolerance below the 500 ms deadline. |
| Fast-reply turn contains no filler | 376 | About 60 ms nominal reply path versus 500 ms first filler: approximately 440 ms. |
| Fourth-turn hmm exists and is not early | 386 | 50 ms early tolerance below 900 ms; only about 50 ms separates the cue deadline and scripted LLM completion, before TTS/dispatch overhead. |
| Fifth-turn reply lands inside filler | 395 | Must land strictly between 500 and 900 ms; the nominal approximately 670 ms landing leaves about 170/230 ms. |
| No filler after reply's first output | 396 | Zero ordering allowance; this is a same-output-boundary ordering invariant. |
| No output after barge-in marker | 404 | Zero allowance between worker enqueue timestamp and output write timestamp. |
| Filler must have started before barge-in | 407 | Cue due at 900 ms versus barge-in after 1,000 ms: about 100 ms nominal onset budget. |

The first/seventh reply ceilings are 600 ms above the scripted 950 ms LLM
delay. Their full scheduler allowance is not a sub-500 ms source limit, so
they are not counted as narrow solely because they use a wall clock. Polling
watchdogs (4/8/40 s) likewise do not supply a cancellation latency contract.

## Proposed fixes for review

1. Inject one coherent scheduler/clock into the filler deadline and pacing
   boundaries. Advance through onset, chunk, completion, resume and escalation
   deadlines explicitly in unit tests. Replacing `time.monotonic()` without
   controlling `asyncio.sleep()` and timer wakeups would create an inconsistent
   clock and would not fix these tests.
2. Use first-write, cue-hook, render-start, dispatch-complete and cancellation
   events to position stimuli. Keep a generous real-time watchdog only to catch
   deadlocks. A pending-render event already makes part of line 1389 deterministic;
   replace its 10 ms start assumption with an explicit render-start signal.
3. For F2, drive the 100 ms held-cue deadline and inspect played rungs before
   advancing to the 400 ms wait deadline. The present 180 ms sleep is not an
   upper bound on elapsed wall time; a stall exceeding 220 ms can admit `wait`.
   Exact chunk-count tests need controlled pacing rather than wider sleeps.
4. For F1, define the interruption contract before relaxing any assertion.
   Keep the cancelled-owner invariant. If the contract starts at output ingress,
   compare against an explicitly observed output-ingress/cancellation event. If
   worker ingress must immediately retire every filler, propose that runtime
   ownership change separately with characterization coverage. No arbitrary
   20 ms grace is justified merely by the chunk size.
5. Keep at least one real-pipeline matrix test. Await identified output events
   for phases rather than assuming a fixed sleep positions the next phase.
   Cancellation/ownership ordering is a behavior requirement and must not be
   hidden by broadening a wall-clock tolerance.

No proposed fix is implemented in this step; the plan requires review first.
