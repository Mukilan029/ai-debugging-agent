"""Optional stdio adapter. One pinned, isolated scratch session per process."""

import json
import tempfile
import time
from pathlib import Path
from typing import Literal

from . import database as db, source, sandbox, verification
from .agent import Registry, Test, Patch


def serve(run_id):
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("Trace")
    meta = json.loads(db.read(run_id, "metadata.json"))
    if db.get(run_id)["status"] != "VERIFIED_FIX":
        raise ValueError("Select a verified run with a cached image")
    deadline = time.monotonic() + 1200

    def check():
        if time.monotonic() > deadline:
            raise TimeoutError("Session expired")

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "source"
        root.mkdir()
        report = db.Report(
            repo="https://github.com/" + meta["repo"], traceback=meta["body"]
        )
        source.ingest(root, report, meta["sha"], check)
        env = sandbox.prepare(root, check, meta["environment"])
        src = dict(source.files(root))
        allowed = set(src) - {
            n.split("::")[0]
            for n in json.loads(db.read(run_id, "baseline.json"))["tests"]
        }
        test_path = root / "debugagent_regression_test.py"
        state = {"log": "", "ready": False}

        def run(scope):
            if scope == "last":
                return state["log"]
            if scope == "baseline" and registry.diff:
                raise ValueError("Restart session for original baseline")
            result = sandbox.execute(
                root,
                env,
                test_path.name if scope == "latest" and test_path.exists() else "",
                check,
            )
            state["log"] = result["log"]
            return state["log"]

        registry = Registry(src, run)

        def call(name, **args):
            check()
            return registry.call(name, args, "").result

        @mcp.tool()
        def list_files() -> str:
            return call("list_files")

        @mcp.tool()
        def read_file(path: str) -> str:
            return call("read_file", path=path)

        @mcp.tool()
        def search_code(query: str) -> str:
            return call("search_code", query=query)

        @mcp.tool()
        def analyze_code(path: str) -> str:
            return call("analyze_code", path=path)

        @mcp.tool()
        def get_diff() -> str:
            return call("get_diff")

        @mcp.tool()
        def get_test_results() -> str:
            return call("get_test_results")

        @mcp.tool()
        def run_tests(scope: Literal["latest", "baseline"]) -> str:
            return call("run_tests", scope=scope)

        @mcp.tool()
        def create_regression_test(test: Test) -> str:
            check()
            if test_path.exists() or test.path not in allowed:
                raise ValueError("Protected path")
            verification.validate(test, src)
            test_path.write_bytes(test.code.encode())
            result = sandbox.execute(root, env, test_path.name, check)
            state["ready"] = not verification.matched(result, test)
            state["log"] = result["log"]
            return state["log"][:4000]

        @mcp.tool()
        def apply_patch(patch: Patch) -> str:
            check()
            if not state["ready"] or registry.diff:
                raise ValueError("Requires reproduced test and clean workspace")
            registry.diff, _ = source.apply(root, patch.diff, allowed)
            return registry.diff

        mcp.run(transport="stdio")
