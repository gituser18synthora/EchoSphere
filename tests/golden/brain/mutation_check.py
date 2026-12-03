"""Mutation check for the turn-understanding goldens (reviewer's tool, not a test).

Branch coverage says a line ran; it does not say a change to that line would be
noticed. This tool makes one small behaviour change at a time to the
understanding module, its brain port and the input/result glue, and runs
``tests/golden/brain``. A change the goldens do not notice is a hole in the
safety net that the extraction steps rely on.

It never touches the main working tree. Give it a separate linked worktree::

    git worktree add --detach /tmp/brain-mut HEAD
    env/bin/python tests/golden/brain/mutation_check.py /tmp/brain-mut
    git worktree remove --force /tmp/brain-mut

Exit status 0 when every mutation is caught, 1 otherwise. ``--only M04,M09``
runs a subset. Each entry is (id and description, exact text to replace, new
text); the exact text must occur once inside the section.
An entry with a callable replacement receives the selected section and returns
its changed text. Exactly one selected section must change; unchanged output
counts as SKIPPED.

``--target FILE`` changes the file (a path relative to the worktree).
``--lines FIRST:LAST`` selects an inclusive line range, or use
``--start-marker TEXT --end-marker TEXT --end-offset N``. The default offset
of one includes the end marker. The default selection is the whole
``turn_understanding.py`` module plus the brain adapter and input/result glue.
Providing a custom target, range or markers selects only that target. Repeat
``--also-target FILE:FIRST:LAST`` to include other ranges or files in the same
run. Ranges in one file must not overlap. Each handwritten mutation must match
exactly once across all selected ranges; one file is changed at a time.

Use `--methods CLASS:METHOD,METHOD` instead of a range to select direct class
methods by name. `--tests PATH` runs that golden suite (default: tests/golden/brain).
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import runpy
from dataclasses import dataclass
import os
import pathlib
import secrets
import subprocess
import sys
import time

TARGET = "voice_runtime/turn_understanding.py"
SECTION_START = '"""Understand one caller turn through live conversation-state ports.'
SECTION_END = "return decision, classification, orchestrated, signal, context_clarification_reply"
SECTION_END_OFFSET = 1
EXTRA_SECTIONS = (
    ("voice_runtime/brain.py", "class _BrainUnderstandingPorts:",
     "class ConversationBrain(FrameProcessor):", 0),
    ("voice_runtime/brain.py", "understanding_input = UnderstandingInput(",
     "context_clarification_reply = understanding_result.context_clarification_reply", 1),
)
STARTUP_NAMES = ("MYSQL_USER", "MYSQL_PASSWORD", "POSTGRES_USER", "POSTGRES_PASSWORD",
                 "JWT_SECRET", "SUPERADMIN_PASSWORD")


def copied_at_start(attribute: str):
    """One live port property keeps its run-entry value across every helper.

    Writes still reach the real port and refresh the copied value, matching the
    original pre-extraction mutation's handling of writes within the section.
    """
    def mutate(section: str) -> str:
        anchor = "        text = turn.text\n        collaborators = ports.collaborators"
        if section.count(anchor) != 1:
            return section
        name = attribute.removeprefix("_")
        prefix = (
            "        _original_ports = ports\n"
            f"        _copied = ports.{name}\n"
            "        class _CopiedPorts:\n"
            "            def __getattr__(self, name):\n"
            f"                if name == {name!r}:\n"
            "                    return _copied\n"
            "                return getattr(_original_ports, name)\n"
            "            def __setattr__(self, name, value):\n"
            "                nonlocal _copied\n"
            "                setattr(_original_ports, name, value)\n"
            f"                if name == {name!r}:\n"
            "                    _copied = value\n"
            "        ports = _CopiedPorts()\n"
        )
        return section.replace(anchor, prefix + anchor)
    return mutate


def several(*pairs: tuple[str, str]):
    """Apply every (exact text, new text) pair; each text must occur once."""
    def mutate(section: str) -> str:
        changed = section
        for old, new in pairs:
            if changed.count(old) != 1:
                return section
            changed = changed.replace(old, new)
        return changed
    return mutate


