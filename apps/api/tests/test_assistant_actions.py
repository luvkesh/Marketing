"""Confirming what the assistant proposed: only the conversation's person, once, within the
time a proposal lasts, with the permission it needs at that moment. It runs as that person
through the owning module (the same function the app's own page calls), and the result is
recorded on the proposal. A scripted model stands in for the assistant's."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, text

from mos.assistant import actions, executors
from mos.assistant import api as assistant
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.orchestration import assistant_turn
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, user_id_of
from tests.test_assistant import Scripted, services
from tests.test_calendar import Team, problem, team
from tests.test_keyword_analyst import cited_report
from tests.test_research import add_source, finding, reference
from tests.test_search_query_reports import synced, term
from tests.test_seo_suggestions import ready
from tests.test_trends import weeks


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def research(t: Team) -> dict[str, str]:
    """The research tests' view of the brand."""
    return {
        "owner": t.subs["owner"],
        "org": t.org,
        "brand": t.brand,
        "base": f"{t.base}/research",
    }


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def proposed(
    t: Team,
    test_db: DbHandles,
    who: str,
    action: str,
    args: list[tuple[str, str]],
    *,
    said: str = "Please do this for me.",
    page: str | None = None,
) -> str:
    """A reply of the assistant to ``who`` proposing ``action``; its id."""
    made = await t.made(who, "POST", "/assistant/conversations", {})
    body = {"text": said, **({"page": page} if page else {})}
    posted = await t.call(who, "POST", f"/assistant/conversations/{made['id']}/messages", body)
    assert posted.status_code == 202, posted.text
    reply_id = str(posted.json()["reply"]["id"])
    provider = Scripted(
        {
            "text": "I can ask for that. Confirm it and it will start.",
            "proposals": [
                {
                    "action": action,
                    "args": [{"name": n, "value": v} for n, v in args],
                    "summary": "Do it.",
                }
            ],
        }
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        step = await assistant_turn.run(
            session,
            system(t),
            services(provider),
            UUID(reply_id),
            final_attempt=True,
            now=datetime.now(UTC),
        )
    assert step.status == "answered"
    shown = await t.made(who, "GET", f"/assistant/conversations/{made['id']}", None)
    reply = shown["messages"][-1]
    assert len(reply["proposals"]) == 1, reply
    (proposal,) = reply["proposals"]
    assert (proposal["action"], proposal["status"]) == (action, "proposed")
    assert proposal["expires_at"] is not None
    return reply_id


async def confirm(t: Team, who: str, reply_id: str, index: int = 0) -> Response:
    return await t.call(who, "POST", f"/assistant/messages/{reply_id}/proposals/{index}/confirm")


async def confirmed(t: Team, who: str, reply_id: str) -> dict[str, Any]:
    r = await confirm(t, who, reply_id)
    assert r.status_code == 200, r.text
    proposal: dict[str, Any] = r.json()["proposals"][0]
    assert proposal["expires_at"] is None
    assert proposal["decided_at"] is not None
    return proposal


async def conversations(t: Team, who: str) -> list[dict[str, Any]]:
    r = await t.call(who, "GET", "/assistant/conversations")
    assert r.status_code == 200, r.text
    found: list[dict[str, Any]] = r.json()
    return found


async def audited(test_db: DbHandles, t: Team, action: str) -> list[dict[str, Any]]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.seq)
        )
        return [r.data for r in rows]


def test_every_request_the_chat_offers_has_an_executor() -> None:
    offered = {k for k, a in actions.ACTIONS.items() if not a.step_up}
    assert set(executors.EXECUTORS) | set(executors.SETTINGS) == offered
    assert not set(executors.EXECUTORS) & set(executors.SETTINGS)


