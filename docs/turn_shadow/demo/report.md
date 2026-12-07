# Real-line shadow call report

27 of 27 exported calls have both admission and a summary. Mode totals count the decisions stored at call time. This report does not recompute their endpoints. Per-call decision counts come from the sink counters, including decisions omitted from retention.

## Call health

| Call | Split | Policy / mode | Summary | Included | Errors / dropped | Terminal | Open / omitted | Interrupt / endpoint / guidance / recovery |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cv_1d09e43a5169 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 5 / 13 / 7 / 0 |
| cv_3cac6a1c4b9a | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 3 / 5 / 1 / 0 |
| cv_3fde2566d133 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 7 / 14 / 7 / 0 |
| cv_445a9b571fdd | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 9 / 10 / 4 / 0 |
| cv_4fbcc50b8c85 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 0 / 0 / 0 |
| cv_5588704a05f1 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 15 / 26 / 16 / 1 |
| cv_5ad6bddfe86d | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 8 / 13 / 6 / 0 |
| cv_64a3a5c758df | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 7 / 19 / 11 / 0 |
| cv_658d6e0c3c28 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 1 / 1 / 0 |
| cv_6938d457652b | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 12 / 9 / 0 |
| cv_6b3519fea9bd | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 7 / 11 / 11 / 4 |
| cv_795bfef6d7e6 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 4 / 7 / 5 / 0 |
| cv_845e92e83b1a | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 3 / 12 / 4 / 0 |
| cv_86269b44eb0d | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 2 / 1 / 0 |
| cv_94463ccbf08f | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 5 / 16 / 9 / 0 |
| cv_9de10d3fe699 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 2 / 2 / 2 / 0 |
| cv_a711347faccb | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 7 / 2 / 0 |
| cv_a8e411543c86 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 6 / 1 / 0 |
| cv_ac2cd066578a | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 10 / 29 / 16 / 0 |
| cv_aff0b8a64b38 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 4 / 77 / 4 / 0 |
| cv_b149ca232c2e | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 2 / 2 / 0 |
| cv_b512a49ed1c8 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 3 / 14 / 4 / 0 |
| cv_b65b95fd3513 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 8 / 8 / 6 / 0 |
| cv_dac29e75006b | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 5 / 9 / 5 / 0 |
| cv_dbe235758aa6 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 4 / 2 / 0 |
| cv_efbccf36e26e | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 11 / 13 / 6 / 0 |
| cv_f0347873fb25 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 3 / 6 / 4 / 0 |

## Decision totals

### local_legacy_sarvam

| Measure | Counts |
| --- | --- |
| interrupt_decision.outcome | agree_accept=5, agree_continue=67, legacy_accept_no_veto=51, v2_only_accept=1 |
| interrupt_decision.legacy_reason | contextual short final (attention)=5, none=68, sustained VAD speech >= 0.8s=15, transcript (2 words >= 2)=20, transcript (3 words >= 2)=6, transcript (4 words >= 2)=6, transcript (5 words >= 2)=4 |
| interrupt_decision.candidate | accept=6, none=118 |
| end_of_thought.relation | earlier=1, same=334, unknown=3 |
| end_of_thought.reason | complete=187, identifier=33, no_condition=114, unknown_cadence=4 |
| end_of_thought.extra_ms_positive | no=338 |
| guidance_opportunity.decision | suppress=146 |
| guidance_opportunity.reason | closing=1, hold=5, not_eligible=138, pending_final=1, unknown_source=1 |
| guidance_opportunity.outcome | excluded=20, failure=1, understood=118, unknown=7 |
| recovery_decision.trigger | reply_still_playing=5 |
| recovery_decision.outcome | agree=5 |
| unknown | ask_kind=29, cadence_ms=255, candidate_total_ms=3, episode=14, legacy_silence_ms=3, presented_readback=124, relation=3, short_word_class=34, veto_evidence=124 |

## Legacy cross-checks

Across included calls, 56 of 56 audible cuts matched. STT missing-final events / shadow missing finals: 14 / 14. Hold acknowledgments / guidance hold records: 3 / 5.

Offsets are shadow accept minus audible cut, in seconds from the call-start event. Each cut takes the nearest unused accept within 0.5 s. The JSON includes individual pairs and unmatched times.

