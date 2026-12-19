"""Join two official harness summaries to the latest paired prediction run."""

import json, sys
from pathlib import Path
from debugagent import database as db

db.init()
joined = []
for arm, path in zip(("single", "agent"), sys.argv[1:], strict=True):
    report = json.loads(Path(path).read_text())
    resolved = set(report["resolved_ids"])
    evaluated = (
        resolved
        | set(report["unresolved_ids"])
        | set(report.get("error_ids", []))
        | set(report.get("empty_patch_ids", []))
    )
    for line in Path("benchmarks", arm + ".jsonl").read_text().splitlines():
        task = json.loads(line)["instance_id"]
        if task not in evaluated and json.loads(line)["model_patch"]:
            raise ValueError(f"No decision for {task}")
        row = db.query(
            "select run_id from benchmark_results where json_extract(data,'$.task')=:task and json_extract(data,'$.arm')=:arm order by id desc limit 1",
            task=task,
            arm=arm,
        )[0]
        joined.append(dict(run=row["run_id"], resolved=task in resolved))
Path("benchmarks/results.json").write_text(json.dumps(joined, indent=2))
