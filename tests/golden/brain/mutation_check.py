"""Mutation check for the turn-understanding goldens (reviewer's tool, not a test).

Branch coverage says a line ran; it does not say a change to that line would be
noticed. This tool makes one small behaviour change at a time to the
understanding section of ``ConversationBrain._handle_turn`` and runs
``tests/golden/brain``. A change the goldens do not notice is a hole in the
safety net that the extraction steps rely on.

It never touches the main working tree. Give it a separate linked worktree::

    git worktree add --detach /tmp/brain-mut HEAD
    env/bin/python tests/golden/brain/mutation_check.py /tmp/brain-mut
    git worktree remove --force /tmp/brain-mut

Exit status 0 when every mutation is caught, 1 otherwise. ``--only M04,M09``
runs a subset. Each entry is (id and description, exact text to replace, new
text); the exact text must occur once inside the section.
"""
from __future__ import annotations

import os
import pathlib
import secrets
import subprocess
import sys

TARGET = "voice_runtime/brain.py"
SECTION_START = "decision = self._router.decide("
SECTION_END = "decision = self._router.apply_entry_fallback("
STARTUP_NAMES = ("MYSQL_USER", "MYSQL_PASSWORD", "POSTGRES_USER", "POSTGRES_PASSWORD",
                 "JWT_SECRET", "SUPERADMIN_PASSWORD")

MUTATIONS = [
    ("M01 own-fact question no longer leaves the knowledge route",
     "and asks_about_context_fact(text, self._runtime_context.prompt_values())", "and False"),
    ("M02 date/time question no longer leaves the knowledge route",
     "and asks_current_datetime(text)", "and False"),
    ("M03 guardrail block also swallows call control and handoff",
     "if guard_input.blocked and decision.kind not in (\n"
     "            RouteKind.CALL_CONTROL, RouteKind.HANDOFF,\n        ):",
     "if guard_input.blocked:"),
    ("M04 knowledge prefetch is not started", "self._start_kb_prefetch(text)", "pass"),
    ("M05 extraction-ahead is not started", "self._start_extraction_ahead(text, decision)", "pass"),
    ("M06 identifier capture does not discard the decision prefetch",
     'self._discard_decision_prefetch("identifier_capture")', "pass"),
    ("M07 deterministic fast path is skipped",
     "fast_path = self._deterministic_fast_path(text, decision)", "fast_path = None"),
    ("M08 deterministic answer is skipped",
     "answer := (self._deterministic_answer(text, decision)\n"
     "                           if self._pending_context_clarification is None else None)",
     "answer := None"),
    ("M09 speculative reply is not started", "self._start_speculative_reply(text, decision)", "pass"),
    ("M10 fallback classifier also runs when the engine is enabled but failed",
     "elif fast_path is None and not self._goal_engine.enabled and not (",
     "elif fast_path is None and not ("),
    ("M11 hmm-affirm is dropped from the fallback signal chain",
     "\n                or self._hmm_affirm(text)", ""),
    ("M12 a model 'hold' is never corroborated",
     'if signal == "hold" and classify_user_signal(text) != "hold":', "if False:"),
    ("M13 hold label threshold is ignored",
     "confidence is None or confidence >= _HOLD_LABEL_MIN_CONFIDENCE",
     "confidence is None or confidence >= 0.0"),
    ("M14 hold is trusted without the tenant opt-in",
     "elif would_trust and self._hold_trust_decision:", "elif would_trust:"),
    ("M15 wording-only wait recovery is off",
     "explicit = explicit_wait_request(text)", "explicit = None"),
    ("M16 clarification-return confidence floor .85 becomes .5",
     "and orchestrated.confidence >= .85 and not orchestrated.context_question",
     "and orchestrated.confidence >= .5 and not orchestrated.context_question"),
    ("M17 an ambiguous workflow answer advances the workflow",
     "and (orchestrated.needs_clarification or orchestrated.decision in (",
     "and (False and orchestrated.decision in ("),
    ("M18 the signal is not attached to the route decision",
     "decision = replace(decision, signal=signal)", "pass"),
    ("M19 the pending-ask kind is not passed to the router",
     "pending_kind=self._pending_ask().kind,", "pending_kind=None,"),
    ("M20 the decision carries the wrong response language",
     "orchestrated.response_language = self._conversation_language",
     'orchestrated.response_language = "xx-XX"'),
    ("M21 a guardrail-blocked utterance is persisted unredacted",
     "safe_text = self._guardrails.redact_for_persistence(text, record=False)", "safe_text = text"),
    ("M22 a guardrail-blocked turn is not added to the LLM history",
     'self._history.append({"role": "user", "content": safe_text})', "pass"),
    ("M23 compliance criticality is not set on a blocked turn",
     'self._naturalness.set_turn_criticality(True, "compliance_route")', "pass"),
    ("M24 open-turn markers are not cleared on a blocked turn",
     "self._open_turn_text = self._open_turn_record = None", "pass"),
    ("M25 the guardrail engine's turn is not begun", "self._guardrails.begin_turn()", "pass"),
    ("M26 a rejected hold keeps its classification signal",
     "signal = None\n                if classification is not None:\n"
     "                    classification.signal = None\n        elif (",
     "signal = None\n        elif ("),
    ("M27 entry fallback always allows an affirmation to enter a workflow",
     "decision, active_workflow=self._active_workflow,\n"
     "            allow_affirm_entry=not self._workflow_ever_routed,",
     "decision, active_workflow=self._active_workflow,\n            allow_affirm_entry=True,"),
    ("M28 the identity_rule event is not recorded",
     '"identity_rule", outcome=fast_path,', '"identity_rule_x", outcome=fast_path,'),
    ("M29 the blocked-turn event reports the wrong stage",
     'stage="input",', 'stage="output",'),
    ("M30 the deterministic-answer resolver is lost from its event",
     "resolver=answer.resolver, ask_kind=answer.kind,",
     "resolver=None, ask_kind=answer.kind,"),
    ("M31 the deterministic-answer event loses its signal",
     "signal=answer.signal,", "signal=None,"),
    ("M32 deterministic-answer events expose numbers, dates and times",
     'answer.value if answer.kind in ("yes_no", "choice", ASK_KIND_HUB)',
     "answer.value if True"),
    ("M33 the identity event loses its verification mode",
     "mode=self._identity.mode,", "mode=None,"),
    ("M34 the identity event reverses whether an explicit question was asked",
     "explicit_asked=self._identity.explicit_asked,",
     "explicit_asked=not self._identity.explicit_asked,"),
    ("M35 confirmed and explicit-reask identity branches are reversed",
     'if fast_path == "identity_confirmed":',
     'if fast_path != "identity_confirmed":'),
    ("M36 the identity reask carries a refusal signal",
     'reason="identity_explicit_reask", signal="affirm",',
     'reason="identity_explicit_reask", signal="refusal",'),
    ("M37 the clarification snapshot receives different caller words",
     "self._snapshot_context_clarification(text)",
     'self._snapshot_context_clarification("changed caller answer")'),
    ("M38 returning to business keeps the pending context clarification",
     "self._pending_context_clarification = None", "pass"),
    ("M39 a clarification followup loses its local question signal",
     '            signal = "question"\n            if orchestrated is not None',
     '            signal = None\n            if orchestrated is not None'),
    ("M40 the clarification decision is no longer a context question",
     "context_question=True,", "context_question=False,"),
    ("M41 rejected-hold diagnostics never report a trustable decision",
     "counter=counter, would_trust=would_trust,",
     "counter=counter, would_trust=False,"),
    ("M42 unsupported model holds ignore the trust confidence floor",
     "and confidence is not None and confidence >= _HOLD_TRUST_MIN_CONFIDENCE",
     "and confidence is not None and confidence >= 0.0"),
    ("M43 ordinary deterministic fast paths report the identifier rule",
     '                        "deterministic_fast_path", rule=fast_path,',
     '                        "deterministic_fast_path", rule="identifier_capture",'),
    ("M44 identifier fast paths report the wrong rule",
     '\n                    "deterministic_fast_path", rule=fast_path,',
     '\n                    "deterministic_fast_path", rule="deterministic_answer",'),
]


