"""Adaptation production (backlog 4.2.2, part 3): a person asks for adaptations of approved
master content to chosen formats, with the assets each shows; each cycle keeps the social
writer's adaptations in its run's name and checks them, the Brand Guardian reviews each
that passed, and what failed goes back to the writer with the problems, until the third
cycle, which goes to a person. Passing adaptations wait in QA for a person to approve. The
workflow itself comes next."""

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
from mos.creative import adaptation_production as svc
from mos.creative import checks
from mos.creative.models import AdaptationProduction, ChannelAdaptation
from mos.outbox.models import OutboxEvent
from mos.workflow import service as workflow
from tests.conftest import DbHandles
from tests.doubles import CRITIC_PASS
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master, stored_image
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_master_content import approved_brief, written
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
    """A finished run of the social writer, the Brand Guardian or the content critic, as the
    runtime stores it."""
    guardian = agent == "d5.brand_guardian"
    input_contract, output_contract = {
        "d5.brand_guardian": ("brand_guardian.request@1", "brand_guardian.review@1"),
        "d5.content_critic": ("qa.critic_request@1", "qa.critic_review@1"),
    }.get(agent, ("creative.adaptation_request@1", "creative.adaptations@1"))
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


def adapted(channel: str, format: str, text_: str, mode: str = "minor") -> dict[str, Any]:
    return {
        "channel": channel,
        "format": format,
        "mode": mode,
        "texts": [{"name": "text", "text": text_}],
        "rationale": "Shorter for the feed.",
    }


def written_by_writer(*adaptations: dict[str, Any]) -> dict[str, Any]:
    return {"adaptations": list(adaptations), "confidence": "high"}


def review(verdict: str, *issues: dict[str, str]) -> dict[str, Any]:
    return {"verdict": verdict, "issues": list(issues), "confidence": "high"}


def target(channel: str, format: str, *assets: str) -> dict[str, Any]:
    return {"channel": channel, "format": format, "asset_version_ids": list(assets)}


async def ask(
    t: Team, master: dict[str, Any], *targets: dict[str, Any], who: str = "marketer"
) -> Any:
    body = {"master_content_id": master["id"], "targets": list(targets)}
    return await t.call(who, "POST", "/adaptation-productions", body)


