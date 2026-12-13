"""Integration tests against real Postgres and Redis (docker compose or CI services)."""

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from mos.core.config import Settings
from mos.main import create_app
from tests.conftest import DbHandles

pytestmark = pytest.mark.integration


async def test_readyz_against_real_dependencies(test_db: DbHandles) -> None:
    app = create_app(Settings(database_url=test_db.app_url))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/readyz")
    assert resp.status_code == 200, resp.json()


async def test_pgvector_extension_available(test_db: DbHandles) -> None:
    engine = create_async_engine(test_db.owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            version = (
                await conn.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                )
            ).scalar_one()
    finally:
        await engine.dispose()
    assert version


async def test_redis_roundtrip() -> None:
    client: Redis = Redis.from_url(str(Settings().redis_url))
    try:
        await client.set("mos:ci:probe", "1", ex=10)
        assert await client.get("mos:ci:probe") == b"1"
    finally:
        await client.aclose()
