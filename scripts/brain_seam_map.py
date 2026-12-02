#!/usr/bin/env python3
"""Map ConversationBrain's lexical AST accesses without importing application code.

Run ``python scripts/brain_seam_map.py --json`` for the complete deterministic
document. Plain output includes the same method/access/site inventories. Nested
functions belong to their containing class method. "After await" means source
position after the first Await node, not execution order or a control-flow proof.
Alias provenance is a conservative, method-wide union, not runtime dataflow.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
from pathlib import Path


MUTATORS = frozenset({
    "append", "extend", "insert", "pop", "popitem", "clear", "update", "add",
    "discard", "remove", "setdefault", "sort", "reverse", "difference_update",
    "intersection_update", "symmetric_difference_update", "__setitem__", "__delitem__",
})
LIFECYCLE = frozenset({
    "create_task", "ensure_future", "cancel", "cancel_task", "add_done_callback",
    "remove_done_callback", "done", "cancelled", "cancelling", "result", "exception",
    "gather", "shield", "wait",
})
TIME_NAMES = frozenset({
    "monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns", "time",
    "time_ns", "sleep", "wait_for", "timeout", "timeout_at", "call_later",
    "call_at", "now", "utcnow",
})
SYNC_NAMES = frozenset({"Lock", "RLock", "Semaphore", "BoundedSemaphore", "Condition", "Event", "Barrier"})
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def position(node):
    return node.lineno, node.col_offset


def expression(node):
    return ast.unparse(node)


def path_parts(node):
    """Return a dotted/subscript receiver path, retaining its root name."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [*path_parts(node.value), node.attr]
    if isinstance(node, ast.Subscript):
        return path_parts(node.value)
    return []


def member(node, prefix=("self",)):
    parts = path_parts(node)
    return parts[len(prefix)] if tuple(parts[:len(prefix)]) == prefix and len(parts) > len(prefix) else None


def parents_of(tree):
    return {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}


def enclosing(node, parents, kinds):
    while node in parents:
        node = parents[node]
        if isinstance(node, kinds):
            return node
    return None


