"""Content production (backlog 4.1.4, part 1; AC: a QA failure creates a revision with the
failed checks): a person asks for master content for an approved brief; each cycle keeps the
copywriter's version in its run's name and checks it, then the Brand Guardian reviews it; a
failed cycle goes back to the writer with the problems, the third goes to a person, and a
passing version waits in QA for a person to approve. The workflow itself is part 2."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.creative import production as svc
from mos.creative.models import ContentProduction, MasterContent
from mos.outbox.models import OutboxEvent
from mos.workflow import service as workflow
from tests.conftest import DbHandles
from tests.doubles import CRITIC_PASS
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team
from tests.test_content_briefs import claim
from tests.test_master_content import approved_brief, written
from tests.test_master_content import move as move_master
from tests.test_qa_reviews import prohibit

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def run_of(t: Team, test_db: DbHandles, agent: str, output: dict[str, Any]) -> UUID:
    """A finished run of the copywriter, the Brand Guardian or the content critic, as the
    runtime stores it."""
    guardian = agent == "d5.brand_guardian"
    input_contract, output_contract = {
        "d5.brand_guardian": ("brand_guardian.request@1", "brand_guardian.review@1"),
        "d5.content_critic": ("qa.critic_request@1", "qa.critic_review@1"),
    }.get(agent, ("creative.copy_request@1", "creative.master_copy@1"))
    async with tenant_session(system(t), test_db.app_maker) as s:
        run = AgentExecution(
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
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


def copy(headline: str = "Beat the heat in the hills", **fields: Any) -> dict[str, Any]:
    return {
        "concept": "Cool hills, short hops",
        "headline": headline,
        "core_message": "Hill stations are a short flight away.",
        "body": "Five hill stations within two hours of a metro.",
        "claim_ids": [],
        "cta": "Plan your trip",
        "rationale": "Answers the brief's key message.",
        "confidence": "high",
        **fields,
    }


def review(verdict: str, *issues: dict[str, str]) -> dict[str, Any]:
    return {"verdict": verdict, "issues": list(issues), "confidence": "high"}


async def ask(t: Team, brief: dict[str, Any], who: str = "marketer") -> Any:
    return await t.call(who, "POST", "/content-productions", {"brief_id": brief["id"]})


async def started(t: Team, test_db: DbHandles, production_id: str) -> None:
    """What the workflow's first step does, without Temporal (part 2)."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        made = await workflow.create_instance(
            s,
            system(t),
            brand_id=UUID(t.brand),
            definition_key="content_production",
            definition_version=1,
            trigger_type="event",
            trigger_ref=f"content_production:{production_id}",
        )
        instance = made.id
        await svc.start(s, system(t), UUID(production_id), instance)


async def step(t: Team, test_db: DbHandles, what: str, production_id: str, run: UUID) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        fn = svc.record_copy if what == "copy" else svc.record_review
        row = await fn(s, system(t), UUID(production_id), run)
        return (row.status, row.cycles, row.master_content_id, row.reason)


async def version(t: Team, master_id: UUID | None) -> dict[str, Any]:
    out: dict[str, Any] = (await t.call("viewer", "GET", f"/master-content/{master_id}")).json()
    return out


