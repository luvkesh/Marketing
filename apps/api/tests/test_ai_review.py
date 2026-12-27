"""AI review (backlog 4.4.2): the Brand Guardian reads master content or an adaptation only
once its deterministic QA checks passed; its verdict is kept from its own stored run, each
issue placed on the field it quotes, and a failing AI review blocks approval."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.creative import qa, qa_team
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, stored_image
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_content_briefs import claim
from tests.test_master_content import approved_brief, written
from tests.test_master_content import move as move_master
from tests.test_qa_reviews import prohibit, reviews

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


async def guardian_run(
    t: Team,
    test_db: DbHandles,
    output: dict[str, Any],
    contract: str = "brand_guardian.review@1",
) -> UUID:
    """A finished Brand Guardian run, as the agent runtime stores it."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        run = AgentExecution(
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
            agent_id="d5.brand_guardian",
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="hybrid",
            runtime_version=1,
            input_contract="brand_guardian.request@1",
            output_contract=contract,
            input_hash="1" * 64,
            status="succeeded",
            output=output,
            checks=[],  # the hybrid runtime's deterministic findings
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


async def critic_run(t: Team, test_db: DbHandles) -> UUID:
    """A finished content critic run that passes the version."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        run = AgentExecution(
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
            agent_id=qa_team.CRITIC,
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="hybrid",
            runtime_version=1,
            input_contract="qa.critic_request@1",
            output_contract=qa_team.CRITIC_CONTRACT,
            input_hash="1" * 64,
            status="succeeded",
            output={
                "verdict": "pass",
                "score": 95,
                "strengths": ["Clear"],
                "issues": [],
                "confidence": "high",
            },
            checks=[],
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


def verdict(kind: str, *issues: dict[str, str]) -> dict[str, Any]:
    return {"verdict": kind, "issues": list(issues), "confidence": "high"}


async def request(t: Team, test_db: DbHandles, subject_type: str, subject_id: str) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        return await qa.ai_request(s, UUID(t.brand), subject_type, UUID(subject_id))


async def record(t: Team, test_db: DbHandles, m: dict[str, Any], run: UUID) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await qa.record_ai(s, system(t), UUID(t.brand), "master_content", UUID(m["id"]), run)
        return row.id


async def test_the_reviewer_reads_only_what_passed_the_checks(t: Team, test_db: DbHandles) -> None:
    offer = await claim(t, "Up to 20% off hill hotels", disclosure="T&Cs apply.")
    brief = await approved_brief(t, claim_ids=[offer])
    await prohibit(t, "cheapest")
    bad = await written(t, brief, headline="The cheapest hills", claim_ids=[offer])
    assert (await move_master(t, "marketer", bad, "in_qa")).status_code == 200
    with pytest.raises(ProblemError) as refused:
        await request(t, test_db, "master_content", bad["id"])
    assert (refused.value.status, refused.value.code) == (409, "checks_not_passed")
    run = await guardian_run(t, test_db, verdict("pass"))
    with pytest.raises(ProblemError) as refused:
        await record(t, test_db, bad, run)
    assert refused.value.code == "checks_not_passed"
    with pytest.raises(ProblemError) as refused:
        await request(t, test_db, "content_brief", brief["id"])
    assert (refused.value.status, refused.value.code) == (422, "no_ai_review")

    assert (await move_master(t, "approver", bad, "rejected", "Wording")).status_code == 200
    good = await written(t, brief, body="Up to 20% off hill hotels. T&Cs apply.", claim_ids=[offer])
    assert (await move_master(t, "marketer", good, "in_qa")).status_code == 200
    asked = await request(t, test_db, "master_content", good["id"])
    assert asked.content.startswith("concept: Cool hills, short hops\n\nheadline: Beat the heat")
    assert "body: Up to 20% off hill hotels. T&Cs apply." in asked.content
    assert asked.channel is None
    assert asked.approved_claims == ["Up to 20% off hill hotels (required disclosure: T&Cs apply.)"]
    assert asked.banned_terms == ["cheapest"]

    # An approved master's adaptation names its format.
    assert (await move_master(t, "approver", good, "approved")).status_code == 200
    photo = await stored_image(t, test_db, 1080, 1080)
    a = await adapt(t, good, copy={"text": "20% off. T&Cs apply"}, asset_version_ids=[photo])
    assert (await move_adaptation(t, "marketer", a.json(), "in_qa")).status_code == 200
    asked = await request(t, test_db, "channel_adaptation", a.json()["id"])
    assert (asked.channel, asked.content) == ("instagram post", "text: 20% off. T&Cs apply")


async def test_a_failing_ai_review_blocks_approval_until_one_passes(
    t: Team, test_db: DbHandles
) -> None:
    brief = await approved_brief(t)
    m = await written(t, brief, body="Hill stations are close. Book with the best app ever.")
    assert (await move_master(t, "marketer", m, "in_qa")).status_code == 200
    issue = {
        "severity": "major",
        "rule": "No superlatives about ourselves",
        "excerpt": "the best  APP ever",
        "suggestion": "Say what the app does instead",
    }
    revise = await guardian_run(t, test_db, verdict("revise", issue))
    review_id = await record(t, test_db, m, revise)
    assert await record(t, test_db, m, revise) == review_id  # the same run finds its review

    newest = (await reviews(t, "master_content", m["id"]))[0]
    assert (newest["stage"], newest["outcome"], newest["agent_execution_id"]) == (
        "final",
        "failed",
        str(revise),
    )
    assert newest["check_versions"] == ["d5.brand_guardian@1"]
    [check] = newest["checks"]
    assert (check["check"], check["version"], check["verdict"], check["confidence"]) == (
        "d5.brand_guardian",
        1,
        "revise",
        "high",
    )
    assert check["findings"] == [
        {
            "field": "body",
            "rule": "No superlatives about ourselves",
            "excerpt": "the best  APP ever",
            "severity": "major",
            "suggestion": "Say what the app does instead",
            # Only the content critic's findings carry these (backlog Q.1).
            "lens": None,
            "problem": None,
            "replacement": None,
            "advice": None,
        }
    ]
    # The checks passed, but the AI review did not: a person cannot approve yet, even after
    # the checks run again.
    assert problem(await move_master(t, "approver", m, "approved")) == (409, "qa_not_passed")
    rerun = {"subject_type": "master_content", "subject_id": m["id"]}
    assert (await t.call("marketer", "POST", "/qa-reviews", rerun)).status_code == 201
    assert problem(await move_master(t, "approver", m, "approved")) == (409, "qa_not_passed")

    other = await guardian_run(t, test_db, {"summary": "not a review"}, "analysis.narrative@1")
    with pytest.raises(ProblemError) as refused:
        await record(t, test_db, m, other)
    assert (refused.value.status, refused.value.code) == (422, "not_a_review")

    await record(t, test_db, m, await guardian_run(t, test_db, verdict("pass")))
    # The guardian passed it, but the content critic has not read it yet (t5-03).
    waiting = await move_master(t, "approver", m, "approved")
    assert problem(waiting) == (409, "qa_not_passed")
    assert waiting.json()["title"] == qa.NOT_REVIEWED
    async with tenant_session(system(t), test_db.app_maker) as s:
        critic = await critic_run(t, test_db)
        await qa_team.record(s, system(t), UUID(t.brand), "master_content", UUID(m["id"]), critic)
    r = await move_master(t, "approver", m, "approved")
    assert r.status_code == 200, r.text

    # Only an AI review names a run, and every AI review does.
    with pytest.raises(DBAPIError, match="ai_review_names_its_run"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO qa_review (id, organization_id, brand_id, subject_type,"
                    " master_content_id, stage, outcome, checks, check_versions,"
                    " requested_by_type) VALUES (gen_random_uuid(), :org, :brand,"
                    " 'master_content', :m, 'final', 'passed', '[]', '{}', 'system')"
                ),
                {"org": t.org, "brand": t.brand, "m": m["id"]},
            )
