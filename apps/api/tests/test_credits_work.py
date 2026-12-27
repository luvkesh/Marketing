"""Credits pay for text work (backlog 9.2.4 part 3b): a post when it is asked for, each
channel version after the first, and one succeeded run of a report, reply or assistant
agent. Work that fails gives its credits back or was never charged; too few credits refuse
before the model is asked; organizations off the price list are untouched."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.agents import runtime
from mos.agents.registry import registry
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.creative import adaptation_production, production
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import ProviderUnavailableError
from mos.orchestration import agent_tasks
from mos.plans import credits, price_list
from mos.workflow import service as workflow
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import admin_auth, make_client
from tests.test_adaptation_production import ask as ask_versions
from tests.test_adaptation_production import target
from tests.test_agent_runtime import NARRATIVE, REQUEST, analyst
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import approved_master
from tests.test_content_production import ask as ask_post
from tests.test_master_content import approved_brief
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done

pytestmark = pytest.mark.integration

ADMIN = "credits-operator"


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    async with platform_maker() as session, session.begin():
        await price_list.sync(session, admin=ADMIN)
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def put_on(client: AsyncClient, t: Team, plan: str) -> None:
    r = await client.put(
        f"/admin/v1/tenants/{t.org}/plan",
        json={"plan_key": plan, "reason": "Paid for it"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 200, r.text


async def give(client: AsyncClient, t: Team, amount: int, key: str) -> None:
    r = await client.post(
        f"/admin/v1/tenants/{t.org}/credits",
        json={"credits": amount, "source": "pack", "key": key, "note": "Bought a pack"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 201, r.text


async def balance(t: Team, test_db: DbHandles) -> int | None:
    async with tenant_session(system(t), test_db.app_maker) as s:
        status = await credits.status(s, system(t))
        return status.balance if status.plan is not None else None


def test_every_agent_is_priced_or_free_on_purpose() -> None:
    ids = {d.id for d in registry().versions()}
    assert ids == set(runtime.CREDIT_ACTION) | runtime.CREDIT_FREE
    assert not set(runtime.CREDIT_ACTION) & runtime.CREDIT_FREE
    assert set(runtime.CREDIT_ACTION.values()) <= set(price_list.load().actions)


async def run_analyst(t: Team, test_db: DbHandles, primary: Scripted, **options: Any) -> Any:
    backup = options.pop("backup", None) or Scripted()
    gateway = Gateway({"anthropic": primary, "backup": backup}, ROUTES, BACKUP_PRICES)
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as s:
        return await runtime.run(
            s, ctx, gateway, analyst(), REQUEST, brand_id=UUID(t.brand), **options
        )


async def test_an_agent_run_is_paid_when_it_succeeds(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    # Off the price list: runs as before, nothing is counted.
    assert (await run_analyst(t, test_db, Scripted(done(NARRATIVE)))).status == "succeeded"
    assert await balance(t, test_db) is None

    await put_on(client, t, "payg_v1")
    await give(client, t, 130, "first")
    assert (await run_analyst(t, test_db, Scripted(done(NARRATIVE)))).status == "succeeded"
    assert await balance(t, test_db) == 70  # a report is 60

    # No answer, no charge; an eval run is never charged.
    down = [Scripted(ProviderUnavailableError("overloaded", "busy")) for _ in range(2)]
    assert (await run_analyst(t, test_db, down[0], backup=down[1])).status == "failed"
    assert (await run_analyst(t, test_db, Scripted(done(NARRATIVE)), charge=False)).output
    assert await balance(t, test_db) == 70

    assert (await run_analyst(t, test_db, Scripted(done(NARRATIVE)))).status == "succeeded"
    assert await balance(t, test_db) == 10
    # Too few credits: refused before the model is asked, and nothing is recorded.
    unused = Scripted()
    with pytest.raises(ProblemError) as refused:
        await run_analyst(t, test_db, unused)
    assert (refused.value.status, refused.value.code) == (409, "credits_exhausted")
    assert unused.calls == []
    assert await balance(t, test_db) == 10


async def test_a_post_is_paid_when_asked_for_and_given_back_when_it_fails(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    await put_on(client, t, "payg_v1")
    await give(client, t, 100, "first")
    brief = await approved_brief(t)
    asked = await ask_post(t, brief)
    assert asked.status_code == 202, asked.text
    assert await balance(t, test_db) == 40

    # Not enough for another: refused, and no production is left behind.
    other = await approved_brief(t)
    assert problem(await ask_post(t, other)) == (409, "credits_exhausted")
    listed = await t.call("viewer", "GET", f"/content-productions?brief_id={other['id']}")
    assert listed.json() == []

    # A production that fails gives the post back, once.
    for _ in range(2):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await production.mark_failed(s, system(t), UUID(asked.json()["id"]), "No writer.")
    assert await balance(t, test_db) == 100


async def test_channel_versions_after_the_first_are_paid(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    await put_on(client, t, "payg_v1")
    await give(client, t, 40, "first")

    # Three formats at once: the first is in the post's price, two are paid.
    first = await ask_versions(
        t, master, target("x", "post"), target("linkedin", "post"), target("facebook", "post")
    )
    assert first.status_code == 202, first.text
    assert await balance(t, test_db) == 10
    async with tenant_session(system(t), test_db.app_maker) as s:
        await adaptation_production.mark_failed(
            s, system(t), UUID(first.json()["id"]), "No writer."
        )
    assert await balance(t, test_db) == 40

    # After a failed try the first is free again; a later ask pays for every format.
    again = await ask_versions(t, master, target("x", "post"))
    assert again.status_code == 202, again.text
    assert await balance(t, test_db) == 40


async def test_one_request_is_paid_once_and_given_back_when_nothing_came_of_it(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    """t5-06: the price list charges a request (a monthly plan, a report), not each agent
    run in it: a retry or a second agent in the same request costs nothing more, even with
    too few credits for another; a request that ends with nothing to use gives it back."""
    await put_on(client, t, "payg_v1")
    await give(client, t, 100, "request")
    ctx = system(t)

    async def instance(key: str, ref: str) -> WorkflowInstance:
        async with tenant_session(ctx, test_db.app_maker) as s:
            row = await workflow.create_instance(
                s,
                ctx,
                brand_id=UUID(t.brand),
                definition_key=key,
                definition_version=1,
                trigger_type="event",
                trigger_ref=ref,
            )
            s.expunge(row)
            return row

    plan = await instance("monthly_plan", f"monthly_plan:{uuid4()}")
    async with tenant_session(ctx, test_db.app_maker) as s:
        key = await agent_tasks.charge_key(s, plan)
    assert key == f"request:{plan.id}"
    for _ in range(2):  # the planner's draft, and its retry
        ran = await run_analyst(t, test_db, Scripted(done(NARRATIVE)), charge_key=key)
        assert ran.status == "succeeded"
    assert await balance(t, test_db) == 40  # one report: 60
    async with tenant_session(ctx, test_db.app_maker) as s:
        found = await s.get(WorkflowInstance, plan.id)
        assert await agent_tasks.give_back(s, ctx, found, agent_tasks.NOTHING_CAME) == 60
        assert await agent_tasks.give_back(s, ctx, found, agent_tasks.NOTHING_CAME) == 0
    assert await balance(t, test_db) == 100

    # "Plan my month": its parts are one request, paid once, given back by the kit only.
    kit_id = uuid4()
    kit = await instance("month_kit", f"month_kit:{kit_id}")
    async with tenant_session(ctx, test_db.app_maker) as s:
        key = await agent_tasks.charge_key(s, kit)
    assert key == f"request:month_kit:{kit_id}"
    await run_analyst(t, test_db, Scripted(done(NARRATIVE)), charge_key=key)
    await run_analyst(t, test_db, Scripted(done(NARRATIVE)), charge_key=key)
    assert await balance(t, test_db) == 40
    async with tenant_session(ctx, test_db.app_maker) as s:
        found = await s.get(WorkflowInstance, kit.id)
        assert await agent_tasks.give_back(s, ctx, found, agent_tasks.NOTHING_CAME) == 60
    assert await balance(t, test_db) == 100
