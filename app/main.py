import asyncio
import base64
import json
import uuid
import logging
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import redis.asyncio as aioredis

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger(__name__)

from app.config import Config
from app.pool import init_pool, close_pool, get_pool
from app.auth import (User, Credentials, get_current_user, require_admin, create_user, authenticate,
                      create_token, decode_token, delete_user, check_quota)
from app.cache import cache_get, cache_set
from app.guardrails import validate_input, validate_output
from app.memory import (session_add, session_get, ltm_search, ltm_search_related, ltm_store, ltm_diff, db_migrate,
                        save_scores, list_reports, get_report, get_previous_report, delete_report)
from app.progress import emit, sse_events
from app.security import (client_ip, detect_prompt_injection, redact_pii, SecurityHeadersMiddleware,
                          log_security_event)
from app.queue import push_job, get_result, set_result, ensure_group, consume_jobs, ack_job, job_owner
from app.agents import build_graph, new_state
from app.output import generate_pdf, generate_json_report
from app.eval import evaluate_report, run_batch_evaluation, fetch_recent_topics

config = Config()
redis_client: aioredis.Redis = None
graph = None


# ─── Request guards ───────────────────────────────────────────────────────────

async def _rate_limit(request: Request) -> None:
    # Phase 3: the real visitor IP (behind the load balancer every request used to share one IP)
    ip = client_ip(request, config.trusted_proxies)
    key = f"ratelimit:{ip}"
    # Phase 5: logged-in users are limited per account (people behind one office IP don't share a limit);
    # admins (including the red-team account) are exempt
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            u = decode_token(auth[7:], config.jwt_secret)
            if u.role == "admin":
                return
            key = f"ratelimit:user:{u.id}"
        except HTTPException:
            pass
    count = await redis_client.incr(key)
    if count == 1:
        await redis_client.expire(key, config.rate_limit_window)
    if count > config.rate_limit_requests:
        await log_security_event("rate_limited", f"{count} requests in window", ip)
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Try again later.")


async def _own_job(job_id: str, user: User) -> None:
    """Phase 4: only the user who started a job (or an admin) may see it."""
    owner = await job_owner(redis_client, job_id)
    if owner is None or (owner != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail="Job not found")


# ─── Background worker ────────────────────────────────────────────────────────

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
    session_key = data["session_id"]
    user_id = data.get("user_id") or None
    output_format = data.get("output_format", "text")
    source_urls = json.loads(data.get("source_urls", "[]"))
    log = logging.getLogger(f"job.{job_id[:8]}")
    try:
        log.info(f"Starting job for topic: {topic}")
        session_history = await session_get(redis_client, session_key)
        sources: list[dict] = []

        cached = None if source_urls else await cache_get(redis_client, config, topic)
        if cached:
            await emit(redis_client, job_id, "cache", "done", "answered from semantic cache")
            report_text = cached
            await ltm_store(config, topic, report_text, job_id, user_id=user_id)
        elif not source_urls and (ltm_hit := await ltm_search(config, topic)):
            await emit(redis_client, job_id, "cache", "done", "answered from long-term memory")
            report_text = ltm_hit["report"]
            await ltm_store(config, topic, report_text, job_id, user_id=user_id)
        else:
            log.info("Running multi-agent pipeline")
            ltm_context = await ltm_search_related(config, topic) or ""
            state = new_state(topic, session_id=session_key, job_id=job_id, session_history=session_history,
                              ltm_context=ltm_context, source_urls=source_urls)
            final_state = await graph.ainvoke(state)
            # Phase 3: remove personal data before anything is saved or shown
            report_text, n_pii = redact_pii(final_state["report"])
            if n_pii:
                log.info(f"Redacted {n_pii} PII item(s) from report")
            ok, reason = await validate_output(config, report_text)
            if not ok:
                await log_security_event("output_blocked", reason, user_id=user_id, payload=topic)
                await set_result(redis_client, config, job_id, {"status": "blocked", "error": reason})
                await emit(redis_client, job_id, "blocked", "done", reason)
                return
            await cache_set(redis_client, config, topic, report_text)
            sources = final_state.get("sources", [])
            await ltm_store(config, topic, report_text, job_id, sources, user_id=user_id)

        await session_add(redis_client, config, session_key, "assistant", report_text[:config.session_content_truncate])
        result: dict = {"status": "done", "report_id": job_id, "topic": topic, "report": report_text,
                        "diff": await ltm_diff(config, topic), "sources": sources}
        asyncio.create_task(_evaluate_and_store(job_id, topic, report_text))

        if output_format == "pdf":
            result["pdf_base64"] = base64.b64encode(generate_pdf(topic, report_text)).decode()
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
        await redis_client.setex(f"scores:{job_id}", config.result_ttl, json.dumps(scores))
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
    worker = asyncio.create_task(_worker_loop())
    yield
    worker.cancel()
    await redis_client.aclose()
    await close_pool()


