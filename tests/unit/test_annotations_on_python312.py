"""The servers run Python 3.12, where an annotation is evaluated when its
function is defined; 3.14 (development) evaluates it later. A name used in an
annotation before it is defined loads here and stops the service there."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _annotations(node):
    """Annotation expressions evaluated while the statement ``node`` runs."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        a = node.args
        yield from (x.annotation for x in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]
                    if x is not None and x.annotation)
        if node.returns:
            yield node.returns
    elif isinstance(node, ast.AnnAssign):
        yield node.annotation
    elif isinstance(node, ast.ClassDef):
        for child in node.body:
            yield from _annotations(child)


def used_before_defined(source: str) -> list[str]:
    tree = ast.parse(source)
    if any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
           and any(a.name == "annotations" for a in n.names) for n in tree.body):
        return []
    line = {}
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            line.setdefault(node.name, node.end_lineno)
    return [f"{name.id} (line {name.lineno})" for node in tree.body for annotation in _annotations(node)
            for name in ast.walk(annotation)
            if isinstance(name, ast.Name) and line.get(name.id, 0) >= name.lineno]


def test_the_check_sees_the_fault():
    fault = "class A:\n    def of(self) -> A:\n        pass\n"
    assert used_before_defined(fault) == ["A (line 2)"]
    assert not used_before_defined(fault.replace("-> A", '-> "A"'))
    assert not used_before_defined("from __future__ import annotations\n" + fault)


def test_no_module_needs_a_later_python():
    faults = {str(path.relative_to(ROOT)): found
              for package in ("backend", "shared", "voice_runtime", "mcp_server")
              for path in (ROOT / package).rglob("*.py")
              if (found := used_before_defined(path.read_text(encoding="utf-8")))}
    assert not faults