@pytest.mark.integration
async def test_a_research_question_is_asked_once_as_the_person(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    source = await add_source(client, research(t), reference())
    question = "How is monsoon travel demand changing?"
    reply = await proposed(t, test_db, "marketer", "research.ask", [("question", question)])

    proposal = await confirmed(t, "marketer", reply)
    assert proposal["status"] == "confirmed"
    result = proposal["result"]
    assert result["kind"] == "research_question"
    assert result["path"] == f"research/questions/{result['id']}"
    assert proposal["result_text"].startswith("The research agent has your question.")
    asked = await t.made("viewer", "GET", f"/research/questions/{result['id']}", None)
    assert (asked["question"], asked["agent_key"], asked["status"]) == (
        question,
        "d2.market_researcher",
        "requested",
    )
    assert asked["requested_by"] == str(await user_id_of(client, t.subs["marketer"]))
    assert asked["source_ids"] == [source]

    # Once only: the same proposal never runs twice.
    assert problem(await confirm(t, "marketer", reply)) == (409, "proposal_used")
    (conversation,) = await conversations(t, "marketer")
    assert await audited(test_db, t, "assistant.proposal_confirmed") == [
        {
            "conversation_id": conversation["id"],
            "index": 0,
            "action": "research.ask",
            "result_kind": "research_question",
            "result_id": result["id"],
        }
    ]
    async with tenant_session(system(t), test_db.app_maker) as session:
        started = await session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.entity_id == UUID(result["id"]))
        )
    assert started == 1


@pytest.mark.integration
async def test_only_its_person_confirms_it_in_time_with_the_permission(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = await team(client, test_db)
    await add_source(client, research(t), reference())
    reply = await proposed(t, test_db, "marketer", "research.ask", [("question", "Goa demand?")])
    # Nobody else: not another member of the organization, not its owner.
    for who in ("owner", "viewer"):
        assert problem(await confirm(t, who, reply)) == (404, "not_found")
    other = await team(client, test_db)
    assert problem(await confirm(other, "owner", reply)) == (404, "not_found")
    cross = f"/api/v1/orgs/{other.org}/brands/{t.brand}/assistant/messages/{reply}"
    r = await client.post(f"{cross}/proposals/0/confirm", headers=auth(other.subs["owner"]))
    assert r.status_code == 404
    # Neither a proposal that does not exist nor the person's own message.
    assert problem(await confirm(t, "marketer", reply, index=1)) == (404, "not_found")
    assert (await confirm(t, "marketer", reply, index=11)).status_code == 422
    (mine,) = await conversations(t, "marketer")
    detail = await t.made("marketer", "GET", f"/assistant/conversations/{mine['id']}", None)
    asked = detail["messages"][0]["id"]
    assert problem(await confirm(t, "marketer", asked)) == (404, "not_found")

    # The permission is checked when it runs: a marketer made viewer may not.
    marketer = await user_id_of(client, t.subs["marketer"])
    await set_role(test_db, t, marketer, "viewer")
    assert problem(await confirm(t, "marketer", reply)) == (403, "forbidden")
    await set_role(test_db, t, marketer, "marketer")

    # Past its time it is refused; the person asks again.
    monkeypatch.setattr(assistant, "PROPOSAL_TTL", timedelta(0))
    assert problem(await confirm(t, "marketer", reply)) == (409, "proposal_expired")
    monkeypatch.undo()
    proposal = await confirmed(t, "marketer", reply)
    assert proposal["status"] == "confirmed"
    assert len(await audited(test_db, t, "assistant.proposal_confirmed")) == 1


async def set_role(test_db: DbHandles, t: Team, user_id: UUID, role: str) -> None:
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE membership SET role = :r WHERE organization_id = :o AND user_id = :u"),
            {"r": role, "o": UUID(t.org), "u": user_id},
        )


