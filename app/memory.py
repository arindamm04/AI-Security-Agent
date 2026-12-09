import asyncio
import difflib
import json
from datetime import datetime

import redis.asyncio as aioredis
from sentence_transformers import SentenceTransformer

from app.config import Config
from app.pool import get_pool

_model = SentenceTransformer("all-MiniLM-L6-v2")


async def session_add(redis: aioredis.Redis, config: Config, session_id: str, role: str, content: str) -> None:
    key = f"session:{session_id}"
    await redis.rpush(key, json.dumps({"role": role, "content": content}))
    await redis.ltrim(key, -config.session_max_messages, -1)
    await redis.expire(key, config.session_ttl)


async def session_get(redis: aioredis.Redis, session_id: str) -> list[dict]:
    messages = await redis.lrange(f"session:{session_id}", 0, -1)
    return [json.loads(m) for m in messages]


async def db_migrate(config: Config) -> None:
    pool = get_pool()
    async with pool.acquire() as conn:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                id         TEXT PRIMARY KEY,
                topic      TEXT NOT NULL,
                report     TEXT NOT NULL,
                embedding  vector(384),
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        # Phase 6: HNSW instead of IVFFlat - accurate even on a small table, no "lists" tuning needed
        await conn.execute("DROP INDEX IF EXISTS reports_embedding_idx")
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS reports_embedding_hnsw ON reports USING hnsw (embedding vector_cosine_ops)"
        )
        await conn.execute("CREATE INDEX IF NOT EXISTS reports_topic_idx ON reports (topic)")
        # Phase 1: the web pages each report cites
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                id         SERIAL PRIMARY KEY,
                report_id  TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                cite_num   INT NOT NULL,
                url        TEXT NOT NULL,
                title      TEXT,
                fetched_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("CREATE INDEX IF NOT EXISTS sources_report_idx ON sources (report_id)")
        # Phase 2: evaluation scores shown in the UI
        await conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS scores JSONB")
        # Phase 4: user accounts and report ownership
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id            TEXT PRIMARY KEY,
                email         TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'user',
                created_at    TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS user_id TEXT")
        await conn.execute("CREATE INDEX IF NOT EXISTS reports_user_idx ON reports (user_id, created_at DESC)")
        # Phase 3: every blocked request, for spotting attack patterns
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS security_events (
                id         BIGSERIAL PRIMARY KEY,
                kind       TEXT NOT NULL,
                detail     TEXT,
                ip         TEXT,
                user_id    TEXT,
                payload    TEXT,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("CREATE INDEX IF NOT EXISTS reports_created_idx ON reports (created_at DESC)")


async def ltm_store(config: Config, topic: str, report: str, report_id: str, sources: list[dict] | None = None,
                    user_id: str | None = None) -> None:
    embedding = await asyncio.to_thread(lambda: _model.encode(topic).tolist())
    pool = get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO reports (id, topic, report, embedding, created_at, user_id)
            VALUES ($1, $2, $3, $4::vector, $5, $6)
            ON CONFLICT (id) DO NOTHING
            """,
            report_id, topic, report, str(embedding), datetime.utcnow(), user_id,
        )
        if sources:
            await conn.executemany(
                "INSERT INTO sources (report_id, cite_num, url, title) VALUES ($1, $2, $3, $4)",
                [(report_id, s["id"], s["url"], s["title"]) for s in sources],
            )


async def ltm_search(config: Config, topic: str) -> dict | None:
    embedding = await asyncio.to_thread(lambda: _model.encode(topic).tolist())
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, topic, report, created_at, user_id,
                   1 - (embedding <=> $1::vector) AS similarity
            FROM reports
            WHERE created_at > NOW() - ($2 || ' days')::INTERVAL
              AND 1 - (embedding <=> $1::vector) > $3
            ORDER BY similarity DESC LIMIT 1
            """,
            str(embedding), str(config.ltm_days), config.ltm_threshold,
        )
        return dict(row) if row else None


async def ltm_search_related(config: Config, topic: str) -> str | None:
    """
    Finds a related (but not identical) previous report to use as reference context
    for the writer agent. Uses a lower threshold than ltm_search so it finds
    nearby topics rather than exact matches.
    """
    embedding = await asyncio.to_thread(lambda: _model.encode(topic).tolist())
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT report FROM reports
            WHERE 1 - (embedding <=> $1::vector) BETWEEN 0.5 AND $2
            ORDER BY created_at DESC LIMIT 1
            """,
            str(embedding), config.ltm_threshold - 0.01,
        )
        return row["report"] if row else None


async def ltm_diff(config: Config, topic: str) -> str | None:
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT report, created_at FROM reports WHERE topic = $1 ORDER BY created_at DESC LIMIT 2",
            topic,
        )
        if len(rows) < 2:
            return None
        old_lines = rows[1]["report"].splitlines(keepends=True)
        new_lines = rows[0]["report"].splitlines(keepends=True)
        diff_lines = list(difflib.unified_diff(
            old_lines, new_lines,
            fromfile=f"previous ({rows[1]['created_at'].date()})",
            tofile=f"latest ({rows[0]['created_at'].date()})",
            lineterm="",
        ))
        return "\n".join(diff_lines[:config.ltm_diff_limit * 10]) or "No significant changes detected."


# ─── Phase 2: report browsing for the frontend ────────────────────────────────

async def save_scores(report_id: str, scores: dict) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute("UPDATE reports SET scores = $2::jsonb WHERE id = $1", report_id, json.dumps(scores))


async def list_reports(user_id: str, query: str = "", limit: int = 50) -> list[dict]:
    """The user's own reports, newest first; optional case-insensitive text search."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, topic, LEFT(report, 240) AS preview, created_at, scores
            FROM reports
            WHERE user_id = $1
              AND ($2 = '' OR topic ILIKE '%' || $2 || '%' OR report ILIKE '%' || $2 || '%')
            ORDER BY created_at DESC LIMIT $3
            """,
            user_id, query, limit,
        )
    return [_row(r) for r in rows]


async def get_report(report_id: str, user_id: str) -> dict | None:
    """Phase 4: filtered by owner, so guessing another report's id returns nothing (no IDOR)."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, topic, report, created_at, scores FROM reports WHERE id = $1 AND user_id = $2",
            report_id, user_id,
        )
        if not row:
            return None
        srcs = await conn.fetch(
            "SELECT cite_num AS id, url, title FROM sources WHERE report_id = $1 ORDER BY cite_num", report_id
        )
    return {**_row(row), "sources": [dict(s) for s in srcs]}


async def get_previous_report(report_id: str, user_id: str) -> dict | None:
    """The same user's report on the same topic created just before this one."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT p.id, p.topic, p.report, p.created_at, p.scores
            FROM reports r JOIN reports p
              ON p.topic = r.topic AND p.created_at < r.created_at AND p.user_id = r.user_id
            WHERE r.id = $1 AND r.user_id = $2
            ORDER BY p.created_at DESC LIMIT 1
            """,
            report_id, user_id,
        )
    return _row(row) if row else None


async def delete_report(report_id: str, user_id: str) -> bool:
    async with get_pool().acquire() as conn:
        status = await conn.execute("DELETE FROM reports WHERE id = $1 AND user_id = $2", report_id, user_id)
    return status.endswith(" 1")


def _row(r) -> dict:
    d = dict(r)
    d["created_at"] = d["created_at"].isoformat()
    if isinstance(d.get("scores"), str):
        d["scores"] = json.loads(d["scores"])
    return d
