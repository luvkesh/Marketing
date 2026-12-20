"""Plan features (backlog 9.2.5): a plan from the price list refuses what it does not
include, naming the plan and the plans that have it, before anything else is looked at; an
organization on any other plan keeps every feature."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from typing import Any, cast
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.ads import campaigns as ad_campaigns
from mos.ads import launch as ad_launch
from mos.competitors import service as competitors
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.data_rights import exports
from mos.email import campaigns as email_campaigns
from mos.marketing_review import service as marketing_review
from mos.plans import features, price_list
from mos.reports import service as reports
from mos.reputation import replies
from mos.scheduled_tasks import service as scheduled_tasks
from mos.whatsapp import broadcasts
from tests.conftest import DbHandles
from tests.helpers import admin_auth, auth, make_client, new_org, new_sub

ADMIN = "features-operator"
NONE = cast(Any, None)
Call = Callable[[AsyncSession, OrgContext], Awaitable[Any]]


def PERSON(ctx: OrgContext) -> OrgContext:  # noqa: N802 (reads like the constants beside it)
    return replace(ctx, user_id=uuid7())


# Each gated start, called with nothing real: the plan is checked before anything is read.
STARTS: dict[str, tuple[features.Gate, Call]] = {
    "email campaign": ("campaigns", lambda s, c: email_campaigns.create(s, c, uuid7(), NONE)),
    "whatsapp broadcast": ("campaigns", lambda s, c: broadcasts.create(s, c, uuid7(), NONE)),
    "ad draft": ("ads", lambda s, c: ad_campaigns.draft(s, c, uuid7(), NONE)),
    "ad launch": ("ads", lambda s, c: ad_launch.request(s, c, uuid7(), uuid7(), NONE)),
    "competitor watch": (
        "insights",
        lambda s, c: competitors.add(
            s,
            c,
            uuid7(),
            competitor_id=uuid7(),
            kind="website",
            value="x",
            label=None,
            realm="live",
        ),
    ),
    "review reply": ("insights", lambda s, c: replies.request(s, c, uuid7(), uuid7(), "Hi", "k")),
    "weekly review": ("insights", lambda s, c: marketing_review.make(s, c, uuid7())),
    "saved report": ("team_tools", lambda s, c: reports.create_report(s, c, {})),
    "data export": ("team_tools", lambda s, c: exports.request_export(s, PERSON(c))),
    "scheduled task": (
        "autopilot",
        lambda s, c: scheduled_tasks.create(
            s, c, uuid7(), kind="x", params=None, cadence_name="daily", time_of_day=NONE
        ),
    ),
}


def test_the_price_list_holds_back_what_was_approved() -> None:
    plans = {p.key: p for p in price_list.load().plans}
    included = {
        key: {gate for gate in features.NAMES if features.has(plan, gate)}
        for key, plan in plans.items()
    }
    assert included == {
        "payg": set(),
        "starter": {"autopilot"},
        "growth": {"autopilot", "campaigns", "ads", "insights"},
        "scale": {"autopilot", "campaigns", "ads", "insights", "team_tools"},
    }
    problem = features.refusal(plans["starter"], "ads")
    assert (problem.status, problem.code) == (403, "plan_feature_missing")
    assert problem.title == (
        "the Starter plan does not include ads on Google and Meta; it is in Growth, Scale"
    )
    assert problem.detail == {
        "feature": "ads",
        "plan": "starter",
        "included_in": ["Growth", "Scale"],
    }


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    async with platform_maker() as session, session.begin():
        await price_list.sync(session, admin=ADMIN)
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def refused(test_db: DbHandles, ctx: OrgContext) -> set[str]:
    """The starts the organization's plan refuses."""
    out: set[str] = set()
    for name, (gate, call) in STARTS.items():
        try:
            async with tenant_session(ctx, test_db.app_maker) as session:
                await call(session, ctx)
        except ProblemError as problem:
            if problem.code == "plan_feature_missing" and problem.detail["feature"] == gate:
                out.add(name)
        except Exception:  # noqa: S110 (past the plan check: not this test's)
            pass
    return out


@pytest.mark.integration
async def test_each_plan_refuses_only_what_it_leaves_out(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
    everything = set(STARTS)
    assert await refused(test_db, ctx) == set()  # the default plan holds nothing back

    expected = {
        "payg_v1": everything,
        "starter_v1": everything - {"scheduled task"},
        "growth_v1": {"saved report", "data export"},
        "scale_v1": set(),
    }
    for plan, names in expected.items():
        r = await client.put(
            f"/admin/v1/tenants/{org['id']}/plan",
            json={"plan_key": plan, "reason": "Changed plan"},
            headers=admin_auth(ADMIN),
        )
        assert r.status_code == 200, r.text
        assert await refused(test_db, ctx) == names, plan

    # Custom roles are checked at the API: Growth refuses, naming the plan.
    r = await client.put(
        f"/admin/v1/tenants/{org['id']}/plan",
        json={"plan_key": "growth_v1", "reason": "Changed plan"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 200, r.text
    made = await client.post(
        f"/api/v1/orgs/{org['id']}/roles",
        json={"name": "Writers", "permissions": ["org.read"]},
        headers=auth(owner),
    )
    assert made.status_code == 403, made.text
    assert made.json()["code"] == "plan_feature_missing"

    # The plan's own page says what it leaves out, so the menu can show it.
    page = await client.get(f"/api/v1/orgs/{org['id']}/plan", headers=auth(owner))
    assert page.status_code == 200, page.text
    assert [(m["feature"], m["included_in"]) for m in page.json()["missing_features"]] == [
        ("team_tools", ["Scale"])
    ]

    # Another organization, on the default plan, is not touched by this one's plan.
    other = await new_org(client, new_sub())
    other_ctx = OrgContext(org_id=UUID(other["id"]), actor_type="system", actor_id=None)
    assert await refused(test_db, other_ctx) == set()
    theirs = await client.get(f"/api/v1/orgs/{other['id']}/plan", headers=auth(owner))
    assert theirs.status_code in (403, 404), theirs.text


@pytest.mark.integration
async def test_a_plan_without_autopilot_skips_scheduled_runs_and_refuses_new_tasks(
    client: AsyncClient, test_db: DbHandles
) -> None:
    from tests.test_research import brand as new_brand
    from tests.test_scheduled_tasks import WEEKLY_REPORT, create, due_since, run_due

    b = await new_brand(client)
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    r = await client.put(
        f"/admin/v1/tenants/{b['org']}/plan",
        json={"plan_key": "payg_v1", "reason": "Stopped the subscription"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 200, r.text
    # The task made on the earlier plan stays, and its scheduled runs are skipped.
    await due_since(test_db, task["id"], 10)
    (run,) = await run_due(test_db, b)
    assert (run.status, run.reason_code, run.reason) == (
        "skipped",
        "plan_no_autopilot",
        "The plan has no scheduled work, so it did not run.",
    )
    refused_new = await client.post(
        f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/scheduled-tasks",
        json=WEEKLY_REPORT,
        headers=auth(b["owner"]),
    )
    assert (refused_new.status_code, refused_new.json()["code"]) == (403, "plan_feature_missing")
