# Shadow scenario report

All inputs are scripted or synthetic. No real call was observed.

Each distinct assembled exchange runs once. Ledger scenarios use the existing parameterized fixtures. Counts include simulated counterexamples and are not estimates of call rates.

| Turn mode | Measure | Value | Count |
| --- | --- | --- | ---: |
| deepgram_flux | interrupt_decision.outcome | v2_only_accept | 7 |
| deepgram_flux | interrupt_decision.outcome | agree_continue | 3 |
| deepgram_flux | interrupt_decision.outcome | late_veto_ignored | 1 |
| deepgram_flux | interrupt_decision.outcome | legacy_accept_no_veto | 1 |
| deepgram_flux | interrupt_decision.outcome | legacy_accept_vetoed | 1 |
| deepgram_flux | end_of_thought.relation | unknown | 1 |
| deepgram_flux | end_of_thought.reason | unknown_cadence | 1 |
| deepgram_flux | recovery_decision.outcome | legacy_redelivers_candidate_prompts | 0 |
| deepgram_flux | unknown_terms | presented_readback | 13 |
| deepgram_flux | unknown_terms | veto_evidence | 10 |
| deepgram_flux | unknown_terms | legacy_reason | 3 |
| deepgram_flux | unknown_terms | ask_kind | 2 |
| deepgram_flux | unknown_terms | episode | 2 |
| deepgram_flux | unknown_terms | episode_source | 2 |
| deepgram_flux | unknown_terms | short_word_class | 2 |
| deepgram_flux | unknown_terms | cadence_ms | 1 |
| deepgram_flux | unknown_terms | candidate_total_ms | 1 |
| deepgram_flux | unknown_terms | legacy_silence_ms | 1 |
| deepgram_flux | unknown_terms | relation | 1 |
| local_legacy_sarvam | interrupt_decision.outcome | agree_continue | 10 |
| local_legacy_sarvam | interrupt_decision.outcome | legacy_accept_no_veto | 6 |
| local_legacy_sarvam | interrupt_decision.outcome | v2_only_accept | 6 |
| local_legacy_sarvam | interrupt_decision.outcome | agree_accept | 2 |
| local_legacy_sarvam | interrupt_decision.outcome | late_veto_ignored | 2 |
| local_legacy_sarvam | interrupt_decision.outcome | legacy_accept_vetoed | 1 |
| local_legacy_sarvam | end_of_thought.relation | same | 42 |
| local_legacy_sarvam | end_of_thought.relation | unknown | 14 |
| local_legacy_sarvam | end_of_thought.relation | later | 1 |
| local_legacy_sarvam | end_of_thought.reason | unknown_features | 54 |
| local_legacy_sarvam | end_of_thought.reason | cue | 2 |
| local_legacy_sarvam | end_of_thought.reason | unknown_cadence | 1 |
| local_legacy_sarvam | recovery_decision.outcome | agree | 4 |
| local_legacy_sarvam | recovery_decision.outcome | both_prompt_candidate_prepends | 4 |
| local_legacy_sarvam | recovery_decision.outcome | legacy_redelivers_candidate_prompts | 3 |
| local_legacy_sarvam | recovery_decision.outcome | unknown | 2 |
| local_legacy_sarvam | guidance_opportunity.decision | suppress | 48 |
| local_legacy_sarvam | guidance_opportunity.decision | deliver | 6 |
| local_legacy_sarvam | unknown_terms | cadence_ms | 55 |
| local_legacy_sarvam | unknown_terms | base_pause_ms | 54 |
| local_legacy_sarvam | unknown_terms | clarify | 54 |
| local_legacy_sarvam | unknown_terms | endpoint_features | 54 |
| local_legacy_sarvam | unknown_terms | wf_repeat | 54 |
| local_legacy_sarvam | unknown_terms | word_count | 54 |
| local_legacy_sarvam | unknown_terms | presented_readback | 27 |
| local_legacy_sarvam | unknown_terms | ask_kind | 25 |
| local_legacy_sarvam | unknown_terms | veto_evidence | 24 |
| local_legacy_sarvam | unknown_terms | candidate_total_ms | 14 |
| local_legacy_sarvam | unknown_terms | legacy_silence_ms | 14 |
| local_legacy_sarvam | unknown_terms | relation | 14 |
| local_legacy_sarvam | unknown_terms | short_word_class | 12 |
| local_legacy_sarvam | unknown_terms | legacy_reason | 11 |
| local_legacy_sarvam | unknown_terms | outcome | 8 |
| local_legacy_sarvam | unknown_terms | critical | 5 |
| local_legacy_sarvam | unknown_terms | tool_executed_same_turn | 5 |
| local_legacy_sarvam | unknown_terms | rejection_class | 4 |
| local_legacy_sarvam | unknown_terms | legacy_unheard | 3 |
| local_legacy_sarvam | unknown_terms | episode | 2 |
| local_legacy_sarvam | unknown_terms | episode_source | 2 |
| local_sarvam_realtime_manual | interrupt_decision.outcome | v2_only_accept | 2 |
| local_sarvam_realtime_manual | interrupt_decision.outcome | agree_continue | 1 |
| local_sarvam_realtime_manual | interrupt_decision.outcome | late_veto_ignored | 1 |
| local_sarvam_realtime_manual | interrupt_decision.outcome | legacy_accept_vetoed | 1 |
| local_sarvam_realtime_manual | end_of_thought.relation | later | 1 |
| local_sarvam_realtime_manual | end_of_thought.relation | same | 1 |
| local_sarvam_realtime_manual | end_of_thought.relation | unknown | 1 |
| local_sarvam_realtime_manual | end_of_thought.reason | cue | 2 |
| local_sarvam_realtime_manual | end_of_thought.reason | unknown_cadence | 1 |
| local_sarvam_realtime_manual | recovery_decision.outcome | legacy_redelivers_candidate_prompts | 0 |
| local_sarvam_realtime_manual | unknown_terms | presented_readback | 5 |
| local_sarvam_realtime_manual | unknown_terms | veto_evidence | 3 |
| local_sarvam_realtime_manual | unknown_terms | ask_kind | 2 |
| local_sarvam_realtime_manual | unknown_terms | legacy_reason | 2 |
| local_sarvam_realtime_manual | unknown_terms | short_word_class | 2 |
| local_sarvam_realtime_manual | unknown_terms | cadence_ms | 1 |
| local_sarvam_realtime_manual | unknown_terms | candidate_total_ms | 1 |
| local_sarvam_realtime_manual | unknown_terms | legacy_silence_ms | 1 |
| local_sarvam_realtime_manual | unknown_terms | relation | 1 |
| sarvam_realtime_native_vad | interrupt_decision.outcome | v2_only_accept | 2 |
| sarvam_realtime_native_vad | interrupt_decision.outcome | agree_continue | 1 |
| sarvam_realtime_native_vad | interrupt_decision.outcome | late_veto_ignored | 1 |
| sarvam_realtime_native_vad | interrupt_decision.outcome | legacy_accept_vetoed | 1 |
| sarvam_realtime_native_vad | end_of_thought.relation | same | 1 |
| sarvam_realtime_native_vad | end_of_thought.reason | unknown_cadence | 1 |
| sarvam_realtime_native_vad | recovery_decision.outcome | legacy_redelivers_candidate_prompts | 0 |
| sarvam_realtime_native_vad | unknown_terms | presented_readback | 5 |
| sarvam_realtime_native_vad | unknown_terms | veto_evidence | 3 |
| sarvam_realtime_native_vad | unknown_terms | ask_kind | 2 |
| sarvam_realtime_native_vad | unknown_terms | legacy_reason | 2 |
| sarvam_realtime_native_vad | unknown_terms | short_word_class | 2 |
| sarvam_realtime_native_vad | unknown_terms | cadence_ms | 1 |
| segmented | interrupt_decision.outcome | legacy_accept_no_veto | 4 |
| segmented | interrupt_decision.outcome | v2_only_accept | 2 |
| segmented | interrupt_decision.outcome | agree_accept | 1 |
| segmented | interrupt_decision.outcome | agree_continue | 1 |
| segmented | interrupt_decision.outcome | late_veto_ignored | 1 |
| segmented | interrupt_decision.outcome | legacy_accept_vetoed | 1 |
| segmented | end_of_thought.relation | same | 9 |
| segmented | end_of_thought.relation | later | 5 |
| segmented | end_of_thought.relation | unknown | 3 |
| segmented | end_of_thought.relation | earlier | 1 |
| segmented | end_of_thought.reason | cue | 8 |
| segmented | end_of_thought.reason | no_condition | 5 |
| segmented | end_of_thought.reason | unknown_cadence | 3 |
| segmented | end_of_thought.reason | unknown_features | 2 |
| segmented | recovery_decision.outcome | both_prompt_candidate_prepends | 1 |
| segmented | recovery_decision.outcome | legacy_redelivers_candidate_prompts | 1 |
| segmented | guidance_opportunity.decision | suppress | 6 |
| segmented | unknown_terms | cadence_ms | 10 |
| segmented | unknown_terms | presented_readback | 10 |
| segmented | unknown_terms | veto_evidence | 8 |
| segmented | unknown_terms | clarify | 6 |
| segmented | unknown_terms | wf_repeat | 6 |
| segmented | unknown_terms | ask_kind | 4 |
| segmented | unknown_terms | short_word_class | 4 |
| segmented | unknown_terms | base_pause_ms | 3 |
| segmented | unknown_terms | candidate_total_ms | 3 |
| segmented | unknown_terms | legacy_reason | 3 |
| segmented | unknown_terms | legacy_silence_ms | 3 |
| segmented | unknown_terms | relation | 3 |
| segmented | unknown_terms | endpoint_features | 2 |
| segmented | unknown_terms | word_count | 2 |
| unknown | interrupt_decision.outcome | legacy_accept_no_veto | 1 |
| unknown | end_of_thought.relation | unknown | 1 |
| unknown | end_of_thought.reason | unknown_cadence | 1 |
| unknown | recovery_decision.outcome | legacy_redelivers_candidate_prompts | 0 |
| unknown | unknown_terms | turn_mode | 2 |
| unknown | unknown_terms | cadence_ms | 1 |
| unknown | unknown_terms | candidate_total_ms | 1 |
| unknown | unknown_terms | legacy_reason | 1 |
| unknown | unknown_terms | legacy_silence_ms | 1 |
| unknown | unknown_terms | presented_readback | 1 |
| unknown | unknown_terms | relation | 1 |
| unknown | unknown_terms | veto_evidence | 1 |