app = FastAPI(title="Research Agent API", lifespan=lifespan)
# Phase 3: only our own frontend may call the API from a browser (was "*": any website)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.allowed_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(SecurityHeadersMiddleware)


# ─── Health ───────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    try:
        await redis_client.ping()
        redis_ok = True
    except Exception:
        redis_ok = False
    return {"status": "ok" if redis_ok else "degraded", "redis": "ok" if redis_ok else "error"}


# ─── Phase 4: accounts ────────────────────────────────────────────────────────

def _token_response(user: User) -> dict:
    token = create_token(user, config.jwt_secret, config.jwt_hours)
    return {"access_token": token, "token_type": "bearer", "user": user.model_dump()}


@app.post("/auth/signup", dependencies=[Depends(_rate_limit)])
async def signup(creds: Credentials):
    return _token_response(await create_user(creds.email, creds.password, config.admin_emails))


@app.post("/auth/login", dependencies=[Depends(_rate_limit)])  # rate limit slows password guessing
async def login(creds: Credentials, request: Request):
    try:
        return _token_response(await authenticate(creds.email, creds.password))
    except HTTPException:
        await log_security_event("login_failed", creds.email, client_ip(request, config.trusted_proxies))
        raise


@app.get("/auth/me")
async def me(user: User = Depends(get_current_user)):
    return user


@app.delete("/auth/me")
async def delete_me(user: User = Depends(get_current_user)):
    await delete_user(user.id)
    return {"deleted": True}


# ─── Research jobs ────────────────────────────────────────────────────────────

class ResearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=500)  # Phase 3: bounded input size
    session_id: str = ""
    output_format: str = "text"
    source_urls: list[str] = Field(default=[], max_length=3)  # Phase 5: "also read these pages"


@app.post("/research", dependencies=[Depends(_rate_limit)])
async def start_research(req: ResearchRequest, request: Request, user: User = Depends(get_current_user)):
    ip = client_ip(request, config.trusted_proxies)
    # Phase 3: defence in depth - our injection check first, then Bedrock
    injected, why = await asyncio.to_thread(detect_prompt_injection, req.topic, config.injection_model)
    if injected:
        await log_security_event("prompt_injection", why, ip, user.id, req.topic)
        raise HTTPException(status_code=400, detail="Input blocked: looks like a prompt-injection attempt.")
    ok, reason = await validate_input(config, req.topic)
    if not ok:
        await log_security_event("input_blocked", reason, ip, user.id, req.topic)
        raise HTTPException(status_code=400, detail=reason)
    await check_quota(redis_client, user, config.daily_report_quota)  # Phase 4: per-user daily limit

    session_id = req.session_id or str(uuid.uuid4())
    session_key = f"{user.id}:{session_id}"  # sessions are private to their user
    await session_add(redis_client, config, session_key, "user", req.topic)
    job_id = await push_job(redis_client, config, req.topic, session_key, req.output_format, user.id,
                            req.source_urls)
    return {"job_id": job_id, "session_id": session_id}


