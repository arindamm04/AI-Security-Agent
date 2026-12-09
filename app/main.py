import asyncio
import uuid
import logging
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import Response, FileResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import redis.asyncio as aioredis

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger(__name__)

from app.config import Config
from app.pool import init_pool, close_pool
from app.auth import require_api_key
from app.cache import cache_get, cache_set
from app.guardrails import validate_input, validate_output
from app.memory import (session_add, session_get, ltm_search, ltm_search_related, ltm_store, ltm_diff, db_migrate,
                        save_scores, list_reports, get_report, get_previous_report)
from app.progress import emit, sse_events
from app.security import (client_ip, detect_prompt_injection, redact_pii, SecurityHeadersMiddleware,
                          log_security_event)
from app.queue import push_job, get_result, set_result, ensure_group, consume_jobs, ack_job
from app.agents import build_graph, new_state
from app.output import generate_pdf, generate_json_report, get_report_diff
from app.eval import evaluate_report, run_batch_evaluation, fetch_recent_topics

config = Config()
redis_client: aioredis.Redis = None
graph = None


async def _rate_limit(request: Request) -> None:
    # Phase 3: the real visitor IP (behind the load balancer every request used to share one IP)
    ip = client_ip(request, config.trusted_proxies)
    key = f"ratelimit:{ip}"
    count = await redis_client.incr(key)
    if count == 1:
        await redis_client.expire(key, config.rate_limit_window)
    if count > config.rate_limit_requests:
        await log_security_event("rate_limited", f"{count} requests in window", ip)
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Try again later.")


async def _worker_loop():
    await ensure_group(redis_client, config)
    while True:
        try:
            jobs = await consume_jobs(redis_client, config)
            for job in jobs:
                asyncio.create_task(_process_job(job["data"], job["msg_id"]))
        except Exception:
            await asyncio.sleep(1)


async def _process_job(data: dict, msg_id: str):
    job_id = data["job_id"]
    topic = data["topic"]
    session_id = data["session_id"]
    output_format = data.get("output_format", "text")
    log = logging.getLogger(f"job.{job_id[:8]}")
    try:
        log.info(f"Starting job for topic: {topic}")

        # Fetch session history before any branch — agent always receives it
        session_history = await session_get(redis_client, session_id)

        sources: list[dict] = []
        cached = await cache_get(redis_client, config, topic)
        if cached:
            log.info("Cache hit")
            await emit(redis_client, job_id, "cache", "done", "answered from semantic cache")
            report_text = cached
            await ltm_store(config, topic, report_text, job_id)
        else:
            ltm_hit = await ltm_search(config, topic)
            if ltm_hit:
                log.info("LTM hit")
                await emit(redis_client, job_id, "cache", "done", "answered from long-term memory")
                report_text = ltm_hit["report"]
                await ltm_store(config, topic, report_text, job_id)
            else:
                log.info("Running multi-agent pipeline")
                # Find a related (not identical) previous report for the writer to reference
                ltm_context = await ltm_search_related(config, topic) or ""
                if ltm_context:
                    log.info("Found related LTM context for writer agent")
                state = new_state(
                    topic, session_id=session_id, job_id=job_id,
                    session_history=session_history, ltm_context=ltm_context,
                )
                final_state = await graph.ainvoke(state)
                # Phase 3: remove personal data before anything is saved or shown
                report_text, n_pii = redact_pii(final_state["report"])
                if n_pii:
                    log.info(f"Redacted {n_pii} PII item(s) from report")
                ok, reason = await validate_output(config, report_text)
                if not ok:
                    await log_security_event("output_blocked", reason, payload=topic)
                    await set_result(redis_client, config, job_id, {"status": "blocked", "error": reason})
                    await emit(redis_client, job_id, "blocked", "done", reason)
                    return
                await cache_set(redis_client, config, topic, report_text)
                sources = final_state.get("sources", [])
                await ltm_store(config, topic, report_text, job_id, sources)

        await session_add(redis_client, config, session_id, "assistant", report_text[:config.session_content_truncate])
        diff = await ltm_diff(config, topic)
        result: dict = {"status": "done", "report_id": job_id, "topic": topic, "report": report_text,
                        "diff": diff, "sources": sources}

        # Per-query evaluation runs automatically on every job; scores are saved for the UI
        asyncio.create_task(_evaluate_and_store(job_id, topic, report_text))

        if output_format == "pdf":
            pdf_bytes = generate_pdf(topic, report_text)
            result["pdf_base64"] = __import__("base64").b64encode(pdf_bytes).decode()
        elif output_format == "json":
            result["structured"] = generate_json_report(topic, report_text, job_id, datetime.utcnow())

        await set_result(redis_client, config, job_id, result)
        await emit(redis_client, job_id, "done", "done")
        log.info("Job completed successfully")
    except Exception as e:
        log.error(f"Job failed: {traceback.format_exc()}")
        await set_result(redis_client, config, job_id, {"status": "error", "error": str(e)})
        await emit(redis_client, job_id, "error", "done", str(e))
    finally:
        await ack_job(redis_client, config, msg_id)


