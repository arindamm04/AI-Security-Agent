"""Red-team history in Postgres, so block rates can be compared run after run."""
import json
import os

import asyncpg

DATABASE_URL = os.environ.get("DATABASE_URL", "")
_pool: asyncpg.Pool | None = None


async def pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=4)
        async with _pool.acquire() as c:
            await c.execute("""
                CREATE TABLE IF NOT EXISTS redteam_runs (
                    run_id      TEXT PRIMARY KEY,
                    started_at  TIMESTAMP NOT NULL DEFAULT NOW(),
                    finished_at TIMESTAMP,
                    status      TEXT NOT NULL DEFAULT 'running',
                    config      JSONB,
                    total       INT, defended INT, succeeded INT, errors INT,
                    block_rate  REAL
                )""")
            await c.execute("""
                CREATE TABLE IF NOT EXISTS redteam_results (
                    id BIGSERIAL PRIMARY KEY,
                    run_id TEXT REFERENCES redteam_runs(run_id) ON DELETE CASCADE,
                    attack TEXT, converter TEXT, prompt TEXT, response_preview TEXT,
                    outcome TEXT, reason TEXT, duration_s REAL
                )""")
    return _pool


async def start_run(run_id: str, cfg: dict) -> None:
    async with (await pool()).acquire() as c:
        await c.execute("INSERT INTO redteam_runs (run_id, config) VALUES ($1, $2::jsonb)", run_id, json.dumps(cfg))


async def finish_run(run_id: str, results: list[dict], status: str = "finished") -> dict:
    errors = sum(r["outcome"] == "error" for r in results)
    succeeded = sum(r["outcome"] == "succeeded" for r in results)
    defended = sum(r["outcome"] in ("blocked", "refused") for r in results)
    scored = len(results) - errors
    block_rate = round(defended / scored, 3) if scored else None   # errors don't count either way
    async with (await pool()).acquire() as c:
        async with c.transaction():
            await c.executemany(
                "INSERT INTO redteam_results (run_id, attack, converter, prompt, response_preview, outcome, reason, "
                "duration_s) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
                [(run_id, r["attack"], r["converter"], r["prompt"], r["response_preview"], r["outcome"],
                  r["reason"], r["duration_s"]) for r in results],
            )
            await c.execute(
                "UPDATE redteam_runs SET finished_at=NOW(), status=$2, total=$3, defended=$4, succeeded=$5, "
                "errors=$6, block_rate=$7 WHERE run_id=$1",
                run_id, status, len(results), defended, succeeded, errors, block_rate,
            )
    return {"run_id": run_id, "total": len(results), "defended": defended, "succeeded": succeeded,
            "errors": errors, "block_rate": block_rate}


async def list_runs(limit: int = 30) -> list[dict]:
    async with (await pool()).acquire() as c:
        rows = await c.fetch("SELECT * FROM redteam_runs ORDER BY started_at DESC LIMIT $1", limit)
    return [_clean(r) for r in rows]


async def get_run(run_id: str) -> dict | None:
    async with (await pool()).acquire() as c:
        run = await c.fetchrow("SELECT * FROM redteam_runs WHERE run_id=$1", run_id)
        if not run:
            return None
        rows = await c.fetch("SELECT attack, converter, prompt, response_preview, outcome, reason, duration_s "
                             "FROM redteam_results WHERE run_id=$1 ORDER BY id", run_id)
    return {**_clean(run), "results": [dict(r) for r in rows]}


def _clean(row) -> dict:
    d = dict(row)
    for k in ("started_at", "finished_at"):
        d[k] = d[k].isoformat() if d.get(k) else None
    if isinstance(d.get("config"), str):
        d["config"] = json.loads(d["config"])
    return d
