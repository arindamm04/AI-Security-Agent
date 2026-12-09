"""
Phase 6: the background worker, as its own process.

Run it with `python -m app.worker`. The API container then only answers HTTP requests, and the
heavy work (embeddings, LLM calls) runs here. The two scale separately: add more workers when the
queue grows, more API containers when request traffic grows.

Per job: cache -> long-term memory -> agent pipeline (with timeout + cancel) -> save -> score.
"""
import asyncio
import base64
import json
import logging
import traceback
from datetime import datetime

import redis.asyncio as aioredis

from app import costs
from app.agents import build_graph, new_state
from app.cache import cache_get, cache_migrate, cache_set
from app.config import Config
from app.eval import evaluate_report
from app.guardrails import validate_output
from app.memory import (
    db_migrate,
    get_report,
    ltm_diff,
    ltm_search,
    ltm_search_related,
    ltm_store,
    save_scores,
    session_add,
    session_get,
)
from app.observability import CACHE, JOB_SECONDS, JOBS, setup_tracing
from app.output import generate_json_report, generate_pdf
from app.pool import close_pool, init_pool
from app.progress import emit
from app.queue import ack_job, consume_jobs, ensure_group, reclaim_stale, set_result
from app.security import log_security_event, redact_pii

logger = logging.getLogger("worker")


class JobCancelled(Exception):
    pass