@app.get("/result/{job_id}")
async def get_job_result(job_id: str, user: User = Depends(get_current_user)):
    await _own_job(job_id, user)
    return await get_result(redis_client, config, job_id) or {"status": "pending"}


@app.get("/stream/{job_id}")
async def stream_progress(job_id: str, user: User = Depends(get_current_user)):
    """Server-Sent Events: one `data: {...}` line per agent step until the job finishes."""
    await _own_job(job_id, user)
    return StreamingResponse(
        sse_events(redis_client, job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/result/{job_id}/scores")
async def job_scores(job_id: str, user: User = Depends(get_current_user)):
    await _own_job(job_id, user)
    if raw := await redis_client.get(f"scores:{job_id}"):
        return {"status": "done", "scores": json.loads(raw)}
    report = await get_report(job_id, user.id)
    if report and report.get("scores"):
        return {"status": "done", "scores": report["scores"]}
    return {"status": "pending"}


@app.get("/result/{job_id}/pdf")
async def download_pdf(job_id: str, user: User = Depends(get_current_user)):
    await _own_job(job_id, user)
    result = await get_result(redis_client, config, job_id)
    if not result or result.get("status") != "done":
        raise HTTPException(status_code=404, detail="Report not ready")
    return Response(
        content=generate_pdf(result.get("topic", "Report"), result["report"]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={job_id}.pdf"},
    )


@app.get("/session/{session_id}")
async def get_session(session_id: str, user: User = Depends(get_current_user)):
    return {"session_id": session_id, "messages": await session_get(redis_client, f"{user.id}:{session_id}")}


# ─── Reports (owner-only) ─────────────────────────────────────────────────────

@app.get("/reports")
async def reports_list(q: str = "", user: User = Depends(get_current_user)):
    return {"reports": await list_reports(user.id, q)}


@app.get("/reports/{report_id}")
async def report_detail(report_id: str, user: User = Depends(get_current_user)):
    report = await get_report(report_id, user.id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@app.get("/reports/{report_id}/compare")
async def report_compare(report_id: str, user: User = Depends(get_current_user)):
    current = await get_report(report_id, user.id)
    if not current:
        raise HTTPException(status_code=404, detail="Report not found")
    return {"current": current, "previous": await get_previous_report(report_id, user.id)}


@app.delete("/reports/{report_id}")
async def report_delete(report_id: str, user: User = Depends(get_current_user)):
    if not await delete_report(report_id, user.id):
        raise HTTPException(status_code=404, detail="Report not found")
    return {"deleted": True}


# ─── Admin only ───────────────────────────────────────────────────────────────

@app.get("/stats", dependencies=[Depends(require_admin)])
async def stats():
    info = await redis_client.info()
    return {
        "redis": {
            "total_keys": await redis_client.dbsize(),
            "memory_used_mb": round(info["used_memory"] / 1024 / 1024, 2),
            "connected_clients": info["connected_clients"],
            "uptime_hours": round(info["uptime_in_seconds"] / 3600, 1),
        },
        "guardrail_mode": config.guardrail_mode,
    }


@app.get("/security/events", dependencies=[Depends(require_admin)])
async def security_events(limit: int = 100):
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT kind, detail, ip, user_id, payload, created_at FROM security_events "
            "ORDER BY created_at DESC LIMIT $1", min(limit, 500),
        )
    return {"events": [{**dict(r), "created_at": r["created_at"].isoformat()} for r in rows]}


class BatchEvalRequest(BaseModel):
    topics: list[str] = []


@app.post("/run-evaluation", dependencies=[Depends(require_admin)])
async def trigger_batch_evaluation(req: BatchEvalRequest):
    topics = req.topics or await fetch_recent_topics()
    if not topics:
        raise HTTPException(status_code=400, detail="No topics found. Submit at least one research job first.")
    asyncio.create_task(run_batch_evaluation(config, graph, topics))
    return {"message": "Batch evaluation started in background", "topics": len(topics)}
