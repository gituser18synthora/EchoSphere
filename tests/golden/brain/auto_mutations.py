"""Automatic mutation check for the turn-understanding goldens (reviewer's tool, not a test).

``mutation_check.py`` holds hand-written mutations. A harness can be tuned until
a fixed list passes, so this tool derives its mutations from the code itself:
every condition, clause, membership list, numeric bound, flag, call and
assignment in the understanding module, its brain port and its glue is changed once, and
``tests/golden/brain`` must notice.

    git worktree add --detach /tmp/brain-mut HEAD
    env/bin/python tests/golden/brain/auto_mutations.py /tmp/brain-mut
    git worktree remove --force /tmp/brain-mut

``--list`` prints the mutations without running anything (any checkout).
``--kinds clause,negate`` or ``--ids clause-8102f058,member-7817bc98`` restrict
the run, which is the quick way to re-check survivors after adding cases.
A full run starts a fresh pytest process for every mutation. It never writes
to the main working tree: the target must be a linked worktree.
The default selection is the complete ``turn_understanding.py`` module plus
the brain adapter and input/result glue; custom target options select only
the explicitly requested regions.

Target selection matches ``mutation_check.py``: ``--target FILE`` and either
``--lines FIRST:LAST`` or ``--start-marker TEXT --end-marker TEXT`` (with
``--end-offset N``). Repeat ``--also-target FILE:FIRST:LAST`` to cover glue or
additional ranges in the same run. Ranges in one file share one AST traversal
and the usual source-order IDs. Additional files prefix their IDs with
``relative/path.py::`` to keep them unambiguous; the primary file's IDs and
all default selections remain unchanged.

Kinds:
  clause       one operand of an ``and``/``or`` becomes neutral (``True``/``False``)
  negate       the test of an ``if``/``elif``/conditional expression is negated
  member       one element is removed from an ``in (...)`` / ``not in (...)`` list
  bound        the right-hand side of ``<``, ``<=``, ``>``, ``>=`` is halved
  flag         a ``True``/``False`` keyword argument is flipped
  text         a string keyword argument gets a suffix
  drop-call    a call statement becomes ``pass``
  drop-assign  an assignment becomes ``pass``
  drop-return  a ``return`` becomes ``pass``
  drop-delete  a ``del`` statement becomes ``pass``

A mutation that the goldens do not notice is MISSED unless its id is listed in
``accepted_survivors.json`` next to this file, as ``{"<id>": "<reason>"}``. A
reason must say why no caller-visible or recorded behaviour can differ: the
branch is unreachable, or another clause of the same condition already implies
it, naming that clause. Exit status 0 only when nothing is MISSED.

Use `--methods CLASS:METHOD,METHOD` instead of a range to select direct class
methods by name. `--tests PATH` runs that golden suite (default: tests/golden/brain).
"""
from __future__ import annotations

import ast
import csv
import argparse
import hashlib
import json
import os
import pathlib
import secrets
import time
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mutation_check as hand  # noqa: E402  (TARGET, section markers, startup names)

ACCEPTED = HERE / "accepted_survivors.json"


def section_span(source: str) -> tuple[int, int]:
    """First and last line of the section, 1-based and inclusive."""
    return hand.section_span(source)


