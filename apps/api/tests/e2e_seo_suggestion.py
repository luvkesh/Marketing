"""Answers a request for SEO proposals as the SeoSuggestion workflow would, for the browser
tests (apps/web/e2e). The SEO strategist stays a draft until a live evaluation, so the
product cannot propose changes yet; this asks in the brand owner's name for the site, then
does what the workflow does with a scripted agent run and the agent made active
(tests/test_seo_suggestions.py). The scripted agent proposes a description for each page
the audit found without one, and a title for one other page that names a year nothing
given states (so its warning shows). Test data only; not part of the product.

    uv run python -m tests.e2e_seo_suggestion <org id> <brand id> <site id>

Prints ``<status> <suggestion id>`` on its last line.
"""

import asyncio
import json
import sys
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents import registry
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, seo_suggestion
from mos.orchestration.types import SeoSuggestionRequest
from mos.website import seo, sites
from tests.test_model_gateway import done
from tests.test_seo_suggestions import INPUT, Strategist, services, strategists

DESCRIPTION = "Who we are, where we started and the team that plans your trips."
TITLE = "Flights, hotels and holidays across India since 2012"


class Writer(Strategist):
    name = "scripted"

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        if match is None:
            raise RuntimeError("no input in the request")
        given: dict[str, Any] = json.loads(match[1])
        proposals = []
        titled = False
        for page in given["pages"]:
            missing = next(
                (e for e in page["evidence"] if e["text"].startswith("Missing description")), None
            )
            if missing is not None:
                field, value, why = (
                    "meta_description",
                    DESCRIPTION,
                    "The page has no description.",
                )
                cited = missing["ref"]
            elif not titled and page["evidence"]:
                titled = True
                field, value, why = (
                    "title",
                    TITLE,
                    "The title says nothing about what the page offers.",
                )
                cited = page["evidence"][0]["ref"]
            else:
                continue
            proposals.append(
                {
                    "page_ref": page["ref"],
                    "fields": [{"name": field, "value": value}],
                    "evidence": [cited],
                    "rationale": why,
                    "confidence": "medium",
                }
            )
        answer = {"proposals": proposals, "gaps": [], "confidence": "medium"}
        return done(json.dumps(answer))


def _activate() -> None:
    """The real definitions, with the strategist active, as the tests' fixture does."""
    real = [d for d in registry.registry().versions() if d.id != seo.AGENT]
    agents = registry.Registry(real + strategists())
    agent_tasks.registry = lambda: agents  # type: ignore[attr-defined,assignment]


async def answer(org: UUID, brand: UUID, site_id: UUID) -> str:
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
        site = await sites.get(session, brand, site_id)
        row = await seo.ask(session, person, site, page_refs=None, today=datetime.now(UTC).date())
    request = SeoSuggestionRequest(org_id=org, suggestion_id=row.id)
    async with tenant_session(system, maker) as session:
        step = await seo_suggestion.prepare(session, system, request, f"e2e/{uuid7()}")
    if step.next == "done" or step.task_id is None:
        return f"{step.status} {row.id}"
    async with tenant_session(system, maker) as session:
        await agent_tasks.claim(session, system, step.task_id)
    async with tenant_session(system, maker) as session:
        await agent_tasks.run(session, system, services(Writer()), step.task_id, final_attempt=True)
    async with tenant_session(system, maker) as session:
        step = await seo_suggestion.record(session, system, request, step.task_id)
    return f"{step.status} {row.id}"


if __name__ == "__main__":
    org, brand, site = (UUID(v) for v in sys.argv[1:4])
    sys.stdout.write(asyncio.run(answer(org, brand, site)) + "\n")
