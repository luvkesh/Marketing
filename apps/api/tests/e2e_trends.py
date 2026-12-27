"""Stands in for what the browser test of trend pages (apps/web/e2e/trends.spec.ts) cannot do
through the UI: a Search Console sync, a finished read of the site, and the writers'
workflows (no Temporal worker runs there). Test data only; not part of the product.

    uv run python -m tests.e2e_trends seed <org id> <brand id>
        stores two weeks of Search Console query rows for the brand (as a sync stores them),
        detects its trends, and records a finished read of its site's domain with one page
    uv run python -m tests.e2e_trends stop-writers <org id> <brand id>
        stops the brand's content and blog post productions nobody is writing, so a person
        writes the version in the UI instead
"""

import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.connectors.sdk import SyncResult, SyncWindow
from mos.connectors.search_console import parse
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative.models import AdaptationProduction, ContentProduction
from mos.iam.models import Membership
from mos.measurement import service as measurement
from mos.research import trends
from mos.research.models import ResearchCapture, ResearchSiteRead, ResearchSource
from mos.website.models import Site
from tests.test_search_query_reports import answers
from tests.test_trends import weeks


async def _seed(org_id: UUID, brand_id: UUID) -> dict[str, object]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    now = datetime.now(UTC)
    # The two weeks end three days ago, as a fresh Search Console sync does: a trend from
    # long ago is shown as old and not offered as an idea (bug t2-5).
    sample = weeks()
    shift = now.date() - timedelta(days=3) - max(sample)
    days = {day + shift: rows for day, rows in sample.items()}
    raw = answers(days)
    async with tenant_session(ctx, maker) as session:
        source = await measurement.create_connector_source(
            session,
            ctx,
            brand_id,
            kind="search_console",
            connector="search_console",
            name="sc-domain:e2e.example (search_console)",
            channel="organic_search",
            account_ref=f"sc-domain:e2e-{uuid4().hex[:6]}.example",
            realm="live",
            settlement_days=4,
        )
        await measurement.ingest_connector_sync(
            session,
            ctx,
            store,
            source,
            resource="search_queries",
            window=SyncWindow(min(days), max(days)),
            result=SyncResult(raw, "application/json", tuple(parse(raw, "organic_search"))),
        )
        found = await trends.detect(
            session, ctx, brand_id, today=now.date(), realm="live", data_source_id=source.id
        )
        site = await session.scalar(
            select(Site).where(Site.brand_id == brand_id).order_by(Site.created_at).limit(1)
        )
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org_id, Membership.role == "owner")
            .limit(1)
        )
        if site is None or owner is None:
            raise SystemExit("the brand needs a site and an owner first")
        read = ResearchSiteRead(
            organization_id=org_id,
            brand_id=brand_id,
            domain=site.domain,
            max_pages=10,
            status="read",
            sitemaps=[],
            requested_by=owner,
            finished_at=now,
        )
        session.add(read)
        await session.flush()
        url = f"https://{site.domain}/blog/goa-beaches"
        page = "Goa beaches in the winter: where the sand is quiet."
        key = f"e2e/{uuid4()}"
        await store.put_once(f"{key}.txt", page.encode(), "text/plain; charset=utf-8")
        await store.put_once(f"{key}.html", page.encode(), "text/html")
        cited = ResearchSource(
            organization_id=org_id,
            brand_id=brand_id,
            kind="web_page",
            title=url,
            url=url,
            retrieved_at=now,
            content_hash=hashlib.sha256(page.encode()).hexdigest(),
            snapshot_storage_key=f"{key}.html",
            text_storage_key=f"{key}.txt",
            max_grade="C",
            data_realm="live",
            created_by_type="user",
            created_by_id=owner,
        )
        session.add(cited)
        await session.flush()
        session.add(
            ResearchCapture(
                organization_id=org_id,
                brand_id=brand_id,
                url=url,
                status="captured",
                source_id=cited.id,
                site_read_id=read.id,
                finished_at=now,
            )
        )
        return {"trends": sorted(t.term for t in found.created)}


async def _stop_writers(org_id: UUID, brand_id: UUID) -> dict[str, object]:
    maker = get_sessionmaker()
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    stopped = 0
    async with tenant_session(ctx, maker) as session:
        for model in (ContentProduction, AdaptationProduction):
            stopped += len(
                (
                    await session.execute(
                        update(model)
                        .where(model.brand_id == brand_id, model.status == "requested")
                        .values(
                            status="failed",
                            reason="No writer runs in the browser tests; a person writes it.",
                            finished_at=datetime.now(UTC),
                        )
                        .returning(model.id)
                    )
                ).all()
            )
    return {"stopped": stopped}


def main() -> None:
    command, org, brand = sys.argv[1], UUID(sys.argv[2]), UUID(sys.argv[3])
    work = {"seed": _seed, "stop-writers": _stop_writers}[command]
    sys.stdout.write(json.dumps(asyncio.run(work(org, brand))) + "\n")


if __name__ == "__main__":
    main()
