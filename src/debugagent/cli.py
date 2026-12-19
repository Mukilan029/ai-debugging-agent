import time
import threading
from pathlib import Path
import typer
import uvicorn
from rich import print_json
from rich.console import Console
from . import database as db, worker

app = typer.Typer()


@app.callback()
def init():
    db.init()


def wait(rid):
    c = Console()
    c.print(rid)
    last = 0
    try:
        while True:
            if not any(t.name == "local-runner" for t in threading.enumerate()):
                threading.Thread(target=worker.drain, name="local-runner").start()
            r = db.get(rid)
            for e in db.rows("events", rid):
                if e["id"] > last:
                    c.print(e["message"], markup=False)
                    last = e["id"]
            if r["finished"]:
                return r
            time.sleep(0.5)
    except KeyboardInterrupt:
        db.cancel(rid)
        raise


@app.command()
def fix(
    issue: str = typer.Argument(""),
    repo: str = "",
    traceback: Path | None = None,
    test: str = "",
):
    wait(
        db.enqueue(
            db.Report(
                issue=issue,
                repo=repo,
                traceback=traceback.read_text("utf8") if traceback else "",
                test=test,
            )
        )
    )


@app.command()
def show(run_id: str):
    print_json(data=dict(run=db.get(run_id), events=db.rows("events", run_id)))


@app.command()
def patch(run_id: str, o: Path = typer.Option(..., "-o")):
    if db.get(run_id)["status"] != "VERIFIED_FIX":
        raise typer.BadParameter("Unverified")
    o.write_bytes(db.read(run_id, "fix.patch").encode())


@app.command()
def cancel(run_id: str):
    db.cancel(run_id)


@app.command()
def replay(run_id: str):
    wait(worker.replay(run_id))


@app.command()
def serve(port: int = 8000):
    uvicorn.run("debugagent.api:app", host="127.0.0.1", port=port)


@app.command()
def benchmark(
    dataset: str = "swe-bench-lite",
    limit: int = 25,
    manifest: Path = Path("benchmarks/tasks.json"),
    results: Path | None = None,
):
    from .benchmark import evaluate

    if dataset != "swe-bench-lite" or not 1 <= limit <= 25:
        raise typer.BadParameter("Expected swe-bench-lite and 1–25 tasks")
    evaluate(manifest, limit, wait, results)


@app.command()
def mcp(run_id: str):
    """Start an optional stdio scratch session."""
    from .mcp_server import serve

    serve(run_id)
