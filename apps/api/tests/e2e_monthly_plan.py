"""Drafts a monthly plan as the monthly plan workflow would, for the browser tests
(apps/web/e2e). The CMO monthly planner stays a draft until a live evaluation, so the product
cannot draft plans yet; this does what the workflow does with a scripted planner run and the
planner made active (tests/test_monthly_plans.py). Test data only; not part of the product.

    uv run python -m tests.e2e_monthly_plan <org id> <brand id> proposed|escalated

- ``proposed``: two clean items, a passing brand review; at the brand's autonomy level the
  plan waits for a person (two months ahead). The first item acts on the brand's accepted
  opportunity, and both take the first pillar of an approved strategy covering their day,
  when there are any.
- ``escalated``: one clean item and one the calendar refuses, twice; the plan is escalated
  (three months ahead).

Prints ``<status> <plan id> <month>`` on its last line.
"""

import asyncio
import sys
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents.contracts import BrandReview, MonthlyPlan, PlannedItem
from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.objectives.models import BusinessObjective
from mos.opportunities.models import ContentOpportunity
from mos.planning import monthly
from mos.planning.models import MarketingStrategy
from mos.workflow import service as workflow
from tests.test_monthly_plans import ACTIVE

PASS = BrandReview(verdict="pass", issues=[], confidence="high")


def _item(
    key: str,
    day: date,
    objective: UUID,
    fmt: str = "carousel",
    *,
    pillar: str | None = None,
    opportunity: UUID | None = None,
) -> PlannedItem:
    return PlannedItem.model_validate(
        {
            "pillar_key": pillar,
            "opportunity_id": opportunity,
            "key": key,
            "topic": f"Monsoon {key}",
            "brief": f"A {fmt} about monsoon travel.",
            "objective_id": objective,
            "kpi_key": "engaged_sessions",
            "channel": "instagram",
            "format": fmt,
            "day": day.isoformat(),
            "time": "10:00",
            "rationale": "Serves the brand's objective.",
        }
    )


async def _run(system: OrgContext, brand: UUID) -> UUID:
    async with tenant_session(system, get_sessionmaker()) as session:
        run = AgentExecution(
            organization_id=system.org_id,
            brand_id=brand,
            agent_id=monthly.PLANNER,
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="llm_structured",
            runtime_version=1,
            input_contract="cmo.monthly_plan_request@1",
            output_contract="cmo.monthly_plan@1",
            input_hash="1" * 64,
            status="succeeded",
            output={"scripted": True},
            tool_calls=[],
            cost_nanos=0,
            cost_limit_nanos=2_000_000_000,
            currency="USD",
            over_limit=False,
            latency_ms=10,
            requested_by_type="workflow",
        )
        session.add(run)
        await session.flush()
        return run.id


async def draft(org: UUID, brand: UUID, kind: str) -> str:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    month = monthly.first_of(date.today() + timedelta(days=62 if kind == "proposed" else 93))
    async with tenant_session(system, maker) as session:
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org, Membership.role == "owner")
            .limit(1)
        )
        objective = await session.scalar(
            select(BusinessObjective.id)
            .where(BusinessObjective.brand_id == brand, BusinessObjective.status == "active")
            .order_by(BusinessObjective.created_at)
            .limit(1)
        )
        opportunity = await session.scalar(
            select(ContentOpportunity.id)
            .where(ContentOpportunity.brand_id == brand, ContentOpportunity.status == "accepted")
            .order_by(ContentOpportunity.created_at)
            .limit(1)
        )
        strategy = await session.scalar(
            select(MarketingStrategy)
            .where(
                MarketingStrategy.brand_id == brand,
                MarketingStrategy.status == "approved",
                MarketingStrategy.period_start <= month + timedelta(days=4),
                MarketingStrategy.period_end >= month + timedelta(days=8),
            )
            .order_by(MarketingStrategy.version.desc())
            .limit(1)
        )
    pillar = str(strategy.pillars[0]["key"]) if strategy and strategy.pillars else None
    if owner is None or objective is None:
        raise SystemExit("the brand needs an owner and an active objective")
    person = OrgContext(
        org_id=org,
        actor_type="user",
        actor_id=owner,
        user_id=owner,
        role="owner",
        permissions=permissions_for("owner"),
    )
    async with tenant_session(person, maker) as session:
        plan = await monthly.request_plan(session, person, brand, month=month, entries_wanted=2)
    async with tenant_session(system, maker) as session:
        instance = await workflow.create_instance(
            session,
            system,
            brand_id=brand,
            definition_key="monthly_plan",
            definition_version=1,
            trigger_type="event",
            trigger_ref=f"monthly_plan:{plan.id}",
        )
        await monthly.start_drafting(session, system, plan.id, instance.id)

    clean = _item(
        "guide", month + timedelta(days=4), objective, pillar=pillar, opportunity=opportunity
    )
    second = _item("reel", month + timedelta(days=8), objective, "reel", pillar=pillar)
    if kind == "escalated":
        second = _item("letter", month + timedelta(days=8), objective, "newsletter")
    summary = "A month of monsoon travel ideas."
    for _ in range(1 if kind == "proposed" else 2):
        run = await _run(system, brand)
        async with tenant_session(system, maker) as session:
            output = MonthlyPlan(summary=summary, items=[clean, second])
            plan = await monthly.record_draft(session, system, plan.id, run, output)
    if kind == "escalated":
        async with tenant_session(system, maker) as session:
            plan = await monthly.escalate(session, system, plan.id)
    else:
        agent = OrgContext(org_id=org, actor_type="agent", actor_id=run)
        async with tenant_session(agent, maker) as session:
            plan = await monthly.decide(session, agent, plan.id, PASS, agents=ACTIVE)
    return f"{plan.status} {plan.id} {month.isoformat()}"


if __name__ == "__main__":
    org, brand, kind = sys.argv[1:4]
    if kind not in ("proposed", "escalated"):
        raise SystemExit("kind is proposed or escalated")
    sys.stdout.write(asyncio.run(draft(UUID(org), UUID(brand), kind)) + "\n")