def generate(source: str, ranges: tuple[tuple[int, int], ...] | None = None) -> list[dict]:
    ranges = ranges if ranges is not None else (section_span(source),)
    data = source.encode("utf-8")  # ast column offsets are UTF-8 byte offsets
    line_starts = [0]
    for position, byte in enumerate(data):
        if byte == 0x0A:
            line_starts.append(position + 1)

    def span(node) -> tuple[int, int]:
        return (line_starts[node.lineno - 1] + node.col_offset,
                line_starts[node.end_lineno - 1] + node.end_col_offset)

    def text(node) -> str:
        start, end = span(node)
        return data[start:end].decode("utf-8")

    found: list[dict] = []

    def add(kind: str, node, replacement: str) -> None:
        start, end = span(node)
        old = data[start:end].decode("utf-8")
        if old != replacement:
            found.append({"kind": kind, "line": node.lineno, "old": old, "new": replacement,
                          "start": start, "end": end})

    for node in ast.walk(ast.parse(source)):
        line, end_line = getattr(node, "lineno", None), getattr(node, "end_lineno", None)
        if line is None or end_line is None or not any(
            first <= line and end_line <= last for first, last in ranges
        ):
            continue
        if isinstance(node, ast.BoolOp):
            neutral = "True" if isinstance(node.op, ast.And) else "False"
            for operand in node.values:
                add("clause", operand, neutral)
        if isinstance(node, (ast.If, ast.IfExp, ast.While)):
            add("negate", node.test, "(not (" + text(node.test) + "))")
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            operator, right = node.ops[0], node.comparators[0]
            if (isinstance(operator, (ast.In, ast.NotIn))
                    and isinstance(right, (ast.Tuple, ast.List, ast.Set)) and len(right.elts) >= 2):
                for index in range(len(right.elts)):
                    rest = [text(e) for position, e in enumerate(right.elts) if position != index]
                    add("member", right, "(" + ", ".join(rest) + ",)")
            if isinstance(operator, (ast.Gt, ast.GtE, ast.Lt, ast.LtE)):
                if isinstance(right, ast.Constant) and isinstance(right.value, (int, float)) \
                        and not isinstance(right.value, bool):
                    add("bound", right, repr(right.value * 0.5 if right.value else 1))
                elif isinstance(right, (ast.Name, ast.Attribute)):
                    add("bound", right, "(" + text(right) + " * 0.5)")
        if isinstance(node, ast.keyword) and isinstance(node.value, ast.Constant):
            value = node.value.value
            if isinstance(value, bool):
                add("flag", node.value, repr(not value))
            elif isinstance(value, str):
                add("text", node.value, repr(value + "_x"))
        if isinstance(node, ast.Expr) and isinstance(node.value, (ast.Call, ast.Await)):
            add("drop-call", node, "pass")
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            add("drop-assign", node, "pass")
        if isinstance(node, ast.Return):
            add("drop-return", node, "pass")
        if isinstance(node, ast.Delete):
            add("drop-delete", node, "pass")

    found.sort(key=lambda m: (m["start"], m["end"], m["kind"], m["new"]))
    seen: dict[str, int] = {}
    for mutation in found:
        digest = hashlib.sha1(
            (mutation["kind"] + "\0" + mutation["old"] + "\0" + mutation["new"]).encode("utf-8")
        ).hexdigest()[:8]
        seen[digest] = seen.get(digest, 0) + 1
        suffix = "" if seen[digest] == 1 else f".{seen[digest]}"
        mutation["id"] = f"{mutation['kind']}-{digest}{suffix}"
    return found


def describe(mutation: dict) -> str:
    old = " ".join(mutation["old"].split())
    new = " ".join(mutation["new"].split())
    if len(old) > 70:
        old = old[:67] + "..."
    if len(new) > 40:
        new = new[:37] + "..."
    return f"{mutation['id']:24s} line {mutation['line']}: {old}  =>  {new}"


def shard(value):
    try:
        index, count = map(int, value.split("/"))
        if 0 <= index < count:
            return index, count
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected I/N with 0 <= I < N")


