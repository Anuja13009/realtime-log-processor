# LogFlow · Distributed Real-Time Log Processor

A Python log pipeline that queues events in Redis Streams, processes them with independent workers, and provides a browser dashboard for recent events and incident analysis.

| Component | Role |
| --- | --- |
| FastAPI | Ingestion, dashboard, and incident analysis |
| Redis Streams | Durable input, processed results, and dead letters |
| Python workers | Consumer-group reads, pending-entry recovery, and retries |
| Retrieval | Log chunking, sparse embeddings, cosine similarity, and cited evidence |

## Run locally

With Docker and the Compose plugin installed, run this from the project root.

```bash
docker compose up --build -d
```

Open [the dashboard](http://localhost:8000) and choose **Generate sample events**. The sample produces five processed events and one dead-letter event. Ask about the database connection pool to see the retrieved evidence and likely cause.

- [API documentation](http://localhost:8000/docs)
- Scale the worker service with `docker compose up -d --scale worker=4`.
- Stop with `docker compose down`. The named Redis volume retains events.

## Failure handling

Workers can reclaim messages left pending by an interrupted consumer. Transient failures are requeued with an incremented attempt count. After three failed attempts, an event is routed to the dead-letter stream. A Redis script acknowledges and appends the destination record in one operation so competing workers cannot settle the same input entry twice. The demo injects failures through internally generated events.

## Incident analysis

The default mode uses local sparse embeddings to retrieve log chunks and a deterministic baseline to explain known sample incidents. Unknown incidents return the top matching excerpt and indicate when the root cause is unclear. Set `OPENAI_API_KEY` in an untracked `.env` file to enable grounded generation with OpenAI. In that mode, the service sends the question and retrieved excerpts to the provider. Use synthetic logs with the demo.

Run the repeatable evaluation using the API container.

```bash
docker compose exec api python -m logflow.evaluate
docker compose exec api python -m logflow.evaluate --openai
```

The offline fixture suite matched the intended first excerpt, citation, and root-cause phrase on all four cases. These cases measure behavior on known synthetic incidents. The optional OpenAI path needs a configured key.

## 2,000-event scaling benchmark

```bash
docker compose exec api python -m logflow.benchmark --events 2000 --work-ms 4 --trials 3
```

Each trial preloads the same number of synthetic events in a fresh stream and measures time from worker startup until all results are written. Each event simulates four milliseconds of work. The benchmark compares the median of three one-worker and three four-worker runs. In the local Redis 6.2 benchmark, the median fell from **8.806 s to 2.356 s**, a **73.25%** reduction. See [all six runs](benchmark-results.json).

## Tests

The integration tests cover retries, dead letters, pending recovery, analysis, and input validation. Run them against a local Redis server or use the included GitHub Actions workflow.

```bash
python -m pip install -r requirements.txt pytest
REDIS_URL=redis://localhost:6379 python -m pytest -q
```

## Run on an existing EC2 instance

On a Linux instance with Docker and Compose installed, transfer or clone the project and use the local Compose command above. The dashboard binds only to the instance loopback interface. Reach it from your machine using an SSH tunnel through your existing EC2 access.

```bash
ssh -L 8000:127.0.0.1:8000 ec2-user@YOUR_INSTANCE_ADDRESS
```

Use the SSH username for your AMI. Keep Redis internal to Compose. The sample measures local worker performance. Run and record a separate benchmark if you deploy to EC2.
