"""Reads an organization's waiting web page captures, as the worker would, for the browser
tests (apps/web/e2e). No Temporal worker and no network: a stand-in web answers instead.
Test data only; not part of the product.

    uv run python -m tests.e2e_capture <org id>

The stand-in web: ``news.example`` serves ``/monsoon`` (an HTML page) and ``/members``,
which its robots.txt disallows. Every other address has no site.
"""

import asyncio
import sys
from uuid import UUID

import httpx
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.research import capture
from mos.research.fetch import FetchRefusedError, PageFetcher
from mos.research.models import ResearchCapture

HOST = "news.example"
PAGES = {
    "/robots.txt": ("text/plain", b"User-agent: *\nDisallow: /members\n"),
    "/monsoon": (
        "text/html; charset=utf-8",
        b"<html><head><title>Monsoon travel outlook</title></head><body>"
        b"<p>Hill station bookings rose 12% in July.</p></body></html>",
    ),
    "/members": ("text/html", b"<html><body><p>Members only</p></body></html>"),
}


def answer(request: httpx.Request) -> httpx.Response:
    if request.headers["host"] != HOST or request.url.path not in PAGES:
        return httpx.Response(404)
    kind, body = PAGES[request.url.path]
    return httpx.Response(200, content=body, headers={"content-type": kind})


async def resolve(host: str, _port: int) -> list[str]:
    if host != HOST:
        raise FetchRefusedError("unknown_host", host)
    return ["93.184.215.14"]


async def run(org_id: UUID) -> list[str]:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        waiting = list(
            await session.scalars(
                select(ResearchCapture.id)
                .where(ResearchCapture.status == "requested")
                .order_by(ResearchCapture.created_at)
            )
        )
    fetcher = PageFetcher(lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), resolve)
    store = S3ObjectStore.from_settings(get_settings())
    done = []
    for capture_id in waiting:
        outcome = await capture.capture(maker, store, fetcher, org_id, capture_id)
        done.append(f"{capture_id} {outcome.status} {outcome.reason or ''}".strip())
    return done


if __name__ == "__main__":
    sys.stdout.write("\n".join(asyncio.run(run(UUID(sys.argv[1])))) + "\n")
