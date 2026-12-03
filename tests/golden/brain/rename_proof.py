"""Compare a working tree with a Git revision after grouping attributes into OpenTurn."""
import argparse
import ast
import json
from pathlib import Path
import re
import subprocess


BRAIN = Path("voice_runtime/brain.py")
HOLDER = Path("voice_runtime/open_turn.py")
FIXTURES = Path("tests/golden/brain/test_rename_proof.py")


class Difference(ValueError):
    pass


def location(source, node):
    line = getattr(node, "lineno", None)
    return f"{source[0]}:{line}: {source[1].splitlines()[line - 1].strip()}" if line else f"{source[0]}: <absent>"


def mismatch(message, before, old, after, new):
    raise Difference(f"{message}\n  old {location(before, old)}\n  new {location(after, new)}")


def first_difference(left, right, old=None, new=None):
    """Find the nearest positioned nodes at the first unequal AST field."""
    if hasattr(left, "lineno"):
        old = left
    if hasattr(right, "lineno"):
        new = right
    if type(left) is not type(right):
        return old, new
    if isinstance(left, ast.AST):
        for name in left._fields:
            difference = first_difference(getattr(left, name), getattr(right, name), old, new)
            if difference:
                return difference
    elif isinstance(left, list):
        for a, b in zip(left, right):
            difference = first_difference(a, b, old, new)
            if difference:
                return difference
        if len(left) != len(right):
            index = min(len(left), len(right))
            return (left[index] if index < len(left) else old,
                    right[index] if index < len(right) else new)
    elif left != right:
        return old, new
    return None


class Rename(ast.NodeTransformer):
    def __init__(self, mapping):
        self.mapping = mapping
        self.count = 0

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if node.attr in self.mapping:
            holder, field = self.mapping[node.attr].split(".")
            node.value = ast.copy_location(ast.Attribute(node.value, holder, ast.Load()), node)
            node.attr = field
            self.count += 1
        return node


def class_member(tree, kind, name):
    return next((node for node in tree.body if isinstance(node, kind) and node.name == name), None)


def normalize_constructor(original, actual, mapping, before, after):
    brain = class_member(original, ast.ClassDef, "ConversationBrain")
    constructor = class_member(brain, ast.FunctionDef, "__init__")
    defaults = {}
    body = []
    for node in constructor.body:
        target = None
        if isinstance(node, ast.AnnAssign):
            target = node.target
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                and target.value.id == "self" and target.attr in mapping):
            if not defaults:
                holder = ast.parse("self._open_turn = OpenTurn()").body[0]
                body.append(ast.increment_lineno(holder, node.lineno - 1))
            field = mapping[target.attr].split(".")[1]
            if field in defaults:
                mismatch("duplicate initializer", before, node, after, None)
            defaults[field] = node
        else:
            body.append(node)
    constructor.body = body
    if len(defaults) != len(mapping):
        mismatch("missing constructor initializer", before, constructor, after, None)

    imported = ast.parse("from voice_runtime.open_turn import OpenTurn").body[0]
    imports = [node for node in actual.body if isinstance(node, ast.ImportFrom)
               and ast.dump(node) == ast.dump(imported)]
    if len(imports) != 1:
        # Report the first constructor difference even when the whole rename is absent.
        other = class_member(actual, ast.ClassDef, "ConversationBrain")
        init = class_member(other, ast.FunctionDef, "__init__") if other else None
        if init and (pair := first_difference(body, init.body, constructor, init)):
            mismatch("constructor differs", before, pair[0], after, pair[1])
        mismatch("expected exactly one OpenTurn import", before, None, after, imports[0] if imports else None)
    actual.body.remove(imports[0])
    return defaults


