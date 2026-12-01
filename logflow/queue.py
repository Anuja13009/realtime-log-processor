import os
import socket
import time
from uuid import uuid4

from redis import Redis
from redis.exceptions import ResponseError

GROUP = "workers"
# All output and acknowledgment happen in one Redis operation. Only one
# consumer can settle an entry, even if its pending lease was reclaimed.
SETTLE = """
local pending = redis.call('XPENDING', KEYS[1], ARGV[1], ARGV[2], ARGV[2], 1)
if #pending == 0 then return 0 end
redis.call('XADD', KEYS[2], '*', unpack(ARGV, 3))
return redis.call('XACK', KEYS[1], ARGV[1], ARGV[2])
"""


class Queue:
    def __init__(self, prefix=None):
        self.redis = Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379"), decode_responses=True
        )
        self.prefix = prefix or os.getenv("LOGFLOW_PREFIX", "logflow")
        self.input = f"{{{self.prefix}}}:incoming"
        self.output = f"{{{self.prefix}}}:processed"
        self.dead = f"{{{self.prefix}}}:dead-letter"

    def ensure_group(self):
        try:
            self.redis.xgroup_create(self.input, GROUP, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    def publish(self, service, level, message, **fields):
        fields = {
            "event_id": str(uuid4()), "service": service, "level": level,
            "message": message, "attempt": "1", **fields,
        }
        self.redis.xadd(self.input, fields)
        return fields["event_id"]

    def settle(self, entry_id, destination, fields):
        payload = [item for pair in fields.items() for item in pair]
        return self.redis.eval(
            SETTLE, 2, self.input, destination, GROUP, entry_id, *payload
        )


def handle(queue, entry_id, event, work_ms):
    attempt = int(event["attempt"])
    if work_ms:
        time.sleep(work_ms / 1000)
    if attempt <= int(event.get("fail_until", "0")):
        if attempt >= 3:
            queue.settle(entry_id, queue.dead, {**event, "reason": "retry limit reached"})
        else:
            queue.settle(entry_id, queue.input, {**event, "attempt": str(attempt + 1)})
        return
    queue.settle(entry_id, queue.output, event)


def run_worker(queue, work_ms=0, lease_ms=30_000):
    queue.ensure_group()
    consumer = f"{socket.gethostname()}-{uuid4().hex[:8]}"
    cursor = "0-0"
    while True:
        cursor, recovered, *_ = queue.redis.xautoclaim(
            queue.input, GROUP, consumer, lease_ms, start_id=cursor, count=16
        )
        for entry_id, event in recovered:
            handle(queue, entry_id, event, work_ms)
        if cursor != "0-0":
            continue
        batches = queue.redis.xreadgroup(
            GROUP, consumer, {queue.input: ">"}, count=16, block=500
        )
        for _, entries in batches:
            for entry_id, event in entries:
                handle(queue, entry_id, event, work_ms)


if __name__ == "__main__":
    run_worker(Queue(), work_ms=int(os.getenv("WORK_MS", "0")))
