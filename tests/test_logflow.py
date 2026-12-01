import os
import time
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from logflow import api
from logflow.queue import GROUP, Queue, handle
from logflow.rag import INCIDENTS, analyze


@pytest.fixture
def queue(monkeypatch):
    if not os.getenv("REDIS_URL"):
        pytest.skip("Set REDIS_URL for real Redis integration tests.")
    queue = Queue(f"test-{uuid4().hex}")
    queue.ensure_group()
    monkeypatch.setattr(api, "queue", queue)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    yield queue
    queue.redis.delete(queue.input, queue.output, queue.dead)


def process(queue):
    batches = queue.redis.xreadgroup(GROUP, "test-worker", {queue.input: ">"}, count=100)
    for _, entries in batches:
        for entry_id, event in entries:
            handle(queue, entry_id, event, 0)
    return bool(batches)


def test_demo_retry_dead_letter_and_api(queue):
    with TestClient(api.app) as client:
        assert client.get("/").status_code == 200
        assert client.post("/api/demo").status_code == 202
        assert client.post("/api/events", json={"service": "svc", "level": "BAD", "message": "x"}).status_code == 422
        while process(queue):
            pass
        state = client.get("/api/dashboard").json()
        assert (state["processed"], state["dead_letter"]) == (5, 1)
        assert state["dead_events"][0]["attempt"] == "3"
        assert next(row for row in state["events"] if "retry example" in row["message"])["attempt"] == "2"
        answer = client.post("/api/analyze", json={"question": "Why did the database connection pool exhaust?"}).json()
        assert "Connection pool saturation" in answer["summary"]
        assert "[" + answer["evidence"][0]["id"] + "]" in answer["summary"]


def test_pending_recovery_does_not_publish_twice(queue):
    queue.publish("database", "INFO", "Sample event")
    _, entries = queue.redis.xreadgroup(GROUP, "lost-worker", {queue.input: ">"})[0]
    entry_id, pending = entries[0]
    time.sleep(0.005)
    recovered = queue.redis.xautoclaim(queue.input, GROUP, "new-worker", 1)[1]
    assert recovered == [(entry_id, pending)]
    handle(queue, entry_id, pending, 0)
    handle(queue, entry_id, pending, 0)
    assert queue.redis.xlen(queue.output) == 1
    assert queue.redis.xpending(queue.input, GROUP)["pending"] == 0


def test_retrieval_abstains_on_unrelated_evidence():
    key, service, message, _, _ = INCIDENTS[0]
    result = analyze("rhythm percussion", [{"event_id": key, "service": service, "message": message}])
    assert result["evidence"] == []
    assert result["summary"] == "Insufficient matching evidence."


def test_openai_mode_sends_retrieved_excerpts(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    key, service, message, _, _ = INCIDENTS[0]
    captured = {}

    def fake_post(url, **kwargs):
        captured.update(kwargs["json"])
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": "Pool saturated [db-pool:0]"}}]},
        )

    monkeypatch.setattr("logflow.rag.httpx.post", fake_post)
    events = [{"event_id": key, "service": service, "message": message},
              {"event_id": "extra", "service": "audio", "message": "Unrelated rhythm percussion"}]
    result = analyze("Why did the database connection pool exhaust?", events, use_openai=True)
    transcript = captured["messages"][1]["content"]
    assert "[db-pool:0]" in transcript
    assert "percussion" not in transcript
    assert result["summary"] == "Pool saturated [db-pool:0]"
    assert result["mode"] == "openai"