MUTATIONS = [
    ("M01 own-fact question no longer leaves the knowledge route",
     "and asks_about_context_fact(text, collaborators.runtime_context.prompt_values())", "and False"),
    ("M02 date/time question no longer leaves the knowledge route",
     "and asks_current_datetime(text)", "and False"),
    ("M03 guardrail block also swallows call control and handoff",
     "if guard_input.blocked and decision.kind not in (\n"
     "            RouteKind.CALL_CONTROL, RouteKind.HANDOFF,\n        ):",
     "if guard_input.blocked:"),
    ("M04 knowledge prefetch is not started", "ports.start_kb_prefetch(text)", "pass"),
    ("M05 extraction-ahead is not started", "ports.start_extraction_ahead(text, decision)", "pass"),
    ("M06 identifier capture does not discard the decision prefetch",
     'ports.discard_decision_prefetch("identifier_capture")', "pass"),
    ("M07 deterministic fast path is skipped",
     "fast_path = ports.deterministic_fast_path(text, decision)", "fast_path = None"),
    ("M08 deterministic answer is skipped",
     "answer := (ports.deterministic_answer(text, decision)\n"
     "                           if ports.pending_context_clarification is None else None)",
     "answer := None"),
    ("M09 speculative reply is not started", "ports.start_speculative_reply(text, decision)", "pass"),
    ("M10 fallback classifier also runs when the engine is enabled but failed",
     "elif fast_path is None and not collaborators.goal_engine.enabled and not (",
     "elif fast_path is None and not ("),
    ("M11 hmm-affirm is dropped from the fallback signal chain",
     "\n                or ports.hmm_affirm(text)", ""),
    ("M12 a model 'hold' is never corroborated",
     'if signal == "hold" and classify_user_signal(text) != "hold":', "if False:"),
    ("M13 hold label threshold is ignored",
     "confidence is None or confidence >= _HOLD_LABEL_MIN_CONFIDENCE",
     "confidence is None or confidence >= 0.0"),
    ("M14 hold is trusted without the tenant opt-in",
     "elif would_trust and turn.hold_trust_decision:", "elif would_trust:"),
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
     "pending_kind=ports.pending_ask().kind,", "pending_kind=None,"),
    ("M20 the decision carries the wrong response language",
     "orchestrated.response_language = ports.conversation_language",
     'orchestrated.response_language = "xx-XX"'),
    ("M21 a guardrail-blocked utterance is persisted unredacted",
     "safe_text = collaborators.guardrails.redact_for_persistence(text, record=False)", "safe_text = text"),
    ("M22 a guardrail-blocked turn is not added to the LLM history",
     'ports.history.append({"role": "user", "content": safe_text})', "pass"),
    ("M23 compliance criticality is not set on a blocked turn",
     'collaborators.naturalness.set_turn_criticality(True, "compliance_route")', "pass"),
    ("M24 open-turn markers are not cleared on a blocked turn",
     "ports.open_turn_text = ports.open_turn_record = None", "pass"),
    ("M25 the guardrail engine's turn is not begun", "collaborators.guardrails.begin_turn()", "pass"),
    ("M26 a rejected hold keeps its classification signal",
     "signal = None\n                if classification is not None:\n"
     "                    classification.signal = None\n"
     '                trace.add("hold_reconciliation", True, "hold_wording", "hold_label_rejected")\n        elif (',
     'signal = None\n                trace.add("hold_reconciliation", True, "hold_wording", "hold_label_rejected")\n        elif ('),
    ("M27 entry fallback always allows an affirmation to enter a workflow",
     "decision, active_workflow=ports.active_workflow,\n"
     "            allow_affirm_entry=not ports.workflow_ever_routed,",
     "decision, active_workflow=ports.active_workflow,\n            allow_affirm_entry=True,"),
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
     "mode=collaborators.identity.mode,", "mode=None,"),
    ("M34 the identity event reverses whether an explicit question was asked",
     "explicit_asked=collaborators.identity.explicit_asked,",
     "explicit_asked=not collaborators.identity.explicit_asked,"),
    ("M35 confirmed and explicit-reask identity branches are reversed",
     'if fast_path == "identity_confirmed":',
     'if fast_path != "identity_confirmed":'),
    ("M36 the identity reask carries a refusal signal",
     'reason="identity_explicit_reask", signal="affirm",',
     'reason="identity_explicit_reask", signal="refusal",'),
    ("M37 the clarification snapshot receives different caller words",
     "ports.snapshot_context_clarification(text)",
     'ports.snapshot_context_clarification("changed caller answer")'),
    ("M38 returning to business keeps the pending context clarification",
     "ports.pending_context_clarification = None", "pass"),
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
    # entries, after M44; a function that changes nothing counts as SKIPPED
    ("M45 a workflow change during a wait is not seen: the active workflow is copied at the start",
     None, copied_at_start("_active_workflow")),
    ("M46 a language switch during a wait is not seen: the conversation language is copied at the start",
     None, copied_at_start("_conversation_language")),
    ("M47 the language detected for the turn is copied at the start",
     None, copied_at_start("_last_turn_detected_language")),
    ("M48 a clarification that ends during a wait is still followed up: it is copied at the start",
     None, copied_at_start("_pending_context_clarification")),
    ("M49 a workflow routed during a wait still allows an affirmation to enter: the flag is copied",
     None, copied_at_start("_workflow_ever_routed")),
    ("M50 the open-turn markers of a blocked turn are cleared only after the safe reply was spoken",
     None, several(
         ("ports.open_turn_text = ports.open_turn_record = None", "pass"),
         ("guardrail_exempt=True,\n            )\n            return True",
          "guardrail_exempt=True,\n            )\n"
          "            ports.open_turn_text = ports.open_turn_record = None\n            return True"),
     )),
]


