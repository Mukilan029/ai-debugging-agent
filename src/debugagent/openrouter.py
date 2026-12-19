"""OpenRouter PKCE. Browser cookies contain opaque handles only."""

import base64
import hashlib
import secrets
import time
import asyncio
from urllib.parse import urlencode
import httpx
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import RedirectResponse
from . import hosting

router = APIRouter(prefix="/auth/openrouter")
sessions = {}


def cookie():
    return "__Host-trace-ai" if hosting.host else "trace-ai"


def remember(response, value, ttl):
    token = secrets.token_urlsafe(32)
    sessions[token] = (time.monotonic() + ttl, value)
    response.set_cookie(
        cookie(),
        token,
        secure=bool(hosting.host),
        httponly=True,
        samesite="lax",
        max_age=ttl,
    )


def lookup(request, remove=False):
    token = request.cookies.get(cookie())
    entry = sessions.pop(token, None) if remove else sessions.get(token)
    if entry and entry[0] > time.monotonic():
        return entry[1]


async def cleanup():
    while True:
        for k, (expiry, _) in list(sessions.items()):
            if expiry <= time.monotonic():
                sessions.pop(k, None)
        await asyncio.sleep(30)


def connected(request):
    c = lookup(request)
    return c if isinstance(c, hosting.Credentials) else None


def redirect(url):
    return RedirectResponse(
        url,
        303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.get("/start")
async def start(request: Request):
    if len(sessions) >= 1000:
        raise HTTPException(429, "Try again later")
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    origin = (
        "https://" + hosting.host if hosting.host else str(request.base_url).rstrip("/")
    )
    params = urlencode(
        dict(
            callback_url=origin + "/auth/openrouter/callback",
            code_challenge=challenge,
            code_challenge_method="S256",
        )
    )
    res = redirect("https://openrouter.ai/auth?" + params)
    remember(res, verifier, 600)
    return res


@router.get("/callback")
async def callback(request: Request, code: str = ""):
    verifier = lookup(request, True)
    if not isinstance(verifier, str) or not code:
        return redirect("/?auth=failed")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                "https://openrouter.ai/api/v1/auth/keys",
                json=dict(
                    code=code, code_verifier=verifier, code_challenge_method="S256"
                ),
            )
            key = r.raise_for_status().json()["key"]
            c = hosting.Credentials(
                provider="OpenRouter",
                model="openrouter/free",
                key=key,
                input_price=0,
                output_price=0,
            )
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return redirect("/?auth=failed")
    res = redirect("/")
    remember(res, c, 3600)
    return res


@router.post("/disconnect")
async def disconnect(request: Request):
    lookup(request, True)
    res = redirect("/")
    res.delete_cookie(cookie(), secure=bool(hosting.host), httponly=True)
    return res
