"""Writes the main version an "Ask the AI writer" request asked for, as the content production
workflow would, for the explainer videos (tools/video) and browser tests. They run without a
workflow worker or a live model, so a request made on the page stays "requested"; this does
the workflow's own steps on the brief's open request with a scripted copywriter and QA team
(Brand Guardian, content critic), storing their runs the way tests/test_content_production.py
does. Test data only; not part of the product.

    uv run python -m tests.e2e_content_production <org id> <brand id> <brief id>

The copywriter's words come from ``COPY`` (a short travel post that states no figures, so
the checks pass); the QA team passes it. Prints ``<status> <master content id>`` on its
last line.
"""

import asyncio
import sys
from typing import Any
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.creative import production as svc
from mos.creative import qa_team
from mos.creative.models import OPEN_PRODUCTION, ContentProduction
from mos.workflow import service as workflow
from tests.doubles import CRITIC_PASS

COPY: dict[str, Any] = {
    "concept": "Swap the city heat for cool hill air",
    "headline": "Your cool weekend is closer than you think",
    "core_message": "The hills are an easy weekend away, with cool air and cosy stays.",
    "body": (
        "Picture this: misty mornings, quiet mountain roads and a warm cup of chai on a "
        "balcony. Our hill station weekends are planned for you from start to finish, so all "
        "you pack is a jacket. Pick a weekend, and we will handle the rest."
    ),
    "claim_ids": [],
    "cta": "Book a weekend trip",
    "rationale": "Leads with the feeling of cool air, then makes booking feel easy.",
    "confidence": "high",
}
REVIEW: dict[str, Any] = {"verdict": "pass", "issues": [], "confidence": "high"}
# What each reviewer of the QA team says when it passes the work.
PASSES: dict[str, dict[str, Any]] = {"d5.brand_guardian": REVIEW, "d5.content_critic": CRITIC_PASS}


# The contracts each scripted agent's run carries: (input, output).
CONTRACTS: dict[str, tuple[str, str]] = {
    "d5.brand_guardian": ("brand_guardian.request@1", "brand_guardian.review@1"),
    "d5.content_critic": ("qa.critic_request@1", "qa.critic_review@1"),
    "d4.copywriter": ("creative.copy_request@1", "creative.master_copy@1"),
    "d4.social_writer": ("creative.adaptation_request@1", "creative.adaptations@1"),
}


async def run_of(ctx: OrgContext, brand: UUID, agent: str, output: dict[str, Any]) -> UUID:
    """A finished run of a scripted agent, stored as the agent runtime stores one."""
    guardian = agent == "d5.brand_guardian"
    input_contract, output_contract = CONTRACTS[agent]
    async with tenant_session(ctx, get_sessionmaker()) as s:
        run = AgentExecution(
            organization_id=ctx.org_id,
            brand_id=brand,
            agent_id=agent,
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="hybrid" if guardian else "llm_tool_loop",
            runtime_version=1,
            input_contract=input_contract,
            output_contract=output_contract,
            input_hash="1" * 64,
            status="succeeded",
            output=output,
            checks=[] if guardian else None,
            tool_calls=[],
            cost_nanos=0,
            cost_limit_nanos=500_000_000,
            currency="USD",
            over_limit=False,
            latency_ms=10,
            requested_by_type="workflow",
        )
        s.add(run)
        await s.flush()
        return run.id


async def write(org: UUID, brand: UUID, brief_id: UUID) -> str:
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=None)
    maker = get_sessionmaker()
    async with tenant_session(ctx, maker) as s:
        row = await s.scalar(
            select(ContentProduction).where(
                ContentProduction.brief_id == brief_id,
                ContentProduction.status.in_(OPEN_PRODUCTION),
            )
        )
    if row is None:
        return "none -"
    production_id, status = row.id, row.status
    if status == "requested":
        await _write(ctx, brand, production_id)
    async with tenant_session(ctx, maker) as s:
        row = await s.get_one(ContentProduction, production_id)
        status = row.status
    for _ in qa_team.TEAM:
        if row.status != "reviewing" or row.master_content_id is None:
            break
        async with tenant_session(ctx, maker) as s:
            agent = await qa_team.next_reviewer(s, "master_content", row.master_content_id)
        if agent is None:
            break
        review = await run_of(ctx, brand, agent, PASSES[agent])
        async with tenant_session(ctx, maker) as s:
            row = await svc.record_review(s, ctx, production_id, review)
    return f"{row.status} {row.master_content_id}"


async def _write(ctx: OrgContext, brand: UUID, production_id: UUID) -> None:
    maker = get_sessionmaker()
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
        await svc.start(s, ctx, production_id, made.id)
    run = await run_of(ctx, brand, svc.WRITER, COPY)
    async with tenant_session(ctx, maker) as s:
        await svc.record_copy(s, ctx, production_id, run)


if __name__ == "__main__":
    org_id, brand_id, brief = sys.argv[1:4]
    result = asyncio.run(write(UUID(org_id), UUID(brand_id), UUID(brief)))
    sys.stdout.write(result + "\n")