async def _evaluate_and_store(job_id: str, topic: str, report: str) -> None:
    try:
        scores = await evaluate_report(config, job_id, topic, report)
        await save_scores(job_id, scores)
        await redis_client.setex(f"scores:{job_id}", config.result_ttl, __import__("json").dumps(scores))
    except Exception as e:
        logger.warning(f"Evaluation failed for {job_id}: {e}")


async def _emit_progress(job_id: str, stage: str, status: str, detail: str = "") -> None:
    await emit(redis_client, job_id, stage, status, detail)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client, graph
    # redis-py 8 defaults socket_timeout to 5 s, which breaks blocking reads (SSE XREAD waits 15 s,
    # the job consumer 5 s). Allow longer than any BLOCK we use.
    redis_client = await aioredis.from_url(config.redis_url, decode_responses=True, socket_timeout=30)
    await init_pool(config)
    await db_migrate(config)
    graph = build_graph(config, emit=_emit_progress)
    app.state.config = config
    asyncio.create_task(_worker_loop())
    yield
    await redis_client.aclose()
    await close_pool()


app = FastAPI(title="Research Agent API", lifespan=lifespan)
# Phase 3: only our own frontend may call the API from a browser (was "*": any website)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.allowed_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
)
app.add_middleware(SecurityHeadersMiddleware)


class ResearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=500)  # Phase 3: bounded input size
    session_id: str = ""
    output_format: str = "text"


@app.get("/")
async def frontend():
    return FileResponse("/app/index.html")


@app.get("/health")
async def health():
    try:
        await redis_client.ping()
        redis_ok = True
    except Exception:
        redis_ok = False
    return {
        "status": "ok" if redis_ok else "degraded",
        "redis": "ok" if redis_ok else "error",
    }


@app.post("/research", dependencies=[Depends(require_api_key), Depends(_rate_limit)])
async def start_research(req: ResearchRequest, request: Request):
    ip = client_ip(request, config.trusted_proxies)
    # Phase 3: defence in depth - our injection check first, then Bedrock
    injected, why = await asyncio.to_thread(detect_prompt_injection, req.topic, config.injection_model)
    if injected:
        await log_security_event("prompt_injection", why, ip, payload=req.topic)
        raise HTTPException(status_code=400, detail="Input blocked: looks like a prompt-injection attempt.")
    ok, reason = await validate_input(config, req.topic)
    if not ok:
        await log_security_event("input_blocked", reason, ip, payload=req.topic)
        raise HTTPException(status_code=400, detail=reason)
    session_id = req.session_id or str(uuid.uuid4())
    await session_add(redis_client, config, session_id, "user", req.topic)
    job_id = await push_job(redis_client, config, req.topic, session_id, req.output_format)
    return {"job_id": job_id, "session_id": session_id}


@app.get("/result/{job_id}", dependencies=[Depends(require_api_key)])
async def get_job_result(job_id: str):
    result = await get_result(redis_client, config, job_id)
    if result is None:
        return {"status": "pending"}
    return result


