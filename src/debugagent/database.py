import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

import sqlalchemy as s
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from filelock import FileLock
from pydantic import BaseModel, model_validator

load_dotenv(Path.cwd() / ".env")
home = Path(os.getenv("DEBUGAGENT_HOME", ".debugagent")).resolve()
home.mkdir(parents=True, exist_ok=True)
engine = s.create_engine(
    s.URL.create("sqlite", database=str(home / "runs.db")), connect_args={"timeout": 20}
)


@s.event.listens_for(engine, "connect")
def configure(db, _):
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")


def init():
    with FileLock(str(home / "schema.lock")):
        cfg = Config()
        cfg.set_main_option(
            "script_location", str(Path(__file__).parent / "migrations")
        )
        with engine.begin() as c:
            cfg.attributes["connection"] = c
            command.upgrade(cfg, "head")


def query(sql, **kw):
    with engine.begin() as c:
        r = c.execute(s.text(sql), kw)
        return [dict(x) for x in r.mappings()] if r.returns_rows else []


def redact(value):
    t = str(value)
    from .hosting import active

    if active.get():
        t = t.replace(active.get().key.get_secret_value(), "[hidden]")
    for key in ("OPENAI_API_KEY", "GITHUB_TOKEN"):
        if os.getenv(key):
            t = t.replace(os.environ[key], "[hidden]")
    t = re.sub(
        r'(?i)(password|secret|token|api[_-]?key|authorization)(["\x27]?\s*[:=]\s*)[^\n,}]+',
        r"\1\2[hidden]",
        t,
    )
    return re.sub(
        r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-|AKIA)[\w-]{12,}|bearer\s+\S+|https?://[^/\s]+@",
        "[hidden]",
        t,
    )


def record(table, rid, **data):
    assert table in [
        "events",
        "artifacts",
        "model_usage",
        "findings",
        "fix_attempts",
        "test_runs",
        "environments",
        "repositories",
        "benchmark_results",
    ]
    query(
        f"insert into {table}(run_id,ts,data) values(:r,:t,:d)",
        r=rid,
        t=time.time(),
        d=json.dumps(data),
    )


def rows(table, rid):
    return [
        dict(id=x["id"], ts=x["ts"], **json.loads(x["data"]))
        for x in query(f"select * from {table} where run_id=:r order by id", r=rid)
    ]


def event(rid, msg):
    record("events", rid, message=redact(msg)[:3000])


def get(rid):
    r = query("select * from runs where id=:r", r=rid)
    if not r:
        raise KeyError(rid)
    return r[0]


def save(rid, name, data):
    path = home / "artifacts" / rid / name
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (data if isinstance(data, str) else json.dumps(data, indent=2)).encode()
    path.write_bytes(content)
    record("artifacts", rid, name=name, sha256=hashlib.sha256(content).hexdigest())


def read(rid, name):
    digest = {x["name"]: x["sha256"] for x in rows("artifacts", rid)}[name]
    b = (home / "artifacts" / rid / name).read_bytes()
    if hashlib.sha256(b).hexdigest() != digest:
        raise ValueError("Evidence integrity mismatch")
    return b.decode()


class Report(BaseModel, extra="forbid"):
    issue: str = ""
    repo: str = ""
    traceback: str = ""
    test: str = ""

    @model_validator(mode="after")
    def valid(self):
        self.issue = self.issue.strip().rstrip("/")
        self.repo = self.repo.strip().rstrip("/").removesuffix(".git")
        if (
            self.issue
            and "/issues/" not in self.issue
            and not (self.repo or self.test or self.traceback)
        ):
            self.repo, self.issue = self.issue.removesuffix(".git"), ""
        if any(
            segment in (".", "..") for segment in (self.issue or self.repo).split("/")
        ):
            raise ValueError("Invalid repository path")
        base = r"https://github\.com/[\w-]+/[\w.-]+"
        if (
            self.issue
            and re.fullmatch(base + r"/issues/[1-9]\d*", self.issue)
            and not (self.repo or self.traceback or self.test)
        ):
            return self
        if (
            self.issue
            or not re.fullmatch(base, self.repo)
            or (self.test and self.traceback.strip())
            or len(self.traceback) > 50000
        ):
            raise ValueError(
                "Use https://github.com/owner/repo or a link ending in /issues/123. Provide at most one traceback or test ID."
            )
        if self.test and (
            not re.fullmatch(r"[\w/.-]+\.py(::[\w.\[\]-]+)+", self.test)
            or ".." in self.test
            or self.test.startswith(("/", "-"))
        ):
            raise ValueError("Invalid pytest node ID")
        self.traceback = redact(self.traceback)
        return self


def enqueue(report, parent=None, sha="", arm="agent"):
    from .hosting import owner

    rid = uuid.uuid4().hex
    query(
        "insert into runs(id,created,status,input,parent,sha,arm,owner) values(:r,:t,'QUEUED',:i,:p,:s,:a,:owner)",
        owner=owner.get(),
        r=rid,
        t=time.time(),
        i=report.model_dump_json(),
        p=parent,
        s=sha,
        a=arm,
    )
    return rid


def cancel(rid):
    get(rid)
    query(
        "update runs set cancelled=1 where id=:r and status in ('QUEUED','RUNNING')",
        r=rid,
    )
