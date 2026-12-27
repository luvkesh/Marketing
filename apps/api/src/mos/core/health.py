"""Liveness and readiness probes.

``/healthz`` answers whether the process is up. ``/readyz`` answers whether its
dependencies are reachable, so a load balancer only routes traffic to instances that
can serve it. A dependency that cannot be checked is reported as failing, never as OK.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from mos.core.config import Settings

CheckFn = Callable[[], Awaitable[None]]


class DependencyStatus(BaseModel):
    name: str
    status: Literal["ok", "failing"]
    detail: str | None = None


class ReadinessReport(BaseModel):
    status: Literal["ready", "not_ready"]
    dependencies: list[DependencyStatus]


def postgres_check(settings: Settings) -> CheckFn:
    async def check() -> None:
        engine = create_async_engine(
            str(settings.database_url), pool_pre_ping=False, hide_parameters=True
        )
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    return check


def redis_check(settings: Settings) -> CheckFn:
    async def check() -> None:
        client: Redis = Redis.from_url(str(settings.redis_url))
        try:
            await client.ping()
        finally:
            await client.aclose()

    return check


async def run_checks(checks: dict[str, CheckFn], timeout_seconds: float) -> ReadinessReport:
    async def run_one(name: str, fn: CheckFn) -> DependencyStatus:
        try:
            await asyncio.wait_for(fn(), timeout=timeout_seconds)
        except TimeoutError:
            return DependencyStatus(name=name, status="failing", detail="timeout")
        except Exception as exc:  # any failure means not ready
            return DependencyStatus(name=name, status="failing", detail=type(exc).__name__)
        return DependencyStatus(name=name, status="ok")

    results = await asyncio.gather(*(run_one(n, f) for n, f in checks.items()))
    ready = all(r.status == "ok" for r in results)
    return ReadinessReport(status="ready" if ready else "not_ready", dependencies=list(results))


def build_router(settings: Settings, checks: dict[str, CheckFn] | None = None) -> APIRouter:
    router = APIRouter(tags=["health"])
    dependency_checks = (
        checks
        if checks is not None
        else {
            "postgres": postgres_check(settings),
            "redis": redis_check(settings),
        }
    )

    @router.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "alive"}

    @router.get("/readyz", response_model=ReadinessReport)
    async def readyz(response: Response) -> ReadinessReport:
        report = await run_checks(dependency_checks, settings.dependency_timeout_seconds)
        if report.status != "ready":
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return report

    return router
