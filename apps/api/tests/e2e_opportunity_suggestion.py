"""Answers a request for opportunity suggestions as the opportunity suggestion workflow would,
for the browser tests (apps/web/e2e). The opportunity analyst stays a draft until a live
evaluation, so the product cannot suggest opportunities yet; this asks in the brand owner's
name with the brand's most relevant active findings, then does what the workflow does with a
scripted agent run and the agent made active (tests/test_opportunity_suggestions.py): it
reads the findings and proposes one candidate for each of the first two, linking the first
objective and audience segment. Test data only; not part of the product.

    uv run python -m tests.e2e_opportunity_suggestion <org id> <brand id> ["<focus>"]

Prints ``<status> <suggestion id>`` on its last line.
"""

import asyncio
import sys
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents import registry
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.opportunities import suggestions
from mos.orchestration import agent_tasks, opportunity_suggestion
from mos.orchestration.types import OpportunitySuggestionRunRequest
from tests.test_opportunity_suggestions import Analyst, analysts, services


def _activate() -> None:
    """The real definitions, with the analyst active, as the tests' fixture does."""
    real = [d for d in registry.registry().versions() if d.id != suggestions.ANALYST]
    agents = registry.Registry(real + analysts())
    agent_tasks.registry = lambda: agents  # type: ignore[attr-defined,assignment]


async def answer(org: UUID, brand: UUID, focus: str | None) -> str:
    _activate()
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org, Membership.role == "owner")
            .limit(1)
        )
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
        row = await suggestions.ask(session, person, brand, focus=focus)
    request = OpportunitySuggestionRunRequest(org_id=org, suggestion_id=row.id)
    async with tenant_session(system, maker) as session:
        step = await opportunity_suggestion.prepare(session, system, request, f"e2e/{uuid7()}")
    if step.next == "done" or step.task_id is None:
        return f"{step.status} {row.id}"
    async with tenant_session(system, maker) as session:
        await agent_tasks.claim(session, system, step.task_id)
    async with tenant_session(system, maker) as session:
        await agent_tasks.run(
            session, system, services(Analyst()), step.task_id, final_attempt=True
        )
    async with tenant_session(system, maker) as session:
        step = await opportunity_suggestion.record(session, system, request, step.task_id)
    return f"{step.status} {row.id}"


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    focus = sys.argv[3] if len(sys.argv) > 3 else None
    sys.stdout.write(asyncio.run(answer(UUID(org), UUID(brand), focus)) + "\n")