@pytest.mark.integration
async def test_a_month_is_planned_and_ideas_wait_for_findings(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    month = [("month", "2027-01-05"), ("entries_wanted", "12")]
    reply = await proposed(t, test_db, "marketer", "planning.monthly_plan", month)
    proposal = await confirmed(t, "marketer", reply)
    plan_id = proposal["result"]["id"]
    assert proposal["result"] == {
        "kind": "monthly_plan",
        "id": plan_id,
        "path": f"calendar/plans/{plan_id}",
    }
    assert proposal["result_text"].startswith("The planner is drafting January 2027.")
    plan = await t.made("viewer", "GET", f"/monthly-plans/{plan_id}", None)
    assert (plan["month"], plan["entries_wanted"], plan["status"]) == (
        "2027-01-01",
        12,
        "requested",
    )
    assert plan["requested_by"] == str(await user_id_of(client, t.subs["marketer"]))

    # Without findings the opportunity analyst has nothing to read: the request fails and
    # says why, and it is used.
    early = await proposed(t, test_db, "marketer", "opportunities.suggest", [("focus", "Monsoon")])
    failed = await confirmed(t, "marketer", early)
    assert (failed["status"], failed["result"], failed["failure"]) == (
        "failed",
        None,
        "no_findings",
    )
    assert failed["result_text"].startswith("This could not be done: ")
    assert problem(await confirm(t, "marketer", early)) == (409, "proposal_used")
    assert [d["code"] for d in await audited(test_db, t, "assistant.proposal_failed")] == [
        "no_findings"
    ]

    source = await add_source(client, research(t), reference())
    made = await client.post(
        f"{t.base}/research/findings",
        json=finding(source),
        headers=auth(t.subs["owner"]),
    )
    assert made.status_code == 201, made.text
    later = await proposed(t, test_db, "marketer", "opportunities.suggest", [("focus", "Monsoon")])
    ideas = await confirmed(t, "marketer", later)
    suggestion = ideas["result"]["id"]
    assert ideas["result"]["path"] == f"opportunities/suggestions/{suggestion}"
    shown = await t.made("viewer", "GET", f"/opportunity-suggestions/{suggestion}", None)
    assert (shown["focus"], shown["status"]) == ("Monsoon", "requested")


@pytest.mark.integration
async def test_keyword_and_trend_requests_read_the_brand_s_search_numbers(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await team(client, test_db)
    b = research(t)
    cited = await cited_report(client, test_db, s3_store, b)
    ask = [("question", "Where is demand for Goa trips?"), ("source_id", cited)]
    # The id is in what the person wrote, so the reply may name it.
    reply = await proposed(
        t, test_db, "marketer", "research.keywords", ask, said=f"Use the report {cited}."
    )
    proposal = await confirmed(t, "marketer", reply)
    # The card names the report it will read (the model's id alone would not say which).
    assert proposal["summary"].startswith("Ask the keyword analyst about the search report \u201c")
    assert proposal["summary"].endswith("\u201cWhere is demand for Goa trips?\u201d")
    asked = await t.made("viewer", "GET", f"/research/questions/{proposal['result']['id']}", None)
    assert (asked["agent_key"], asked["source_ids"]) == ("d2.keyword_analyst", [cited])

    # Trends need two full weeks of query rows from one source.
    fresh = await team(client, test_db)
    early = await proposed(fresh, test_db, "owner", "research.detect_trends", [])
    failed = await confirmed(fresh, "owner", early)
    assert (failed["status"], failed["failure"]) == ("failed", "no_query_data")
    await synced(test_db, s3_store, research(fresh), weeks())
    await term(client, research(fresh), "AerTrip")
    reply = await proposed(fresh, test_db, "owner", "research.detect_trends", [])
    found = await confirmed(fresh, "owner", reply)
    assert found["result"]["kind"] == "trend_detection"
    assert found["result"]["path"] == "opportunities"
    assert found["result_text"] == (
        "2 new rising searches in the last two weeks of your Search Console numbers."
    )
    listed = await fresh.call("viewer", "GET", "/trends")
    assert len(listed.json()) == 2


@pytest.mark.integration
async def test_search_suggestions_are_asked_for_the_site_on_the_page(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await team(client, test_db)
    site = await ready(t, test_db, s3_store)
    reply = await proposed(
        t,
        test_db,
        "marketer",
        "website.seo_suggest",
        [("site_id", site["id"])],
        page=f"website/{site['id']}",
    )
    proposal = await confirmed(t, "marketer", reply)
    assert proposal["summary"] == (
        f"Ask the SEO strategist for better titles and descriptions for \u201c{site['name']}\u201d."
    )
    suggestion = proposal["result"]["id"]
    assert proposal["result"]["path"] == f"website/{site['id']}/seo/{suggestion}"
    shown = await t.made("viewer", "GET", f"/sites/{site['id']}/seo-suggestions/{suggestion}", None)
    assert (shown["status"], shown["site_id"]) == ("requested", site["id"])
    assert shown["requested_by"] == str(await user_id_of(client, t.subs["marketer"]))
