import argparse
import json
import multiprocessing as mp
import statistics
import time
from uuid import uuid4

from logflow.queue import Queue, run_worker


def trial(workers, events, work_ms):
    prefix = f"benchmark-{uuid4().hex}"
    queue = Queue(prefix)
    queue.ensure_group()
    with queue.redis.pipeline(transaction=False) as batch:
        for index in range(events):
            batch.xadd(queue.input, {
                "event_id": str(index), "service": "benchmark", "level": "INFO",
                "message": "Synthetic benchmark event", "attempt": "1",
            })
        batch.execute()
    context = mp.get_context("spawn")
    pool = [
        context.Process(target=worker, args=(prefix, work_ms))
        for _ in range(workers)
    ]
    try:
        started = time.perf_counter()
        for process in pool:
            process.start()
        while queue.redis.xlen(queue.output) < events:
            if time.perf_counter() - started > 120 or any(not child.is_alive() for child in pool):
                raise RuntimeError("Worker failed or benchmark timed out")
            time.sleep(0.01)
        return round(time.perf_counter() - started, 3)
    finally:
        for process in pool:
            if process.pid:
                process.terminate()
                process.join()
        queue.redis.delete(queue.input, queue.output, queue.dead)


def worker(prefix, work_ms):
    run_worker(Queue(prefix), work_ms)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=2000)
    parser.add_argument("--work-ms", type=float, default=4)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.events < 1 or args.work_ms < 0 or args.trials < 1:
        parser.error("events and trials must be positive and work-ms nonnegative")
    samples = {str(n): [trial(n, args.events, args.work_ms) for _ in range(args.trials)]
               for n in (1, 4)}
    one, four = (statistics.median(samples[str(n)]) for n in (1, 4))
    print(json.dumps({"events": args.events, "synthetic_work_ms": args.work_ms,
                      "seconds_by_worker_count": samples, "median_1_worker_seconds": one,
                      "median_4_workers_seconds": four,
                      "drain_time_reduction_pct": round(100 * (1 - four / one), 2)}, indent=2))


if __name__ == "__main__":
    main()
