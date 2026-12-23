"""Measure newly written tests against single changes to a trusted implementation."""
import ast
from collections import Counter
import hashlib
from itertools import islice, zip_longest
from pathlib import Path
import tempfile
import time

from .datasets import hidden_tests, public_task, reference_files
from .tools import FileTools, added_tests, file_map, is_test, reject_plugin_injection


MAX_MUTANTS = 20
SWAPS = {
    ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Add: ast.Sub, ast.Sub: ast.Add,
    ast.And: ast.Or, ast.Or: ast.And,
}


def _edits(tree):
    # Comparisons first so small budgets cover common off-by-one errors.
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for index, op in enumerate(node.ops):
                if type(op) in SWAPS:
                    ops = node.ops.copy()
                    ops[index] = SWAPS[type(op)]()
                    yield node, "ops", ops, f"{type(op).__name__}->{type(ops[index]).__name__}"
    for node in ast.walk(tree):
        if isinstance(node, (ast.BinOp, ast.AugAssign, ast.BoolOp)) and type(node.op) in SWAPS:
            new = SWAPS[type(node.op)]()
            yield node, "op", new, f"{type(node.op).__name__}->{type(new).__name__}"
        elif isinstance(node, ast.Constant):
            if type(node.value) is bool:
                yield node, "value", not node.value, "bool"
            elif type(node.value) is int and node.value in (0, 1):
                yield node, "value", 1 - node.value, f"{node.value}->{1 - node.value}"
        elif isinstance(node, ast.Return):
            value = node.value
            if isinstance(value, ast.ListComp) or (
                isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id == "list" and value.args
            ):
                yield node, "value", ast.List(elts=[], ctx=ast.Load()), "return_empty_list"
        elif (isinstance(node, ast.Attribute) and node.attr == "join"
              and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            separator = "" if node.value.value else " "
            yield node, "value", ast.Constant(value=separator), "join_separator"


def _variants(path, source):
    tree = ast.parse(source)
    seen = set()
    for node, field, replacement, operator in _edits(tree):
        original = getattr(node, field)
        try:
            setattr(node, field, replacement)
            code = ast.unparse(tree) + "\n"
        finally:
            setattr(node, field, original)
        digest = hashlib.sha256((path + "\0" + code).encode()).hexdigest()
        if digest not in seen:
            seen.add(digest)
            yield {"id": digest, "path": path, "line": node.lineno, "operator": operator}, code


def mutants(reference, limit):
    """Visit modules in round-robin order, without executing or changing source files."""
    streams = [_variants(p, source) for p, source in sorted(reference.items())
               if p.endswith(".py") and not is_test(p)]
    candidates = (item for group in zip_longest(*streams) for item in group if item is not None)
    yield from islice(candidates, limit)


def _verdict(outcome, expected=None):
    if outcome.timed_out or outcome.error_kind == "timeout":
        return "timeout"
    if outcome.error_kind == "sandbox_error":
        return "sandbox_error"
    # Reject changes in collection, skips, setup errors and incomplete node ID evidence.
    ids = outcome.passed_ids + outcome.failed_ids
    if (not ids or len(ids) != outcome.collected or len(set(ids)) != len(ids)
            or (expected is not None and set(ids) != set(expected.passed_ids))):
        return "invalid"
    if outcome.ok and outcome.passed == outcome.collected:
        return "passed"
    if (not outcome.ok and outcome.error_kind == "failed_tests" and outcome.exit_code == 1
            and outcome.failed_ids):
        return "failed"
    return "invalid"


def evaluate_mutations(manifest, row, workspace, sandbox, limit, timeout):
    if not 1 <= limit <= MAX_MUTANTS:
        raise ValueError(f"变异体数量应为 1 到 {MAX_MUTANTS}")
    started = time.monotonic()
    tests = added_tests(public_task(manifest, row).initial_files, file_map(workspace))
    details = []

    def finish(status):
        counts = Counter(item["outcome"] for item in details)
        valid = counts["killed"] + counts["survived"]
        return {"status": status, "requested": limit, "test_files": sorted(tests),
                "killed": counts["killed"], "survived": counts["survived"], "valid": valid,
                "excluded": len(details) - valid, "counts": dict(counts), "mutants": details,
                "score": counts["killed"] / valid if valid else None, "duration": time.monotonic() - started}

    if not tests:
        return finish("missing_tests")
    try:
        reject_plugin_injection(tests)
    except (ValueError, RecursionError):
        return finish("invalid_tests")
    reference = {path: source for path, source in reference_files(manifest, row).items()
                 if path.endswith(".py") and not is_test(path)}
    hidden = hidden_tests(manifest, row)

    def run(files, suite):
        with tempfile.TemporaryDirectory(prefix="swe-mutation-") as directory:
            root = Path(directory)
            FileTools(root, None).write_files(files)
            return sandbox.run(root, hidden_tests=suite, timeout=timeout)

    # Each suite gets its own container. Never place generated code or public tests
    # alongside the oracle, and never return the oracle's output to the model.
    baseline = run(reference, tests)
    status = _verdict(baseline)
    if status != "passed":
        return finish(status if status in ("timeout", "sandbox_error") else "invalid_tests")
    oracle = run(reference, hidden)
    status = _verdict(oracle)
    if status != "passed":
        return finish(status if status in ("timeout", "sandbox_error") else "invalid_reference")
    for metadata, code in mutants(reference, limit):
        files = {**reference, metadata["path"]: code}
        status = _verdict(run(files, hidden), oracle)
        phase = "oracle"
        if status == "failed":
            phase = "generated"
            status = _verdict(run(files, tests), baseline)
            status = {"failed": "killed", "passed": "survived"}.get(status, status)
        elif status == "passed":
            status = "undetected"
        details.append({**metadata, "phase": phase, "outcome": status})
    if not details:
        return finish("no_mutants")
    scored = any(item["outcome"] in ("killed", "survived") for item in details)
    return finish("completed" if scored else "no_valid_mutants")
