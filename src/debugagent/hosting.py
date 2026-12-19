"""Single-process hosted mode. No provider keys in SQLite, URLs or cookies."""

import hashlib
import os
import secrets
import time
import re
import threading
from contextvars import ContextVar
from fastapi import HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, SecretStr, Field
from . import database as db

host = os.getenv("TRACE_HOST", "")
providers = {
    "OpenAI": "https://api.openai.com/v1",
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Groq": "https://api.groq.com/openai/v1",
}
pending = {}
lock = threading.Lock()
owner = ContextVar("owner", default=None)
active = ContextVar("active", default=None)


class Credentials(BaseModel):
    provider: str
    model: str = Field(pattern=r"^[a-zA-Z0-9._:/-]{1,150}$")
    key: SecretStr = Field(min_length=8, max_length=512)
    input_price: float = Field(ge=0, lt=100000)
    output_price: float = Field(ge=0, lt=100000)


async def session(request, call_next):
    if not host:
        return await call_next(request)
    cookie = request.cookies.get("__Host-trace", "")
    new = not re.fullmatch("[0-9a-f]{64}", cookie)
    if new:
        cookie = secrets.token_hex(32)
    visitor = hashlib.sha256(cookie.encode()).hexdigest()
    token = owner.set(visitor)
    try:
        if request.method == "POST" and (
            new or request.headers.get("origin") != "https://" + host
        ):
            return PlainTextResponse(
                "Reload the dashboard to establish a secure session.", 403
            )
        match = re.match(r"^/api/runs/([^/]+)", request.url.path)
        if match and not db.query(
            "select id from runs where id=:r and owner=:o", r=match[1], o=visitor
        ):
            return PlainTextResponse("Run unavailable", 404)
        res = await call_next(request)
        if new and request.url.path == "/":
            res.set_cookie(
                "__Host-trace", cookie, secure=True, httponly=True, samesite="strict"
            )
        res.headers["Cache-Control"] = "private, no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return res
    finally:
        owner.reset(token)


def submit(fn, credentials=None):
    if not host:
        with lock:
            marker = owner.set("free" if credentials else None)
            try:
                rid = fn()
            finally:
                owner.reset(marker)
            if credentials:
                pending[rid] = credentials
            return rid
    with lock:
        if not owner.get():
            raise HTTPException(403)
        if db.query(
            "select id from runs where owner=:o and status in ('QUEUED','RUNNING')",
            o=owner.get(),
        ) or db.query(
            "select id from runs where created>:t limit 1 offset 19",
            t=time.time() - 3600,
        ):
            raise HTTPException(429, "Run limit reached. Try again later.")
        rid = fn()
        if credentials:
            pending[rid] = credentials
        return rid


def process(rid, fn):
    with lock:
        c = pending.pop(rid, None)
    token = active.set(c)
    try:
        fn(rid)
    finally:
        active.reset(token)
