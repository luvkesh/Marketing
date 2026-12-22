"""Search Console query rows and a keyword question, for the browser tests (apps/web/e2e).

Live Search Console needs the customer's Google OAuth client, so ``seed`` stores October 2026
query rows for a brand exactly as a ``search_queries`` sync stores them (the rows of
tests/test_search_query_reports.py). The keyword analyst stays a draft until a live
evaluation, so ``ask`` asks it about a cited query report in the brand owner's name and does
what the ResearchQuestion workflow does, with a scripted run and the analyst made active
(tests/test_keyword_analyst.py). The report must be cited in research already (the page's
"Cite in research"). Test data only; not part of the product.

    uv run python -m tests.e2e_search_queries seed <org id> <brand id> [<name>]
    uv run python -m tests.e2e_search_queries ask <org id> <brand id> <report id> "<question>"

With a name, the searches for the brand carry that name (the guide videos' business) in place
of the tests' own, and the scripted analyst answers with them. ``seed`` prints the data source
id; ``ask`` prints ``<status> <question id>``, on the last line.
"""

import asyncio
import json
import sys
from dataclasses import replace
from datetime import date
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents import registry
from mos.connectors.sdk import SyncResult, SyncWindow
from mos.connectors.search_console import parse
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.measurement import service as measurement
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, research_question
from mos.orchestration.types import ResearchQuestionRunRequest
from mos.research import questions
from mos.research.models import ResearchSource
from tests.test_keyword_analyst import ANALYST, Analyst, analysts
from tests.test_research_questions import services
from tests.test_search_query_reports import DAYS, answers


def _own(name: str) -> dict[str, str]:
    return {
        "aertrip.com login": f"{name.lower()} login",
        "AerTrip hotels": f"{name.lower()} hotels",
        "aertrips deals": "family holiday deals",
    }


class SampleAnalyst(Analyst):
    """Answers with the searches the report holds, under whichever name ``seed`` gave them."""

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        made = await super().complete(route, request)
        text = made.text
        for ending in ("login", "hotels"):
            theirs = next(q for q in _own("") if q.endswith(ending))
            for asked in self.inputs[-1]["queries"]:
                if asked["query"].endswith(f" {ending}"):
                    text = text.replace(json.dumps(theirs), json.dumps(asked["query"]))
        return replace(made, text=text)


def rows(name: str | None) -> dict[date, list[tuple[str, int, int, float]]]:
    """The tests' query rows, with the searches for the brand under ``name`` when given."""
    if name is None:
        return DAYS
    own = _own(name)
    return {
        day: [(own.get(q, q), clicks, shown, at) for q, clicks, shown, at in found]
        for day, found in DAYS.items()
    }


async def seed(org: UUID, brand: UUID, name: str | None = None) -> str:
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(get_settings())
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=None)
    raw = answers(rows(name))
    async with tenant_session(ctx, maker) as session:
        source = await measurement.create_connector_source(
            session,
            ctx,
            brand,
            kind="search_console",
            connector="search_console",
            name="example.com (search_console)",
            channel="organic_search",
            account_ref="sc-domain:example.com",
            realm="live",
            settlement_days=4,
        )
        await measurement.ingest_connector_sync(
            session,
            ctx,
            store,
            source,
            resource="search_queries",
            window=SyncWindow(min(DAYS), max(DAYS)),
            result=SyncResult(raw, "application/json", tuple(parse(raw, "organic_search"))),
        )
        return str(source.id)


def _activate() -> None:
    """The real definitions, with the keyword analyst active, as the tests' fixture does."""
    real = [d for d in registry.registry().versions() if d.id != ANALYST]
    agents = registry.Registry(real + analysts())
    agent_tasks.registry = lambda: agents  # type: ignore[attr-defined,assignment]


async def ask(org: UUID, brand: UUID, report: UUID, question: str) -> str:
    _activate()
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        source = await session.scalar(
            select(ResearchSource.id).where(
                ResearchSource.brand_id == brand, ResearchSource.search_query_report_id == report
            )
        )
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org, Membership.role == "owner")
            .limit(1)
        )
    if source is None:
        raise SystemExit("cite the report in research first")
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
        row = await questions.ask(
            session, person, brand, question=question, source_ids=[source], agent=ANALYST
        )
        question_id = row.id
    request = ResearchQuestionRunRequest(org_id=org, question_id=question_id)
    async with tenant_session(system, maker) as session:
        step = await research_question.prepare(session, system, request, f"e2e/{uuid7()}")
    if step.next == "done" or step.task_id is None:
        return f"{step.status} {question_id}"
    async with tenant_session(system, maker) as session:
        await agent_tasks.claim(session, system, step.task_id)
    async with tenant_session(system, maker) as session:
        await agent_tasks.run(
            session,
            system,
            services(SampleAnalyst()),  # type: ignore[arg-type]
            step.task_id,
            final_attempt=True,
        )
    async with tenant_session(system, maker) as session:
        step = await research_question.record(session, system, request, step.task_id)
    return f"{step.status} {question_id}"


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["seed", org, brand]:
            sys.stdout.write(asyncio.run(seed(UUID(org), UUID(brand))) + "\n")
        case ["seed", org, brand, name]:
            sys.stdout.write(asyncio.run(seed(UUID(org), UUID(brand), name)) + "\n")
        case ["ask", org, brand, report, question]:
            sys.stdout.write(
                asyncio.run(ask(UUID(org), UUID(brand), UUID(report), question)) + "\n"
            )
        case _:
            raise SystemExit(__doc__)
