import ast
import re

from .agent import Stop
from .source import protected


def validate(test, source):
    if test.path not in source or protected(test.path):
        raise Stop("INVALID_REPRODUCTION")
    try:
        tree = ast.parse(test.code)
    except SyntaxError:
        raise Stop("INVALID_REPRODUCTION")
    for n in ast.walk(tree):
        if isinstance(n, ast.Assert) and (
            isinstance(n.test, ast.Constant)
            or not any(isinstance(x, (ast.Name, ast.Call)) for x in ast.walk(n.test))
        ):
            raise Stop("INVALID_REPRODUCTION")
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in (
            "skip",
            "xfail",
            "fail",
        ):
            raise Stop("INVALID_REPRODUCTION")


def matched(before, test):
    if before["errors"] or before["rc"] not in (0, 1) or len(before["tests"]) != 1:
        return "INVALID_REPRODUCTION"
    if before["rc"] == 0:
        return "UNREPRODUCED" if passed(before) else "INVALID_REPRODUCTION"
    reason = before["reason"]
    if test.expected.strip().lower() in (
        "assert",
        "assertionerror",
        "error",
        "exception",
    ):
        return "INVALID_REPRODUCTION"
    if (
        list(before["tests"].values()) != ["failed"]
        or not before["coverage"].get(test.path)
        or re.search(
            r"ImportError|ModuleNotFoundError|SyntaxError|NameError|IndentationError",
            reason,
        )
        or not any(
            test.expected in line
            for line in reason.splitlines()
            if line.lstrip().startswith(("E ", "E\t"))
        )
    ):
        return "INVALID_REPRODUCTION"
    return None


def passed(x):
    return x["rc"] == 0 and not x["errors"] and list(x["tests"].values()) == ["passed"]


def classify(base, after, repeats, full, checks):
    checks["passes_after"] = passed(after)
    checks["stable"] = len(repeats) == 3 and all(map(passed, repeats))
    checks["suite_complete"] = (
        full["rc"] in (0, 1)
        and not full["errors"]
        and all(
            full["tests"].get(k) == "passed"
            for k, v in base["tests"].items()
            if v == "passed"
        )
        and not any(
            v == "failed" and base["tests"].get(k) != "failed"
            for k, v in full["tests"].items()
        )
    )
    if passed(after) and any(
        full["tests"].get(k, "passed") != "passed" for k in after["tests"]
    ):
        return "FLAKY"
    if any((x["tests"], x["rc"]) != (after["tests"], after["rc"]) for x in repeats):
        return "FLAKY"
    if not checks["passes_after"]:
        return "REPAIR_UNSUCCESSFUL"
    if not checks["suite_complete"]:
        return "REGRESSION_INTRODUCED"
    return "VERIFIED_FIX" if all(checks.values()) else "REPAIR_UNSUCCESSFUL"
