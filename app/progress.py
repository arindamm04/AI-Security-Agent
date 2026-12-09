"""
Phase 2: live progress events.

Each agent step writes an event to a small Redis Stream `progress:<job_id>`.
GET /stream/<job_id> replays those events and then waits for new ones, sending each to the
browser as a Server-Sent Event (SSE). A stream (not pub/sub) means a browser that connects
late still sees every step that already happened.
"""
import json
import time

import redis.asyncio as aioredis

PROGRESS_TTL = 3600
FINAL_STAGES = {"done", "error", "blocked", "cancelled"}


def _key(job_id: str) -> str:
    return f"progress:{job_id}"


async def emit(redis: aioredis.Redis, job_id: str, stage: str, status: str = "start", detail: str = "") -> None:
    if not job_id:
        return
    event = {"stage": stage, "status": status, "detail": detail, "ts": time.time()}
    await redis.xadd(_key(job_id), {"data": json.dumps(event)}, maxlen=200)
    await redis.expire(_key(job_id), PROGRESS_TTL)


async def sse_events(redis: aioredis.Redis, job_id: str, timeout_s: int = 600):
    """Async generator of SSE-formatted strings. Ends on a final stage or after timeout_s."""
    last_id = "0"
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = await redis.xread({_key(job_id): last_id}, block=15000, count=50)
        if not resp:
            yield ": keep-alive\n\n"  # comment line stops proxies closing an idle connection
            continue
        for _, entries in resp:
            for entry_id, fields in entries:
                last_id = entry_id
                yield f"data: {fields['data']}\n\n"
                if json.loads(fields["data"])["stage"] in FINAL_STAGES:
                    return