async def test_a_person_asks_for_an_approved_brief(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    brief = await approved_brief(t)
    assert problem(await ask(t, brief, "viewer")) == (403, "forbidden")
    r = await ask(t, brief)
    assert r.status_code == 202, r.text
    asked = r.json()
    assert (asked["status"], asked["cycles"], asked["master_content_id"]) == ("requested", 0, None)
    assert problem(await ask(t, brief)) == (409, "production_in_progress")
    async with tenant_session(system(t), test_db.app_maker) as s:
        events = (
            await s.scalars(select(OutboxEvent).where(OutboxEvent.entity_id == UUID(asked["id"])))
        ).all()
    assert [(e.event_type, e.data["brief_id"]) for e in events] == [
        ("creative.production_requested", brief["id"])
    ]

    # A version someone is writing, or a brief not approved, is refused.
    other = await approved_brief(t)
    await written(t, other)
    assert problem(await ask(t, other)) == (409, "content_in_progress")
    draft = await t.made(
        "marketer", "POST", "/briefs", {"calendar_entry_id": brief["calendar_entry_id"]}
    )
    assert problem(await ask(t, draft)) == (409, "brief_not_approved")

    listed = await t.call("viewer", "GET", f"/content-productions?brief_id={brief['id']}")
    assert [p["id"] for p in listed.json()] == [asked["id"]]
    stranger = new_sub()
    await new_org(client, stranger)
    hidden = await client.get(f"{t.base}/content-productions/{asked['id']}", headers=auth(stranger))
    assert hidden.status_code in (403, 404)


async def test_failed_cycles_go_back_to_the_writer_with_what_failed(
    t: Team, test_db: DbHandles
) -> None:
    offer = await claim(t, "Up to 20% off hill hotels", disclosure="T&Cs apply.")
    brief = await approved_brief(t, claim_ids=[offer])
    await prohibit(t, "cheapest")
    p = (await ask(t, brief)).json()
    await started(t, test_db, p["id"])

    # Cycle 1: the checks fail; the version goes back to its writer, problems listed.
    first = await run_of(t, test_db, "d4.copywriter", copy("The cheapest hills"))
    status, cycles, v1, _ = await step(t, test_db, "copy", p["id"], first)
    assert (status, cycles) == ("writing", 1)
    assert await step(t, test_db, "copy", p["id"], first) == (status, cycles, v1, None)
    got = await version(t, v1)
    assert (got["status"], got["author_type"], got["agent_execution_id"]) == (
        "draft",
        "agent",
        str(first),
    )
    assert got["decision_note"].startswith('Revise: headline: Prohibited term "cheapest"')
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(ContentProduction, UUID(p["id"]))
        assert row is not None
        asked = await svc.revision(s, row)
    assert asked is not None
    assert asked.headline == "The cheapest hills"
    assert asked.problems[0].startswith('headline: Prohibited term "cheapest" ("')

    # Cycle 2: the checks pass, the Brand Guardian asks for a revision.
    second = await run_of(
        t,
        test_db,
        "d4.copywriter",
        copy(body="Up to 20% off hill hotels. T&Cs apply.", claim_ids=[offer]),
    )
    status, cycles, v2, _ = await step(t, test_db, "copy", p["id"], second)
    assert (status, cycles) == ("reviewing", 2)
    assert (await version(t, v1))["status"] == "superseded"
    issue = {
        "severity": "major",
        "rule": "Say who the offer is for",
        "excerpt": "up to 20% OFF hill hotels",
        "suggestion": "Name the traveller",
    }
    guardian = await run_of(t, test_db, "d5.brand_guardian", review("revise", issue))
    status, cycles, still_v2, _ = await step(t, test_db, "review", p["id"], guardian)
    assert (status, cycles, still_v2) == ("writing", 2, v2)
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(ContentProduction, UUID(p["id"]))
        assert row is not None
        asked = await svc.revision(s, row)
    assert asked is not None
    assert asked.problems == [
        'body: Say who the offer is for ("up to 20% OFF hill hotels"). Suggestion: Name the'
        " traveller"
    ]

    # Cycle 3 passes both: the version waits in QA; only a person approves it.
    third = await run_of(
        t,
        test_db,
        "d4.copywriter",
        copy(body="For families: up to 20% off hill hotels. T&Cs apply.", claim_ids=[offer]),
    )
    assert (await step(t, test_db, "copy", p["id"], third))[:2] == ("reviewing", 3)
    passed = await run_of(t, test_db, "d5.brand_guardian", review("pass"))
    status, cycles, v3, reason = await step(t, test_db, "review", p["id"], passed)
    # The guardian passed it; the content critic reviews it next, and passes it too.
    assert (status, cycles, reason) == ("reviewing", 3, None)
    critique = await run_of(t, test_db, "d5.content_critic", CRITIC_PASS)
    status, cycles, v3, reason = await step(t, test_db, "review", p["id"], critique)
    assert (status, cycles, reason) == ("ready", 3, None)
    done = (await t.call("viewer", "GET", f"/content-productions/{p['id']}")).json()
    assert done["finished_at"] is not None
    assert (await version(t, v3))["status"] == "in_qa"
    r = await move_master(t, "approver", {"id": str(v3)}, "approved")
    assert r.status_code == 200, r.text


async def test_the_third_failed_cycle_goes_to_a_person(t: Team, test_db: DbHandles) -> None:
    brief = await approved_brief(t)
    await prohibit(t, "cheapest")
    p = (await ask(t, brief)).json()
    await started(t, test_db, p["id"])
    for n in range(1, 4):
        run = await run_of(t, test_db, "d4.copywriter", copy(f"The cheapest hills {n}"))
        status, cycles, latest, reason = await step(t, test_db, "copy", p["id"], run)
    assert (status, cycles) == ("escalated", 3)
    assert reason.startswith("3 versions failed their review. Last problems: headline: Prohibited")
    # The last version stays in QA, with its reviews, for a person.
    assert (await version(t, latest))["status"] == "in_qa"
    late = await run_of(t, test_db, "d4.copywriter", copy())
    assert (await step(t, test_db, "copy", p["id"], late))[:2] == ("escalated", 3)
    # A person can ask again once they have dealt with the version.
    r = await move_master(t, "approver", {"id": str(latest)}, "rejected", "Starting over")
    assert r.status_code == 200, r.text
    assert (await ask(t, brief)).status_code == 202


async def test_failures_and_the_database_rules(t: Team, test_db: DbHandles) -> None:
    brief = await approved_brief(t)
    p = (await ask(t, brief)).json()
    await started(t, test_db, p["id"])
    wrong = await run_of(t, test_db, "d5.brand_guardian", review("pass"))
    with pytest.raises(ProblemError, match="no usable answer"):
        await step(t, test_db, "copy", p["id"], wrong)
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await svc.mark_failed(s, system(t), UUID(p["id"]), "The copywriter could not run.")
        assert (row.status, row.reason) == ("failed", "The copywriter could not run.")
        again = await svc.mark_failed(s, system(t), UUID(p["id"]), "later")
        assert again.reason == "The copywriter could not run."
        versions = (
            await s.scalars(
                select(MasterContent).where(MasterContent.brief_id == UUID(brief["id"]))
            )
        ).all()
        assert versions == []

    second = (await ask(t, brief)).json()
    with pytest.raises(DBAPIError, match="uq_content_production_open"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO content_production (id, organization_id, brand_id, brief_id,"
                    " status, requested_by, cycles, data_realm) SELECT gen_random_uuid(),"
                    " organization_id, brand_id, brief_id, 'writing', requested_by, 0, data_realm"
                    " FROM content_production WHERE id = :id"
                ),
                {"id": second["id"]},
            )
    with pytest.raises(DBAPIError, match="finished_when_closed"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text("UPDATE content_production SET status = 'ready' WHERE id = :id"),
                {"id": second["id"]},
            )
