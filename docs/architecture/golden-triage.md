# Brain refactor Step 0: baseline and golden triage

Date: 2026-11-30 (Asia/Kolkata). Investigated HEAD:
`850bc54751c20f40b937c3e2e5fdb79f54f44863` on `voice-improvements`.

This is a diagnosis-only report. No runtime code, existing test, caller script,
or golden recording was changed. The classifications below are the executor's
assessment, not owner approval. Owner decision cells are intentionally empty.

## Baseline

The full check completed without interruption. The additional `--junitxml`
option only wrote a machine-readable report outside the repository.

```bash
env/bin/python -m pytest tests/unit tests/golden -q --junitxml=<temporary-directory>/baseline.xml
```

| Selection | Total | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|---:|
| Full check | 9,755 | 9,689 | 62 | 0 | 4 |
| Unit tests, partition of full check | 8,319 | 8,314 | 1 | 0 | 4 |
| Golden tests, partition of full check | 1,436 | 1,375 | 61 | 0 | 0 |

Pytest's final summary reported **848.36 s (14 min 8.36 s)** and 1,060
warnings; process wall time was **855.58 s**, including startup and shutdown.
The exit status was **1** because of the listed failures. The 61 golden
failure IDs and messages in the full run exactly match the isolated golden
runs; no additional cross-suite golden failures appeared.

The plan's isolated golden fast check therefore remains red at the recorded
baseline. The supplementary five-file unit fast check passed
**217/217**, with 0 failures, 0 errors, and 0 skips, in **12.60 s** of pytest
time / **15.53 s** process wall time (exit 0):

```bash
env/bin/python -m pytest tests/unit/test_brain_workflow_routing.py \
  tests/unit/test_hold_wait_handling.py tests/unit/test_pending_ask.py \
  tests/unit/test_brain_hybrid_intents.py tests/unit/test_core_purity.py \
  -q --junitxml=<temporary-directory>/fast-unit.xml
```

This focused pass does not make the full baseline green.

Environment: Python 3.14.4 from the existing project virtualenv, unchanged
local settings, and no new dependency installation. The three model-backed
unit tests remain intentionally disabled, and one audio test lacks its
optional emulator clips; their IDs and skip reasons are recorded below.


The plan's Step 0 explicitly requires investigating pre-existing failures;
those failures were recorded rather than treated as permission to fix them.
The main working tree was clean before the Step 0 status changed to
`IN PROGRESS`.

## Golden failure groups

| Group | Cases | First differing commit and subject | Expected versus observed | Classification | Reasoning | Owner decision |
|---|---|---|---|---|---|---|
| G1 | 59 workflow replays: Honasa Customer Care 30; OYO Stock Team Validation 2; OYO Property Verification 8; OYO Booking Support 19. Every failing ID is in Appendix A. | `d08d9f2212311b8eb20caaac122092a49ae97e1b` — `17-11-2026` | A supplied identifier fills the public slot and advances to lookup; now it stays private, the workflow remains at the identifier ask, and an extra yes/no readback is required. | **(b) Compatibility regression against the frozen v1 contract; the new feature itself is deliberate.** | All fixtures still resolve to behavior v1. The commit adds inferred identifier confirmation to the shared ask pipeline without a behavior-version gate. New confirmation unit tests prove feature intent, including confirmation when an older entity has `requireConfirmation: false`; they do not migrate the frozen callers or preserve their old turn sequence. | **`stale, migrate scripts`**. Owner, 2026-11-30: keep identifier confirmation for all bots. Recorded by the reviewer from the owner's answer. |
| G2 | 2 cases: one router row and one workflow replay. Both IDs are in Appendix B. | `1b6cbaac0438be85a18384414517ba89f81c3c6d` — `Recognise Roman affirmations and particle-prefixed refusals` | For `pakka`, `signal: null` becomes `signal: "affirm"`. | **(a) Intended vocabulary correction; stale golden expectation, pending owner acceptance.** | The commit explicitly adds `pakka` to Hindi affirmation surfaces and adds unit assertions for its affirmative signal and short-signal routing. The affected workflow replay differs only in the recorded signal. | **`stale, re-record`**. Owner, 2026-11-30: `pakka` stays an affirmation. Recorded by the reviewer from the owner's answer. |

G1 accounts for a single shared change with 59 cascading replay failures, not
59 independently established defects. The later scripted business turns are
now presented to a confirmation question, so their downstream differences
must not be interpreted as separate lookup, return, or booking bugs.
Re-recording those scripts unchanged would freeze the new confirmation/retry
paths and lose coverage of their original business journeys. The owner must
choose whether to preserve v1 semantics or explicitly approve a migration;
this report makes neither change.

### Expected versus observed evidence

The replay assertion uses `tests.golden.harness.diff_turns`. Its exact
representative differences are recorded below.

G1, Honasa case 01, first divergence (turn index 1):

```text
turn 1 ('7001002') trace: expected ["n_ask_order", "n_api_lookup", "n_hub"] got ["n_ask_order"]
  turn 1 ('7001002') reply: expected "Thank you! Give me a moment while I pull up your order. I've found your order. Would you like the order status and delivery details, or help with a return or replacement?" got "मैंने आपका ID seven, zero, zero, one, zero, zero, two सुना है। क्या यह सही है? कृपया हाँ या ना में बताइए।"
  turn 1 ('7001002') slots: expected {"order_ref": "7001002"} got {}
```