| Call | Cuts | Pairs | Unmatched cuts / accepts | Median offset (s) | Confirmations by reason | Missing finals (legacy / shadow) | Hold (legacy / shadow) | Mismatch |
| --- | ---: | ---: | --- | --- | --- | --- | --- | --- |
| cv_1d09e43a5169 | 3 | 3 | 0 / 0 | 0.104586 | contextual short final (attention)=2, transcript (2 words >= 2)=1 | 3 / 3 | 0 / 0 | none |
| cv_3cac6a1c4b9a | 2 | 2 | 0 / 0 | 0.102778 | transcript (2 words >= 2)=2 | 0 / 0 | 0 / 0 | none |
| cv_3fde2566d133 | 3 | 3 | 0 / 0 | 0.074101 | bot stopped during gated speech=1, sustained VAD speech >= 0.8s=1, transcript (2 words >= 2)=1, transcript (4 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_445a9b571fdd | 5 | 5 | 0 / 0 | 0.09962 | bot stopped during gated speech=1, contextual short final (attention)=1, sustained VAD speech >= 0.8s=1, transcript (2 words >= 2)=2, transcript (3 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_4fbcc50b8c85 | 0 | 0 | 0 / 0 | unknown | bot stopped during gated speech=1 | 0 / 0 | 0 / 0 | none |
| cv_5588704a05f1 | 7 | 7 | 0 / 0 | 0.071851 | bot stopped during gated speech=2, transcript (2 words >= 2)=3, transcript (3 words >= 2)=3, transcript (4 words >= 2)=1 | 2 / 2 | 0 / 0 | none |
| cv_5ad6bddfe86d | 4 | 4 | 0 / 0 | 0.082843 | bot stopped during gated speech=1, transcript (2 words >= 2)=1, transcript (3 words >= 2)=1, transcript (5 words >= 2)=2 | 0 / 0 | 0 / 0 | none |
| cv_64a3a5c758df | 0 | 0 | 0 / 0 | unknown | bot stopped during gated speech=1 | 2 / 2 | 1 / 2 | hold |
| cv_658d6e0c3c28 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_6938d457652b | 1 | 1 | 0 / 0 | 0.084772 | transcript (4 words >= 2)=1 | 1 / 1 | 0 / 0 | none |
| cv_6b3519fea9bd | 1 | 1 | 0 / 0 | 0.135968 | contextual short final (attention)=1 | 4 / 4 | 0 / 0 | none |
| cv_795bfef6d7e6 | 3 | 3 | 0 / 0 | 0.096598 | sustained VAD speech >= 0.8s=3, transcript (6 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_845e92e83b1a | 0 | 0 | 0 / 0 | unknown | bot stopped during gated speech=2 | 0 / 0 | 0 / 0 | none |
| cv_86269b44eb0d | 1 | 1 | 0 / 0 | 0.097601 | transcript (2 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_94463ccbf08f | 3 | 3 | 0 / 0 | 0.078823 | sustained VAD speech >= 0.8s=2, transcript (18 words >= 2)=1, transcript (4 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_9de10d3fe699 | 1 | 1 | 0 / 0 | 0.07939 | sustained VAD speech >= 0.8s=1 | 0 / 0 | 0 / 0 | none |
| cv_a711347faccb | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_a8e411543c86 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_ac2cd066578a | 5 | 5 | 0 / 0 | 0.077737 | transcript (2 words >= 2)=4, transcript (5 words >= 2)=1 | 1 / 1 | 0 / 0 | none |
| cv_aff0b8a64b38 | 2 | 2 | 0 / 0 | 0.078621 | sustained VAD speech >= 1.0s=1, transcript (2 words >= 2)=2, transcript (3 words >= 2)=1, transcript (4 words >= 2)=1, transcript (5 words >= 2)=2 | 0 / 0 | 2 / 3 | hold |
| cv_b149ca232c2e | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_b512a49ed1c8 | 2 | 2 | 0 / 0 | 0.090587 | sustained VAD speech >= 0.8s=2, transcript (25 words >= 2)=1 | 1 / 1 | 0 / 0 | none |
| cv_b65b95fd3513 | 4 | 4 | 0 / 0 | 0.0887 | contextual short final (attention)=1, sustained VAD speech >= 0.8s=2, transcript (2 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_dac29e75006b | 4 | 4 | 0 / 0 | 0.119116 | sustained VAD speech >= 0.8s=3, transcript (4 words >= 2)=2 | 0 / 0 | 0 / 0 | none |
| cv_dbe235758aa6 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_efbccf36e26e | 4 | 4 | 0 / 0 | 0.077271 | bot stopped during gated speech=3, transcript (2 words >= 2)=3, transcript (3 words >= 2)=2 | 0 / 0 | 0 / 0 | none |
| cv_f0347873fb25 | 1 | 1 | 0 / 0 | 0.086053 | bot stopped during gated speech=1, transcript (2 words >= 2)=1 | 0 / 0 | 0 / 0 | none |

## Labeling and paired counts

Holdout cutoff `2026-12-07T09:06:00Z`. A known started_at strictly after the UTC cutoff is eligible for the hash split. Eligible calls with int(sha256(control_plane_id.encode()).hexdigest(), 16) % 2 == 1 enter holdout. All other calls enter tuning.

Private context uses transcript onset or record time and held-event time within ±5 s of the offset-adjusted decision timestamp. The fallback is the median of included calls’ measured offsets. With no offset anywhere, time and context are unavailable. Unclear and unlabeled rows remain separate. A late veto is informational regardless of label. Guidance and recovery have no defined paired class. No promotion margin is applied.

| Split | Calls (included / exported) | Selected rows | Classes | Label status | Paired classes |
| --- | --- | ---: | --- | --- | --- |
| tuning | 27 / 27 | 2 | end_of_thought.earlier=1, interrupt_decision.v2_only_accept=1 | labeled=0, unclear=0, unlabeled=2 | — |
| holdout | 0 / 0 | 0 | — | labeled=0, unclear=0, unlabeled=0 | — |
