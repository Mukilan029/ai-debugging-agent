from fastapi.testclient import TestClient
from debugagent.api import app
from debugagent import database as db, hosting, openrouter, worker, source, chat


def test_repository_chat(monkeypatch):
    monkeypatch.setattr(worker, "drain", lambda: None)
    with TestClient(app) as client:
        rid = db.enqueue(db.Report(repo="https://github.com/example/cart"))
        url = f"/api/runs/{rid}/chat"

        def ask(q):
            return client.post(url, json={"question": q})

        assert ask("test").status_code == 409
        db.query(
            "update runs set status='UNREPRODUCED',finished=1,sha='abc' where id=:r",
            r=rid,
        )
        db.record("test_runs", rid, label="baseline")
        db.save(
            rid,
            "baseline.json",
            {
                "tests": {
                    "test_cart.py::test_sum": "passed",
                    "test_cart.py::test_tax": "skipped",
                }
            },
        )
        db.save(rid, "metadata.json", {"repo": "example/cart"})
        assert "1 skipped" in ask("Summarize tests").json()["answer"]
        assert "No patch" in ask("Show the patch").json()["answer"]

        def ingest(root, report, sha, check):
            assert sha == "abc"
            (root / "cart.py").write_text("def total(): return 5")

        monkeypatch.setattr(source, "ingest", ingest)
        assert "cart.py" in ask("Explain total").json()["answer"]
        creds = hosting.Credentials(
            provider="OpenRouter",
            key="fixture-secret",
            model="openrouter/free",
            input_price=0,
            output_price=0,
        )
        monkeypatch.setattr(openrouter, "connected", lambda req: creds)

        def post(url, **kwargs):
            payload = kwargs["json"]
            assert payload["model"] == "openrouter/free" and "tools" not in payload
            assert "cart.py" in payload["messages"][1]["content"]
            return chat.httpx.Response(
                200,
                request=chat.httpx.Request("POST", url),
                json={"choices": [{"message": {"content": "The total is 5."}}]},
            )

        monkeypatch.setattr(chat.httpx, "post", post)
        assert ask("Explain total").json()["answer"] == "The total is 5."

    def limited(url, **kwargs):
        assert kwargs["json"]["model"] == "openrouter/free"
        assert all(x == 0 for x in kwargs["json"]["provider"]["max_price"].values())
        return chat.httpx.Response(429, request=chat.httpx.Request("POST", url))

    monkeypatch.setattr(chat.httpx, "post", limited)
    result = ask("Explain total").json()
    assert "rate limit" in result["answer"] and "cart.py" in result["answer"]

    def documented(root, report, sha, check):
        (root / "README.md").write_text(
            "# Example\n\nThis repository calculates the total of a shopping cart."
        )

    monkeypatch.setattr(source, "ingest", documented)
    result = ask("what is thisd proj about?").json()
    assert "rate limit" in result["answer"]

    def ai(url, **kwargs):
        payload = kwargs["json"]
        assert payload["model"] == "openrouter/free"
        return chat.httpx.Response(
            200,
            request=chat.httpx.Request("POST", url),
            json={"choices": [{"message": {"content": "An AI explanation."}}]},
        )

    monkeypatch.setattr(chat.httpx, "post", ai)
    assert ask("What is this project about?").json()["answer"] == "An AI explanation."
    assert (
        client.post("/api/chat", json={"question": "What is recursion?"}).json()[
            "answer"
        ]
        == "An AI explanation."
    )