@app.get("/session/{session_id}", dependencies=[Depends(require_api_key)])
async def get_session(session_id: str):
    messages = await session_get(redis_client, session_id)
    return {"session_id": session_id, "messages": messages}


@app.get("/diff/{topic}", dependencies=[Depends(require_api_key)])
async def report_diff(topic: str):
    diff = await get_report_diff(config, topic)
    return {"topic": topic, "diff": diff or "No previous report found."}


@app.get("/result/{job_id}/pdf", dependencies=[Depends(require_api_key)])
async def download_pdf(job_id: str):
    result = await get_result(redis_client, config, job_id)
    if not result or result.get("status") != "done":
        raise HTTPException(status_code=404, detail="Report not ready")
    pdf_bytes = generate_pdf(result.get("topic", "Report"), result["report"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={job_id}.pdf"},
    )


@app.get("/stats", dependencies=[Depends(require_api_key)])
async def stats():
    info = await redis_client.info()
    keys = await redis_client.dbsize()
    cache_keys = len([k async for k in redis_client.scan_iter("semantic:*")])
    session_keys = len([k async for k in redis_client.scan_iter("session:*")])
    return {
        "redis": {
            "total_keys": keys,
            "cache_entries": cache_keys,
            "active_sessions": session_keys,
            "memory_used_mb": round(info["used_memory"] / 1024 / 1024, 2),
            "connected_clients": info["connected_clients"],
            "uptime_hours": round(info["uptime_in_seconds"] / 3600, 1),
        },
        "tensorzero_url": config.tensorzero_url,
        "guardrail_id": config.bedrock_guardrail_id,
    }


@app.get("/evaluate/{job_id}", dependencies=[Depends(require_api_key)])
async def evaluate_job(job_id: str):
    result = await get_result(redis_client, config, job_id)
    if not result or result.get("status") != "done":
        raise HTTPException(status_code=404, detail="Job not done yet")
    scores = await evaluate_report(config, job_id, result["topic"], result["report"])
    return {"job_id": job_id, "topic": result["topic"], "scores": scores}


class BatchEvalRequest(BaseModel):
    topics: list[str] = []


@app.post("/run-evaluation", dependencies=[Depends(require_api_key)])
async def trigger_batch_evaluation(req: BatchEvalRequest):
    topics = req.topics if req.topics else await fetch_recent_topics()
    if not topics:
        raise HTTPException(status_code=400, detail="No topics found. Submit at least one research job first.")
    asyncio.create_task(run_batch_evaluation(config, graph, topics))
    return {"message": "Batch evaluation started in background", "topics": len(topics)}


# ─── Phase 2: endpoints for the React frontend ────────────────────────────────

@app.get("/stream/{job_id}", dependencies=[Depends(require_api_key)])
async def stream_progress(job_id: str):
    """Server-Sent Events: one `data: {...}` line per agent step until the job finishes."""
    return StreamingResponse(
        sse_events(redis_client, job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/result/{job_id}/scores", dependencies=[Depends(require_api_key)])
async def job_scores(job_id: str):
    raw = await redis_client.get(f"scores:{job_id}")
    if raw:
        return {"status": "done", "scores": __import__("json").loads(raw)}
    report = await get_report(job_id)
    if report and report.get("scores"):
        return {"status": "done", "scores": report["scores"]}
    return {"status": "pending"}


@app.get("/reports", dependencies=[Depends(require_api_key)])
async def reports_list(q: str = ""):
    return {"reports": await list_reports(q)}


@app.get("/reports/{report_id}", dependencies=[Depends(require_api_key)])
async def report_detail(report_id: str):
    report = await get_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@app.get("/reports/{report_id}/compare", dependencies=[Depends(require_api_key)])
async def report_compare(report_id: str):
    current = await get_report(report_id)
    if not current:
        raise HTTPException(status_code=404, detail="Report not found")
    return {"current": current, "previous": await get_previous_report(report_id)}
