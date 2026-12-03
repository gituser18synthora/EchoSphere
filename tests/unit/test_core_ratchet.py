"""Ceilings for existing core debt; reductions pass and should lower the JSON.

Each literal counts once per category, regardless of repeated words or characters.
File sizes include blank lines and comments; AST method spans exclude decorators.
"""

import ast
import json
import pathlib
import re

from tests.unit.test_core_purity import INDIC, TENANT_TOKENS, _code_strings


ROOT = pathlib.Path(__file__).resolve().parents[2]
BASELINE = pathlib.Path(__file__).with_name("core_ratchet_baseline.json")
SIZE_TRACKED = {
    "voice_runtime/brain.py", "voice_runtime/call_policy.py",
    "voice_runtime/turn_understanding.py",
}
EXCLUDED_PACKS = {"lang", "signals", "extensions"}
EXTRA_TENANT_TOKENS = re.compile(r"\b(haier|jeeves|wordline|pristyn|zee5)\b", re.I)


def _core_paths(root):
    paths = list((root / "voice_runtime").rglob("*.py"))
    orchestration = root / "shared/orchestration"
    paths.extend(
        path
        for path in orchestration.rglob("*.py")
        if path.relative_to(orchestration).parts[0] not in EXCLUDED_PACKS
    )
    return sorted(paths)


def _metrics(path, relative):
    strings = [value for _, value in _code_strings(path)]
    metrics = {
        "indic_literals": sum(bool(INDIC.search(value)) for value in strings),
        "tenant_literals": sum(
            bool(TENANT_TOKENS.search(value) or EXTRA_TENANT_TOKENS.search(value))
            for value in strings
        ),
    }
    if relative in SIZE_TRACKED:
        source = path.read_text(encoding="utf-8")
        metrics["total_lines"] = len(source.splitlines())
        if relative == "voice_runtime/brain.py":
            classes = [
                node for node in ast.parse(source).body
                if isinstance(node, ast.ClassDef) and node.name == "ConversationBrain"
            ]
            assert len(classes) == 1, "Expected exactly one ConversationBrain class"
            methods = [
                node for node in classes[0].body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            metrics["method_count"] = len(methods)
            for name in ("_handle_turn", "process_frame"):
                matches = [node for node in methods if node.name == name]
                assert len(matches) == 1, f"Expected exactly one ConversationBrain.{name}"
                metrics[f"{name.lstrip('_')}_lines"] = matches[0].end_lineno - matches[0].lineno + 1
    return metrics


def _ratchet_increases(root, baseline):
    increases = []
    for path in _core_paths(root):
        relative = path.relative_to(root).as_posix()
        limits = baseline.get(relative, {})
        for metric, actual in _metrics(path, relative).items():
            allowed = limits.get(metric, 0)
            if actual > allowed:
                increases.append(f"{relative}: {metric} = {actual}, baseline = {allowed}")
    return increases


def test_core_metrics_do_not_increase():
    paths = {path.relative_to(ROOT).as_posix() for path in _core_paths(ROOT)}
    assert SIZE_TRACKED <= paths, f"Missing size-tracked core files: {SIZE_TRACKED - paths}"
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    increases = _ratchet_increases(ROOT, baseline)
    assert not increases, (
        "Core ratchet increased (new files start at zero):\n"
        + "\n".join(increases)
        + "\nReduce the code/literal count to its baseline. When a count goes down, "
        "lower that file's matching value by hand in tests/unit/core_ratchet_baseline.json "
        "to retain the improvement. An intentional increase requires a hand-edited JSON "
        "value in the same commit as the code that needs it; do not regenerate the baseline."
    )


def _import_targets(tree, relative):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            package = relative.parent.parts
            if node.level > len(package):
                # Invalid beyond-top-level imports do not resolve to an absolute module.
                continue
            base = package[:len(package) - node.level + 1] if node.level else ()
            if node.module:
                base += tuple(node.module.split("."))
            for alias in node.names:
                yield node.lineno, ".".join((*base, alias.name))


def _import_violations(root):
    violations = []
    for source, forbidden in (
        ("voice_runtime", {"backend"}),
        ("shared", {"backend", "voice_runtime"}),
    ):
        for path in sorted((root / source).rglob("*.py")):
            relative = path.relative_to(root)
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for lineno, target in _import_targets(tree, relative):
                if target.split(".")[0] in forbidden:
                    violations.append(f"{relative.as_posix()}:{lineno}: {target}")
    return violations


def test_core_import_boundaries():
    violations = _import_violations(ROOT)
    assert not violations, (
        "Forbidden core imports: voice_runtime must not import backend; shared must not "
        "import backend or voice_runtime:\n" + "\n".join(violations)
    )
