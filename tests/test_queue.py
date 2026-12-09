import asyncio

import fakeredis.aioredis as far

from app import queue
from app.progress import emit, sse_events


class Cfg:
    stream_key, consumer_group, consumer_name = "research:jobs", "workers", "w2"
    result_ttl, claim_idle_ms, max_deliveries = 60, 0, 2


def test_crashed_job_is_rescued_then_dead_lettered():
    async def run():
        r = far.FakeRedis(decode_responses=True)
        cfg, crashed = Cfg(), Cfg()
        crashed.consumer_name = "w1"
        await queue.ensure_group(r, cfg)
        await queue.ensure_group(r, cfg)  # idempotent
        job_id = await queue.push_job(r, cfg, "topic", "s", "text", "user-1")
        assert await queue.job_owner(r, job_id) == "user-1"
        assert len(await queue.consume_jobs(r, crashed)) == 1  # w1 takes it and "crashes" (no ACK)
        assert len(await queue.reclaim_stale(r, cfg)) == 1     # w2 rescues it (2nd delivery)
        assert len(await queue.reclaim_stale(r, cfg)) == 0     # 3rd delivery > max: dead letter
        assert await r.xlen("research:jobs:dead") == 1
        assert (await queue.get_result(r, cfg, job_id))["status"] == "error"
    asyncio.run(run())


def test_progress_stream_replays_and_stops_at_done():
    async def run():
        r = far.FakeRedis(decode_responses=True)
        await emit(r, "j1", "plan", "start")
        await emit(r, "j1", "plan", "done")
        await emit(r, "j1", "done", "done")
        await emit(r, "j1", "never-sent", "start")
        return [e async for e in sse_events(r, "j1", timeout_s=5)]
    events = asyncio.run(run())
    assert len(events) == 3 and '"stage": "done"' in events[-1]
