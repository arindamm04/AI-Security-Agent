"""
Integration tests against a REAL Postgres with pgvector (CI starts one as a service).
Run locally:  docker compose up -d postgres
              TEST_DATABASE_URL=postgresql://dbadmin:localpassword@localhost:5432/researchdb pytest -m integration
"""
import asyncio
import os
import uuid

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"),
]


def run(coro):
    return asyncio.run(coro)


async def _setup():
    from app.cache import cache_migrate
    from app.config import Config
    from app.memory import db_migrate
    from app.pool import get_pool, init_pool
    cfg = Config()
    await init_pool(cfg)
    await db_migrate(cfg)
    await db_migrate(cfg)  # migrations must be safe to run twice
    await cache_migrate()
    return cfg, get_pool()


def test_reports_are_owner_filtered_and_cascade():
    async def body():
        from app.memory import delete_report, get_previous_report, get_report, list_reports, ltm_store
        from app.pool import close_pool
        cfg, pool = await _setup()
        alice, bob = str(uuid.uuid4()), str(uuid.uuid4())
        topic = f"topic-{uuid.uuid4().hex[:6]}"
        r1, r2 = str(uuid.uuid4()), str(uuid.uuid4())
        src = [{"id": 1, "url": "https://a.example", "title": "A"}]
        await ltm_store(cfg, topic, "first report [1]", r1, src, user_id=alice)
        await asyncio.sleep(0.01)
        await ltm_store(cfg, topic, "second report [1]", r2, src, user_id=alice)

        got = await get_report(r2, alice)
        assert got["sources"] == [{"id": 1, "url": "https://a.example", "title": "A"}]
        assert await get_report(r2, bob) is None                     # no IDOR
        assert (await get_previous_report(r2, alice))["id"] == r1    # compare view
        assert len(await list_reports(alice, topic)) == 2 and await list_reports(bob, topic) == []
        assert await delete_report(r2, bob) is False
        assert await delete_report(r2, alice) is True
        async with pool.acquire() as c:                              # sources deleted with the report
            assert await c.fetchval("SELECT COUNT(*) FROM sources WHERE report_id=$1", r2) == 0
        await close_pool()
    run(body())


def test_semantic_cache_roundtrip_and_threshold():
    async def body():
        from app.cache import cache_get, cache_set
        from app.memory import ltm_store
        from app.pool import close_pool
        cfg, _ = await _setup()
        user, rid = str(uuid.uuid4()), str(uuid.uuid4())
        query = f"solid state battery outlook {uuid.uuid4().hex[:6]}"
        await ltm_store(cfg, query, "battery report", rid, user_id=user)
        await cache_set(cfg, query, rid)
        hit = await cache_get(cfg, query)
        assert hit["report_id"] == rid and hit["report"] == "battery report" and hit["user_id"] == user
        assert await cache_get(cfg, "medieval french poetry and pastry recipes") is None
        await close_pool()
    run(body())


def test_user_delete_removes_their_reports():
    async def body():
        from app.auth import authenticate, create_user, delete_user
        from app.memory import get_report, ltm_store
        from app.pool import close_pool
        cfg, _ = await _setup()
        email = f"it-{uuid.uuid4().hex[:8]}@example.com"
        user = await create_user(email, "password123", [])
        assert (await authenticate(email, "password123")).id == user.id
        rid = str(uuid.uuid4())
        await ltm_store(cfg, "anything", "text", rid, user_id=user.id)
        await delete_user(user.id)
        assert await get_report(rid, user.id) is None
        await close_pool()
    run(body())
