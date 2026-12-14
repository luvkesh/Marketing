"""The brand's website read and guideline proposals, for the browser tests (apps/web/e2e).

``read`` reads the brand's waiting site read as the SiteRead workflow would, without Temporal
and without the network: a stand-in web answers for ``brand.example`` (robots.txt, a sitemap
and three pages, one of which robots.txt disallows). The brand profiler stays a draft until a
live evaluation, so ``draft`` asks it for proposals from the latest finished read in the
brand owner's name and does what the ProfileDraft workflow does, with a scripted run and the
profiler made active (tests/test_profile_drafts.py). Test data only; not part of the product.

    uv run python -m tests.e2e_website read <org id> <brand id>
    uv run python -m tests.e2e_website draft <org id> <brand id>

Each prints ``<status> <id>`` on its last line.
"""

import asyncio
import sys
from uuid import UUID

import httpx
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents import registry
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.orchestration import agent_tasks, profile_draft
from mos.orchestration.types import ProfileDraftRunRequest
from mos.research import capture, profile_drafts, site
from mos.research.fetch import FetchRefusedError, PageFetcher
from mos.research.models import ResearchSiteRead
from tests.test_profile_drafts import Profiler, profilers, services

HOSTS = {"brand.example", "www.brand.example"}
SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://brand.example/about</loc></url>
  <url><loc>https://brand.example/members/offers</loc></url>
  <url><loc>https://brand.example/flights/goa</loc></url>
</urlset>"""


def _page(title: str, body: str) -> tuple[str, bytes]:
    html = f"<html><head><title>{title}</title></head><body><p>{body}</p></body></html>"
    return "text/html; charset=utf-8", html.encode()


PAGES = {
    "/robots.txt": (
        "text/plain",
        b"User-agent: *\nDisallow: /members\nSitemap: https://brand.example/sitemap.xml\n",
    ),
    "/sitemap.xml": ("application/xml", SITEMAP),
    "/": _page("Example Travel", "Flights and holidays across India, booked in minutes."),
    "/about": _page("About us", "We keep prices fair and say things plainly."),
    "/flights/goa": _page("Flights to Goa", "Daily flights to Goa from Delhi and Mumbai."),
}


def answer(request: httpx.Request) -> httpx.Response:
    if request.headers["host"] not in HOSTS or request.url.raw_path.decode() not in PAGES:
        return httpx.Response(404)
    kind, body = PAGES[request.url.raw_path.decode()]
    return httpx.Response(200, content=body, headers={"content-type": kind})


async def resolve(host: str, _port: int) -> list[str]:
    if host not in HOSTS:
        raise FetchRefusedError("unknown_host", host)
    return ["93.184.215.14"]


async def read(org: UUID, brand: UUID) -> str:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        waiting = await session.scalar(
            select(ResearchSiteRead.id).where(
                ResearchSiteRead.brand_id == brand, ResearchSiteRead.status == "requested"
            )
        )
    if waiting is None:
        raise SystemExit("ask for a read of the website first")
    fetcher = PageFetcher(lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), resolve)
    store = S3ObjectStore.from_settings(get_settings())
    for capture_id in await site.discover(maker, fetcher, org, waiting):
        await capture.capture(maker, store, fetcher, org, capture_id)
    row = await site.finish(maker, org, waiting)
    return f"{row.status} {row.id}"


def _activate() -> None:
    """The real definitions, with the brand profiler active, as the tests' fixture does."""
    real = [d for d in registry.registry().versions() if d.id != profile_drafts.PROFILER]
    agents = registry.Registry(real + profilers())
    agent_tasks.registry = lambda: agents  # type: ignore[attr-defined,assignment]


async def draft(org: UUID, brand: UUID) -> str:
    _activate()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(get_settings())
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        finished = await session.scalar(
            select(ResearchSiteRead.id)
            .where(ResearchSiteRead.brand_id == brand, ResearchSiteRead.status == "read")
            .order_by(ResearchSiteRead.created_at.desc())
            .limit(1)
        )
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org, Membership.role == "owner")
            .limit(1)
        )
    if finished is None:
        raise SystemExit("read the website first")
    if owner is None:
        raise SystemExit("the organization needs an owner")
    person = OrgContext(
        org_id=org,
        actor_type="user",
        actor_id=owner,
        user_id=owner,
        role="owner",
        permissions=permissions_for("owner"),
    )
    async with tenant_session(person, maker) as session:
        row = await profile_drafts.ask(session, person, brand, finished)
        draft_id = row.id
    request = ProfileDraftRunRequest(org_id=org, draft_id=draft_id)
    async with tenant_session(system, maker) as session:
        step = await profile_draft.prepare(session, system, request, f"e2e/{uuid7()}")
    if step.next == "done" or step.task_id is None:
        return f"{step.status} {draft_id}"
    async with tenant_session(system, maker) as session:
        await agent_tasks.claim(session, system, step.task_id)
    async with tenant_session(system, maker) as session:
        await agent_tasks.run(
            session, system, services(Profiler(), store), step.task_id, final_attempt=True
        )
    async with tenant_session(system, maker) as session:
        step = await profile_draft.record(session, system, request, step.task_id)
    return f"{step.status} {draft_id}"


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["read", org, brand]:
            sys.stdout.write(asyncio.run(read(UUID(org), UUID(brand))) + "\n")
        case ["draft", org, brand]:
            sys.stdout.write(asyncio.run(draft(UUID(org), UUID(brand))) + "\n")
        case _:
            raise SystemExit(__doc__)