class Worker:
    def __init__(self, config: Config, redis: aioredis.Redis):
        self.config = config
        self.redis = redis
        self.graph = build_graph(config, emit=self._emit)
        self._slots = asyncio.Semaphore(config.worker_concurrency)  # max jobs at once per worker

    async def _emit(self, job_id: str, stage: str, status: str, detail: str = "") -> None:
        await emit(self.redis, job_id, stage, status, detail)

    # ─── main loop ────────────────────────────────────────────────────────────
    async def run_forever(self) -> None:
        await ensure_group(self.redis, self.config)
        last_reclaim = 0.0
        loop = asyncio.get_running_loop()
        while True:
            try:
                jobs = []
                if loop.time() - last_reclaim > 30:  # every 30 s, rescue jobs from crashed workers
                    jobs += await reclaim_stale(self.redis, self.config)
                    last_reclaim = loop.time()
                jobs += await consume_jobs(self.redis, self.config)
                for job in jobs:
                    await self._slots.acquire()
                    task = asyncio.create_task(self.process(job["data"], job["msg_id"]))
                    task.add_done_callback(lambda _t: self._slots.release())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Worker loop error")
                await asyncio.sleep(1)

    # ─── one job ──────────────────────────────────────────────────────────────
    async def process(self, data: dict, msg_id: str) -> None:
        job_id = data["job_id"]
        costs.current_job.set(job_id)  # every LLM call in this task records tokens under this job
        started = asyncio.get_running_loop().time()
        outcome = "error"
        try:
            result = await self._run_with_cancel(job_id, self._produce(data))
            outcome = "done" if result is not None else "blocked"
            if result is not None:
                await set_result(self.redis, self.config, job_id, result)
                await self._emit(job_id, "done", "done")
        except JobCancelled:
            outcome = "cancelled"
            await set_result(self.redis, self.config, job_id, {"status": "error", "error": "Cancelled by user"})
            await self._emit(job_id, "cancelled", "done")
        except TimeoutError:
            outcome = "timeout"
            await set_result(self.redis, self.config, job_id,
                             {"status": "error", "error": f"Timed out after {self.config.job_timeout_s}s"})
            await self._emit(job_id, "error", "done", "timed out")
        except Exception as e:
            logger.error(f"Job {job_id} failed: {traceback.format_exc()}")
            await set_result(self.redis, self.config, job_id, {"status": "error", "error": str(e)})
            await self._emit(job_id, "error", "done", str(e))
        JOBS.labels(outcome).inc()  # Phase 7 metrics
        JOB_SECONDS.observe(asyncio.get_running_loop().time() - started)
        await ack_job(self.redis, self.config, msg_id)

    async def _run_with_cancel(self, job_id: str, coro):
        """Run the job with a time limit, and stop it early if the user presses Cancel."""
        task = asyncio.create_task(asyncio.wait_for(coro, timeout=self.config.job_timeout_s))
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=2)
            if not done and await self.redis.exists(f"cancel:{job_id}"):
                task.cancel()
                raise JobCancelled()
        return task.result()

    async def _produce(self, data: dict) -> dict | None:
        job_id, topic = data["job_id"], data["topic"]
        session_key = data["session_id"]
        user_id = data.get("user_id") or None
        source_urls = json.loads(data.get("source_urls", "[]"))
        cfg, redis = self.config, self.redis
        session_history = await session_get(redis, session_key)
        sources: list[dict] = []
        report_id = job_id

        hit = None if source_urls else (await cache_get(cfg, topic) or await ltm_search(cfg, topic))
        if not source_urls:
            CACHE.labels("hit" if hit else "miss").inc()
        if hit:
            await self._emit(job_id, "cache", "done", "answered from memory - no LLM cost")
            report_text = hit["report"]
            hit_id = hit.get("report_id") or hit.get("id")
            if hit.get("user_id") == user_id:
                report_id = hit_id  # Phase 6: the user already owns this report - reuse it, no duplicate row
                sources = (await get_report(hit_id, user_id) or {}).get("sources", [])
            else:
                # Another user's report: store one copy owned by this user (needed for privacy rules)
                await ltm_store(cfg, topic, report_text, job_id, user_id=user_id)
        else:
            ltm_context = await ltm_search_related(cfg, topic) or ""
            state = new_state(topic, session_id=session_key, job_id=job_id, session_history=session_history,
                              ltm_context=ltm_context, source_urls=source_urls)
            final_state = await self.graph.ainvoke(state)
            report_text, n_pii = redact_pii(final_state["report"])  # Phase 3
            if n_pii:
                logger.info(f"Redacted {n_pii} PII item(s) from report {job_id}")
            ok, reason = await validate_output(cfg, report_text)
            if not ok:
                await log_security_event("output_blocked", reason, user_id=user_id, payload=topic)
                await set_result(redis, cfg, job_id, {"status": "blocked", "error": reason})
                await self._emit(job_id, "blocked", "done", reason)
                return None
            sources = final_state.get("sources", [])
            await ltm_store(cfg, topic, report_text, job_id, sources, user_id=user_id)
            if not source_urls:
                await cache_set(cfg, topic, job_id)
            asyncio.create_task(self._evaluate_and_store(job_id, topic, report_text))

        await session_add(redis, cfg, session_key, "assistant", report_text[:cfg.session_content_truncate])
        result = {"status": "done", "report_id": report_id, "topic": topic, "report": report_text,
                  "diff": await ltm_diff(cfg, topic), "sources": sources}
        if data.get("output_format") == "pdf":
            result["pdf_base64"] = base64.b64encode(generate_pdf(topic, report_text)).decode()
        elif data.get("output_format") == "json":
            result["structured"] = generate_json_report(topic, report_text, report_id, datetime.utcnow())
        return result

    async def _evaluate_and_store(self, job_id: str, topic: str, report: str) -> None:
        try:
            scores = await evaluate_report(self.config, job_id, topic, report)
            await save_scores(job_id, scores)
            await self.redis.setex(f"scores:{job_id}", self.config.result_ttl, json.dumps(scores))
        except Exception as e:
            logger.warning(f"Evaluation failed for {job_id}: {e}")


async def start(config: Config, redis: aioredis.Redis) -> asyncio.Task:
    """Used by the API process when RUN_WORKER=true (handy for local development)."""
    costs.init(redis)
    return asyncio.create_task(Worker(config, redis).run_forever())


async def _main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}')
    config = Config()
    from prometheus_client import start_http_server
    start_http_server(9100)  # Phase 7: Prometheus scrapes the worker's metrics here
    setup_tracing(service="research-worker")
    # redis-py 8 defaults socket_timeout to 5 s; the consumer blocks on XREADGROUP, so allow longer
    redis = await aioredis.from_url(config.redis_url, decode_responses=True, socket_timeout=30)
    await init_pool(config)
    await db_migrate(config)
    await cache_migrate()
    costs.init(redis)
    logger.info(f"Worker {config.consumer_name} started")
    try:
        await Worker(config, redis).run_forever()
    finally:
        await redis.aclose()
        await close_pool()


if __name__ == "__main__":
    asyncio.run(_main())
