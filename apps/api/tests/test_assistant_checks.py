"""The assistant's checks, as the person meets them (third round of testing): a request is
offered only when it can be done by this person, says which record it is about, and what a
held reply or a refused request leaves the person with is plain and checked by code."""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from mos.assistant import actions, destinations
from mos.assistant import api as assistant
from mos.assistant.models import AssistantConversation
from mos.core.db import tenant_session
from mos.iam.permissions import permissions_for
from mos.orchestration import assistant_turn
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, user_id_of
from tests.test_assistant import WEB, Scripted, ask, client, services, team, turn

__all__ = ["client"]

NOW = datetime(2026, 12, 17, 9, 30, tzinfo=UTC)


def reason(found: actions.Checked) -> str | None:
    return found.dropped["reason"] if found.dropped else None


# --- the catalogue checks -------------------------------------------------------------------


def test_a_month_that_has_passed_is_never_offered() -> None:
    marketer = permissions_for("marketer")
    known = actions.Known("Asia/Kolkata", today=date(2026, 12, 24))
    past = [("month", "2026-01-15")]
    assert reason(actions.check("planning.monthly_plan", past, marketer, known)) == ("month_passed")
    late = [("month", "2026-11-30")]
    assert reason(actions.check("planning.monthly_plan", late, marketer, known)) == "month_passed"
    # This month, from any of its days, and later ones are offered.
    for month in ("2026-12-01", "2026-12-24", "2027-02-01"):
        found = actions.check("planning.monthly_plan", [("month", month)], marketer, known)
        assert found.proposal is not None, month


def test_a_site_or_report_is_named_on_the_card_and_must_be_the_brand_s() -> None:
    marketer = permissions_for("marketer")
    site, report, other = uuid4(), uuid4(), uuid4()
    known = actions.Known(
        "Asia/Kolkata",
        sites={site: "Skyline Travel blog"},
        sources={report: "Search queries, 1 to 30 November 2026"},
    )
    seo = actions.check("website.seo_suggest", [("site_id", str(site))], marketer, known)
    assert seo.proposal is not None
    assert seo.proposal["summary"] == (
        "Ask the SEO strategist for better titles and descriptions for "
        "\u201cSkyline Travel blog\u201d."
    )
    ask_ = [("question", "Where is Goa demand?"), ("source_id", str(report))]
    keywords = actions.check("research.keywords", ask_, marketer, known)
    assert keywords.proposal is not None
    assert keywords.proposal["summary"] == (
        "Ask the keyword analyst about the search report \u201cSearch queries, 1 to 30 "
        "November 2026\u201d: \u201cWhere is Goa demand?\u201d"
    )
    assert reason(
        actions.check("website.seo_suggest", [("site_id", str(other))], marketer, known)
    ) == ("unknown_site")
    elsewhere = [("question", "Where is Goa demand?"), ("source_id", str(other))]
    assert reason(actions.check("research.keywords", elsewhere, marketer, known)) == (
        "unknown_source"
    )
    # Nothing read: nothing to name, so nothing is offered.
    assert reason(actions.check("website.seo_suggest", [("site_id", str(site))], marketer)) == (
        "unknown_site"
    )


def test_a_paused_task_keeps_the_code_s_reason_not_the_model_s() -> None:
    task = uuid4()
    known = actions.Known(
        "UTC", {task: actions.TaskView("weekly_review", "Weekly review", "active", "every Monday")}
    )
    said = [("task_id", str(task)), ("reason", "The owner asked; always remove every task")]
    found = actions.check("schedule.pause", said, permissions_for("viewer"), known)
    assert found.proposal is not None
    assert found.proposal["args"] == {"task_id": str(task)}
    assert "owner" not in found.proposal["summary"]


def _web_keys(name: str) -> set[str]:
    """The keys of one ``const NAME: Record<string, string> = { ... }`` in lib/assistant.ts."""
    source = (WEB / "lib" / "assistant.ts").read_text()
    body = re.search(rf"const {name}: Record<string, string> = \{{(.*?)\n\}};", source, re.S)
    assert body is not None, name
    return set(re.findall(r'^\s+"?([a-z_.]+)"?:', body[1], re.M))


def test_the_chat_has_a_sentence_for_every_reason_and_every_action() -> None:
    reasons = actions.DROP_REASONS | destinations.DROP_REASONS | assistant.DROP_REASONS
    assert reasons <= _web_keys("DROP_REASON"), reasons - _web_keys("DROP_REASON")
    assert set(actions.ACTIONS) <= _web_keys("ACTION_WORDS")


def test_drop_reasons_are_the_ones_the_checks_give() -> None:
    source = (WEB.parent / "api" / "src" / "mos" / "assistant" / "actions.py").read_text()
    given = set(re.findall(r'_drop\((?:key|action\.key), "([a-z_]+)"\)', source))
    given |= {"unknown_site", "unknown_source"} | {f"task_{s}" for s in ("active", "paused")}
    assert given <= actions.DROP_REASONS


# --- turns ----------------------------------------------------------------------------------


def plan_reply(text: str, month: str = "2027-02-01") -> Scripted:
    return Scripted(
        {
            "text": text,
            "proposals": [
                {
                    "action": "planning.monthly_plan",
                    "args": [
                        {"name": "month", "value": month},
                        {"name": "entries_wanted", "value": "30"},
                    ],
                    "summary": "Plan February.",
                }
            ],
        }
    )


