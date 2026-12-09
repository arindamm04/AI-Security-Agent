"""
Phase 6: semantic cache on pgvector.

Before: every lookup fetched EVERY cached embedding from Redis and compared them one by one in
Python, so lookups got slower with every report. Now Postgres does the search with an HNSW index,
which finds the nearest embedding in roughly logarithmic time however large the cache grows.
"""
import asyncio
from datetime import datetime, timedelta

from app.config import Config
from app.memory import _model
from app.pool import get_pool


async def cache_migrate() -> None:
    async with get_pool().acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS semantic_cache (
                id         BIGSERIAL PRIMARY KEY,
                query      TEXT NOT NULL,
                report_id  TEXT NOT NULL,
                embedding  vector(384) NOT NULL,
                expires_at TIMESTAMP NOT NULL
            )
        """)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS semantic_cache_hnsw ON semantic_cache "
            "USING hnsw (embedding vector_cosine_ops)"
        )


async def _embed(text: str) -> str:
    vector = await asyncio.to_thread(lambda: _model.encode(text).tolist())
    return str(vector)


async def cache_get(config: Config, query: str) -> dict | None:
    """Return {"report_id", "report", "user_id"} of the closest fresh cached report, or None."""
    emb = await _embed(query)
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT c.report_id, r.report, r.user_id, 1 - (c.embedding <=> $1::vector) AS similarity
            FROM semantic_cache c JOIN reports r ON r.id = c.report_id
            WHERE c.expires_at > NOW()
            ORDER BY c.embedding <=> $1::vector     -- ORDER BY distance is what lets the index work
            LIMIT 1
            """,
            emb,
        )
    if row and row["similarity"] >= config.cache_similarity_threshold:
        return dict(row)
    return None


async def cache_set(config: Config, query: str, report_id: str) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            "INSERT INTO semantic_cache (query, report_id, embedding, expires_at) VALUES ($1, $2, $3::vector, $4)",
            query, report_id, await _embed(query), datetime.utcnow() + timedelta(seconds=config.cache_ttl),
        )
        await conn.execute("DELETE FROM semantic_cache WHERE expires_at < NOW()")  # keep the table small