Observed sinks dropped 0 records and reported 0 errors.

## Relative queue delay per scripted call

Delay is receipt time minus push time, with each call's minimum subtracted, in ms. The assembled exchanges use a virtual clock. Two unit observers receive scripted pushes. Direct ledger fixtures inject receipt times and have no observer queue or sink. No real-time queue latency can be inferred from those traces.

| Call | Scenario | Timing | Samples | p50 | p95 | Max | Drops / errors |
| ---: | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | assembled_exchange | scripted_observer | 26 | 0.000 | 0.000 | 0.000 | 0 / 0 |
| 2 | assembled_short_stop | scripted_observer | 26 | 0.000 | 0.000 | 0.000 | 0 / 0 |
| 3 | assembled_missing_final | scripted_observer | 31 | 0.000 | 0.000 | 0.000 | 0 / 0 |
| 4 | test_veto_availability_at_legacy_push[0-legacy_accept_vetoed-local_legacy_sarvam-vad-1200] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 5 | test_veto_availability_at_legacy_push[0-legacy_accept_vetoed-local_sarvam_realtime_manual-vad-500] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 6 | test_veto_availability_at_legacy_push[0-legacy_accept_vetoed-sarvam_realtime_native_vad-provider-600] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 7 | test_veto_availability_at_legacy_push[0-legacy_accept_vetoed-deepgram_flux-user_turn-400] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 8 | test_veto_availability_at_legacy_push[0-legacy_accept_vetoed-segmented-vad-1200] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 9 | test_veto_availability_at_legacy_push[1000000-late_veto_ignored-local_legacy_sarvam-vad-1200] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 10 | test_veto_availability_at_legacy_push[1000000-late_veto_ignored-local_sarvam_realtime_manual-vad-500] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 11 | test_veto_availability_at_legacy_push[1000000-late_veto_ignored-sarvam_realtime_native_vad-provider-600] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 12 | test_veto_availability_at_legacy_push[1000000-late_veto_ignored-deepgram_flux-user_turn-400] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 13 | test_veto_availability_at_legacy_push[1000000-late_veto_ignored-segmented-vad-1200] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 14 | test_flux_single_final_provider_span_and_veto_scope[True-None-accept-v2_only_accept] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 15 | test_flux_single_final_provider_span_and_veto_scope[True-veto1-vetoed-agree_continue] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 16 | test_flux_single_final_provider_span_and_veto_scope[True-veto2-accept-v2_only_accept] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 17 | test_flux_single_final_provider_span_and_veto_scope[True-veto3-accept-v2_only_accept] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 18 | test_flux_single_final_provider_span_and_veto_scope[True-veto4-accept-v2_only_accept] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 19 | test_flux_single_final_provider_span_and_veto_scope[True-veto5-accept-v2_only_accept] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 20 | test_flux_single_final_provider_span_and_veto_scope[False-None-none-agree_continue] | injected_ledger | 3 | 7000.000 | 14000.000 | 14000.000 | n/a |
| 21 | test_recent_local_answer_uses_push_time[1900-True] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 22 | test_recent_local_answer_uses_push_time[2000-True] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 23 | test_recent_local_answer_uses_push_time[2100-False] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 24 | test_no_short_class_during_explanation[haan] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 25 | test_no_short_class_during_explanation[nahi] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 26 | test_first_relevant_interim_anchors_non_sliding_cap[-1-local_legacy_sarvam-vad-1200] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 27 | test_first_relevant_interim_anchors_non_sliding_cap[-1-local_sarvam_realtime_manual-vad-500] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 28 | test_first_relevant_interim_anchors_non_sliding_cap[-1-sarvam_realtime_native_vad-provider-600] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 29 | test_first_relevant_interim_anchors_non_sliding_cap[-1-deepgram_flux-user_turn-400] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 30 | test_first_relevant_interim_anchors_non_sliding_cap[-1-segmented-vad-1200] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 31 | test_first_relevant_interim_anchors_non_sliding_cap[0-local_legacy_sarvam-vad-1200] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 32 | test_first_relevant_interim_anchors_non_sliding_cap[0-local_sarvam_realtime_manual-vad-500] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 33 | test_first_relevant_interim_anchors_non_sliding_cap[0-sarvam_realtime_native_vad-provider-600] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 34 | test_first_relevant_interim_anchors_non_sliding_cap[0-deepgram_flux-user_turn-400] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 35 | test_first_relevant_interim_anchors_non_sliding_cap[0-segmented-vad-1200] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 36 | test_first_relevant_interim_anchors_non_sliding_cap[1-local_legacy_sarvam-vad-1200] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 37 | test_first_relevant_interim_anchors_non_sliding_cap[1-local_sarvam_realtime_manual-vad-500] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 38 | test_first_relevant_interim_anchors_non_sliding_cap[1-sarvam_realtime_native_vad-provider-600] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 39 | test_first_relevant_interim_anchors_non_sliding_cap[1-deepgram_flux-user_turn-400] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 40 | test_first_relevant_interim_anchors_non_sliding_cap[1-segmented-vad-1200] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 41 | test_one_comparison_per_episode_even_with_multiple_finals | injected_ledger | 11 | 35000.000 | 70000.000 | 70000.000 | n/a |
| 42 | test_incomplete_evidence_preserves_legacy[deepgram_flux-None-episode] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 43 | test_incomplete_evidence_preserves_legacy[unknown-user_turn-turn_mode] | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 44 | test_preferred_source_seen_prevents_fallback_and_speech_must_overlap_generation | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 45 | test_legacy_events_are_read_incrementally_even_at_terminal | scripted_observer | 4 | 0.920 | 3.691 | 3.691 | 0 / 0 |
| 46 | test_late_veto_cannot_undo_legacy_but_is_available_to_a_later_short_decision | injected_ledger | 6 | 14000.000 | 35000.000 | 35000.000 | n/a |
| 47 | test_each_audible_generation_is_scored_once_inside_continuous_speech | injected_ledger | 9 | 28000.000 | 56000.000 | 56000.000 | n/a |
| 48 | test_duplicate_frame_ids_do_not_reopen_expired_comparisons | injected_ledger | 6 | 14000.000 | 35000.000 | 35000.000 | n/a |
| 49 | test_terminal_freezes_decisions_but_preserves_late_frame_observations | injected_ledger | 5 | 14000.000 | 28000.000 | 28000.000 | n/a |
| 50 | test_only_within_turn_vad_gaps_contribute_to_call_cadence[local_legacy_sarvam] | injected_ledger | 21 | 8000.000 | 15200.000 | 16000.000 | n/a |
| 51 | test_only_within_turn_vad_gaps_contribute_to_call_cadence[local_sarvam_realtime_manual] | injected_ledger | 21 | 8000.000 | 15200.000 | 16000.000 | n/a |
| 52 | test_only_within_turn_vad_gaps_contribute_to_call_cadence[segmented] | injected_ledger | 21 | 8000.000 | 15200.000 | 16000.000 | n/a |
| 53 | test_remote_endpoint_never_infers_local_vad_cadence[sarvam_realtime_native_vad-200] | injected_ledger | 10 | 3200.000 | 7200.000 | 7200.000 | n/a |
| 54 | test_remote_endpoint_never_infers_local_vad_cadence[deepgram_flux-unknown] | injected_ledger | 10 | 3200.000 | 7200.000 | 7200.000 | n/a |
| 55 | test_remote_endpoint_never_infers_local_vad_cadence[unknown-unknown] | injected_ledger | 10 | 3200.000 | 7200.000 | 7200.000 | n/a |
| 56 | test_open_vad_span_only_supplies_silence_after_its_close | injected_ledger | 6 | 1600.000 | 4000.000 | 4000.000 | n/a |
| 57 | test_endpoint_total_is_clamped_at_the_row_cap[3249-3499-later] | injected_ledger | 8 | 2400.000 | 5600.000 | 5600.000 | n/a |
| 58 | test_endpoint_total_is_clamped_at_the_row_cap[3250-3500-later] | injected_ledger | 8 | 2400.000 | 5600.000 | 5600.000 | n/a |
| 59 | test_endpoint_total_is_clamped_at_the_row_cap[3251-3500-later] | injected_ledger | 8 | 2400.000 | 5600.000 | 5600.000 | n/a |
| 60 | test_endpoint_total_is_clamped_at_the_row_cap[3499-3500-later] | injected_ledger | 8 | 2400.000 | 5600.000 | 5600.000 | n/a |
| 61 | test_endpoint_total_is_clamped_at_the_row_cap[3500-3500-same] | injected_ledger | 8 | 2400.000 | 5600.000 | 5600.000 | n/a |
| 62 | test_endpoint_total_is_clamped_at_the_row_cap[3501-3500-earlier] | injected_ledger | 8 | 2400.000 | 5600.000 | 5600.000 | n/a |
| 63 | test_cv_c337303f00bb_cut_reply_uses_originating_turn[True-none-True-True-False-prepend_reply_then_reask_pending_question-both_prompt_candidate_prepends] | injected_ledger | 10 | 28000.000 | 63000.000 | 63000.000 | n/a |
| 64 | test_cv_c337303f00bb_cut_reply_uses_originating_turn[False-none-True-False-False-reask_pending_question-legacy_redelivers_candidate_prompts] | injected_ledger | 10 | 28000.000 | 63000.000 | 63000.000 | n/a |
| 65 | test_cv_c337303f00bb_cut_reply_uses_originating_turn[False-same_turn-False-True-True-prepend_reply_then_ask_repeat-both_prompt_candidate_prepends] | injected_ledger | 10 | 28000.000 | 63000.000 | 63000.000 | n/a |
| 66 | test_cv_c337303f00bb_cut_reply_uses_originating_turn[False-previous_turn-False-False-False-ask_repeat-legacy_redelivers_candidate_prompts] | injected_ledger | 12 | 35000.000 | 77000.000 | 77000.000 | n/a |
| 67 | test_cv_c337303f00bb_cut_reply_uses_originating_turn[True-no_turn-True-None-None-reask_pending_question-unknown] | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 68 | test_recovery_notice_still_playing_and_uncommitted_park[notice_only-redeliver_once-True-True] | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 69 | test_recovery_notice_still_playing_and_uncommitted_park[reply_still_playing-none-False-None] | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 70 | test_recovery_notice_still_playing_and_uncommitted_park[provisional_released-resume_parked-False-None] | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 71 | test_guidance_persistence_shared_cooldown_and_lifetime_budget | injected_ledger | 24 | 77000.000 | 154000.000 | 161000.000 | n/a |
| 72 | test_shared_cooldown_uses_delivered_legacy_repair_read_time[repair0] | injected_ledger | 11 | 35000.000 | 70000.000 | 70000.000 | n/a |
| 73 | test_shared_cooldown_uses_delivered_legacy_repair_read_time[repair1] | injected_ledger | 11 | 35000.000 | 70000.000 | 70000.000 | n/a |
| 74 | test_guidance_keeps_only_rejection_code[no_speech-intelligibility-failure] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 75 | test_guidance_keeps_only_rejection_code[noise_duration-intelligibility-failure] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 76 | test_guidance_keeps_only_rejection_code[impossible_rate-intelligibility-failure] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 77 | test_guidance_keeps_only_rejection_code[weak_signal:single_token+brief-intelligibility-failure] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 78 | test_guidance_keeps_only_rejection_code[weak_signal:single_token+bot_audio_overlap-excluded-excluded] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 79 | test_guidance_keeps_only_rejection_code[low_confidence-excluded-excluded] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 80 | test_guidance_keeps_only_rejection_code[unsupported_script-excluded-excluded] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 81 | test_guidance_keeps_only_rejection_code[unsupported_language-excluded-excluded] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 82 | test_guidance_keeps_only_rejection_code[empty-excluded-excluded] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 83 | test_guidance_keeps_only_rejection_code[recording_announcement-excluded-excluded] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 84 | test_guidance_keeps_only_rejection_code[new_reason_code-unknown-unknown] | injected_ledger | 4 | 7000.000 | 21000.000 | 21000.000 | n/a |
| 85 | test_guidance_missing_requires_repair_and_understanding_resets_failures | injected_ledger | 12 | 35000.000 | 77000.000 | 77000.000 | n/a |
| 86 | test_same_turn_tool_survives_orchestration_marker_and_filler_generation | injected_ledger | 10 | 28000.000 | 63000.000 | 63000.000 | n/a |
| 87 | test_previous_turn_tool_precedes_reply_turn_cursor | injected_ledger | 9 | 28000.000 | 56000.000 | 56000.000 | n/a |
| 88 | test_tool_first_read_on_legacy_accept_counts | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 89 | test_greeting_tool_evidence_stays_unknown_without_a_preceding_user_turn_stop | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 90 | test_newer_speech_supersedes_the_old_cut_and_duplicate_control_counts_once | injected_ledger | 7 | 21000.000 | 42000.000 | 42000.000 | n/a |
| 91 | test_guidance_resumed_speech_and_missing_dispositions | injected_ledger | 16 | 49000.000 | 105000.000 | 105000.000 | n/a |
| 92 | test_generation_context_is_read_once_at_open_before_the_brain_rewinds | scripted_observer | 7 | 2.738 | 3.531 | 3.531 | 0 / 0 |
| 93 | test_guidance_selection_superseded_before_handoff_does_not_start_cooldown | injected_ledger | 13 | 42000.000 | 84000.000 | 84000.000 | n/a |
| 94 | test_opted_out_shadow_call_has_its_own_budget | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 95 | test_opted_out_shadow_call_has_its_own_budget | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 96 | test_late_missing_repair_read_at_next_onset_cannot_prompt_over_new_speech | injected_ledger | 8 | 21000.000 | 49000.000 | 49000.000 | n/a |
| 97 | test_appended_notice_excluded_without_clearing_the_unresolved_difficulty | injected_ledger | 16 | 49000.000 | 105000.000 | 105000.000 | n/a |
| 98 | test_only_last_three_eligible_episodes_count_toward_guidance | injected_ledger | 20 | 63000.000 | 126000.000 | 133000.000 | n/a |
