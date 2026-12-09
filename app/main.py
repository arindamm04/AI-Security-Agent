import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger(__name__)

from app.agents import build_graph
from app.auth import (
    Credentials,
    User,
    authenticate,
    check_quota,
    create_token,
    create_user,
    decode_token,
    delete_user,
    get_current_user,
    require_admin,
)
from app.cache import cache_migrate
from app.config import Config
from app.costs import job_cost
from app.eval import fetch_recent_topics, run_batch_evaluation
from app.guardrails import validate_input
from app.memory import (
    db_migrate,
    delete_report,
    get_previous_report,
    get_report,
    list_reports,
    session_add,
    session_get,
)
from app.observability import instrument_app
from app.output import generate_pdf
from app.pool import close_pool, get_pool, init_pool
from app.progress import sse_events
from app.queue import get_result, job_owner, push_job
from app.security import SecurityHeadersMiddleware, client_ip, detect_prompt_injection, log_security_event
from app.worker import start as start_worker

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client, graph
    # redis-py 8 defaults socket_timeout to 5 s, which breaks blocking reads (SSE XREAD waits 15 s,
    # the job consumer 5 s). Allow longer than any BLOCK we use.
    redis_client = await aioredis.from_url(config.redis_url, decode_responses=True, socket_timeout=30)
    await init_pool(config)
    await db_migrate(config)
    await cache_migrate()
    graph = build_graph(config)  # used by admin batch evaluation only; jobs run in the worker
    app.state.config = config
    # Phase 6: in production the worker is its own container. RUN_WORKER=true runs it in-process (dev).
    worker = await start_worker(config, redis_client) if config.run_worker else None
    yield
    if worker:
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
instrument_app(app)  # Phase 7: /metrics + optional tracing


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


@app.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, user: User = Depends(get_current_user)):
    """Phase 6: the worker checks this flag every 2 seconds and stops the job."""
    await _own_job(job_id, user)
    await redis_client.setex(f"cancel:{job_id}", 3600, "1")
    return {"cancelling": True}


@app.get("/result/{job_id}/cost")
async def job_cost_endpoint(job_id: str, user: User = Depends(get_current_user)):
    """Phase 6: tokens used per agent step and the estimated price of this report."""
    await _own_job(job_id, user)
    return await job_cost(redis_client, job_id, config.usd_per_m_input, config.usd_per_m_output)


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