def enclosing_methods(source):
    """Attribute nested callbacks to the method that defines them."""
    owners = {}

    def visit(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owners.update(dict.fromkeys(range(node.lineno, node.end_lineno + 1), node.name))
        else:
            for child in ast.iter_child_nodes(node):
                visit(child)

    visit(ast.parse(source))
    return owners


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    hand.target_arguments(parser)
    parser.add_argument("--list", action="store_true", help="List without mutating or running tests")
    parser.add_argument("--verbose", action="store_true", help="Report each mutation, including caught and invalid")
    parser.add_argument("--kinds", help="Comma-separated mutation kinds")
    parser.add_argument("--ids", help="Comma-separated mutation IDs")
    parser.add_argument("--report", type=pathlib.Path, help="Write a tab-separated mutation report")
    parser.add_argument("--shard", type=shard, metavar="I/N", help="Run every Nth generated mutation from index I")
    args = parser.parse_args(argv)
    kinds = set(args.kinds.split(",")) if args.kinds else None
    ids = set(args.ids.split(",")) if args.ids else None
    worktree = args.worktree.resolve()
    try:
        targets = hand.selected_targets(args, worktree)
    except (ValueError, AssertionError, argparse.ArgumentTypeError) as error:
        parser.error(str(error))
    mutations = []
    for index, target in enumerate(targets):
        owners = enclosing_methods(target.source)
        # Count repeated mutation texts in the whole file for named selections.
        # A focused check and its full corridor must identify the same mutation.
        named = args.methods and index == 0
        ranges = ((1, len(target.source.splitlines())),) if named else target.ranges
        for mutation in generate(target.source, ranges):
            if named and not any(lo <= mutation["line"] <= hi for lo, hi in target.ranges):
                continue
            mutation["method"] = owners.get(mutation["line"], "<module>")
            if index:
                mutation["id"] = target.name + "::" + mutation["id"]
            mutation["target"] = target
            mutations.append(mutation)
    if args.shard:
        index, count = args.shard
        mutations = mutations[index::count]
    if kinds:
        mutations = [m for m in mutations if m["kind"] in kinds]
    if ids:
        mutations = [m for m in mutations if m["id"] in ids]
    if args.list:
        for mutation in mutations:
            print(describe(mutation), f"[{mutation['target'].name}]")
        print(f"\n{len(mutations)} mutations")
        return 0
    if not (worktree / ".git").is_file():
        print(f"refusing: {worktree} is not a linked worktree (its .git is not a file).")
        return 2
    accepted_path = ACCEPTED if args.tests == "tests/golden/brain" else worktree / args.tests / "accepted_survivors.json"
    accepted = json.loads(accepted_path.read_text(encoding="utf-8")) if accepted_path.exists() else {}
    env = dict(os.environ)
    for name in hand.STARTUP_NAMES:
        env.setdefault(name, secrets.token_hex(16))

    started = time.monotonic()
    code, _ = hand.run_goldens(worktree, args.tests, env)
    timeout = 10 * (time.monotonic() - started)
    if code != 0:
        print("the goldens do not pass unmutated; fix that first.")
        return 2
    totals: dict[str, dict[str, int]] = {}
    missed: list[dict] = []
    used_accepted: set[str] = set()
    rows = []
    try:
        for mutation in mutations:
            target = mutation["target"]
            original = target.source
            data = original.encode("utf-8")
            mutated = (data[:mutation["start"]] + mutation["new"].encode("utf-8")
                       + data[mutation["end"]:]).decode("utf-8")
            bucket = totals.setdefault(mutation["kind"], {"caught": 0, "accepted": 0,
                                                          "MISSED": 0, "invalid": 0})
            try:
                compile(mutated, str(target.path), "exec")
            except SyntaxError:
                if args.verbose:
                    print(f"invalid  {describe(mutation)}", flush=True)
                rows.append((mutation, "invalid"))
                bucket["invalid"] += 1
                continue
            hand.write_variant(target.path, mutated)
            code, _ = hand.run_goldens(worktree, args.tests, env, timeout)
            hand.write_variant(target.path, original)
            if args.tests != "tests/golden/brain" and code not in (None, 0, 1):
                raise RuntimeError(f"pytest exited {code} for {mutation['id']}")
            if code != 0:
                outcome = "caught"
            elif mutation["id"] in accepted:
                outcome = "accepted"
                used_accepted.add(mutation["id"])
            else:
                outcome = "MISSED"
                missed.append(mutation)
            bucket[outcome] += 1
            label = "caught (timeout)" if code is None else outcome
            rows.append((mutation, label))
            if args.verbose or label != "caught":
                print(f"{label:8s} {describe(mutation)}", flush=True)
    finally:
        for target in targets:
            hand.write_variant(target.path, target.source)
    if args.report:
        with args.report.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(("id", "method", "line", "kind", "outcome"))
            for m, outcome in rows:
                writer.writerow((m["id"], m["method"], m["line"], m["kind"], outcome))
    print("\nkind          caught  accepted  MISSED  invalid")
    for kind in sorted(totals):
        row = totals[kind]
        print(f"{kind:12s} {row['caught']:7d} {row['accepted']:9d} {row['MISSED']:7d} {row['invalid']:8d}")
    total = {key: sum(row[key] for row in totals.values())
             for key in ("caught", "accepted", "MISSED", "invalid")}
    print(f"{'total':12s} {total['caught']:7d} {total['accepted']:9d} {total['MISSED']:7d} "
          f"{total['invalid']:8d}")
    expected = set(accepted)
    if args.shard:
        expected.intersection_update(m["id"] for m in mutations)
    stale = sorted(expected - used_accepted) if not kinds and not ids else []
    if stale:
        print("\naccepted ids that are no longer surviving mutations (remove them):")
        for item in stale:
            print("  " + item)
    return 0 if not missed and not stale else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
