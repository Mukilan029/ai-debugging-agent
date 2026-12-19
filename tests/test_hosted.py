import httpx
import hashlib
import base64
from urllib.parse import parse_qs, urlsplit
from fastapi.testclient import TestClient
from debugagent import database as db, hosting, worker
from debugagent.api import app
from debugagent.agent import Model


def test_cloud(monkeypatch):
    monkeypatch.setattr(hosting, "host", "testserver")
    monkeypatch.setattr(worker, "drain", lambda: None)
    with TestClient(app, base_url="https://testserver") as client:
        assert "Connect OpenRouter" in client.get("/").text
        payload = {"issue": "https://github.com/a/b/issues/1"}
        key = "not-a-real-key"
        headers = {"origin": "https://testserver"}
        assert (
            client.post("/api/runs", json=payload, headers=headers).status_code == 401
        )
        start = client.get("/auth/openrouter/start", follow_redirects=False)
        params = parse_qs(urlsplit(start.headers["location"]).query)

        async def exchange(self, url, json):
            assert url == "https://openrouter.ai/api/v1/auth/keys"
            challenge = (
                base64.urlsafe_b64encode(
                    hashlib.sha256(json["code_verifier"].encode()).digest()
                )
                .decode()
                .rstrip("=")
            )
            assert params["code_challenge"] == [challenge]
            return httpx.Response(
                200, json={"key": key}, request=httpx.Request("POST", url)
            )

        monkeypatch.setattr(httpx.AsyncClient, "post", exchange)
        page = client.get("/auth/openrouter/callback?code=example")
        assert "Disconnect" in page.text and key not in page.text
        res = client.post("/api/runs", json=payload, headers=headers)
        rid = res.json()["id"]
        assert key not in str(db.get(rid))
        assert client.get("/api/runs").json()[0]["id"] == rid
        assert (
            client.post("/api/runs", json=payload, headers=headers).status_code == 429
        )
        client.post("/auth/openrouter/disconnect", headers=headers)
        assert (
            client.post("/api/runs", json=payload, headers=headers).status_code == 401
        )
        client.cookies.clear()
        client.get("/")
        assert client.get("/api/runs").json() == []
        for path in ("", "/events", "/patch", "/report"):
            assert client.get("/api/runs/" + rid + path).status_code == 404
        for path in ("/cancel", "/replay"):
            assert (
                client.post("/api/runs/" + rid + path, headers=headers).status_code
                == 404
            )

        def use(r):
            model = Model(r, lambda: None)
            assert model.key == key and model.model == "openrouter/free"
            assert key not in db.redact(key)

        hosting.process(rid, use)
        assert hosting.active.get() is None and rid not in hosting.pending
        db.query("update runs set status='CANCELLED' where id=:r", r=rid)
