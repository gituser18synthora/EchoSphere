# Real-line shadow call report

25 of 25 exported calls have both admission and a summary. Mode totals count the decisions stored at call time. This report does not recompute their endpoints. Per-call decision counts come from the sink counters, including decisions omitted from retention.

## Call health

| Call | Split | Policy / mode | Summary | Included | Errors / dropped | Terminal | Open / omitted | Interrupt / endpoint / guidance / recovery |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cv_2493a187d989 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 0 / 0 / 0 |
| cv_2d0c292c3c4a | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 1 / 1 / 0 |
| cv_33c4c60d42f9 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 3 / 1 / 0 |
| cv_43b162b0858f | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 12 / 5 / 0 |
| cv_441b64004ad9 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 3 / 2 / 0 |
| cv_48e46f9e5023 | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 5 / 1 / 0 |
| cv_4e6c1793c6fa | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 0 / 0 / 0 |
| cv_4efca059214f | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 3 / 2 / 0 |
| cv_539ae4b5c2fb | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 3 / 11 / 5 / 0 |
| cv_573a2e0a018a | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 6 / 0 / 0 |
| cv_654960c6108f | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 2 / 3 / 1 / 0 |
| cv_848f6f762da2 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 1 / 1 / 0 |
| cv_883576b6d419 | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 1 / 1 / 0 |
| cv_8bca0839a64f | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 0 / 4 / 2 / 0 |
| cv_8d1f7181a6f4 | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 1 / 1 / 0 |
| cv_9ae251044a78 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 4 / 4 / 3 / 0 |
| cv_9debb2fa7377 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 3 / 1 / 0 |
| cv_a37818122a9c | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 1 / 1 / 0 |
| cv_b9eff9e000de | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 5 / 4 / 2 / 0 |
| cv_c96218ef72d9 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 3 / 4 / 3 / 0 |
| cv_d2d8baf12fb3 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 4 / 8 / 6 / 0 |
| cv_e2b0109a3333 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 1 / 3 / 1 / 0 |
| cv_e4d99ffb86a5 | holdout | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 2 / 10 / 1 / 0 |
| cv_e506a757ae46 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 6 / 8 / 1 / 0 |
| cv_fbff9a64ce66 | tuning | shadow / local_legacy_sarvam | True | True | 0 / 0 | True | 0 / 0 | 5 / 7 / 3 / 0 |

## Decision totals

### local_legacy_sarvam

| Measure | Counts |
| --- | --- |
| interrupt_decision.outcome | agree_continue=11, legacy_accept_no_veto=31 |
| interrupt_decision.legacy_reason | none=11, sustained VAD speech >= 0.5s=28, sustained VAD speech >= 0.8s=2, transcript (2 words >= 2)=1 |
| interrupt_decision.candidate | none=42 |
| end_of_thought.relation | same=106 |
| end_of_thought.reason | complete=103, no_condition=2, unknown_cadence=1 |
| end_of_thought.extra_ms_positive | no=106 |
| guidance_opportunity.decision | suppress=45 |
| guidance_opportunity.reason | closing=3, not_eligible=42 |
| guidance_opportunity.outcome | understood=44, unknown=1 |
| recovery_decision.trigger | — |
| recovery_decision.outcome | — |
| unknown | ask_kind=32, cadence_ms=106, episode=3, presented_readback=42, short_word_class=32, veto_evidence=42 |

## Legacy cross-checks

Across included calls, 31 of 31 audible cuts matched. STT missing-final events / shadow missing finals: 1 / 1. Hold acknowledgments / guidance hold records: 1 / 0.

Offsets are shadow accept minus audible cut, in seconds from the call-start event. Each cut takes the nearest unused accept within 0.5 s. The JSON includes individual pairs and unmatched times.

