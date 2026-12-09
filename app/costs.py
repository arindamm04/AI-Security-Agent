"""
Phase 6: token and cost tracking.

TensorZero returns token usage with every response. We add it up per job in a Redis hash, so the UI
can show what each report cost and which agent step is the most expensive.
The current job id travels in a ContextVar: set once by the worker, readable from any agent call.
"""
import contextvars

import redis.asyncio as aioredis

current_job: contextvars.ContextVar[str] = contextvars.ContextVar("current_job", default="")
_redis: aioredis.Redis | None = None


def init(redis: aioredis.Redis) -> None:
    global _redis
    _redis = redis


async def record_usage(function_name: str, usage: dict) -> None:
    from app.observability import LLM_TOKENS
    LLM_TOKENS.labels(function_name, "input").inc(int(usage.get("input_tokens", 0)))
    LLM_TOKENS.labels(function_name, "output").inc(int(usage.get("output_tokens", 0)))
    job_id = current_job.get()
    if not (_redis and job_id and usage):
        return
    key = f"cost:{job_id}"
    await _redis.hincrby(key, f"{function_name}:input", int(usage.get("input_tokens", 0)))
    await _redis.hincrby(key, f"{function_name}:output", int(usage.get("output_tokens", 0)))
    await _redis.expire(key, 86400)


async def job_cost(redis: aioredis.Redis, job_id: str, usd_in_per_m: float, usd_out_per_m: float) -> dict:
    raw = await redis.hgetall(f"cost:{job_id}")
    steps: dict[str, dict] = {}
    for field, value in raw.items():
        fn, kind = field.rsplit(":", 1)
        steps.setdefault(fn, {"input": 0, "output": 0})[kind] = int(value)
    total_in = sum(s["input"] for s in steps.values())
    total_out = sum(s["output"] for s in steps.values())
    usd = total_in / 1e6 * usd_in_per_m + total_out / 1e6 * usd_out_per_m
    return {"input_tokens": total_in, "output_tokens": total_out, "usd": round(usd, 4), "by_function": steps}
