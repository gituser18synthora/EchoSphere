# Independent review of Claude session 5c1b75f6

## Final commit review, 24 December 2026, 07:02 IST

**Hold for corrections.** Reviewed de290ef3 (runtime and tests) and 30860d66 (proposed configuration) against 7a63e12a. Re-ran all 15 independent synthetic cases on 30860d66. The same 13 failures remain. These are test scenarios, not 13 distinct defects or production incidents. The full-frame repeated request and Jaipur correction cases passed.

Claude's saved full3.log shows 15,443 passes, one failure, four skips and 129 expected failures outside the native VAD file. All three modified full runs failed the browser timing case with acknowledgement off. The final run measured 171.053 ms against a limit below 130 ms. My isolated rerun passed. The clean full run failed a different test and had more skips. Timing regression remains unresolved. The separate native VAD comparison shows identical lists of 46 failures on both revisions.

## Follow-up prompt for Claude

Review the findings below against the final commits. Work locally only. Reproduce each failure with the supplied command, preserve the original review cases, and add focused regression tests under tests/unit. Prioritize caller opt-out and live-caller protection. Verify the proposed city workflow with realistic edges and a mocked dialer. Resolve the monitor and language cases. Investigate the full-suite timing failure without relaxing assertions. Report each verified fix, remaining limitation and external dependency separately. Do not change any production code, configuration, service or database.

## Reproduce from the repository root

```bash
PYTHONPATH="$PWD" env/bin/python -B -m pytest -p no:cacheprovider -c pytest.ini -q --tb=short output/call_audits/claude_review_5c1b75f6/review_cases.py
```

The cases use the project's mocked brain and switch fixtures, plus a synthetic city workflow with the guard read from the proposal. Keep these tests separate from Claude's changes. Review outcomes after each relevant change.

## Findings requiring fixes

1. **P0 — Opt-out lost.** In voice_runtime/brain.py, automated_line.on_segment runs before the caller-level gate and detect_do_not_call. In test_optout, the opt-out detector recognizes “Do not call me again, I'll pass on your message.” The full path closes as call_screening with _dnc false. Respect confirmed caller opt-outs, protect existing DNC state, and preserve the background-speaker gate.
2. **P1 — Live callers disconnected.** shared/orchestration/lang/notices.py matches fragments anywhere. All three test_live_caller cases push EndWorkerFrame, including a caller asking who is calling. Require stronger evidence before ending the call. Test real screening prompts alongside live questions and family-member responses. The feature defaults on for all tenants.
3. **P1 — Transfer outcomes missing or stale.** voice_runtime/freeswitch.py leaves no summary if ESL cannot connect. It leaves pending after disconnect or a monitor deadline shorter than the ring window. Persist an explicit unconfirmed result with reason on terminal monitor exits without bridge evidence. Preserve successful bridges. Differentiate CALL_REJECTED from USER_BUSY and avoid assigning the disconnecting party without evidence.
4. **P1 — Language refusals counted as requests.** voice_runtime/language_follow.py selects Kannada for “I don't speak Kannada”, “No Kannada” and “Kannada nahi”. Together they trigger a language_unsupported close. Handle negation on both sides. Review the new test expecting Hindi for a caller saying they do not know Hindi.
5. **P1 — City guard cannot verify location.** In a synthetic unmatched branch using the proposed elseAnswerGuard, “I am busy”, “Call me tomorrow” and “I cannot hear you” become town values and cause handoff. “I am from New Delhi” fails the word limit. Check the real workflow with its actual intent edges, explicit corrections, and consent before treating this as resolved. Results are limited to the unmatched branch.
6. **P2 — Repetition detection.** Direct on_segment calls classify a third identical long appointment request as a recording even with other words in between. The separate whole-frame replay passed. Verify with realistic timing before changing this path.

## Outstanding verification

- Greeting, city, keyterm and ring-time settings remain proposals. Permission to talk alone does not establish identity before disclosing a treatment category.
- The switch must implement the ring timeout and fallback. A serialized field cannot establish that the switch enforces it. Verify that the reporting surface reads the actual transfer outcome.
- Review remaining STT missing-final and short-answer cases separately. The decline in failed calls is unmeasured.
- The ratchet baseline increased brain.py by 23 allowed lines and voice_identity.py by eight Indic literals. Justify these increases or bring them back down. The baseline policy permits explicit intentional changes.
- Review the final test summaries and commit diff. Avoid the proposed hard reset in a shared workspace. Prefer reverting only the relevant changes.
