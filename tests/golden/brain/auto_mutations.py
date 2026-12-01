"""Automatic mutation check for the turn-understanding goldens (reviewer's tool, not a test).

``mutation_check.py`` holds hand-written mutations. A harness can be tuned until
a fixed list passes, so this tool derives its mutations from the code itself:
every condition, clause, membership list, numeric bound, flag, call and
assignment in the understanding section is changed once, and
``tests/golden/brain`` must notice.

    git worktree add --detach /tmp/brain-mut HEAD
    env/bin/python tests/golden/brain/auto_mutations.py /tmp/brain-mut
    git worktree remove --force /tmp/brain-mut

``--list`` prints the mutations without running anything (any checkout).
``--kinds clause,negate`` or ``--ids clause-8102f058,member-7817bc98`` restrict
the run, which is the quick way to re-check survivors after adding cases; a
full run takes about 17 minutes. It never writes to the main working tree: the
target must be a linked worktree.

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
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import pathlib
import secrets
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mutation_check as hand  # noqa: E402  (TARGET, section markers, startup names)

ACCEPTED = HERE / "accepted_survivors.json"


def section_span(source: str) -> tuple[int, int]:
    """First and last line of the section, 1-based and inclusive."""
    lines = source.split("\n")
    ends = [i for i, line in enumerate(lines) if hand.SECTION_END in line]
    assert len(ends) == 1, f"expected one {hand.SECTION_END!r}, found {len(ends)}"
    starts = [i for i, line in enumerate(lines[:ends[0]]) if hand.SECTION_START in line]
    assert starts, f"no {hand.SECTION_START!r} before the section end"
    return starts[-1] + 1, ends[0] + 4


def generate(source: str) -> list[dict]:
    first, last = section_span(source)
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
        if line is None or end_line is None or line < first or end_line > last:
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


def main(argv: list[str]) -> int:
    flags = {a for a in argv if a.startswith("--")}
    kinds = None
    values = [a for a in argv if not a.startswith("--")]
    if "--kinds" in argv:
        kinds = set(argv[argv.index("--kinds") + 1].split(","))
        values.remove(argv[argv.index("--kinds") + 1])
    ids = None
    if "--ids" in argv:
        ids = set(argv[argv.index("--ids") + 1].split(","))
        values.remove(argv[argv.index("--ids") + 1])
    if len(values) != 1:
        print(__doc__)
        return 2
    worktree = pathlib.Path(values[0]).resolve()
    target = worktree / hand.TARGET
    original = target.read_text(encoding="utf-8")
    mutations = [m for m in generate(original)
                 if (not kinds or m["kind"] in kinds) and (not ids or m["id"] in ids)]
    if "--list" in flags:
        for mutation in mutations:
            print(describe(mutation))
        print(f"\n{len(mutations)} mutations")
        return 0
    if not (worktree / ".git").is_file():
        print(f"refusing: {worktree} is not a linked worktree (its .git is not a file).")
        return 2
    accepted = json.loads(ACCEPTED.read_text(encoding="utf-8")) if ACCEPTED.exists() else {}
    env = dict(os.environ)
    for name in hand.STARTUP_NAMES:
        env.setdefault(name, secrets.token_hex(16))

    def run_goldens() -> int:
        return subprocess.run(
            [sys.executable, "-m", "pytest", "tests/golden/brain", "-q", "--no-header",
             "-p", "no:cacheprovider", "-x"],
            cwd=worktree, env=env, capture_output=True, text=True,
        ).returncode

    if run_goldens() != 0:
        print("the goldens do not pass unmutated; fix that first.")
        return 2
    data = original.encode("utf-8")
    totals: dict[str, dict[str, int]] = {}
    missed: list[dict] = []
    used_accepted: set[str] = set()
    try:
        for mutation in mutations:
            mutated = (data[:mutation["start"]] + mutation["new"].encode("utf-8")
                       + data[mutation["end"]:]).decode("utf-8")
            bucket = totals.setdefault(mutation["kind"], {"caught": 0, "accepted": 0,
                                                          "MISSED": 0, "invalid": 0})
            try:
                compile(mutated, str(target), "exec")
            except SyntaxError:
                bucket["invalid"] += 1
                continue
            target.write_text(mutated, encoding="utf-8")
            code = run_goldens()
            target.write_text(original, encoding="utf-8")
            if code != 0:
                outcome = "caught"
            elif mutation["id"] in accepted:
                outcome = "accepted"
                used_accepted.add(mutation["id"])
            else:
                outcome = "MISSED"
                missed.append(mutation)
            bucket[outcome] += 1
            if outcome != "caught":
                print(f"{outcome:8s} {describe(mutation)}", flush=True)
    finally:
        target.write_text(original, encoding="utf-8")
    print("\nkind          caught  accepted  MISSED  invalid")
    for kind in sorted(totals):
        row = totals[kind]
        print(f"{kind:12s} {row['caught']:7d} {row['accepted']:9d} {row['MISSED']:7d} {row['invalid']:8d}")
    total = {key: sum(row[key] for row in totals.values())
             for key in ("caught", "accepted", "MISSED", "invalid")}
    print(f"{'total':12s} {total['caught']:7d} {total['accepted']:9d} {total['MISSED']:7d} "
          f"{total['invalid']:8d}")
    stale = sorted(set(accepted) - used_accepted) if not kinds and not ids else []
    if stale:
        print("\naccepted ids that are no longer surviving mutations (remove them):")
        for item in stale:
            print("  " + item)
    return 0 if not missed and not stale else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