def section_span(
    source: str, *, lines: tuple[int, int] | None = None,
    start_marker: str = SECTION_START, end_marker: str = SECTION_END,
    end_offset: int = SECTION_END_OFFSET,
) -> tuple[int, int]:
    """First and last selected line, 1-based and inclusive."""
    source_lines = source.split("\n")
    if lines is not None:
        first, last = lines
        if not 1 <= first <= last <= len(source_lines):
            raise ValueError(f"invalid line range {first}:{last} for {len(source_lines)} lines")
        return first, last
    if end_offset < 0:
        raise ValueError("--end-offset must be nonnegative")
    ends = [i for i, line in enumerate(source_lines) if end_marker in line]
    assert len(ends) == 1, f"expected one {end_marker!r}, found {len(ends)}"
    starts = [i for i, line in enumerate(source_lines[:ends[0]]) if start_marker in line]
    assert starts, f"no {start_marker!r} before the section end"
    first, last = starts[-1] + 1, ends[0] + end_offset
    if not first <= last <= len(source_lines):
        raise ValueError("end marker and offset extend beyond the source")
    return first, last


def split_section(source: str, lines: tuple[int, int] | None = None) -> tuple[str, str, str]:
    first, last = section_span(source, lines=lines)
    lines = source.split("\n")
    return "\n".join(lines[:first - 1]), "\n".join(lines[first - 1:last]), "\n".join(lines[last:])


def line_range(value: str) -> tuple[int, int]:
    try:
        first, last = (int(part) for part in value.split(":"))
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected FIRST:LAST") from error
    if not 1 <= first <= last:
        raise argparse.ArgumentTypeError("line numbers must satisfy 1 <= FIRST <= LAST")
    return first, last


def target_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("worktree", type=pathlib.Path)
    parser.add_argument("--target", default=TARGET, help="Target path relative to the worktree")
    parser.add_argument("--tests", default="tests/golden/brain", help="Golden test directory")
    parser.add_argument("--methods", metavar="CLASS:METHOD,METHOD",
                        help="Select the named direct methods of one class in --target")
    parser.add_argument("--lines", type=line_range, help="Inclusive FIRST:LAST line range")
    parser.add_argument("--start-marker", help="Start of the selected section")
    parser.add_argument("--end-marker", help="End of the selected section")
    parser.add_argument("--end-offset", type=int, default=SECTION_END_OFFSET,
                        help="Lines included from the end marker (default: 1; 0 excludes it)")
    parser.add_argument("--also-target", action="append", default=[], metavar="FILE:FIRST:LAST",
                        help="Include another non-overlapping range; may be repeated")


@dataclass(frozen=True)
class MutationTarget:
    name: str
    path: pathlib.Path
    source: str
    ranges: tuple[tuple[int, int], ...]


def selected_targets(args, worktree: pathlib.Path) -> list[MutationTarget]:
    if args.lines and (args.start_marker is not None or args.end_marker is not None
                       or args.end_offset != SECTION_END_OFFSET):
        raise ValueError("--lines cannot be combined with marker options")
    selected: dict[pathlib.Path, dict] = {}

    def select(name, span=None, markers=None):
        path = (worktree / name).resolve()
        try:
            relative = path.relative_to(worktree)
        except ValueError as error:
            raise ValueError(f"target must be inside the worktree: {name}") from error
        entry = selected.setdefault(path, {"name": str(relative), "source": None, "ranges": []})
        if entry["source"] is None:
            entry["source"] = path.read_text(encoding="utf-8")
        first, last = section_span(
            entry["source"], lines=span,
            start_marker=markers[0] if markers else args.start_marker or SECTION_START,
            end_marker=markers[1] if markers else args.end_marker or SECTION_END,
            end_offset=markers[2] if markers else args.end_offset,
        )
        if any(first <= other_last and other_first <= last
               for other_first, other_last in entry["ranges"]):
            raise ValueError(f"overlapping target ranges for {relative}: {first}:{last}")
        entry["ranges"].append((first, last))

    if args.methods:
        if args.lines or args.start_marker or args.end_marker or args.end_offset != SECTION_END_OFFSET:
            raise ValueError("--methods cannot be combined with a line range or markers")
        class_name, separator, methods = args.methods.partition(":")
        names = set(methods.split(","))
        if not separator or not all(name.isidentifier() for name in names):
            raise ValueError("--methods expects CLASS:METHOD,METHOD")
        path = (worktree / args.target).resolve()
        path.relative_to(worktree)
        module = ast.parse(path.read_bytes())
        classes = [n for n in module.body if isinstance(n, ast.ClassDef) and n.name == class_name]
        if len(classes) != 1:
            raise ValueError(f"expected one top-level class {class_name!r}")
        for node in classes[0].body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
                select(args.target, (node.lineno, node.end_lineno))
                names.remove(node.name)
        if names:
            raise ValueError(f"unknown methods in {class_name}: {sorted(names)}")
    else:
        select(args.target, args.lines)
    if (not args.methods and args.target == TARGET and args.lines is None and args.start_marker is None
            and args.end_marker is None and args.end_offset == SECTION_END_OFFSET
            and not args.also_target):
        for name, start, end, offset in EXTRA_SECTIONS:
            select(name, markers=(start, end, offset))
    for specification in args.also_target:
        try:
            name, first, last = specification.rsplit(":", 2)
        except ValueError as error:
            raise ValueError("--also-target expects FILE:FIRST:LAST") from error
        select(name, line_range(first + ":" + last))
    return [MutationTarget(entry["name"], path, entry["source"], tuple(sorted(entry["ranges"])))
            for path, entry in selected.items()]


