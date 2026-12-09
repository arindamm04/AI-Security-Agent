"""
Redis Streams job queue.

Phase 6 adds crash recovery:
- A worker that dies mid-job never ACKs it, so the job sits in the "pending entries list" (PEL).
- reclaim_stale() uses XAUTOCLAIM to take over jobs idle longer than `claim_idle_ms`.
- Every claim increases the job's delivery count. After `max_deliveries` attempts the job moves to a
  dead-letter stream instead of retrying forever.
"""
import json
import uuid

import redis.asyncio as aioredis

from app.config import Config


async def push_job(redis: aioredis.Redis, config: Config, topic: str, session_id: str, output_format: str,
                   user_id: str = "", source_urls: list[str] | None = None) -> str:
    job_id = str(uuid.uuid4())
    # Phase 4: remember who owns the job so only they can read its result and progress
    await redis.setex(f"job_owner:{job_id}", config.result_ttl, user_id)
    await redis.xadd(config.stream_key, {
        "job_id": job_id,
        "topic": topic,
        "session_id": session_id,
        "output_format": output_format,
        "user_id": user_id,
        "source_urls": json.dumps(source_urls or []),
    })
    return job_id


async def job_owner(redis: aioredis.Redis, job_id: str) -> str | None:
    return await redis.get(f"job_owner:{job_id}")


async def get_result(redis: aioredis.Redis, config: Config, job_id: str) -> dict | None:
    data = await redis.get(f"result:{job_id}")
    return json.loads(data) if data else None


async def set_result(redis: aioredis.Redis, config: Config, job_id: str, result: dict) -> None:
    await redis.setex(f"result:{job_id}", config.result_ttl, json.dumps(result))


async def ensure_group(redis: aioredis.Redis, config: Config) -> None:
    try:
        await redis.xgroup_create(config.stream_key, config.consumer_group, id="0", mkstream=True)
    except aioredis.ResponseError as e:
        if "BUSYGROUP" not in str(e):  # group already exists = fine
            raise


async def consume_jobs(redis: aioredis.Redis, config: Config) -> list[dict]:
    messages = await redis.xreadgroup(
        config.consumer_group, config.consumer_name, {config.stream_key: ">"}, count=1, block=5000,
    )
    return [{"msg_id": msg_id, "data": data} for _, entries in (messages or []) for msg_id, data in entries]


async def ack_job(redis: aioredis.Redis, config: Config, msg_id: str) -> None:
    await redis.xack(config.stream_key, config.consumer_group, msg_id)


async def reclaim_stale(redis: aioredis.Redis, config: Config) -> list[dict]:
    """Take over jobs another (probably crashed) worker claimed but never finished."""
    _next, claimed, *_ = await redis.xautoclaim(
        config.stream_key, config.consumer_group, config.consumer_name,
        min_idle_time=config.claim_idle_ms, start_id="0-0", count=10,
    )
    jobs = []
    for msg_id, data in claimed:
        if not data:  # the entry was trimmed from the stream; nothing to run
            await ack_job(redis, config, msg_id)
            continue
        info = await redis.xpending_range(config.stream_key, config.consumer_group, min=msg_id, max=msg_id, count=1)
        deliveries = info[0]["times_delivered"] if info else 1
        if deliveries > config.max_deliveries:
            await dead_letter(redis, config, msg_id, data, f"failed after {deliveries - 1} attempts")
        else:
            jobs.append({"msg_id": msg_id, "data": data})
    return jobs


async def dead_letter(redis: aioredis.Redis, config: Config, msg_id: str, data: dict, reason: str) -> None:
    """Park a poison job for a human to inspect, tell the user, and stop retrying it."""
    await redis.xadd(f"{config.stream_key}:dead", {**data, "reason": reason, "original_id": msg_id}, maxlen=10000)
    await set_result(redis, config, data["job_id"], {"status": "error", "error": "Job failed repeatedly: " + reason})
    await ack_job(redis, config, msg_id)