def split_section(source: str) -> tuple[str, str, str]:
    lines = source.split("\n")
    ends = [i for i, line in enumerate(lines) if SECTION_END in line]
    assert len(ends) == 1, f"expected one {SECTION_END!r}, found {len(ends)}"
    starts = [i for i, line in enumerate(lines[:ends[0]]) if SECTION_START in line]
    assert starts, f"no {SECTION_START!r} before the section end"
    start, end = starts[-1], ends[0] + 4
    return "\n".join(lines[:start]), "\n".join(lines[start:end]), "\n".join(lines[end:])


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    only = None
    if "--only" in argv:
        only = set(argv[argv.index("--only") + 1].split(","))
        args = [a for a in args if a != argv[argv.index("--only") + 1]]
    if len(args) != 1:
        print(__doc__)
        return 2
    worktree = pathlib.Path(args[0]).resolve()
    if not (worktree / ".git").is_file():
        print(f"refusing: {worktree} is not a linked worktree (its .git is not a file).")
        return 2
    target = worktree / TARGET
    original = target.read_text(encoding="utf-8")
    head, section, tail = split_section(original)
    env = dict(os.environ)
    for name in STARTUP_NAMES:
        env.setdefault(name, secrets.token_hex(16))

    def run_goldens() -> tuple[int, str]:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/golden/brain", "-q", "--no-header",
             "-p", "no:cacheprovider", "-x"],
            cwd=worktree, env=env, capture_output=True, text=True,
        )
        return result.returncode, (result.stdout.strip().split("\n") or [""])[-1]

    code, summary = run_goldens()
    print(f"baseline: {summary}")
    if code != 0:
        print("the goldens do not pass unmutated; fix that first.")
        return 2
    caught = missed = skipped = 0
    try:
        for name, old, new in MUTATIONS:
            if only and name.split()[0] not in only:
                continue
            count = section.count(old)
            if count != 1:
                skipped += 1
                print(f"SKIPPED  {name}: text found {count} times in the section")
                continue
            mutated = head + "\n" + section.replace(old, new) + "\n" + tail
            try:
                compile(mutated, str(target), "exec")
            except SyntaxError as error:
                skipped += 1
                print(f"SKIPPED  {name}: mutation does not compile ({error.msg})")
                continue
            target.write_text(mutated, encoding="utf-8")
            code, summary = run_goldens()
            target.write_text(original, encoding="utf-8")
            if code != 0:
                caught += 1
                print(f"caught   {name}")
            else:
                missed += 1
                print(f"MISSED   {name}")
    finally:
        target.write_text(original, encoding="utf-8")
    print(f"\ncaught {caught}, missed {missed}, skipped {skipped}")
    return 0 if missed == 0 and skipped == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