def check_defaults(defaults, before, after):
    module = ast.parse(after[1], str(after[0]))
    holder = class_member(module, ast.ClassDef, "OpenTurn")
    fields = [entry for entry in holder.body if not (
        isinstance(entry, ast.Expr) and isinstance(entry.value, ast.Constant) and isinstance(entry.value.value, str)
    )] if holder else []
    if holder is None or len(fields) != len(defaults):
        mismatch("OpenTurn field count differs", before, next(iter(defaults.values())), after, holder)
    for (name, init), entry in zip(defaults.items(), fields):
        if not (isinstance(entry, ast.AnnAssign) and isinstance(entry.target, ast.Name) and entry.target.id == name):
            mismatch(f"expected field {name}", before, init, after, entry)
        value = init.value
        expected = (ast.parse("field(default_factory=list)", mode="eval").body
                    if isinstance(value, ast.List) and not value.elts else value)
        if entry.value is None or ast.dump(entry.value) != ast.dump(expected):
            mismatch(f"default differs for {name}", before, init, after, entry)
        annotation = (init.annotation if isinstance(init, ast.AnnAssign)
                      else ast.Name(type(ast.literal_eval(value)).__name__, ast.Load()))
        if ast.dump(entry.annotation) != ast.dump(annotation):
            mismatch(f"annotation differs for {name}", before, init, after, entry)


def leftover(tree, pattern):
    for node in ast.walk(tree):
        for _, value in ast.iter_fields(node):
            values = value if isinstance(value, list) else (value,)
            for item in values:
                if isinstance(item, str) and pattern.search(item):
                    return node


def prove_file(path, original_text, text, mapping, pattern, hand=False):
    before, after = (path, original_text or ""), (path, text)
    old = ast.parse(before[1], str(path))
    new = ast.parse(text, str(path))
    defaults = {}
    rename = Rename(mapping)
    if original_text is not None and not hand:
        if path == BRAIN:
            defaults = normalize_constructor(old, new, mapping, before, after)
        rename.visit(old)
        if ast.dump(old) != ast.dump(new):
            a, b = first_difference(old, new)
            mismatch("syntax tree differs", before, a, after, b)
    if path != FIXTURES and (remaining := leftover(new, pattern)):
        mismatch("old name remains", before, leftover(old, pattern), after, remaining)
    return rename.count, defaults


def run(revision, mapping, directories, hand_edited):
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    def relative(path):
        return path.resolve().relative_to(root)
    directories = [relative(path) for path in directories]
    hand = {relative(path) for path in hand_edited}
    for path in sorted(hand):
        if path.parts[:1] != ("tests",) or not any(path.is_relative_to(d) for d in directories):
            raise Difference(f"hand-edited path must be under tests/ and in the selection: {path}")
    old_paths = subprocess.check_output(["git", "ls-tree", "-rz", "--name-only", revision,
                                         "--", *directories], cwd=root).decode().split("\0")
    old = {Path(name) for name in old_paths if name.endswith(".py")}
    current = {p.relative_to(root) for d in directories for p in (root / d).rglob("*.py")}
    if missing := (hand | old) - current:
        raise Difference(f"missing working-tree file: {min(missing)}")
    if not mapping or any(not key.isidentifier() or not re.fullmatch(r'_open_turn\.[a-zA-Z_]\w*', value)
                          for key, value in mapping.items()) or len(set(mapping.values())) != len(mapping):
        raise Difference("invalid or duplicate name in mapping")
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, mapping)) + r")\b")
    # Read Git blobs in a single batch, consuming each response before requesting another.
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, cwd=root) as blobs:
        try:
            for path in sorted(current):
                text = (root / path).read_text(encoding="utf-8-sig")
                original = None
                if path in old:
                    blobs.stdin.write(f"{revision}:{path}\n".encode())
                    blobs.stdin.flush()
                    size = int(blobs.stdout.readline().split()[2])
                    original = blobs.stdout.read(size).decode("utf-8-sig")
                    blobs.stdout.read(1)
                count, defaults = prove_file(path, original, text, mapping, pattern, path in hand)
                detail = ""
                if defaults:
                    holder = root / HOLDER
                    check_defaults(defaults, (path, original), (HOLDER, holder.read_text() if holder.is_file() else ""))
                    detail = f", {len(defaults)} initial values"
                if path in hand:
                    detail = ", hand-edited"
                print(f"{path}: {count} renamed places{detail}")
        finally:
            blobs.stdin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("mapping", type=Path)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--hand-edited", action="append", default=[], type=Path)
    args = parser.parse_args()
    try:
        run(args.revision, json.loads(args.mapping.read_text()), args.directories, args.hand_edited)
    except (Difference, SyntaxError, OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