def write_variant(path, source):
    path.write_text(source, encoding="utf-8")
    # Timestamp bytecode caches can otherwise reuse a same-size variant
    # written within the same second.
    pathlib.Path(importlib.util.cache_from_source(str(path))).unlink(missing_ok=True)


def run_goldens(worktree, tests, env, timeout=None):
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", tests, "-q", "--no-header",
             "-p", "no:cacheprovider", "-x"],
            cwd=worktree, env=env, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, "caught (timeout)"
    return result.returncode, result.stdout.strip().split("\n")[-1]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target_arguments(parser)
    parser.add_argument("--only", help="Comma-separated mutation IDs")
    args = parser.parse_args(argv)
    only = set(args.only.split(",")) if args.only else None
    worktree = args.worktree.resolve()
    if not (worktree / ".git").is_file():
        print(f"refusing: {worktree} is not a linked worktree (its .git is not a file).")
        return 2
    try:
        targets = selected_targets(args, worktree)
    except (ValueError, AssertionError, argparse.ArgumentTypeError) as error:
        parser.error(str(error))
    sections = [(target, *split_section(target.source, span))
                for target in targets for span in target.ranges]
    env = dict(os.environ)
    for name in STARTUP_NAMES:
        env.setdefault(name, secrets.token_hex(16))

    started = time.monotonic()
    code, summary = run_goldens(worktree, args.tests, env)
    timeout = 10 * (time.monotonic() - started)
    print(f"baseline: {summary}")
    if code != 0:
        print("the goldens do not pass unmutated; fix that first.")
        return 2
    caught = missed = skipped = 0
    try:
        seeds = worktree / args.tests / "seed_mutations.py"
        mutations = runpy.run_path(str(seeds))["MUTATIONS"] if seeds.is_file() else MUTATIONS
        for name, old, new in mutations:
            if only and name.split()[0] not in only:
                continue
            if callable(new):
                changed = [(*entry, new(entry[2])) for entry in sections]
                changed = [entry for entry in changed if entry[4] != entry[2]]
                if len(changed) != 1:
                    skipped += 1
                    print(f"SKIPPED  {name}: function changed {len(changed)} selected sections")
                    continue
                target, head, section, tail, replacement = changed[0]
            else:
                count = sum(section.count(old) for _, _, section, _ in sections)
                if count != 1:
                    skipped += 1
                    print(f"SKIPPED  {name}: text found {count} times in the section")
                    continue
                target, head, section, tail = next(
                    entry for entry in sections if old in entry[2])
                replacement = section.replace(old, new)
            mutated = head + "\n" + replacement + "\n" + tail
            try:
                compile(mutated, str(target.path), "exec")
            except SyntaxError as error:
                skipped += 1
                print(f"SKIPPED  {name}: mutation does not compile ({error.msg})")
                continue
            write_variant(target.path, mutated)
            code, summary = run_goldens(worktree, args.tests, env, timeout)
            write_variant(target.path, target.source)
            if args.tests != "tests/golden/brain" and code not in (None, 0, 1):
                raise RuntimeError(f"pytest exited {code} for {name}: {summary}")
            if code != 0:
                caught += 1
                label = "caught (timeout)" if code is None else "caught"
                print(f"{label}   {name}")
            else:
                missed += 1
                print(f"MISSED   {name}")
    finally:
        for target in targets:
            write_variant(target.path, target.source)
    print(f"\ncaught {caught}, missed {missed}, skipped {skipped}")
    return 0 if missed == 0 and skipped == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