def literal_names(node, parents):
    """Resolve literal getattr names and names bound by a surrounding literal loop."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name):
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.For, ast.AsyncFor)) and isinstance(current.target, ast.Name) and current.target.id == node.id:
                if isinstance(current.iter, (ast.Tuple, ast.List, ast.Set)) and all(isinstance(value, ast.Constant) and isinstance(value.value, str) for value in current.iter.elts):
                    return sorted({value.value for value in current.iter.elts})
                break
    return []


def accesses(node, *, prefix=("self",), excluded=frozenset(), private_only=False):
    """Return lexical root-member accesses, with replacement and mutation separate."""
    parents = parents_of(node)
    found = []
    unresolved = []

    def add(target, mode, operation, attribute=None):
        name = attribute or member(target, prefix)
        if name is None or name in excluded or (private_only and not name.startswith("_")):
            return
        found.append({"attribute": name, "mode": mode, "operation": operation,
                      "line": target.lineno, "column": target.col_offset,
                      "expression": expression(target)})

    for part in ast.walk(node):
        if isinstance(part, ast.Attribute):
            name = member(part, prefix)
            if name is None:
                continue
            # The innermost member is the root collaborator/state attribute.
            direct = len(path_parts(part)) == len(prefix) + 1
            if direct and isinstance(part.ctx, ast.Load):
                add(part, "READ", "attribute")
            elif isinstance(part.ctx, (ast.Store, ast.Del)):
                if direct:
                    add(part, "ASSIGN", "delete" if isinstance(part.ctx, ast.Del) else "attribute")
                    if isinstance(parents.get(part), ast.AugAssign):
                        add(part, "READ", "augmented_assignment")
                        add(part, "IN_PLACE", "augmented_assignment_may_mutate")
                else:
                    add(part, "IN_PLACE", "nested_delete" if isinstance(part.ctx, ast.Del) else "nested_assignment")
        elif isinstance(part, ast.Subscript) and isinstance(part.ctx, (ast.Store, ast.Del)):
            add(part, "IN_PLACE", "subscript_delete" if isinstance(part.ctx, ast.Del) else "subscript_assignment")
        elif isinstance(part, ast.Call):
            if isinstance(part.func, ast.Attribute) and part.func.attr in MUTATORS:
                add(part, "IN_PLACE", "mutator:" + part.func.attr, member(part.func.value, prefix))
            if isinstance(part.func, ast.Name) and part.func.id in {"getattr", "setattr", "delattr"} and len(part.args) >= 2:
                if path_parts(part.args[0]) != list(prefix):
                    continue
                names = literal_names(part.args[1], parents)
                if not names:
                    unresolved.append({"line": part.lineno, "column": part.col_offset,
                                       "expression": expression(part), "operation": part.func.id})
                for name in names:
                    add(part, "READ" if part.func.id == "getattr" else "ASSIGN", "dynamic:" + part.func.id, name)
    unique = {json.dumps(row, sort_keys=True): row for row in found}
    return sorted(unique.values(), key=lambda row: (row["line"], row["column"], row["attribute"], row["mode"], row["operation"])), sorted(unresolved, key=lambda row: (row["line"], row["column"]))


def owner_of(node, methods):
    matches = [method for method in methods if method.lineno <= node.lineno <= method.end_lineno]
    return min(matches, key=lambda method: method.end_lineno - method.lineno) if matches else None


def aliases_for(method, class_methods):
    """Conservative provenance for local task aliases, including tuple clears."""
    parents = parents_of(method)
    aliases = {}

    def roots(value):
        result = set()
        for part in ast.walk(value):
            name = member(part)
            if name and name not in class_methods:
                result.add(name)
            if isinstance(part, ast.Name):
                result.update(aliases.get(part.id, set()))
            if isinstance(part, ast.Call) and isinstance(part.func, ast.Name) and part.func.id == "getattr" and len(part.args) >= 2 and path_parts(part.args[0]) == ["self"]:
                result.update(literal_names(part.args[1], parents))
        return result

    def bind(target, value):
        changed = False
        if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
            for left, right in zip(target.elts, value.elts):
                changed |= bind(left, right)
        elif isinstance(target, ast.Name):
            previous = aliases.setdefault(target.id, set())
            before = len(previous)
            previous.update(roots(value))
            changed = len(previous) != before
        return changed

    # Each pass adds a finite attribute name; stop at the fixed point.
    changed = True
    while changed:
        changed = False
        for part in ast.walk(method):
            if isinstance(part, ast.Assign):
                for target in part.targets:
                    changed |= bind(target, part.value)
            elif isinstance(part, ast.AnnAssign) and part.value is not None:
                changed |= bind(part.target, part.value)
            elif isinstance(part, (ast.For, ast.AsyncFor)):
                changed |= bind(part.target, part.iter)
    return aliases, roots


def alias_accesses(method, aliases):
    """Flag possible object reads/mutations through locals with self provenance."""
    rows = []

    def add(node, mode, operation, receiver=None):
        parts = path_parts(receiver if receiver is not None else node)
        if not parts or parts[0] == "self":
            return
        for name in sorted(aliases.get(parts[0], ())):
            rows.append({"attribute": name, "mode": mode, "operation": operation,
                         "line": node.lineno, "column": node.col_offset,
                         "expression": expression(node), "certainty": "MAY_ALIAS",
                         "alias": parts[0]})

    for node in ast.walk(method):
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            if isinstance(node.ctx, ast.Load):
                add(node, "READ", "alias_object_read")
            elif isinstance(node.ctx, (ast.Store, ast.Del)):
                add(node, "READ", "alias_mutation_receiver")
                add(node, "IN_PLACE", "alias_delete" if isinstance(node.ctx, ast.Del) else "alias_assignment")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATORS:
            add(node, "READ", "alias_mutation_receiver", node.func.value)
            add(node, "IN_PLACE", "alias_mutator:" + node.func.attr, node.func.value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            add(node.target, "READ", "alias_augmented_receiver")
            add(node.target, "IN_PLACE", "alias_augmented_assignment_may_mutate")
    return list({json.dumps(row, sort_keys=True): row for row in rows}.values())


def analyze_source(source, source_name="voice_runtime/brain.py", class_name="ConversationBrain"):
    tree = ast.parse(source, filename=source_name)
    cls = next((node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name), None)
    if cls is None:
        raise ValueError(f"{class_name} is not a top-level class in {source_name}")
    methods = [node for node in cls.body if isinstance(node, FUNCTIONS)]
    method_names = {node.name for node in methods}
    parents = parents_of(tree)
    summaries = []
    aliases = {}
    root_resolvers = {}
    for method in methods:
        aliases[method.name], root_resolvers[method.name] = aliases_for(method, method_names)
        await_nodes = sorted((node for node in ast.walk(method) if isinstance(node, ast.Await)), key=position)
        first_await = position(await_nodes[0]) if await_nodes else None
        rows, unresolved = accesses(method, excluded=method_names)
        for row in rows:
            row["certainty"] = "LEXICAL"
        rows.extend(alias_accesses(method, aliases[method.name]))
        rows.sort(key=lambda row: (row["line"], row["column"], row["attribute"], row["mode"], row["operation"]))
        for row in rows:
            row["after_first_await"] = bool(isinstance(method, ast.AsyncFunctionDef) and first_await and (row["line"], row["column"]) > first_await)
        calls = []
        for part in ast.walk(method):
            if isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) and isinstance(part.func.value, ast.Name) and part.func.value.id == "self" and part.func.attr in method_names:
                calls.append({"method": part.func.attr, "line": part.lineno, "column": part.col_offset, "expression": expression(part)})
        summaries.append({
            "name": method.name, "line": method.lineno, "end_line": method.end_lineno,
            "line_count": method.end_lineno - method.lineno + 1,
            "is_async": isinstance(method, ast.AsyncFunctionDef), "await_count": len(await_nodes),
            "first_await": {"line": first_await[0], "column": first_await[1]} if first_await else None,
            "reads": sorted({row["attribute"] for row in rows if row["mode"] == "READ"}),
            "assignments": sorted({row["attribute"] for row in rows if row["mode"] == "ASSIGN"}),
            "in_place": sorted({row["attribute"] for row in rows if row["mode"] == "IN_PLACE"}),
            "after_first_await": {mode: sorted({row["attribute"] for row in rows if row["after_first_await"] and row["mode"] == label}) for mode, label in (("reads", "READ"), ("assignments", "ASSIGN"), ("in_place", "IN_PLACE"))},
            "may_alias": {mode: sorted({row["attribute"] for row in rows if row["certainty"] == "MAY_ALIAS" and row["mode"] == label}) for mode, label in (("reads", "READ"), ("in_place", "IN_PLACE"))},
            "calls": sorted({row["method"] for row in calls}),
            "method_call_sites": sorted(calls, key=lambda row: (row["line"], row["column"])),
            "accesses": rows, "unresolved_dynamic_accesses": unresolved,
            "await_sites": [{"line": node.lineno, "column": node.col_offset, "expression": expression(node)} for node in await_nodes],
        })
    summaries.sort(key=lambda row: (row["name"], row["line"]))
    class_bindings = {
        part.id
        for statement in cls.body if isinstance(statement, (ast.Assign, ast.AnnAssign))
        for target in (statement.targets if isinstance(statement, ast.Assign) else [statement.target])
        for part in ast.walk(target) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)
    }
    attribute_names = sorted({row["attribute"] for method in summaries for row in method["accesses"]})
    attributes = []
    for name in attribute_names:
        attributes.append({
            "name": name,
            "binding_kind": "class_attribute" if name in class_bindings else "assigned_instance_attribute" if any(name in method["assignments"] for method in summaries) else "unassigned_root_reference",
            **{mode: sorted({method["name"] for method in summaries if name in method[mode]}) for mode in ("reads", "assignments", "in_place")},
            "after_first_await": {mode: sorted({method["name"] for method in summaries if name in method["after_first_await"][mode]}) for mode in ("reads", "assignments", "in_place")},
            "access_count": sum(row["attribute"] == name for method in summaries for row in method["accesses"]),
        })

    def site(node):
        owner = owner_of(node, methods)
        return {"file": source_name, "method": owner.name if owner else None,
                "line": node.lineno, "column": node.col_offset, "expression": expression(node)}

    def assignment_for(node):
        assignment = enclosing(node, parents, (ast.Assign, ast.AnnAssign))
        if assignment is None:
            return None, [], []
        targets = assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]
        holders = sorted({member(part) for target in targets for part in ast.walk(target) if isinstance(part, ast.Attribute) and member(part)})
        locals_ = sorted({part.id for target in targets for part in ast.walk(target) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)})
        return assignment, holders, locals_

    create_sites, lifecycle_sites, time_sites, sync_sites, factories = [], [], [], [], []
    holder_info = {}
    for node in ast.walk(cls):
        if isinstance(node, ast.AnnAssign) and member(node.target) and any(isinstance(part, (ast.Name, ast.Attribute)) and (part.id if isinstance(part, ast.Name) else part.attr) == "Task" for part in ast.walk(node.annotation)):
            name = member(node.target)
            annotation = expression(node.annotation)
            storage = "tuple" if "tuple[" in annotation else "set" if "set[" in annotation else "direct"
            holder_info[name] = {"name": name, "storage": {storage}, "annotations": [{**site(node), "annotation": annotation}]}
    calls = sorted((node for node in ast.walk(tree) if isinstance(node, ast.Call)), key=position)
    for call in calls:
        function = expression(call.func)
        tail = call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id if isinstance(call.func, ast.Name) else ""
        owner = owner_of(call, methods)
        roots = root_resolvers.get(owner.name) if owner else None
        if tail in LIFECYCLE:
            receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
            relevant = receiver if tail != "cancel_task" else call.args[0] if call.args else receiver
            lifecycle_sites.append({**site(call), "operation": tail, "function": function,
                                    "attribute_candidates": sorted(roots(relevant)) if roots and relevant is not None else [],
                                    "callback_attribute_candidates": sorted({name for arg in call.args for name in roots(arg)}) if roots and tail in {"add_done_callback", "remove_done_callback"} else [],
                                    "callbacks": [expression(arg) for arg in call.args] if tail in {"add_done_callback", "remove_done_callback"} else []})
        if tail in TIME_NAMES:
            time_sites.append({**site(call), "function": function})
        if tail in SYNC_NAMES:
            sync_sites.append({**site(call), "function": function, "kind": tail})
        if tail == "create_task":
            assignment, holders, locals_ = assignment_for(call)
            storage = "tuple" if assignment and isinstance(assignment.value, (ast.Tuple, ast.List)) else "direct"
            for name in holders:
                holder_info.setdefault(name, {"name": name, "storage": set(), "annotations": []})["storage"].add(storage)
            if owner and locals_:
                for other in ast.walk(owner):
                    if isinstance(other, ast.Call) and isinstance(other.func, ast.Attribute) and other.func.attr in {"add", "append", "extend", "update"} and any(isinstance(arg, ast.Name) and arg.id in locals_ for arg in other.args):
                        name = member(other.func.value)
                        if name:
                            holders.append(name)
                            holder_info.setdefault(name, {"name": name, "storage": set(), "annotations": []})["storage"].add("set" if other.func.attr == "add" else "collection")
            create_sites.append({**site(call), "function": function, "coroutine": expression(call.args[0]) if call.args else None,
                                 "holders": sorted(set(holders)), "local_targets": locals_,
                                 "assignment": expression(assignment) if assignment else None})
        for keyword in call.keywords:
            if keyword.arg == "create_task":
                assignment, holders, _ = assignment_for(call)
                factories.append({**site(call), "factory": expression(keyword.value), "holders": holders})
                for name in holders:
                    holder_info.setdefault(name, {"name": name, "storage": set(), "annotations": []})["storage"].add("delegated_object")
    task_attributes = []
    for name, item in sorted(holder_info.items()):
        task_attributes.append({
            **item, "storage": sorted(item["storage"]),
            "created_by": [row for row in create_sites if name in row["holders"]],
            "cancelled_by": [row for row in lifecycle_sites if name in row["attribute_candidates"] and row["operation"] in {"cancel", "cancel_task"}],
            "callback_sites": [row for row in lifecycle_sites if name in row["attribute_candidates"] + row["callback_attribute_candidates"] and row["operation"] in {"add_done_callback", "remove_done_callback"}],
            "assigned_by": next((row["assignments"] for row in attributes if row["name"] == name), []),
        })
    port = next((node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "_BrainUnderstandingPorts"), None)
    port_rows = []
    if port:
        for method in (node for node in port.body if isinstance(node, FUNCTIONS)):
            rows, _ = accesses(method, prefix=("self", "_brain"))
            port_rows.extend({**row, "method": method.name} for row in rows)
    return {
        "schema_version": 1, "source": source_name, "class": class_name,
        "semantics": {
            "scope": "Direct class methods; nested functions count for the containing method.",
            "after_first_await": "Lexical (line,column) position, including nested functions; not execution order.",
            "attributes": "Root self members; known class methods are reported separately as calls. Nested-object assignments mutate the root member in place.",
            "augmented_assignment": "Direct augmented targets are reads, assignments and possible in-place mutations.",
            "aliases": "Task attribute_candidates use a conservative method-wide syntactic union, not control-flow analysis.",
            "may_alias_accesses": "MAY_ALIAS object reads/writes through locals may reach the listed root member. Provenance is a method-wide union: copied/derived values and reassigned names can overapproximate; LEXICAL accesses remain distinguishable.",
            "dynamic": "Literal names and surrounding constant-string loop bindings resolved; unresolved sites listed explicitly.",
            "lifecycle": "Syntactic candidates include non-task cancel/result APIs; annotations and creation holders identify task storage.",
        },
        "method_count": len(summaries), "attribute_count": len(attributes),
        "attribute_counts": dict(sorted(Counter(row["binding_kind"] for row in attributes).items())),
        "methods": summaries, "attributes": attributes,
        "port_accesses": sorted(port_rows, key=lambda row: (row["attribute"], row["line"], row["column"], row["mode"])),
        "create_task_sites": create_sites, "task_lifecycle_sites": lifecycle_sites,
        "task_factory_delegations": factories, "task_attributes": task_attributes,
        "time_calls": time_sites, "time_call_counts": dict(sorted(Counter(row["function"] for row in time_sites).items())),
        "synchronization_sites": sync_sites,
    }


def external_accesses(root, source):
    found, unresolved = [], []
    for package in ("voice_runtime", "shared"):
        for path in sorted((root / package).rglob("*.py")):
            if path.resolve() == source.resolve():
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for prefix in (("brain",), ("self", "brain"), ("self", "_brain")):
                rows, unknown = accesses(tree, prefix=prefix, private_only=True)
                found.extend({**row, "file": path.relative_to(root).as_posix(), "receiver": ".".join(prefix)} for row in rows)
                unresolved.extend({**row, "file": path.relative_to(root).as_posix(), "receiver": ".".join(prefix)} for row in unknown)
    return sorted(found, key=lambda row: (row["file"], row["line"], row["column"], row["attribute"], row["mode"])), sorted(unresolved, key=lambda row: (row["file"], row["line"], row["column"], row["receiver"]))


def print_plain(document):
    print(f"{document['class']}: {document['method_count']} methods, {document['attribute_count']} root attributes")
    print(json.dumps(document["semantics"], sort_keys=True))
    print("ATTRIBUTE_COUNTS " + json.dumps(document["attribute_counts"], sort_keys=True))
    for method in document["methods"]:
        print(f"\nMETHOD {method['name']} lines={method['line_count']} async={method['is_async']} awaits={method['await_count']}")
        print(json.dumps(method, ensure_ascii=False, sort_keys=True))
    for key in ("attributes", "port_accesses", "external_accesses", "unresolved_external_accesses", "create_task_sites", "task_lifecycle_sites", "task_factory_delegations", "task_attributes", "time_call_counts", "time_calls", "synchronization_sites"):
        print(f"\n{key.upper()}")
        print(json.dumps(document[key], ensure_ascii=False, sort_keys=True))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--source", type=Path, default=Path("voice_runtime/brain.py"))
    parser.add_argument("--class-name", default="ConversationBrain")
    parser.add_argument("--json", action="store_true", help="Print the complete deterministic JSON document")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    source = args.source if args.source.is_absolute() else root / args.source
    source_name = source.relative_to(root).as_posix() if source.is_relative_to(root) else source.name
    document = analyze_source(source.read_text(encoding="utf-8"), source_name, args.class_name)
    document["external_accesses"], document["unresolved_external_accesses"] = external_accesses(root, source)
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print_plain(document)


if __name__ == "__main__":
    main()
