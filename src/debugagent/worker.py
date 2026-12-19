import hashlib
import httpx
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from filelock import FileLock, Timeout

from . import database as db
from . import sandbox, source
from . import verification as verify
from .agent import Model, Patch, Registry, Stop, Test


def replay(rid):
    r = db.get(rid)
    for n in ["metadata.json", "regression_test.py", "fix.patch"]:
        db.read(rid, n)
    return db.enqueue(db.Report.model_validate_json(r["input"]), rid, r["sha"])


def run(rid):
    r = db.get(rid)
    parent = r["parent"]
    start = time.time()
    checks = {}
    meta = dict(
        model=os.getenv("MODEL", ""),
        settings={
            k: os.getenv(k, v)
            for k, v in dict(
                MAX_SECONDS="1200", MAX_COST="2", MAX_TOKENS="100000", ATTEMPTS="3"
            ).items()
        },
    )

    def log(msg):
        db.event(rid, msg)

    def save(name, value):
        db.save(rid, name, value)

    def check():
        row = db.get(rid)
        if row["cancelled"]:
            raise Stop("CANCELLED")
        if (
            time.time() - start > float(meta["settings"]["MAX_SECONDS"])
            or row["cost"] > float(meta["settings"]["MAX_COST"])
            or row["tokens"] > int(meta["settings"]["MAX_TOKENS"])
        ):
            raise Stop("BUDGET_EXCEEDED")

    stage = "Docker startup"

    def pipeline(tmp):
        nonlocal stage
        check()
        if not shutil.which("docker"):
            raise RuntimeError(
                "Docker unavailable. Install Docker Desktop in Linux container mode."
            )
        original = tmp / "original"
        original.mkdir()
        report = db.Report.model_validate_json(r["input"])
        stage = "Repository download"
        log("Pinning public repository")
        previous = json.loads(db.read(parent, "metadata.json")) if parent else {}
        repo, sha, body = source.ingest(
            original,
            report
            if not parent
            else db.Report(
                repo="https://github.com/" + previous["repo"],
                traceback=previous["body"],
            ),
            r["sha"],
            check,
            meta.setdefault("download", {}),
        )
        stats = meta["download"]
        if stats:
            stats["message"] = (
                f"Downloaded {stats['downloaded']} files. Skipped {stats['skipped']} assets ({stats['bytes_skipped'] / 1e6:.1f} MB): {', '.join(stats['extensions'])}. Tests requiring those files may be incomplete."
            )
            log(stats["message"])
        auto = not (report.issue or report.traceback.strip() or report.test)
        if auto:
            body = "Run the repository test suite and investigate the first failure."
            log(body)
        meta.update(repo=repo, sha=sha, body=body)
        db.query("update runs set sha=:s where id=:r", s=sha, r=rid)
        db.record("repositories", rid, repo=repo, sha=sha)
        src = dict(source.files(original))
        if not src:
            raise ValueError("No Python source")
        stage = "Model configuration"
        model = None if parent or r["arm"] == "baseline" else Model(rid, check)
        if model:
            meta["model"] = model.model
            meta["prices_per_token"] = model.prices
        if r["arm"] in ("agent", "baseline"):
            log("Preparing dependencies")
        current = original
        latest = ""
        target = "debugagent_regression_test.py"

        def execute(label, node="", directory=None):
            nonlocal latest
            log("pytest · " + label)
            x = sandbox.execute(directory or current, env, node, check)
            check()
            latest = db.redact(x["log"])
            save(label + ".log", latest)
            log(latest[-1200:] or "pytest completed")
            db.record(
                "test_runs",
                rid,
                label=label,
                rc=x["rc"],
                count=len(x["tests"]),
                errors=len(x["errors"]),
            )
            save(label + ".json", {k: v for k, v in x.items() if k != "log"})
            return x

        def tool(scope):
            if scope == "last":
                return latest
            return execute(
                "probe",
                report.test
                if scope == "baseline"
                else (target if (current / target).exists() else ""),
                original if scope == "baseline" else current,
            )["log"]

        registry = Registry(src, tool)
        if r["arm"] in ("agent", "baseline"):
            stage = "Dependency installation"
            requirements = original / "requirements.txt"
            lines = (
                set(requirements.read_text("utf8").splitlines())
                if requirements.is_file()
                else set()
            )
            if (
                stats
                and auto
                and {"tensorflow==2.15.0", "opencv-python==4.9.0.80", "numpy<2.0.0"}
                <= lines
                and not parent
            ):
                meta["profile"] = (
                    "Lightweight vision tests using NumPy and headless OpenCV. TensorFlow 2.15 cannot install on Python 3.12. Training, camera hardware and actual model inference are not validated."
                )
                log(meta["profile"])
                env = sandbox.prepare(original, check, vision_tests=True)
                env["profile"] = meta["profile"]
            else:
                env = sandbox.prepare(original, check, previous.get("environment"))
                if env.get("profile"):
                    meta["profile"] = env["profile"]
            stage = "Test execution"
            meta["environment"] = env
            db.record("environments", rid, **env)
            base = execute("baseline")
            if base["rc"] not in (0, 1) or base["errors"] or not base["tests"]:
                raise RuntimeError(
                    "pytest could not complete collection. Check the baseline log for missing dependencies or configuration."
                )
            if auto:
                failures = [k for k, v in base["tests"].items() if v == "failed"]
                if not failures:
                    log(
                        f"No failing tests among {len(base['tests'])} collected tests. Supply a specific issue or traceback to investigate other behavior."
                    )
                    return "UNREPRODUCED"
                report.test = failures[0]
                if report.test.startswith(("-", "@", "/")) or ".." in report.test.split(
                    "::"
                )[0].split("/"):
                    raise ValueError("Unsupported pytest path")
                log(f"{len(failures)} failing tests. Investigating {report.test}")
                if r["arm"] == "baseline":
                    log(
                        f"{len(failures)} of {len(base['tests'])} tests failed. Connect OpenRouter and run again to investigate {report.test}."
                    )
                    return "TESTS_FAILED"
                body += " " + report.test
                meta["body"] = body
            collected = {node.split("::")[0] for node in base["tests"]}
            allowed = set(src) - collected
            if report.test:
                if report.test not in base["tests"]:
                    raise ValueError("Test ID not collected")
                if base["tests"][report.test] != "failed":
                    return "UNREPRODUCED"
                body += "\n" + execute("reported", report.test)["log"][-3000:]
        stage = "Code analysis and repair"
        context, stats = source.localize(
            src, body, int(os.getenv("CONTEXT_TOKENS", "6000"))
        )
        meta["retrieval"] = stats
        context = body + "\n" + context
        log(f"Selected {stats['selected']} of {stats['indexed']} files")
        if r["arm"] == "single":
            patch = model.ask(registry, "apply_patch", context, True)
            try:
                diff, _ = source.apply(original, patch.diff, src)
            except (ValueError, IndexError):
                return "REPAIR_UNSUCCESSFUL"
            save("fix.patch", diff)
            return "GENERATED"
        test = (
            Test(**previous["test"], code=db.read(parent, "regression_test.py"))
            if parent
            else model.ask(registry, "create_regression_test", context)
        )
        if (
            any(
                db.redact(x) != x
                for x in (test.code, test.path, test.cause, test.expected)
            )
            or test.path in collected
        ):
            raise Stop("INVALID_REPRODUCTION")
        meta["test"] = json.loads(test.model_dump_json(exclude={"code"}))
        db.record("findings", rid, cause=db.redact(test.cause), path=test.path)
        save("regression_test.py", test.code)
        verify.validate(test, src)
        if (original / target).exists():
            raise ValueError("Test name collision")
        (original / target).write_bytes(test.code.encode())
        before = execute("before", target)
        save("coverage.json", before["coverage"])
        reason = verify.matched(before, test)
        checks["fails_before"] = before["rc"] == 1
        checks["expected_failure"] = not reason
        checks["target_covered"] = bool(before["coverage"].get(test.path))
        if reason:
            return reason

        def frozen(root):
            return {
                p.relative_to(root).as_posix(): hashlib.sha256(
                    p.read_bytes()
                ).hexdigest()
                for p in root.rglob("*")
                if p.is_file()
                and (
                    p.relative_to(root).as_posix() in collected
                    or source.protected(p.relative_to(root).as_posix())
                )
            }

        hashes = frozen(original)
        meta["test_hash"] = hashes[target]
        context += "\nFrozen test:\n" + test.code + "\nFailure:\n" + latest[-2500:]
        feedback = ""
        outcome = "REPAIR_UNSUCCESSFUL"
        for i in range(
            1, 2 if parent else min(3, int(meta["settings"]["ATTEMPTS"])) + 1
        ):
            check()
            log(f"Repair attempt {i}")
            patch = (
                Patch(diff=db.read(parent, "fix.patch"), cause="Replay")
                if parent
                else model.ask(registry, "apply_patch", context + feedback)
            )
            current = tmp / f"try{i}"
            shutil.copytree(original, current)
            try:
                diff, paths = source.apply(current, patch.diff, allowed)
            except (ValueError, IndexError) as e:
                feedback = (
                    f"\nRejected patch: {e}. Return an exact diff against the original."
                )
                log(feedback)
                db.record("fix_attempts", rid, attempt=i, error=str(e))
                continue
            registry.diff = diff
            save(f"attempt{i}.patch", diff)
            save("fix.patch", diff)
            checks["allowed_paths"] = True
            after = execute(f"after{i}", target)
            save("after.log", after["log"])
            repeats = [execute(f"repeat{i}_{j}", target) for j in range(3)]
            full = execute(f"suite{i}")
            checks["protected_files"] = hashes == frozen(current)
            checks["regression_integrity"] = (
                hashlib.sha256((current / target).read_bytes()).hexdigest()
                == hashes[target]
            )
            checks["production_covered"] = bool(
                after["coverage"].get(test.path)
            ) and any(after["coverage"].get(p) for p in paths)
            if report.test:
                checks["reported_test_fixed"] = (
                    full["tests"].get(report.test) == "passed"
                )
            outcome = verify.classify(base, after, repeats, full, checks)
            db.record(
                "fix_attempts",
                rid,
                attempt=i,
                outcome=outcome,
                cause=db.redact(patch.cause),
                paths=paths,
            )
            feedback = (
                f"\nPrevious patch:\n{diff}\n{outcome}\n"
                + after["log"][-1400:]
                + full["log"][-1800:]
            )
            if outcome == "FLAKY":
                return outcome
            if outcome == "VERIFIED_FIX":
                if model:
                    log("Independent advisory review")
                    try:
                        meta["review"] = model.review(context + diff)
                    except (ValueError, KeyError, httpx.HTTPError) as exc:
                        meta["review"] = "Advisory unavailable: " + type(exc).__name__
                        log(meta["review"])
                check()
                return outcome
            shutil.rmtree(current)
            current = original
        return outcome

    try:
        with tempfile.TemporaryDirectory() as temp:
            outcome = pipeline(Path(temp))
    except Stop as e:
        outcome = str(e)
    except Exception as e:
        reason = db.redact(str(e))[-1300:]
        if isinstance(e, httpx.HTTPError):
            reason = (
                "GitHub or model request failed. Check the URL, access limits and connectivity. "
                + reason
            )
        if "No Python source" in reason:
            reason = "No Python source found. Select a Python repository containing pytest tests."
        if "Download limit" in reason:
            reason = "Repository archive exceeds the 60 MB limit. Use a source-only revision."
        meta["error"] = f"{stage} failed. {reason}"
        log(meta["error"])
        outcome = "ENVIRONMENT_ERROR"
    log(outcome)
    row = db.get(rid)
    save("verification.json", dict(outcome=outcome, checks=checks))
    save("metadata.json", meta)
    save(
        "usage.json",
        dict(
            cost=row["cost"],
            tokens=row["tokens"],
            seconds=time.time() - start,
            calls=db.rows("model_usage", rid),
        ),
    )
    save("events.jsonl", "\n".join(json.dumps(x) for x in db.rows("events", rid)))
    save(
        "report.md",
        f"# {outcome}\n\nRun {rid} · {row['sha']} · {row['tokens']} tokens · USD {row['cost']:.5f}\n\n"
        + "\n".join(f"- [{'x' if v else ' '}] {k}" for k, v in checks.items())
        + "\n\n"
        + db.redact(meta.get("test", {}).get("cause", ""))
        + "\n\n"
        + meta.get("review", "")
        + "\n\n"
        + "\n".join(x["message"] for x in db.rows("events", rid)),
    )
    db.query(
        "update runs set status=:s, finished=:t where id=:r",
        s=outcome,
        t=time.time(),
        r=rid,
    )


def drain():
    try:
        with FileLock(str(db.home / "worker.lock"), timeout=0):
            for row in db.query("select id from runs where status='RUNNING'"):
                db.event(row["id"], "Interrupted worker")
                db.query(
                    "update runs set status='ENVIRONMENT_ERROR',finished=:t where id=:r",
                    t=time.time(),
                    r=row["id"],
                )
            while jobs := db.query(
                "select id from runs where status='QUEUED' order by created limit 1"
            ):
                rid = jobs[0]["id"]
                db.query(
                    "update runs set status='RUNNING',started=:t where id=:r",
                    t=time.time(),
                    r=rid,
                )
                from .hosting import process

                process(rid, run)
    except Timeout:
        pass
