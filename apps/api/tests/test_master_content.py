"""Master content (backlog 4.1.2): fixed versions for an approved brief, each naming its
author, approved by someone else only after a QA pass (tests/test_qa_reviews.py covers a
failing review), using only the brief's claims."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.agents.models import AgentExecution
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.creative import master as svc
from mos.creative import qa, qa_team
from mos.creative.models import QaTeamRun
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub, qa_team_reads, user_id_of
from tests.test_calendar import Team, problem, team
from tests.test_content_briefs import claim, entry, ready
from tests.test_content_briefs import move as move_brief

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def approved_brief(t: Team, **fields: Any) -> dict[str, Any]:
    b = await ready(t, await entry(t), cta="Plan your trip", **fields)
    r = await move_brief(t, "approver", b, "approved")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def content(**fields: Any) -> dict[str, Any]:
    return {
        "concept": "Cool hills, short hops",
        "headline": "Beat the heat in the hills",
        "core_message": "Hill stations are a short flight away this monsoon.",
        "body": "Five hill stations within two hours of a metro, and how to plan them.",
        **fields,
    }


async def write(t: Team, brief: dict[str, Any], who: str = "marketer", **fields: Any) -> Response:
    return await t.call(
        who, "POST", "/master-content", {"brief_id": brief["id"], **content(**fields)}
    )


async def written(
    t: Team, brief: dict[str, Any], who: str = "marketer", **fields: Any
) -> dict[str, Any]:
    r = await write(t, brief, who, **fields)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def move(
    t: Team, who: str, m: dict[str, Any], status: str, note: str | None = None
) -> Response:
    if status == "approved" and t.maker is not None:
        # The QA team reads a person's version before anyone may approve it.
        await qa_team_reads(t.maker, UUID(t.org), UUID(m["id"]))
    body = {"status": status, "note": note}
    return await t.call(who, "POST", f"/master-content/{m['id']}/status", body)


async def test_versions_are_written_for_an_approved_brief_and_never_change(
    t: Team, test_db: DbHandles
) -> None:
    goa = await entry(t, topic="Goa")
    draft = (await t.call("marketer", "POST", "/briefs", {"calendar_entry_id": goa["id"]})).json()
    assert problem(await write(t, draft)) == (409, "brief_not_approved")

    brief = await approved_brief(t)
    first = await written(t, brief, headline="  Beat the   heat ")
    assert (first["version"], first["status"], first["headline"], first["cta"]) == (
        1,
        "draft",
        "Beat the heat",
        "Plan your trip",  # the brief's
    )
    assert (first["author_type"], first["agent_execution_id"]) == ("user", None)
    assert first["author_user_id"] is not None
    assert first["calendar_entry_id"] == brief["calendar_entry_id"]
    assert problem(await write(t, brief)) == (409, "content_in_progress")

    second = await written(t, brief, based_on_id=first["id"], cta="")
    assert (second["version"], second["based_on_id"], second["cta"]) == (2, first["id"], None)
    replaced = (await t.call("viewer", "GET", f"/master-content/{first['id']}")).json()
    assert (replaced["status"], replaced["superseded_by_id"]) == ("superseded", second["id"])

    assert (await move(t, "marketer", second, "in_qa")).status_code == 200
    assert problem(await write(t, brief, based_on_id=second["id"])) == (409, "content_in_progress")
    listed = await t.call("viewer", "GET", f"/master-content?brief_id={brief['id']}")
    assert [(m["version"], m["status"]) for m in listed.json()] == [
        (2, "in_qa"),
        (1, "superseded"),
    ]
    other = await approved_brief(t)
    r = await write(t, other, based_on_id=second["id"])
    assert problem(r) == (422, "other_brief")

    ctx = OrgContext(UUID(t.org), "system", None)
    for statement in (
        "UPDATE master_content SET headline = 'x' WHERE id = :id",
        "UPDATE master_content SET claim_ids = ARRAY[gen_random_uuid()] WHERE id = :id",
        "UPDATE master_content SET status = 'draft' WHERE id = :old",  # superseded stays
        "DELETE FROM master_content WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as s:
                await s.execute(text(statement), {"id": second["id"], "old": first["id"]})


async def test_approval_needs_a_qa_pass_and_someone_else(t: Team, test_db: DbHandles) -> None:
    brief = await approved_brief(t)
    first = await written(t, brief)
    await move(t, "owner", first, "in_qa")  # the owner sends the marketer's version to QA
    assert problem(await move(t, "marketer", first, "approved")) == (403, "forbidden")
    assert problem(await move(t, "owner", first, "approved")) == (403, "creator_cannot_approve")
    assert problem(await move(t, "approver", first, "rejected")) == (422, "note_required")
    r = await move(t, "approver", first, "approved", "Lovely")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["decision_note"]) == ("approved", "Lovely")

    second = await written(t, brief, based_on_id=first["id"], headline="Hills, sooner")
    await move(t, "marketer", second, "in_qa")
    assert (await move(t, "approver", second, "approved")).status_code == 200
    old = (await t.call("viewer", "GET", f"/master-content/{first['id']}")).json()
    assert (old["status"], old["superseded_by_id"]) == ("superseded", second["id"])

    third = await written(t, brief, based_on_id=second["id"])
    await move(t, "marketer", third, "in_qa")
    assert problem(await move(t, "approver", third, "draft")) == (422, "note_required")
    assert (await move(t, "approver", third, "draft", "Shorter body")).status_code == 200
    await move(t, "marketer", third, "in_qa")
    assert (await move(t, "approver", third, "rejected", "Off brief")).status_code == 200

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        actions = (
            await s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(first["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert actions == [
        "master_content.drafted",
        "master_content.sent_to_qa",
        "master_content.approved",
        "master_content.superseded",
    ]


async def test_approval_waits_for_every_qa_reviewers_verdict(t: Team, test_db: DbHandles) -> None:
    """t5-03: a version sent to QA may not be approved while the QA team is still reading
    it, nor when a reviewer could not read it (skipped): pending or skipped is no pass."""
    brief = await approved_brief(t)
    m = await written(t, brief)
    assert (await move(t, "marketer", m, "in_qa")).status_code == 200
    body = {"status": "approved", "note": None}
    early = await t.call("approver", "POST", f"/master-content/{m['id']}/status", body)
    assert problem(early) == (409, "qa_not_passed")
    assert early.json()["title"] == qa.TEAM_READING
    shown = (await t.call("viewer", "GET", f"/master-content/{m['id']}")).json()
    assert (shown["status"], shown["checks_passed"]) == ("in_qa", False)

    # A reviewer could not read it (escalated, invalid output): the run ends, no verdict.
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        run = await s.scalar(select(QaTeamRun).where(QaTeamRun.version_id == UUID(m["id"])))
        assert run is not None
        run = await qa_team.start(s, ctx, run.id, uuid7())
        for agent in run.reviewers:
            await qa_team.reviewed(s, ctx, run.id, agent, None, "invalid output")
        await qa_team.finish(s, ctx, run.id)
    skipped = await t.call("approver", "POST", f"/master-content/{m['id']}/status", body)
    assert problem(skipped) == (409, "qa_not_passed")
    assert skipped.json()["title"] == qa.NOT_REVIEWED

    # Asked again, the team reads it and passes it: now a person may approve it.
    asker = await user_id_of(t.client, t.subs["marketer"])
    async with tenant_session(ctx, test_db.app_maker) as s:
        s.add(
            QaTeamRun(
                organization_id=UUID(t.org),
                brand_id=UUID(t.brand),
                subject_type="master_content",
                version_id=UUID(m["id"]),
                reviewers=list(run.reviewers),
                trigger="asked",
                requested_by=asker,
            )
        )
    assert (await move(t, "approver", m, "approved")).status_code == 200


async def test_only_the_briefs_usable_claims(t: Team) -> None:
    kept = await claim(t, "No hidden fees")
    extra = await claim(t, "Free date changes")
    brief = await approved_brief(t, claim_ids=[kept])
    r = await write(t, brief, claim_ids=[kept, extra])
    assert problem(r) == (422, "claim_not_in_brief")
    assert r.json()["detail"] == [extra]
    assert problem(await write(t, brief, claim_ids=[kept, kept])) == (422, "duplicate_claim")
    m = await written(t, brief, claim_ids=[kept])
    assert [c["claim_text"] for c in m["claims"]] == ["No hidden fees"]
    await move(t, "marketer", m, "in_qa")
    assert t.maker is not None
    await qa_team_reads(t.maker, UUID(t.org), UUID(m["id"]))  # it passed the QA team

    retired = await t.call("approver", "POST", f"/claims/{kept}/decision", {"action": "retire"})
    assert retired.status_code == 200, retired.text
    r = await move(t, "approver", m, "approved")
    assert problem(r) == (409, "claim_not_usable")
    await move(t, "marketer", m, "draft")
    r = await write(t, brief, based_on_id=m["id"], claim_ids=[kept])
    assert problem(r) == (422, "claim_not_usable")


async def test_an_agent_run_is_named_as_the_author(t: Team, test_db: DbHandles) -> None:
    brief = await approved_brief(t)
    org, brand = UUID(t.org), UUID(t.brand)
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as s:
        run = AgentExecution(
            organization_id=org,
            brand_id=brand,
            agent_id="d4.copywriter",
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="llm_tool_loop",
            runtime_version=1,
            input_contract="creative.copy_request@1",
            output_contract="creative.master_copy@1",
            input_hash="1" * 64,
            status="succeeded",
            output={"ok": True},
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
        run_id = run.id

    agent = OrgContext(org, "agent", run_id)
    async with tenant_session(agent, test_db.app_maker) as s:
        made = await svc.create(
            s,
            agent,
            brand,
            UUID(brief["id"]),
            svc.Content(concept="c", headline="h", core_message="m", body="b"),
        )
        made_id = made.id
    got = (await t.call("viewer", "GET", f"/master-content/{made_id}")).json()
    assert (got["author_type"], got["agent_execution_id"], got["author_user_id"]) == (
        "agent",
        str(run_id),
        None,
    )
    # The agent's draft goes to QA through a person, who then cannot approve it.
    assert (await move(t, "marketer", got, "in_qa")).status_code == 200

    system = OrgContext(org, "system", None)
    with pytest.raises(ProblemError, match="person or agent"):
        async with tenant_session(system, test_db.app_maker) as s:
            await svc.create(
                s,
                system,
                brand,
                UUID(brief["id"]),
                svc.Content(concept="c", headline="h", core_message="m", body="b"),
            )
    # The database refuses a version that names no author.
    with pytest.raises(DBAPIError, match="names_its_author"):
        async with tenant_session(system, test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO master_content (id, organization_id, brand_id, brief_id,"
                    " calendar_entry_id, version, status, concept, headline, core_message, body,"
                    " claim_ids, data_realm, author_type, superseded_at) VALUES"
                    " (gen_random_uuid(), :org, :brand, :brief, :entry, 99, 'superseded', 'c',"
                    " 'h', 'm', 'b', '{}', 'live', 'user', now())"
                ),
                {
                    "org": t.org,
                    "brand": t.brand,
                    "brief": brief["id"],
                    "entry": brief["calendar_entry_id"],
                },
            )


async def test_fields_roles_and_isolation(client: AsyncClient, t: Team) -> None:
    brief = await approved_brief(t)
    for field in ("headline", "concept", "core_message", "body"):
        assert problem(await write(t, brief, **{field: "   "})) == (422, f"{field}_required")
    assert (await write(t, brief, headline="x" * 201)).status_code == 422
    assert (await write(t, brief, "viewer")).status_code == 403
    m = await written(t, brief)
    assert (await t.call("viewer", "GET", f"/master-content/{m['id']}")).status_code == 200
    assert problem(await move(t, "viewer", m, "in_qa")) == (403, "forbidden")

    outsider = new_sub()
    org = await new_org(client, outsider)
    brands = await client.get(f"/api/v1/orgs/{org['id']}/brands", headers=auth(outsider))
    other = f"/api/v1/orgs/{org['id']}/brands/{brands.json()[0]['id']}"
    hidden = await client.get(f"{other}/master-content/{m['id']}", headers=auth(outsider))
    assert hidden.status_code == 404
    r = await client.post(
        f"{other}/master-content",
        json={"brief_id": brief["id"], **content()},
        headers=auth(outsider),
    )
    assert r.status_code == 404
    assert (await client.get(f"{other}/master-content", headers=auth(outsider))).json() == []