async def started(t: Team, test_db: DbHandles, production_id: str) -> None:
    """What the workflow's first step does, without Temporal."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        made = await workflow.create_instance(
            s,
            system(t),
            brand_id=UUID(t.brand),
            definition_key="adaptation_production",
            definition_version=1,
            trigger_type="event",
            trigger_ref=f"adaptation_production:{production_id}",
        )
        await svc.start(s, system(t), UUID(production_id), made.id)


async def wrote(t: Team, test_db: DbHandles, production_id: str, run: UUID) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await svc.record_adaptations(s, system(t), UUID(production_id), run)
        return row.status, row.cycles, {svc.key_of(x): x for x in row.targets}


async def reviewed(t: Team, test_db: DbHandles, production_id: str, run: UUID) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(AdaptationProduction, UUID(production_id))
        assert row is not None
        nxt = svc.next_review(row)
        assert nxt is not None
        row = await svc.record_review(
            s, system(t), UUID(production_id), UUID(nxt["adaptation_id"]), run
        )
        return row.status, row.cycles, {svc.key_of(x): x for x in row.targets}, row.reason


async def revisions(t: Team, test_db: DbHandles, production_id: str) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(AdaptationProduction, UUID(production_id))
        assert row is not None
        return await svc.revisions(s, row)


async def adaptation(t: Team, adaptation_id: str) -> dict[str, Any]:
    out: dict[str, Any] = (await t.call("viewer", "GET", f"/adaptations/{adaptation_id}")).json()
    return out


async def test_a_person_asks_for_formats_the_assets_fit(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1350)
    post = target("instagram", "post", photo)
    assert problem(await ask(t, master, post, who="viewer")) == (403, "forbidden")
    assert problem(await ask(t, master, target("instagram", "tweet"))) == (
        422,
        "unknown_format",
    )
    assert problem(await ask(t, master, post, post)) == (422, "duplicate_target")
    assert problem(await ask(t, master)) == (422, "validation_failed")

    # What the writer cannot fix is refused at once: media the format does not take, and
    # assets without a licence for the day it goes out.
    unlicensed = await stored_image(t, test_db, 1080, 1080, licensed=False)
    r = await ask(t, master, target("instagram", "post"), target("linkedin", "post", unlicensed))
    assert problem(r) == (422, "assets_unfit")
    assert r.json()["detail"] == [
        {
            "target": "instagram/post",
            "field": "media",
            "rule": "Needs at least 1 picture or video (has 0)",
        },
        {
            "target": "linkedin/post",
            "field": "asset_version_ids[0]",
            "rule": checks.NO_RIGHT,
        },
    ]
    draft = await written(t, await approved_brief(t))
    assert problem(await ask(t, draft, post)) == (409, "master_not_approved")

    r = await ask(t, master, post, target("x", "post"))
    assert r.status_code == 202, r.text
    asked = r.json()
    assert (asked["status"], asked["cycles"]) == ("requested", 0)
    assert [
        (x["channel"], x["format"], x["state"], x["asset_version_ids"]) for x in asked["targets"]
    ] == [
        ("instagram", "post", "pending", [photo]),
        ("x", "post", "pending", []),
    ]
    assert problem(await ask(t, master, target("x", "post"))) == (409, "production_in_progress")
    async with tenant_session(system(t), test_db.app_maker) as s:
        events = (
            await s.scalars(select(OutboxEvent).where(OutboxEvent.entity_id == UUID(asked["id"])))
        ).all()
    assert [(e.event_type, e.data["targets"]) for e in events] == [
        ("creative.adaptation_production_requested", ["instagram/post", "x/post"])
    ]

    # A format with a version someone is writing is refused.
    other = await approved_master(t)
    open_version = await adapt(t, other, channel="x", format="post", copy={"text": "Hills"})
    assert open_version.status_code == 201, open_version.text
    r = await ask(t, other, target("x", "post"))
    assert problem(r) == (409, "adaptation_in_progress")
    assert r.json()["detail"][0]["channel_adaptation_id"] == open_version.json()["id"]

    listed = await t.call(
        "viewer", "GET", f"/adaptation-productions?master_content_id={master['id']}"
    )
    assert [p["id"] for p in listed.json()] == [asked["id"]]
    stranger = new_sub()
    await new_org(client, stranger)
    hidden = await client.get(
        f"{t.base}/adaptation-productions/{asked['id']}", headers=auth(stranger)
    )
    assert hidden.status_code in (403, 404)


async def test_failed_formats_go_back_to_the_writer_until_a_person_takes_over(
    t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1350)
    await prohibit(t, "cheapest")
    p = (await ask(t, master, target("instagram", "post", photo), target("x", "post"))).json()
    await started(t, test_db, p["id"])

    # Cycle 1: the Instagram caption fails its checks and goes back to its writer; the
    # X post passes them and goes to the Brand Guardian.
    first = await run_of(
        t,
        test_db,
        "d4.social_writer",
        written_by_writer(
            adapted("instagram", "post", "The cheapest hills"),
            adapted("x", "post", "Hills, two hours away"),
        ),
    )
    status, cycles, targets = await wrote(t, test_db, p["id"], first)
    assert (status, cycles) == ("reviewing", 1)
    assert await wrote(t, test_db, p["id"], first) == (status, cycles, targets)
    insta, x = targets["instagram/post"], targets["x/post"]
    assert (insta["state"], x["state"]) == ("pending", "reviewing")
    assert insta["problems"][0].startswith('text: Prohibited term "cheapest"')
    got = await adaptation(t, insta["adaptation_id"])
    assert (got["status"], got["agent_execution_id"], got["asset_version_ids"]) == (
        "draft",
        str(first),
        [photo],
    )
    assert got["decision_note"].startswith('Revise: text: Prohibited term "cheapest"')

    passed = await run_of(t, test_db, "d5.brand_guardian", review("pass"))
    status, cycles, targets, _ = await reviewed(t, test_db, p["id"], passed)
    # The guardian passed the X post; the content critic reviews it next, and passes it too.
    assert (status, cycles, targets["x/post"]["state"]) == ("reviewing", 1, "reviewing")
    critique = await run_of(t, test_db, "d5.content_critic", CRITIC_PASS)
    status, cycles, targets, _ = await reviewed(t, test_db, p["id"], critique)
    assert (status, cycles, targets["x/post"]["state"]) == ("writing", 1, "passed")
    asked = await revisions(t, test_db, p["id"])
    assert [(r.channel, r.format, r.texts[0].text) for r in asked] == [
        ("instagram", "post", "The cheapest hills")
    ]
    assert asked[0].problems == insta["problems"]

    # Cycle 2: the caption breaks the format (refused, nothing stored); the attempt and its
    # breach are what the writer revises.
    second = await run_of(
        t,
        test_db,
        "d4.social_writer",
        written_by_writer(adapted("instagram", "post", "x" * 2_201)),
    )
    status, cycles, targets = await wrote(t, test_db, p["id"], second)
    assert (status, cycles) == ("writing", 2)
    assert targets["instagram/post"]["problems"] == ["text: Over 2,200 characters (2,201)"]
    assert targets["instagram/post"]["adaptation_id"] == insta["adaptation_id"]
    asked = await revisions(t, test_db, p["id"])
    assert asked[0].texts[0].text == "x" * 2_201

    # Cycle 3: the checks pass, the guardian asks for a revision: no cycles are left, so a
    # person takes over; the caption stays in QA for them, the X post waits too.
    third = await run_of(
        t,
        test_db,
        "d4.social_writer",
        written_by_writer(adapted("instagram", "post", "Hills are close", mode="redevelop")),
    )
    status, cycles, targets = await wrote(t, test_db, p["id"], third)
    assert (status, cycles, targets["instagram/post"]["state"]) == ("reviewing", 3, "reviewing")
    v3 = targets["instagram/post"]["adaptation_id"]
    assert (await adaptation(t, insta["adaptation_id"]))["status"] == "superseded"
    issue = {
        "severity": "major",
        "rule": "Name the season",
        "excerpt": "Hills are close",
        "suggestion": "Say monsoon",
    }
    revise = await run_of(t, test_db, "d5.brand_guardian", review("revise", issue))
    status, cycles, targets, reason = await reviewed(t, test_db, p["id"], revise)
    assert (status, cycles) == ("escalated", 3)
    assert reason == (
        '1 of 2 formats failed after 3 cycles: instagram/post: text: Name the season ("Hills are'
        ' close"). Suggestion: Say monsoon'
    )
    assert (await adaptation(t, v3))["status"] == "in_qa"

    # The X post passed both: only a person approves it.
    x_version = {"id": targets["x/post"]["adaptation_id"]}
    approved = await move_adaptation(t, "approver", x_version, "approved")
    assert approved.status_code == 200, approved.text


async def test_missing_formats_unreviewed_formats_and_failures(t: Team, test_db: DbHandles) -> None:
    master = await approved_master(t)
    p = (await ask(t, master, target("x", "post"), target("linkedin", "post"))).json()
    await started(t, test_db, p["id"])
    wrong = await run_of(t, test_db, "d5.brand_guardian", review("pass"))
    with pytest.raises(ProblemError, match="no usable answer"):
        await wrote(t, test_db, p["id"], wrong)

    # A format the writer left out is to write again, saying so.
    only_x = await run_of(
        t, test_db, "d4.social_writer", written_by_writer(adapted("x", "post", "Hills"))
    )
    status, _, targets = await wrote(t, test_db, p["id"], only_x)
    assert (status, targets["linkedin/post"]["problems"]) == ("reviewing", [svc.MISSING])
    assert targets["linkedin/post"]["adaptation_id"] is None
    asked = await revisions(t, test_db, p["id"])
    assert [(r.format, r.texts, r.problems) for r in asked] == [("post", [], [svc.MISSING])]

    # No Brand Guardian could review it: it passes without one, saying why.
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await svc.go_without_review(
            s, system(t), UUID(p["id"]), UUID(targets["x/post"]["adaptation_id"]), "No guardian."
        )
        assert (row.status, row.targets[0]["state"], row.targets[0]["note"]) == (
            "writing",
            "passed",
            "No guardian.",
        )
    both = await run_of(
        t, test_db, "d4.social_writer", written_by_writer(adapted("linkedin", "post", "Hills"))
    )
    status, _, targets = await wrote(t, test_db, p["id"], both)
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await svc.go_without_review(
            s, system(t), UUID(p["id"]), UUID(targets["linkedin/post"]["adaptation_id"]), "None."
        )
        assert (row.status, row.reason) == ("ready", "No guardian.")
        again = await svc.mark_failed(s, system(t), UUID(p["id"]), "later")
        assert again.status == "ready"

    # The master content is no longer approved: the production fails rather than write.
    other = await approved_master(t)
    q = (await ask(t, other, target("x", "post"))).json()
    await started(t, test_db, q["id"])
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE master_content SET status = 'superseded', superseded_at = now()"
                " WHERE id = :id"
            ),
            {"id": other["id"]},
        )
    late = await run_of(
        t, test_db, "d4.social_writer", written_by_writer(adapted("x", "post", "Hills"))
    )
    status, _, _ = await wrote(t, test_db, q["id"], late)
    assert status == "failed"
    async with tenant_session(system(t), test_db.app_maker) as s:
        made = (
            await s.scalars(
                select(ChannelAdaptation).where(
                    ChannelAdaptation.master_content_id == UUID(other["id"])
                )
            )
        ).all()
        assert made == []


async def test_the_database_rules(t: Team, test_db: DbHandles) -> None:
    master = await approved_master(t)
    p = (await ask(t, master, target("x", "post"))).json()
    with pytest.raises(DBAPIError, match="uq_adaptation_production_open"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO adaptation_production (id, organization_id, brand_id,"
                    " master_content_id, status, requested_by, cycles, targets, data_realm)"
                    " SELECT gen_random_uuid(), organization_id, brand_id, master_content_id,"
                    " 'writing', requested_by, 0, targets, data_realm"
                    " FROM adaptation_production WHERE id = :id"
                ),
                {"id": p["id"]},
            )
    with pytest.raises(DBAPIError, match="targets_listed"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text("UPDATE adaptation_production SET targets = '[]' WHERE id = :id"),
                {"id": p["id"]},
            )
    with pytest.raises(DBAPIError, match="finished_when_closed"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text("UPDATE adaptation_production SET status = 'ready' WHERE id = :id"),
                {"id": p["id"]},
            )
