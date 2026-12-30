"""Work Chief Mo passes to the AI team (owner, 2026-12-29: "talk to just 1 AI team member -
your CMO. and they can command the rest of the AI team. Depending on your level of
automation"): a post for a calendar entry, a video plan, an ad review, reply suggestions and
the trend scout. Each is a request the person confirms; it runs as them through the module
the app's own page calls, and the card ends with what the brand's AI permission level lets
the AI do once the work is approved."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.assistant import actions
from mos.assistant import api as assistant
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative.models import AutoPost
from mos.iam.permissions import permissions_for
from mos.orchestration import agent_tasks, assistant_turn
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_assistant import Scripted, services
from tests.test_assistant_actions import confirmed, proposed, system
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
def chief_mo(monkeypatch: pytest.MonkeyPatch) -> None:
    """The assistant as its next version will be: v2 with the calendar and goals tools,
    active as version 4, so a turn is offered every team request and may read both."""
    source = registry.DEFINITIONS_DIR / "executive_strategy" / "d0.assistant.v2.yaml"
    base = yaml.safe_load(source.read_text())
    base.update(
        version=4,
        tools_allowed=[*base["tools_allowed"], "calendar.read", "goals.read"],
        memory_scopes=[*base["memory_scopes"], "content_calendar", "business_goals"],
    )
    real = [d for d in registry.registry().versions() if d.id != "d0.assistant"]
    agents = registry.Registry([*real, AgentDefinition.model_validate(base)])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


async def planned(t: Team, topic: str = "Monsoon hill-station guide") -> dict[str, Any]:
    day = (datetime.now(UTC) + timedelta(days=7)).date()
    r = await t.plan(topic=topic, planned_local=f"{day.isoformat()}T10:00:00")
    assert r.status_code == 201, r.text
    entry: dict[str, Any] = r.json()
    return entry


def test_the_team_requests_are_for_the_version_that_knows_them() -> None:
    team_keys = {k for k in actions.ACTIONS if k.startswith("team.")}
    assert team_keys == {
        "team.make_post",
        "team.make_video",
        "team.ad_review",
        "team.reply_suggestions",
        "team.trend_scout",
        "team.plan_month",
        "team.make_month_posts",
    }
    owner = permissions_for("owner")
    month = {"team.plan_month", "team.make_month_posts"}
    assert team_keys <= {a.key for a in actions.offered(owner, 4)}
    assert team_keys - month <= {a.key for a in actions.offered(owner, 3)}
    assert not month & {a.key for a in actions.offered(owner, 3)}
    assert not team_keys & {a.key for a in actions.offered(owner, 2)}
    assert "team.ad_review" not in {a.key for a in actions.offered(permissions_for("viewer"), 3)}
    for level in range(1, 6):
        said = actions.then_text("content.publish", level)
        assert said.startswith("Publishing then follows your AI permission for")
        assert actions.LEVEL_NAMES[level] in said


async def asked_after_reading(t: Team, test_db: DbHandles, entry_id: str) -> tuple[str, Scripted]:
    """A turn where the model reads the calendar, then proposes the post for ``entry_id``."""
    return await asked_after(
        t,
        test_db,
        "calendar_read",
        {"days": 14},
        "team.make_post",
        [("calendar_entry_id", entry_id), ("say", "Our new monsoon offer")],
    )


async def asked_after(
    t: Team,
    test_db: DbHandles,
    tool: str,
    tool_args: dict[str, Any],
    action: str,
    args: list[tuple[str, str]],
) -> tuple[str, Scripted]:
    """A turn where the model calls ``tool``, then proposes ``action`` with ``args``."""
    made = await t.made("owner", "POST", "/assistant/conversations", {})
    body = {"text": "Make Friday's post for me."}
    posted = await t.call("owner", "POST", f"/assistant/conversations/{made['id']}/messages", body)
    assert posted.status_code == 202, posted.text
    reply_id = str(posted.json()["reply"]["id"])
    provider = Scripted(
        [(tool, tool_args)],
        {
            "text": "Your AI team can do it. Confirm it and it will start.",
            "proposals": [
                {
                    "action": action,
                    "args": [{"name": n, "value": v} for n, v in args],
                    "summary": "Do it.",
                }
            ],
        },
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
    return reply_id, provider


@pytest.mark.usefixtures("chief_mo")
async def test_a_post_for_a_calendar_entry_is_made_by_the_team_and_the_card_says_what_follows(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    entry = await planned(t)
    reply_id, provider = await asked_after_reading(t, test_db, entry["id"])
    (read,) = provider.results
    assert entry["id"] in read
    assert '"ai_team_can_make_it": true' in read
    listed: list[dict[str, Any]] = (await t.call("owner", "GET", "/assistant/conversations")).json()
    first = listed[0]
    shown = await t.made("owner", "GET", f"/assistant/conversations/{first['id']}", None)
    (card,) = shown["messages"][-1]["proposals"]
    assert card["summary"].startswith(
        "Your AI team makes the post for \u201cMonsoon hill-station guide\u201d ("
    )
    assert card["summary"].endswith(actions.then_text("content.publish", 1))

    proposal = await confirmed(t, "owner", reply_id)
    assert proposal["status"] == "confirmed", proposal
    assert proposal["result"]["path"] == "studio"
    posts: list[dict[str, Any]] = (await t.call("owner", "GET", "/auto-posts")).json()
    assert [p["calendar_entry_id"] for p in posts] == [entry["id"]]

    # The entry has a brief now, so the team is not offered it again.
    async with tenant_session(system(t), test_db.app_maker) as session:
        known = await assistant.known_for(
            session, UUID(t.brand), UUID(int=0), permissions_for("owner"), now=datetime.now(UTC)
        )
    assert UUID(entry["id"]) not in known.entries
    again = actions.check(
        "team.make_post", [("calendar_entry_id", entry["id"])], permissions_for("owner"), known
    )
    assert again.dropped is not None
    assert again.dropped["reason"] == "unknown_entry"


async def test_the_card_ends_with_the_brand_s_level_for_publishing(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    entry = await planned(t, "Diwali getaway ideas")
    async with tenant_session(system(t), test_db.app_maker) as session:
        known = await assistant.known_for(
            session, UUID(t.brand), UUID(int=0), permissions_for("owner"), now=datetime.now(UTC)
        )
    assert UUID(entry["id"]) in known.entries
    assert "\u201cDiwali getaway ideas\u201d" in known.entries[UUID(entry["id"])]
    level = known.levels["content.publish"]
    card = actions.check(
        "team.make_post", [("calendar_entry_id", entry["id"])], permissions_for("owner"), known
    )
    assert card.proposal is not None
    assert card.proposal["summary"].endswith(actions.then_text("content.publish", level))
    video = actions.check(
        "team.make_video",
        [("idea", "Our monsoon offer"), ("seconds", "20")],
        permissions_for("owner"),
        known,
    )
    assert video.proposal is not None
    assert video.proposal["summary"].startswith(
        "The AI video director plans a 20-second Instagram Reel video about "
        "\u201cOur monsoon offer\u201d"
    )


async def test_ads_replies_and_the_scout_start_their_agents_or_say_why_not(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    # Nothing runs and no comment waits: each says so plainly and nothing is made.
    ads = await confirmed(t, "owner", await proposed(t, test_db, "owner", "team.ad_review", []))
    assert (ads["status"], ads["failure"]) == ("failed", "nothing_running"), ads["result_text"]
    replies = await confirmed(
        t, "owner", await proposed(t, test_db, "owner", "team.reply_suggestions", [])
    )
    assert (replies["status"], replies["failure"]) == ("failed", "nothing_to_sort")
    video = await confirmed(
        t,
        "owner",
        await proposed(
            t,
            test_db,
            "owner",
            "team.make_video",
            [("idea", "Our monsoon offer"), ("seconds", "20")],
        ),
    )
    assert video["status"] == "confirmed", (video["failure"], video["result_text"])
    assert video["result"]["path"].startswith("videos/")
    scout = await confirmed(t, "owner", await proposed(t, test_db, "owner", "team.trend_scout", []))
    assert scout["status"] == "confirmed", scout
    assert scout["result"]["path"] == "studio"


@pytest.mark.usefixtures("chief_mo")
async def test_one_ask_plans_the_month_and_another_starts_every_post_of_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    now = datetime.now(UTC)
    nxt = (now.replace(day=1) + timedelta(days=32)).replace(day=1).date()
    async with tenant_session(system(t), test_db.app_maker) as session:
        known = await assistant.known_for(
            session, UUID(t.brand), UUID(int=0), permissions_for("owner"), now=now
        )
    goal = UUID(t.objective)
    assert goal in known.goals
    plan = actions.check(
        "team.plan_month",
        [("objective_id", t.objective), ("month", nxt.isoformat()), ("posts", "8")],
        permissions_for("owner"),
        known,
    )
    assert plan.proposal is not None
    assert plan.proposal["summary"].startswith(
        f"Your AI team plans {nxt:%B %Y} around your goal \u201c{known.goals[goal]}\u201d"
    )
    past = actions.check(
        "team.plan_month",
        [("objective_id", t.objective), ("month", "2026-01-01")],
        permissions_for("owner"),
        known,
    )
    assert past.dropped is not None
    assert past.dropped["reason"] == "month_passed"
    stranger = actions.check(
        "team.plan_month",
        [("objective_id", str(UUID(int=7))), ("month", nxt.isoformat())],
        permissions_for("owner"),
        known,
    )
    assert stranger.dropped is not None
    assert stranger.dropped["reason"] == "unknown_goal"

    asked, provider = await asked_after(
        t,
        test_db,
        "goals_read",
        {},
        "team.plan_month",
        [("objective_id", t.objective), ("month", nxt.isoformat())],
    )
    assert t.objective in provider.results[0]
    kit = await confirmed(t, "owner", asked)
    assert kit["status"] == "confirmed", (kit["failure"], kit["result_text"])
    assert kit["result"]["path"] == f"calendar/month-plan/{kit['result']['id']}"

    # The approved plan's entries (planned here by hand): one ask starts a post for each.
    for n, topic in enumerate(("Goa in January", "Kerala backwaters", "Rann Utsav")):
        r = await t.plan(
            topic=topic, planned_local=f"{nxt.replace(day=10 + n).isoformat()}T10:00:00"
        )
        assert r.status_code == 201, r.text
    month = nxt.isoformat()
    made = await confirmed(
        t, "owner", await proposed(t, test_db, "owner", "team.make_month_posts", [("month", month)])
    )
    assert made["status"] == "confirmed", (made["failure"], made["result_text"])
    assert made["result_text"].startswith(f"Your AI team started 3 posts for {nxt:%B %Y},")
    assert made["result"]["path"] == f"calendar/month-review/{nxt:%Y-%m}"
    posts: list[dict[str, Any]] = (await t.call("owner", "GET", "/auto-posts")).json()
    assert len(posts) == 3
    # Written ahead (mos.creative.ahead): the AI picks the pictures, the month review shows them.
    async with tenant_session(system(t), test_db.app_maker) as session:
        flags = list(await session.scalars(select(AutoPost.ahead)))
    assert flags == [True, True, True]
    again = await confirmed(
        t, "owner", await proposed(t, test_db, "owner", "team.make_month_posts", [("month", month)])
    )
    assert (again["status"], again["failure"]) == ("failed", "nothing_planned")
