"""Does every AI team step that is waiting in a brand, as the content and adaptation
production workflows would, for the explainer videos (tools/video) and browser tests. They
run without a workflow worker or a live model, so a post the AI team was asked to make stays
"requested"; this runs each open request with a scripted copywriter, social writer and Brand
Guardian, storing their runs the way tests/test_content_production.py and
tests/test_adaptation_production.py do. Test data only; not part of the product.

    uv run python -m tests.e2e_ai_team <org id> <brand id>

The copywriter's words come from ``tests.e2e_content_production.COPY`` for the brief whose
topic is ``HERO`` and are made from the brief's own topic for the others (short travel posts
that state no figures, so the checks pass). The social writer keeps the main version's words
for each format; the QA team passes everything. Prints one ``<kind> <status> <id>`` line per
request it moved.
"""

import asyncio
import sys
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.creative import adaptation_production as adapt
from mos.creative import production, qa_team
from mos.creative.models import (
    OPEN_PRODUCTION,
    AdaptationProduction,
    ContentBrief,
    ContentProduction,
    MasterContent,
)
from mos.workflow import service as workflow
from tests.e2e_content_production import COPY, PASSES, run_of

HERO: Final = "Five hill stations for a cool weekend"


def copy_for(topic: str, cta: str | None) -> dict[str, Any]:
    if topic == HERO:
        return COPY
    return {
        "concept": topic,
        "headline": topic[:200],
        "core_message": f"{topic}, planned for you from start to finish.",
        "body": (
            f"{topic}. We plan the stays, the travel and the little extras, so you only "
            "pick the dates. Ask us, and we will put together a trip that fits."
        ),
        "claim_ids": [],
        "cta": cta or "Plan your trip",
        "rationale": "Leads with the trip, then makes planning feel easy.",
        "confidence": "high",
    }


async def _contents(ctx: OrgContext, brand: UUID) -> list[str]:
    maker = get_sessionmaker()
    out = []
    async with tenant_session(ctx, maker) as s:
        rows = (
            await s.execute(
                select(ContentProduction, ContentBrief)
                .join(ContentBrief, ContentBrief.id == ContentProduction.brief_id)
                .where(
                    ContentProduction.brand_id == brand,
                    ContentProduction.status.in_(OPEN_PRODUCTION),
                )
            )
        ).all()
        todo = [(p.id, p.status, b.topic, b.cta) for p, b in rows]
    for production_id, status, topic, cta in todo:
        if status == "requested":
            async with tenant_session(ctx, maker) as s:
                made = await workflow.create_instance(
                    s,
                    ctx,
                    brand_id=brand,
                    definition_key="content_production",
                    definition_version=1,
                    trigger_type="event",
                    trigger_ref=f"content_production:{production_id}",
                )
                await production.start(s, ctx, production_id, made.id)
            run = await run_of(ctx, brand, production.WRITER, copy_for(topic, cta))
            async with tenant_session(ctx, maker) as s:
                row = await production.record_copy(s, ctx, production_id, run)
                status = row.status
        for _ in qa_team.TEAM:
            if status != "reviewing" or row.master_content_id is None:
                break
            async with tenant_session(ctx, maker) as s:
                agent = await qa_team.next_reviewer(s, "master_content", row.master_content_id)
            if agent is None:
                break
            review = await run_of(ctx, brand, agent, PASSES[agent])
            async with tenant_session(ctx, maker) as s:
                row = await production.record_review(s, ctx, production_id, review)
                status = row.status
        out.append(f"content {status} {production_id}")
    return out


def _adapted(target: dict[str, Any], master: MasterContent) -> dict[str, Any]:
    words = f"{master.headline}\n\n{master.body}\n\n{master.cta or ''}".strip()
    return {
        "channel": target["channel"],
        "format": target["format"],
        "mode": "minor",
        "texts": [{"name": "text", "text": words}],
        "rationale": "Kept the main version's words for the feed.",
    }


async def _adaptations(ctx: OrgContext, brand: UUID) -> list[str]:
    maker = get_sessionmaker()
    out = []
    async with tenant_session(ctx, maker) as s:
        ids = list(
            await s.scalars(
                select(AdaptationProduction.id).where(
                    AdaptationProduction.brand_id == brand,
                    AdaptationProduction.status.in_(("requested", "writing", "reviewing")),
                )
            )
        )
    for production_id in ids:
        async with tenant_session(ctx, maker) as s:
            row = await s.get_one(AdaptationProduction, production_id)
            if row.status == "requested":
                made = await workflow.create_instance(
                    s,
                    ctx,
                    brand_id=brand,
                    definition_key="adaptation_production",
                    definition_version=1,
                    trigger_type="event",
                    trigger_ref=f"adaptation_production:{production_id}",
                )
                row = await adapt.start(s, ctx, production_id, made.id)
            master = await s.get_one(MasterContent, row.master_content_id)
            pending = [dict(t) for t in adapt.to_write(row)]
            status = row.status
        if status == "writing" and pending:
            written = {
                "adaptations": [_adapted(t, master) for t in pending],
                "confidence": "high",
            }
            run = await run_of(ctx, brand, adapt.WRITER, written)
            async with tenant_session(ctx, maker) as s:
                row = await adapt.record_adaptations(s, ctx, production_id, run)
                status = row.status
        for _ in range(10):
            async with tenant_session(ctx, maker) as s:
                row = await s.get_one(AdaptationProduction, production_id)
                nxt = adapt.next_review(row)
                if row.status != "reviewing" or nxt is None:
                    status = row.status
                    break
            async with tenant_session(ctx, maker) as s:
                agent = await qa_team.next_reviewer(
                    s, "channel_adaptation", UUID(nxt["adaptation_id"])
                )
            if agent is None:
                break
            review = await run_of(ctx, brand, agent, PASSES[agent])
            async with tenant_session(ctx, maker) as s:
                row = await adapt.record_review(
                    s, ctx, production_id, UUID(nxt["adaptation_id"]), review
                )
                status = row.status
        out.append(f"adaptation {status} {production_id}")
    return out


async def work(org: UUID, brand: UUID) -> list[str]:
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=None)
    return await _contents(ctx, brand) + await _adaptations(ctx, brand)


if __name__ == "__main__":
    org_id, brand_id = sys.argv[1:3]
    for line in asyncio.run(work(UUID(org_id), UUID(brand_id))):
        sys.stdout.write(line + "\n")