G2, the workflow replay:

```text
turn 6 ('pakka') signal: expected null got "affirm"
```

The router corpus row independently reports the same `null` to `affirm` change.

### Classification evidence

- `shared/orchestration/behavior.py` defines undeclared definitions as v1,
  frozen to the 2026-09-17 semantics. The existing golden test
  `test_all_fixture_definitions_are_behavior_v1` passes at investigated HEAD.
- At `d08d9f22`, `outcome_filled` calls `start_confirmation` before exporting
  the captured value; `resolve_ask` handles confirmation before its existing
  resolver pipeline. `identifier_kind` also infers common identifier fields.
- That commit's tests include
  `test_candidate_is_private_and_no_action_runs_until_yes` and
  `test_default_false_does_not_disable_id_confirmation_but_yes_no_choices_are_exempt`.
  This supports the intentional feature / compatibility regression distinction.
- At `1b6cbaac`, `test_roman_accha_family_is_an_affirmation` includes `pakka`,
  and `test_short_roman_affirmations_route_to_chat` covers its route. The
  commit message explicitly identifies the previously signal-less words.

## Historical reproduction and bisect

A new detached worktree was created specifically for this investigation.
It used the same existing virtualenv as the main workspace and a private
copy of the local `.env`; no setting values are included here. External
databases, services, packages, remotes, and production state were not changed. Historical
commits used today's installed dependencies rather than reinstalling packages.

Before bisecting, `pytest tests/golden -q` was run in both locations at
`850bc547`. Both collected **1,436** tests, with **1,375 passed, 61 failed,
0 errors, 0 skipped**. All failing IDs and failure messages were identical.
The pytest durations were 16.44 s (main) and 16.49 s (worktree); process wall
times were 19.47 s and 19.53 s. At the recording commit `eca32368`, the
worktree golden suite had **1,436 passed, 0 failed, 0 errors, 0 skipped**
in 11.37 s of pytest time.

Each group was bisected separately with `git bisect run`, from good
`eca32368898a3733ea6313e0ecc2a4386bc17d25` to bad
`850bc54751c20f40b937c3e2e5fdb79f54f44863`. A temporary driver invoked
pytest on **every failing node ID in that group**, wrote JUnit output, and
returned 0 for all passing, 1 for assertion failures, or 125 for collection,
environment, skipped, or missing-test errors. No commit needed to be skipped.
The command shape was:

```bash
git bisect start 850bc547 eca32368
git bisect run /var/www/html/python/EchoSphere/env/bin/python <temporary-driver.py> <group>
git bisect log
git bisect reset
```

The selected node IDs are fully listed in Appendices A and B. The driver ran
`python -m pytest -q <group-node-ids> --junitxml=<temporary-report.xml>`;
it never invoked a recorder. The complete tested-commit results follow.

### G1 bisect results

| Commit tested | Passed | Failed | Errors / skipped |
|---|---|---|---|
| `916ab232` | 59 | 0 | 0 / 0 |
| `94ceaa7f` | 59 | 0 | 0 / 0 |
| `d08d9f22` | 0 | 59 | 0 / 0 |
| `5e1eaacb` | 59 | 0 | 0 / 0 |
| `74d9b791` | 59 | 0 | 0 / 0 |
| `66e9dbe1` | 59 | 0 | 0 / 0 |
| `ea6ca1da` | 59 | 0 | 0 / 0 |

### G2 bisect results

| Commit tested | Passed | Failed | Errors / skipped |
|---|---|---|---|
| `916ab232` | 0 | 2 | 0 / 0 |
| `5c396226` | 2 | 0 | 0 / 0 |
| `9d86507f` | 0 | 2 | 0 / 0 |
| `958180ba` | 0 | 2 | 0 / 0 |
| `386fcb35` | 0 | 2 | 0 / 0 |
| `1b6cbaac` | 0 | 2 | 0 / 0 |
| `63c87aa1` | 2 | 0 | 0 / 0 |


The adjacent-parent checks are particularly important: G1 passed **59/59**
at `ea6ca1da` and failed **59/59** at its child `d08d9f22`; G2 passed **2/2**
at `63c87aa1` and failed **2/2** at its child `1b6cbaac`. Thus every case in
each group reproduces the same boundary. A bisect's "bad" means a mismatch
with the recording, not an automatic verdict about desired product behavior.

Both bisect sessions were reset. The investigation worktree (including its
private settings copy) was removed after collecting the results. Pre-existing
worktrees were not changed.

## Unit failure accounting

Exactly one unit test failed, both in the full suite and in an isolated
reproduction. It is accounted for as U1, separately from the golden groups.

