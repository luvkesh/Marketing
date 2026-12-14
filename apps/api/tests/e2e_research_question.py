"""Answers a research question as the research question workflow would, for the browser tests
(apps/web/e2e). The research agent stays a draft until a live evaluation, so the product
cannot research questions yet; this asks one in the brand owner's name with the brand's
recent sources, then does what the workflow does with a scripted agent run and the agent
made active (tests/test_research_questions.py): it reads every source and proposes one
finding per source. Test data only; not part of the product.

    uv run python -m tests.e2e_research_question <org id> <brand id> "<question>"

Prints ``<status> <question id>`` on its last line.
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
from mos.orchestration import agent_tasks, research_question
from mos.orchestration.types import ResearchQuestionRunRequest
from mos.research import questions
from tests.test_research_questions import Researcher, researchers, services


def _activate() -> None:
    """The real definitions, with the research agent active, as the tests' fixture does."""
    real = [d for d in registry.registry().versions() if d.id != questions.RESEARCHER]
    agents = registry.Registry(real + researchers())
    agent_tasks.registry = lambda: agents  # type: ignore[attr-defined,assignment]


async def answer(org: UUID, brand: UUID, question: str) -> str:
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
        row = await questions.ask(session, person, brand, question=question)
    request = ResearchQuestionRunRequest(org_id=org, question_id=row.id)
    async with tenant_session(system, maker) as session:
        step = await research_question.prepare(session, system, request, f"e2e/{uuid7()}")
    if step.next == "done" or step.task_id is None:
        return f"{step.status} {row.id}"
    async with tenant_session(system, maker) as session:
        await agent_tasks.claim(session, system, step.task_id)
    async with tenant_session(system, maker) as session:
        await agent_tasks.run(
            session, system, services(Researcher()), step.task_id, final_attempt=True
        )
    async with tenant_session(system, maker) as session:
        step = await research_question.record(session, system, request, step.task_id)
    return f"{step.status} {row.id}"


if __name__ == "__main__":
    org, brand, question = sys.argv[1:4]
    sys.stdout.write(asyncio.run(answer(UUID(org), UUID(brand), question)) + "\n")
