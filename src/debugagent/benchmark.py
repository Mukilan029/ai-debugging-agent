import json
import shutil
import os
from pathlib import Path
from . import database as db


def evaluate(manifest, limit, wait, results):
    tasks = json.loads(manifest.read_text())[:limit]
    if results:
        for row in json.loads(results.read_text()):
            db.query(
                "update benchmark_results set data=json_set(data,'$.resolved',:v) where run_id=:r",
                r=row["run"],
                v=int(row["resolved"]),
            )
        return
    if (
        not 0
        < float(os.getenv("MAX_COST", "2")) * len(tasks) * 2
        <= float(os.getenv("BENCHMARK_USD", "0"))
    ):
        raise ValueError(
            "Set BENCHMARK_USD to cover both arms at the configured run cap"
        )
    if not all(
        os.getenv(k)
        for k in ("OPENAI_API_KEY", "MODEL", "INPUT_USD_PER_M", "OUTPUT_USD_PER_M")
    ):
        raise ValueError("Missing model or pricing")
    if not shutil.which("docker"):
        raise RuntimeError("Benchmark requires Docker")
    for arm in ("single", "agent"):
        path = Path("benchmarks") / (arm + ".jsonl")
        with path.open("w") as out:
            for t in tasks:
                rid = db.enqueue(
                    db.Report(
                        repo="https://github.com/" + t["repo"],
                        traceback=t["problem_statement"],
                    ),
                    sha=t["base_commit"],
                    arm=arm,
                )
                r = wait(rid)
                try:
                    patch = db.read(rid, "fix.patch")
                except KeyError:
                    patch = ""
                item = dict(
                    instance_id=t["instance_id"],
                    model_patch=patch,
                    model_name_or_path=arm,
                )
                print(json.dumps(item), file=out, flush=True)
                db.record(
                    "benchmark_results",
                    rid,
                    task=t["instance_id"],
                    arm=arm,
                    run=rid,
                    cost=r["cost"],
                    seconds=r["finished"] - r["started"],
                    status=r["status"],
                    resolved=None,
                )