| Call | Cuts | Pairs | Unmatched cuts / accepts | Median offset (s) | Confirmations by reason | Missing finals (legacy / shadow) | Hold (legacy / shadow) | Mismatch |
| --- | ---: | ---: | --- | --- | --- | --- | --- | --- |
| cv_2493a187d989 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_2d0c292c3c4a | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_33c4c60d42f9 | 1 | 1 | 0 / 0 | 0.093916 | sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_43b162b0858f | 1 | 1 | 0 / 0 | 0.090671 | sustained VAD speech >= 0.8s=1 | 0 / 0 | 0 / 0 | none |
| cv_441b64004ad9 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_48e46f9e5023 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_4e6c1793c6fa | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_4efca059214f | 1 | 1 | 0 / 0 | 0.093008 | sustained VAD speech >= 0.5s=1 | 1 / 1 | 0 / 0 | none |
| cv_539ae4b5c2fb | 1 | 1 | 0 / 0 | 0.101151 | sustained VAD speech >= 0.8s=1 | 0 / 0 | 1 / 0 | hold |
| cv_573a2e0a018a | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_654960c6108f | 2 | 2 | 0 / 0 | 0.120743 | sustained VAD speech >= 0.5s=2 | 0 / 0 | 0 / 0 | none |
| cv_848f6f762da2 | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_883576b6d419 | 1 | 1 | 0 / 0 | 0.09326 | sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_8bca0839a64f | 0 | 0 | 0 / 0 | unknown | — | 0 / 0 | 0 / 0 | none |
| cv_8d1f7181a6f4 | 1 | 1 | 0 / 0 | 0.117895 | sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_9ae251044a78 | 1 | 1 | 0 / 0 | 0.096194 | bot stopped during gated speech=1, sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_9debb2fa7377 | 1 | 1 | 0 / 0 | 0.091962 | sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_a37818122a9c | 1 | 1 | 0 / 0 | 0.099583 | sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_b9eff9e000de | 3 | 3 | 0 / 0 | 0.08619 | sustained VAD speech >= 0.5s=3 | 0 / 0 | 0 / 0 | none |
| cv_c96218ef72d9 | 2 | 2 | 0 / 0 | 0.088701 | sustained VAD speech >= 0.5s=2 | 0 / 0 | 0 / 0 | none |
| cv_d2d8baf12fb3 | 3 | 3 | 0 / 0 | 0.095319 | sustained VAD speech >= 0.5s=3 | 0 / 0 | 0 / 0 | none |
| cv_e2b0109a3333 | 1 | 1 | 0 / 0 | 0.100763 | sustained VAD speech >= 0.5s=1 | 0 / 0 | 0 / 0 | none |
| cv_e4d99ffb86a5 | 2 | 2 | 0 / 0 | 0.102612 | sustained VAD speech >= 0.5s=2 | 0 / 0 | 0 / 0 | none |
| cv_e506a757ae46 | 6 | 6 | 0 / 0 | 0.090967 | sustained VAD speech >= 0.5s=5, transcript (2 words >= 2)=1 | 0 / 0 | 0 / 0 | none |
| cv_fbff9a64ce66 | 3 | 3 | 0 / 0 | 0.089176 | sustained VAD speech >= 0.5s=3 | 0 / 0 | 0 / 0 | none |

## Labeling and paired counts

Holdout cutoff `2026-12-07T09:06:00Z`. A known started_at strictly after the UTC cutoff is eligible for the hash split. Eligible calls with int(sha256(control_plane_id.encode()).hexdigest(), 16) % 2 == 1 enter holdout. All other calls enter tuning.

Private context uses transcript onset or record time and held-event time within ±5 s of the offset-adjusted decision timestamp. The fallback is the median of included calls’ measured offsets. With no offset anywhere, time and context are unavailable. Unclear and unlabeled rows remain separate. A late veto is informational regardless of label. Guidance and recovery have no defined paired class. No promotion margin is applied.

| Split | Calls (included / exported) | Selected rows | Classes | Label status | Paired classes |
| --- | --- | ---: | --- | --- | --- |
| tuning | 17 / 17 | 0 | — | labeled=0, unclear=0, unlabeled=0 | — |
| holdout | 8 / 8 | 0 | — | labeled=0, unclear=0, unlabeled=0 | — |
