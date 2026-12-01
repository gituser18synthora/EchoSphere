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


## Resolution — Step 3 review, 2026-12-01

The review authorized decisions A–F as separate commits. This section records
that follow-up; the original investigation and its blocked outcome above are
preserved as historical evidence. Runtime code, dependencies, golden recordings
and tenant folders are unchanged.

### A. Tool-connection isolation and neutrality proof

Before adding the fixture, the complete normal-workspace unit suite ran with
an external throwaway spy on the original `_load_connection_sync`. It returned
the original result unchanged, recording the test node, input triple and result.
It distinguished a replaced MySQL session factory from the actual factory;
this keeps the deliberate fake-session cache tests separate from database-backed
calls. No real SQL result was substituted in this proof.

Command: `env/bin/python -m pytest tests/unit -q -p connection_spy
--junitxml=<temporary file>`.
Result: **8,317 passed, 0 failed, 0 errors, 4 skipped** in **1,076.687 s pytest /
1,085.265 s wall**. There were **56 actual MySQL-backed loader calls from 43
distinct tests, using five input triples; every result was `None`**. No lookup
returned a database connection row. The spy's completed-call count matched its
recorded log. Every actual call is listed below in original call order; sequence
gaps are the separate synthetic calls.

| Call | Test node ID | Tenant / bot / tool | Result |
|---:|---|---|---|
| 1 | `tests/unit/test_identifier_confirmation.py::test_candidate_is_private_and_no_action_runs_until_yes` | `tenant` / `bot` / `lookup` | `None` |
| 2 | `tests/unit/test_identifier_confirmation.py::test_no_then_replacement_requires_new_confirmation` | `tenant` / `bot` / `lookup` | `None` |
| 3 | `tests/unit/test_identifier_confirmation.py::test_inline_correction_never_approves_old_candidate[no, 1132986A]` | `tenant` / `bot` / `lookup` | `None` |
| 4 | `tests/unit/test_identifier_confirmation.py::test_inline_correction_never_approves_old_candidate[yes, actually 1132986A]` | `tenant` / `bot` / `lookup` | `None` |
| 5 | `tests/unit/test_identifier_confirmation.py::test_inline_correction_never_approves_old_candidate[1132986A]` | `tenant` / `bot` / `lookup` | `None` |
| 6 | `tests/unit/test_identifier_confirmation.py::test_masked_phone_readback_does_not_export_raw_value` | `tenant` / `bot` / `lookup` | `None` |
| 7 | `tests/unit/test_identifier_confirmation.py::test_secondary_phone_capture_cannot_skip_confirmation` | `tenant` / `bot` / `lookup` | `None` |
| 8 | `tests/unit/test_identifier_confirmation.py::test_rollback_restores_pending_candidate_and_reset_discards_it` | `tenant` / `bot` / `lookup` | `None` |
| 9 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[bookingId-metadata0]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 10 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[bookingId-metadata0]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 11 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[complaintID-metadata1]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 12 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[complaintID-metadata1]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 13 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[customerReferenceNumber-metadata2]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 14 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[customerReferenceNumber-metadata2]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 15 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[ticketNo-metadata3]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 16 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[ticketNo-metadata3]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 17 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[shipment-number-metadata4]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 18 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[shipment-number-metadata4]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 19 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[shipping_id-metadata5]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 20 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[shipping_id-metadata5]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 21 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[order_ref2-metadata6]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 22 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[order_ref2-metadata6]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 23 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[registrationReference-metadata7]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 24 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[registrationReference-metadata7]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 25 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[serialNumber-metadata8]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 26 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[serialNumber-metadata8]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 27 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[customValue-metadata9]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 28 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[customValue-metadata9]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 29 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[opaque-metadata10]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 30 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[opaque-metadata10]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 31 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[opaque-metadata11]` | `booking_tenant` / `bot` / `lookup` | `None` |
| 32 | `tests/unit/test_identifier_confirmation.py::test_any_tenant_reference_uses_the_common_gate[opaque-metadata11]` | `complaint_tenant` / `bot` / `lookup` | `None` |
| 33 | `tests/unit/test_identifier_confirmation.py::test_all_letter_ids_correct_and_reconfirm_without_treating_yes_as_a_new_id` | `tenant` / `bot` / `lookup` | `None` |
| 34 | `tests/unit/test_identifier_confirmation.py::test_unavailable_outcomes_are_distinct_from_valid_all_letter_ids` | `tenant` / `bot` / `lookup` | `None` |
| 35 | `tests/unit/test_identifier_confirmation.py::test_configured_unavailable_values_do_not_depend_on_digit_content` | `tenant` / `bot` / `lookup` | `None` |
| 36 | `tests/unit/test_identifier_confirmation.py::test_control_like_prefix_is_preserved_inside_a_reference[NO-5678]` | `tenant` / `bot` / `lookup` | `None` |
| 37 | `tests/unit/test_identifier_confirmation.py::test_control_like_prefix_is_preserved_inside_a_reference[LAST-5678]` | `tenant` / `bot` / `lookup` | `None` |
| 38 | `tests/unit/test_identifier_confirmation.py::test_control_like_prefix_is_preserved_inside_a_reference[NOT-5678]` | `tenant` / `bot` / `lookup` | `None` |
| 39 | `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[ONE]` | `tenant` / `bot` / `lookup` | `None` |
| 40 | `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[DO]` | `tenant` / `bot` / `lookup` | `None` |
| 41 | `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[NA]` | `tenant` / `bot` / `lookup` | `None` |
| 42 | `tests/unit/test_identifier_confirmation.py::test_valid_letter_ids_are_not_rewritten_as_number_words_or_unavailability[NONE]` | `tenant` / `bot` / `lookup` | `None` |
| 43 | `tests/unit/test_identifier_confirmation.py::test_corrected_reference_at_an_intent_hub_cannot_bypass_confirmation` | `tenant` / `bot` / `lookup` | `None` |
| 44 | `tests/unit/test_identifier_confirmation.py::test_natural_confirmation_commits_original_candidate_once[Okay yes it's correct]` | `tenant` / `bot` / `lookup` | `None` |
| 45 | `tests/unit/test_identifier_confirmation.py::test_natural_confirmation_commits_original_candidate_once[It's correct]` | `tenant` / `bot` / `lookup` | `None` |
| 46 | `tests/unit/test_identifier_confirmation.py::test_natural_confirmation_commits_original_candidate_once[that's right]` | `tenant` / `bot` / `lookup` | `None` |
| 47 | `tests/unit/test_identifier_confirmation.py::test_suffix_continuation_amends_private_candidate_then_reconfirms[1132986-and B, B for boy-1132986B]` | `tenant` / `bot` / `lookup` | `None` |
| 48 | `tests/unit/test_identifier_confirmation.py::test_suffix_continuation_amends_private_candidate_then_reconfirms[4166725A-MM for mango-4166725M]` | `tenant` / `bot` / `lookup` | `None` |
| 49 | `tests/unit/test_identifier_confirmation.py::test_suffix_continuation_amends_private_candidate_then_reconfirms[1132986-\u092c\u0940 \u092b\u094b\u0930 \u092c\u0949\u092f-1132986B]` | `tenant` / `bot` / `lookup` | `None` |
| 50 | `tests/unit/test_identifier_partial_recovery.py::test_valid_chunk_accumulation_wins_when_both_fresh_and_combined_lengths_are_allowed` | `tenant` / `bot` / `lookup` | `None` |
| 51 | `tests/unit/test_identifier_partial_recovery.py::test_custom_structured_id_prefix_remains_appendable_when_not_yet_a_full_match` | `tenant` / `bot` / `lookup` | `None` |
| 60 | `tests/unit/test_zepto_mdnd_definition.py::test_cv_3fc5b4c31fe0_question_at_grounded_verify_hub_reaches_the_llm` | `tn_x` / `bot_x` / `Zepto Register MDND Concern` | `None` |
| 61 | `tests/unit/test_zepto_mdnd_definition.py::test_cv_ee8fe14ab6d3_replay_correction_after_registration_is_applied` | `tn_x` / `bot_x` / `Zepto Register MDND Concern` | `None` |
| 62 | `tests/unit/test_zepto_mdnd_definition.py::test_correction_after_registration_wins_over_the_decline_edge` | `tn_x` / `bot_x` / `Zepto Register MDND Concern` | `None` |
| 63 | `tests/unit/test_zepto_mdnd_definition.py::test_correction_after_registration_wins_over_the_decline_edge` | `tn_x` / `bot_x` / `Zepto Register MDND Concern` | `None` |
| 64 | `tests/unit/test_zepto_ob_deduction_definition.py::TestCorrections::test_new_deduction_mentioned_at_the_end_is_a_new_concern` | `tn_04250683f1b3` / `bot_ob` / `Zepto Register OB Fee Verification` | `None` |

The four `TestConnectionCache` tests intentionally exercise the implementation
with `_FakeConnectionSession` and clear the cache before and after each test.
Their eight calls are not actual MySQL results: six return the known synthetic
connection dictionary and two return `None`. All eight are listed here rather
than being omitted from the implementation-call count.

| Call | Test node ID | Tool | Synthetic result |
|---:|---|---|---|
| 52 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_second_resolution_within_ttl_never_hits_the_db` | `check_payment_status` | `synthetic connection dictionary` |
| 53 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_second_resolution_within_ttl_never_hits_the_db` | `check_payment_status` | `synthetic connection dictionary` |
| 54 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_cached_entry_is_a_copy_not_a_shared_dict` | `check_payment_status` | `synthetic connection dictionary` |
| 55 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_cached_entry_is_a_copy_not_a_shared_dict` | `check_payment_status` | `synthetic connection dictionary` |
| 56 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_miss_is_not_cached` | `ghost` | `None` |
| 57 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_miss_is_not_cached` | `ghost` | `None` |
| 58 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_expired_entry_requeries` | `check_payment_status` | `synthetic connection dictionary` |
| 59 | `tests/unit/test_tool_executor.py::TestConnectionCache::test_expired_entry_requeries` | `check_payment_status` | `synthetic connection dictionary` |

The new `tests/unit/conftest.py` autouse fixture supplies `None` by default.
Per-test scoped monkeypatches still override this default. Only the existing
four cache tests carry the registered `real_tool_connection_loader` opt-out;
their bodies, assertions, fake session factories and cleanup are unchanged.
`test_workflow_definitions.py` is unchanged. The six affected focused files
passed **467/467 in 47.56 s** with the fixture.

### B. Explicit Sarvam platform-default assertion

`test_default_model_is_still_saaras_v3` is renamed to
`test_empty_bot_model_falls_back_to_platform_default`. It explicitly sets the
cached platform `stt_model` to `saaras:v3` with `monkeypatch`, and restores it at
teardown. The original model assertions are unchanged. The test file plus the
platform-v4-default regression passed **26/26 in 2.77 s**. The checked-in v4
platform default is unchanged.

### C and E. CI gates and workflow settings

The initial approved-marker collection contained **9,760 unique cases**:
**122 timing cases** from the two complete modules plus F3, and **9,638 ordinary
cases**. The additional rule-9 markers and final selection are recorded below.
No case is removed. AST comparisons confirmed that the marker-only edits change
no existing test body or assertion.

CI first requires every case without `timing` to pass, then runs the entire
`timing` selection up to three times, stopping at the first completely passing
attempt. Three failures propagate the final pytest exit status. A temporary
fake-command harness checked first-, second- and third-attempt success, plus
three-attempt failures with exit codes 1, 2 and 5; call counts and exit statuses
were preserved in all six scenarios. Both phases gate; neither
uses `continue-on-error`.

The workflow is valid YAML. It triggers on pull requests and pushes to `main`,
`voice-improvements` and `brain-refactor`; runs share a concurrency group per
workflow/ref with cancellation; the job timeout is 45 minutes. Python remains
3.14.4 and setup-python caches pip against `requirements.txt`. The six generated
startup values remain disposable; no application credential is supplied and no
backing service or deployment job is added. No GitHub-hosted run was performed.

### D. Output-receipt interruption boundary

Only the turn-6 interruption path records the exact `InterruptionFrame` entering
this output instance's `queue_frame`, immediately before delegating to the
original output mixin. No await occurs before the timestamp. This is the first
boundary where that output can cancel owners, earlier than `process_frame`.
The temporary wrapper remains installed until both exact-frame receipt and the
existing processing-completion condition hold. The worker-enqueue timestamp is
retained separately, and the test asserts receipt is not earlier than enqueue.

The post-interruption write assertion uses that output-receipt timestamp with
**zero grace**. The cancelled-owner invariant and the original prerequisite
that filler had started before worker enqueue remain unchanged. The focused
True-True case passed in **11.55 s**. No filler or transport runtime code changed.

### Repeated matrix and full-workspace verification

The complete matrix file ran twenty times while the normal full check was
running. All twenty started and finished before that full process exited:
**20/20 files and 80/80 cases passed, 0 failed, 0 skipped**. There were no
post-output-receipt filler writes and no cancelled-owner assertion failures.
The full check's separate four matrix cases also passed with zero post-receipt
filler writes, for 84 observed cases including the control cases.

The external observer wraps only the test's `run_conversation` helper: it awaits
the original helper, reads its existing records after the worker/feeder finish,
then returns the same result. It changes no frame, runtime method, clock,
assertion, sleep or scheduling task. It writes accumulated snapshots at session
finish. Case counts and outcomes below come from pytest/JUnit, not the observer.

| Run | Passed / failed | Wall seconds | Full overlap throughout | Post-receipt filler writes |
|---:|---|---:|---|---:|
| 1 | 4 / 0 | 41.899 | yes | 0 |
| 2 | 4 / 0 | 41.355 | yes | 0 |
| 3 | 4 / 0 | 41.091 | yes | 0 |
| 4 | 4 / 0 | 41.006 | yes | 0 |
| 5 | 4 / 0 | 41.458 | yes | 0 |
| 6 | 4 / 0 | 41.857 | yes | 0 |
| 7 | 4 / 0 | 41.070 | yes | 0 |
| 8 | 4 / 0 | 41.259 | yes | 0 |
| 9 | 4 / 0 | 40.883 | yes | 0 |
| 10 | 4 / 0 | 40.790 | yes | 0 |
| 11 | 4 / 0 | 40.965 | yes | 0 |
| 12 | 4 / 0 | 42.043 | yes | 0 |
| 13 | 4 / 0 | 43.802 | yes | 0 |
| 14 | 4 / 0 | 42.044 | yes | 0 |
| 15 | 4 / 0 | 41.527 | yes | 0 |
| 16 | 4 / 0 | 41.292 | yes | 0 |
| 17 | 4 / 0 | 41.586 | yes | 0 |
| 18 | 4 / 0 | 40.888 | yes | 0 |
| 19 | 4 / 0 | 40.898 | yes | 0 |
| 20 | 4 / 0 | 41.096 | yes | 0 |

One stress case did write filler after the worker-enqueue marker but before
output receipt. These are observations inside the measured propagation window,
not violations of the reviewed output-boundary assertion:

| Run | Case | Label | From enqueue (ms) | From output receipt (ms) | Cancelled at write | Mixed |
|---:|---|---|---:|---:|---|---|
| 9 | `tests/unit/test_breathing_filler_matrix.py::test_each_family_sounds_only_when_its_own_switch_is_on[True-True]` | `hmm` | +2.125500 | -4.087600 | false | false |

This records an actual post-enqueue write before this output could act on the
interruption. It demonstrates a propagation window in this run; it does not
establish that every historical F1 failure had the same cause. No grace period
was introduced to obtain the passing result.

The normal unfiltered full check, with the external connection spy and matrix
observer, completed uncut: **9,756 passed, 0 failed, 0 errors, 4 skipped**, in
**900.783 s pytest / 908.040 s wall**. All 1,439 goldens and both core ratchet
checks passed within it. Separate fast checks also passed: **1,439 goldens in
16.91 s**, and **217 fast unit cases in 12.29 s**.

With the fixture active, the full-run connection spy recorded **zero actual
MySQL-backed loader calls**. It recorded only the **same eight synthetic cache
implementation calls** listed above, with matching test/input/result tuples:
six synthetic dictionaries and two `None` results. Its completion count was
eight, exit status zero. The fixture removes the demonstrated metadata lookup
dependency without suppressing the loader's own fake-session cache tests.

### Additional intermittent cases found by the clean CI gate

The initial fresh ordinary phase (the initial 122-case marker selection)
completed with **9,608 passed, 2 failed, 0 errors, 28 skipped, 122 deselected**,
in **851.533 s pytest / 860.166 s wall**. The timing phase correctly did not
start after that failed gate. Its two failures were:

- F4: `tests/unit/test_call_recording_wire.py::TestForkReplyStart::test_no_dead_air_in_the_first_packets_of_a_reply[True]`,
  line 565: audible gaps `[0.0703]` instead of `[]`.
- F5: `tests/unit/test_latency_filler_readiness.py::test_playable_readiness_across_slow_tts_turns_and_threshold_edges[True]`,
  line 249: `filler_start_ms` was 664.878 against `495 <= onset < 600`, in
  `slow_tts_turn_6` with acknowledgements enabled.

After both full/stress and initial fresh processes finished, each failed node
ran alone three times in that same requirements-only environment and clean
tracked snapshot, without an observer or any concurrent test process. Only the
six generated startup settings were supplied. Both passed all three runs:

| Case | Isolated attempt | Result | Pytest seconds | Wall seconds |
|---|---:|---|---:|---:|
| reply_gap | 1 | pass | 3.717 | 6.552 |
| reply_gap | 2 | pass | 3.586 | 6.523 |
| reply_gap | 3 | pass | 3.819 | 6.621 |
| readiness | 1 | pass | 16.975 | 19.600 |
| readiness | 2 | pass | 16.905 | 19.736 |
| readiness | 3 | pass | 16.781 | 19.506 |

Their test bodies and runtime code were unchanged by this step. They therefore
meet rule 9's intermittent procedure, and the review's decision C explicitly
authorizes the mechanical `timing` marker after that procedure. Commit
`d8f04857` marks **only the two failed `[True]` parameters**, leaving both
`[False]` variants ordinary. No assertion, tolerance, parameter value or test
body changes. Their specific causes remain unconfirmed; no runtime fix is
claimed. Both are recorded as F4/F5 in the plan.

AST normalization proved each file identical after stripping only its added
True-parameter marker. Final collection preserves all 9,760 existing node IDs:
**124 timing / 9,636 ordinary**. The timing set differs from the original
122-case set by exactly F4 and F5, with no other additions or removals. The
unfiltered normal full result above covers those same case IDs and bodies.
The clean tracked-file snapshot was then rebuilt from this marker commit for
both CI phases to run again; the fresh venv and requirements are unchanged.

### Final requirements-only CI verification

A new tracked-file snapshot at `d8f04857` (the final test/CI code) contained no
`.env` or `.git`. It used the external Python 3.14.4 venv created and installed
from `requirements.txt` alone; `pip check` passed and system site-packages were
disabled. Each child inherited only basic OS settings plus the six independently
generated startup values. No root application settings, private recordings,
provider credentials or backing service configuration were supplied.

Both actual CI phase commands then passed:

| Phase | Command selection | Passed | Failed / errors | Skipped | Deselected | JUnit suite seconds | Wall seconds |
|---|---|---:|---|---:|---:|---:|---:|
| Ordinary | `python -m pytest tests/unit tests/golden -m "not timing" -q` | 9,608 | 0 / 0 | 28 | 124 | 976.584 | 987.827 |
| Timing, attempt 1 | `python -m pytest tests/unit tests/golden -m timing -q` | 124 | 0 / 0 | 0 | 9,636 | 97.068 | 106.758 |

The first complete timing attempt passed, so attempts 2 and 3 were not run.
JUnit node IDs were checked against collection: the 9,636 ordinary and 124
timing cases are disjoint and their union is exactly all 9,760 existing cases.
The fresh union is **9,732 passed, 0 failed, 0 errors, 28 skipped**. Its skips
have the same documented categories: 20 private recordings, four optional
PostgreSQL checkpoint cases, three opt-in model cases and one local model asset.
The normal full check skipped the same three opt-in model tests and the
speaker-consistency case; its skip reason was absent emulator clips.

`docs/TESTING.md` now describes both gating phases, their exact marker scope,
startup settings and fresh-checkout procedure; its blocked-validation paragraph
is removed. Initial failed outcomes above remain visible, along with the exact
rule-9 procedure that led to the two approved parameter markers.

Step 3's local verification is complete. The workflow has not been pushed or
executed on GitHub. An injected scheduler/clock remains deferred. No numerical
timing tolerance was widened; the interruption assertion uses the reviewed
output-receipt boundary. Runtime behavior is unchanged. F4/F5's specific causes
remain unconfirmed. Temporary snapshots, venv, observers, fixtures and raw logs
are removed after the evidence is recorded; no debug artifact is committed.