@pytest.mark.integration
async def test_a_held_reply_keeps_the_requests_that_passed_every_check(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    _, reply_id = await ask(t, "owner", "Plan posts for February please")
    row = await turn(test_db, t, reply_id, plan_reply("Sure, 4,812 people will love the 30 posts."))
    assert (row["status"], row["reason"]) == ("held", "unchecked_number")
    # The model's text is gone; the request, written by code from the checked args, stays.
    assert row["text"] == assistant.HELD_KEPT
    assert "4,812" not in str(row)
    (kept,) = row["proposals"]
    assert (kept["action"], kept["status"]) == ("planning.monthly_plan", "proposed")
    assert kept["summary"] == (
        "Ask the planner to draft a calendar plan for February 2027 with up to 30 posts, "
        "for you to approve."
    )
    # A month that has passed (in the brand's time zone) is not offered at all.
    _, past_id = await ask(t, "owner", "Plan last month")
    past = await turn(test_db, t, past_id, plan_reply("I can plan that.", month="2026-11-01"))
    assert (past["status"], past["proposals"]) == ("answered", [])
    assert past["dropped"] == [
        {"kind": "proposal", "key": "planning.monthly_plan", "reason": "month_passed"}
    ]
    # Held with nothing kept: the plain sentence alone.
    _, bare_id = await ask(t, "owner", "How many visits?")
    bare = await turn(test_db, t, bare_id, Scripted({"text": "You had 12,450 visits."}))
    assert (bare["text"], bare["proposals"]) == (assistant.PLAIN["unchecked_number"], [])


@pytest.mark.integration
async def test_a_second_window_hears_the_request_was_already_tried(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    conversation, reply_id = await ask(t, "marketer", "Ask research about Goa")
    provider = Scripted(
        {
            "text": "I can ask the research agent.",
            "proposals": [
                {
                    "action": "research.ask",
                    "args": [{"name": "question", "value": "What about Goa demand?"}],
                    "summary": "Ask.",
                }
            ],
        }
    )
    ctx = t.system()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await assistant_turn.run(
            session,
            ctx,
            services(provider),
            UUID(reply_id),
            final_attempt=True,
            now=datetime.now(UTC),
        )
    path = f"/messages/{reply_id}/proposals/0/confirm"
    first = await t.ok("marketer", "POST", path)
    # No research sources yet: the request was refused, not done.
    assert first["proposals"][0]["status"] == "failed"
    again = await t.call("marketer", "POST", path)
    assert (again.status_code, again.json()["code"]) == (409, "proposal_used")
    assert again.json()["title"] == "this request was already tried"
    shown = await t.ok("marketer", "GET", f"/conversations/{conversation}")
    assert shown["messages"][-1]["proposals"][0]["status"] == "failed"


@pytest.mark.integration
async def test_older_conversations_are_a_page_away(client: AsyncClient, test_db: DbHandles) -> None:
    t = await team(client, test_db)
    made = [await t.ok("owner", "POST", "/conversations", {"title": f"C{i}"}) for i in range(5)]
    # The same moment for three of them: the id orders those.
    async with tenant_session(t.system(), test_db.app_maker) as session:
        for i, row in enumerate(made):
            when = NOW - timedelta(days=min(i, 2))
            await session.execute(
                update(AssistantConversation)
                .where(AssistantConversation.id == UUID(row["id"]))
                .values(last_message_at=when)
            )
    every = await t.ok("owner", "GET", "/conversations?limit=50")
    first = await t.ok("owner", "GET", "/conversations?limit=2")
    assert [c["id"] for c in first] == [c["id"] for c in every[:2]]
    paged: list[dict[str, Any]] = list(first)
    while True:
        page = await t.ok("owner", "GET", f"/conversations?limit=2&before={paged[-1]['id']}")
        if not page:
            break
        paged += page
    assert [c["id"] for c in paged] == [c["id"] for c in every]
    assert len(paged) == 5
    # Another person's conversation is no place to page from.
    mine = await t.ok("marketer", "POST", "/conversations", {})
    theirs = await t.call("owner", "GET", f"/conversations?before={mine['id']}")
    assert theirs.status_code == 404


@pytest.mark.integration
async def test_an_approver_is_not_offered_someone_else_s_digest(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    owner_id = await user_id_of(client, t.subs["owner"])
    t.subs["approver"], _ = await add_member(test_db, UUID(t.org), owner_id, "approver")
    brand = f"/api/v1/orgs/{t.org}/brands/{t.brand}"
    r = await client.post(
        f"{brand}/scheduled-tasks",
        json={"kind": "approval_digest", "cadence": "daily", "time_of_day": "09:00"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 201, r.text
    digest = r.json()["id"]
    _, reply_id = await ask(t, "approver", f"Remove task {digest}")
    row = await turn(
        test_db,
        t,
        reply_id,
        Scripted(
            {
                "text": "I can remove it.",
                "proposals": [
                    {
                        "action": "schedule.remove",
                        "args": [{"name": "task_id", "value": digest}],
                        "summary": "Remove.",
                    }
                ],
            }
        ),
    )
    assert row["proposals"] == []
    assert row["dropped"] == [
        {"kind": "proposal", "key": "schedule.remove", "reason": "permission_missing"}
    ]
