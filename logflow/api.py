import os
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from logflow.queue import Queue
from logflow.rag import INCIDENTS, analyze

app = FastAPI(title="LogFlow")
queue = Queue()


class Log(BaseModel):
    service: str = Field(min_length=1, max_length=48)
    level: Literal["INFO", "WARN", "ERROR"] = "INFO"
    message: str = Field(min_length=1, max_length=4_000)


class Query(BaseModel):
    question: str = Field(min_length=3, max_length=300)


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).resolve().parents[1] / "static/index.html")


@app.get("/health")
def health():
    return {"redis": queue.redis.ping()}


@app.post("/api/events", status_code=202)
def enqueue(event: Log):
    return {"id": queue.publish(**event.model_dump())}


@app.post("/api/demo", status_code=202)
def demo():
    for _, service, message, _, _ in INCIDENTS:
        queue.publish(service, "ERROR", message)
    queue.publish("worker", "WARN", "Synthetic retry example", fail_until="1")
    queue.publish("worker", "ERROR", "Synthetic dead-letter example", fail_until="3")
    return {"queued": len(INCIDENTS) + 2}


@app.get("/api/dashboard")
def latest():
    redis = queue.redis
    return {
        "processed": redis.xlen(queue.output),
        "dead_letter": redis.xlen(queue.dead),
        "events": [data for _, data in redis.xrevrange(queue.output, count=15)],
        "dead_events": [data for _, data in redis.xrevrange(queue.dead, count=5)],
    }


@app.post("/api/analyze")
def summarize(query: Query):
    events = [data for _, data in queue.redis.xrevrange(queue.output, count=100)]
    try:
        return analyze(query.question, events, use_openai=bool(os.getenv("OPENAI_API_KEY")))
    except httpx.HTTPError as error:
        raise HTTPException(502, "The optional analysis provider is unavailable.") from error