| Item | Evidence |
|---|---|
| ID | `tests/unit/test_brain_language.py::TestSessionAnnouncement::test_session_config_precedes_greeting` |
| Intended assertion | A `session_config` notification with `sampleRate=16000` precedes a spoken greeting. |
| Observed | `TypeError: ..._say() got an unexpected keyword argument 'authored'`; execution stops before the test's assertions. |
| Immediate cause | The test installs `async def _say(text)` at lines 226–229. `_open_session` calls `_say_opening_greeting` at `voice_runtime/brain.py:11780`, which calls `_say(text, authored=authored)` at line 7365. The replacement callable does not implement that keyword argument. |
| Assessment | Existing test-double/interface mismatch. This failure does not establish that real greeting delivery is broken. No test or runtime fix was made in Step 0. |
| Isolated reproduction | `env/bin/python -m pytest tests/unit/test_brain_language.py::TestSessionAnnouncement::test_session_config_precedes_greeting -q --junitxml=<temporary-directory>/unit-repro.xml` → **0 passed, 1 failed, 0 errors, 0 skipped**, 1.47 s pytest time / 3.95 s process wall time. |

The plan's Step 1 only describes golden updates and shared-orchestration
regression fixes. It does not explicitly assign this existing unit failure;
the reviewer/owner must determine its disposition before requiring a zero-exit
full-suite CI run. This report does not expand Step 0 into a repair.

The four skips in the full check were:

- `tests/unit/test_mdnd_slots.py::test_real_model_semantic_regressions` — requires `RUN_LLM_TESTS=1`.
- `tests/unit/test_zepto_mdnd_wording_llm.py::test_final_confirmation_wording_when_the_readout_was_heard` — requires `RUN_LLM_TESTS=1`.
- `tests/unit/test_zepto_mdnd_wording_llm.py::test_final_confirmation_keeps_the_recap_only_when_the_readout_was_not_heard` — requires `RUN_LLM_TESTS=1`.
- `tests/unit/test_speaker_consistency.py::TestOnnxBackend::test_embeds_known_voices_and_separates_them` — emulator clips are not present.

Failure reconciliation: **59 G1 + 2 G2 + 1 U1 = 62 failures**. Every golden
failure appears exactly once in the appendices, and U1 is the only failing
unit ID. There were no collection, setup, or teardown errors.


## Appendix A: G1 failing test IDs

- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::01 order status with ETA (7001002)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::02 broad where-is-my-order (7001003)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::03 order amount + discount (7001001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::04 refund status in process (7001006)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::05 no refund on order (7001007)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::06 tracking link over WhatsApp (7001002)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::07 tracking not live yet (7001004)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::08 ETA unavailable \u2014 honest answer (7001004)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::09 lookup by registered phone (9876501003)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::10 phone with multiple orders (9876509999)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::11 change-of-mind return raised (7001001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::12 return window closed (7001005)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::13 non-returnable category (7001008)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::14 eligibility question answered (7001007)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::15 damaged -> replacement (7001011)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::16 damaged -> refund (7001001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::17 wrong item -> correct product (7001011)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::18 missing item -> send item (7001012)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::19 defective/expired -> replacement (7001007)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::20 quality window closed -> agent (7001005)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::21 vague reason defaults to return (7001001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::22 return declined at confirm (7001001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::23 wrong then correct order id (retry lookup)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::24 unknown order id twice -> escalation (handoff)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::25 request changes mid-call (status -> return)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::26 off-script question mid-flow, then continues]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::27 repeated question re-answered]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::34 spoken digit dictation]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::35 id and question in one utterance]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_71194477c0eb::36 hindi entry stays in flow]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_78b6aa83d94a::29 stock team confirms (601011)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_78b6aa83d94a::30 stock team cannot confirm (601004)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::21 PM confirms (601012)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::22 PM overbooked but availability -> penalty -> accepts (601005)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::23 PM genuinely overbooked (601004)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::24 PM maintenance, no alternate room (601007)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::25 PM maintenance with alternate room (601006)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::26 PM price low, meets ARR -> accepts (601008)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::27 PM price low, below ARR -> compensation -> accepts (601009)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_99177674902a::28 PM price refused even with compensation (601010)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::01 system confirmation only (601001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::02 cancelled + dispute -> transfer (601002)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::03 cancelled by customer (601013)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::04 PM confirms booking (601001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::05 PM no answer -> stock confirms (601003)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::06 overbooked -> shift accepted (601004)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::07 overbooked-but-available -> penalty accepted (601005)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::08 maintenance + alternate room (601006)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::09 maintenance no room -> shift declined (601007)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::10 price meets ARR -> honored (601008)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::11 price below ARR -> compensation added (601009)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::12 price refused -> shift (601010)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::13 PM + stock unavailable -> shift (601011)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::14 voucher to email on file (601001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::15 voucher, no email on file (601012)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::16 booking details answered immediately (601001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::32 direct hotel-name answer after verification (601001)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::17 verification failure (601001, wrong name)]`
- `tests/golden/test_golden_replays.py::test_golden_replay[bot_e8cf0b05bb79::18 unknown booking id]`

## Appendix B: G2 failing test IDs

- `tests/golden/test_golden_replays.py::test_golden_replay[bot_059e49443c76::13 SMS not received -> address spoken]`
- `tests/golden/test_golden_router_signals.py::test_router_classification_is_frozen[pakka]`
