import asyncio
from .chat import ask, general
import json
import os
import shutil
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware
from . import database as db, worker, hosting, openrouter

web = Path(__file__).parent / "web"
templates = Jinja2Templates(directory=web)


@asynccontextmanager
async def lifespan(app):
    db.init()
    stop = threading.Event()

    def poll():
        while not stop.wait(0.4):
            worker.drain()

    t = threading.Thread(target=poll, daemon=True)
    t.start()
    cleanup = asyncio.create_task(openrouter.cleanup())
    yield
    cleanup.cancel()
    stop.set()
    t.join(timeout=1)


app = FastAPI(lifespan=lifespan)
app.include_router(openrouter.router)
app.middleware("http")(hosting.session)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[hosting.host]
    if hosting.host
    else ["localhost", "127.0.0.1", "testserver"],
)
app.mount("/static", StaticFiles(directory=web), name="static")


@app.middleware("http")
async def local(req: Request, next):
    if req.method == "POST" and (
        req.headers.get("origin", str(req.base_url).rstrip("/"))
        != str(req.base_url).rstrip("/")
        or req.headers.get("sec-fetch-site") == "cross-site"
    ):
        return PlainTextResponse("Origin rejected", 403)
    return await next(req)


@app.exception_handler(KeyError)
async def missing(request, e):
    return PlainTextResponse("Run or evidence unavailable", 404)


@app.get("/")
def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "hosted": bool(hosting.host),
            "providers": hosting.providers,
            "connected": bool(openrouter.connected(request)),
        },
    )


@app.get("/api/health")
def health():
    return {
        "docker": bool(shutil.which("docker")),
        "model": bool(hosting.host)
        or all(
            os.getenv(k)
            for k in ["MODEL", "OPENAI_API_KEY", "INPUT_USD_PER_M", "OUTPUT_USD_PER_M"]
        ),
    }


@app.get("/api/runs")
def runs():
    if hosting.host:
        return db.query(
            "select * from runs where owner=:o order by created desc",
            o=hosting.owner.get(),
        )
    return db.query("select * from runs order by created desc")


@app.post("/api/runs")
def create(report: db.Report, request: Request):
    c = openrouter.connected(request)
    if (
        not hosting.host
        and not c
        and request.headers.get("x-trace-free")
        and report.repo
        and not (report.test or report.traceback)
    ):
        return {"id": db.enqueue(report, arm="baseline")}
    if (
        hosting.host
        or os.getenv("TRACE_DESKTOP")
        or request.headers.get("x-trace-free")
    ) and not c:
        raise HTTPException(401, "Reconnect OpenRouter to use a free model.")
    return {"id": hosting.submit(lambda: db.enqueue(report), c)}


@app.get("/api/runs/{rid}")
def show(rid: str):
    r = db.get(rid)
    data = {
        k: db.read(rid, k)
        for k in {x["name"] for x in db.rows("artifacts", rid)}
        if k
        in (
            "before.log",
            "after.log",
            "fix.patch",
            "verification.json",
            "metadata.json",
            "regression_test.py",
        )
    }
    return dict(
        **r,
        evidence=data,
        events=db.rows("events", rid),
        attempts=db.rows("fix_attempts", rid),
        test_runs=db.rows("test_runs", rid),
        findings=db.rows("findings", rid),
    )


@app.post("/api/runs/{rid}/cancel")
def cancel(rid: str):
    db.cancel(rid)
    return {"id": rid}


@app.post("/api/runs/{rid}/replay")
def replay(rid: str):
    return {"id": hosting.submit(lambda: worker.replay(rid))}


@app.get("/api/runs/{rid}/patch")
def patch(rid: str):
    if db.get(rid)["status"] != "VERIFIED_FIX":
        raise HTTPException(409, "Unverified patch")
    return PlainTextResponse(
        db.read(rid, "fix.patch"),
        headers={"Content-Disposition": "attachment; filename=fix.patch"},
    )


@app.get("/api/runs/{rid}/report")
def report(rid: str):
    return PlainTextResponse(db.read(rid, "report.md"))


@app.get("/api/runs/{rid}/events")
def events(rid: str, request: Request, after: int = 0):
    db.get(rid)

    async def stream(last):
        while True:
            done = db.get(rid)["finished"]
            for e in db.rows("events", rid):
                if e["id"] > last:
                    last = e["id"]
                    yield f"id: {last}\ndata: {json.dumps(e)}\n\n"
            if done:
                yield "event: complete\ndata: {}\n\n"
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(int(request.headers.get("last-event-id", after))),
        media_type="text/event-stream",
    )


@app.get("/api/benchmarks")
def benchmarks():
    if hosting.host:
        return []
    return [
        json.loads(r["data"])
        for r in db.query("select data from benchmark_results order by id desc")
    ]


@app.get("/ready", response_class=PlainTextResponse)
def ready():
    h = health()
    return "Local worker · " + (
        "Ready"
        if all(h.values())
        else "Configure " + " and ".join(k for k, v in h.items() if not v)
    )


app.post("/api/runs/{rid}/chat")(ask)

app.post("/api/chat")(general)
