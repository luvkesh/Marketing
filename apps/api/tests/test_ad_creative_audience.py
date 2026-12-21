"""Creative swaps and audience changes as decisions (backlog 7.4.3): a new ad with other
approved creative replaces the ad in the campaign's ad group, or the ad group's audience is
replaced; neither while the platform learns, neither spends anything new; each is read back
and what the platform reads is stored. A lost answer is asked again and the worker reads
first, so nothing is made twice."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads.models import AdCampaign
from mos.audit.models import AuditEvent
from mos.connectors.sdk import ApprovedAction, ExecutionResult, TransientError
from mos.connectors.simulated.ads import _SimulatedAds
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations import service as integrations
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_budget_changes import learned
from tests.test_ad_decisions import decide, run
from tests.test_ad_launch import (
    GOOGLE_AUDIENCE,
    ad_groups,
    attempt,
    budget,
    drafted,
    holds,
    launched,
    requests_of,
    shown,
    system,
    twin,
)
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master, stored_image
from tests.test_publications import approved_adaptation

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def running(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    platform: str = "simulated_meta_ads",
    **f: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    account, c = await drafted(t, test_db, platform, **f)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    return account, await shown(t, c)


async def platform_groups(
    t: Team, test_db: DbHandles, account: dict[str, Any], c: dict[str, Any]
) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        acct = integrations.account_for(row)
    return await twin(account["platform"]).ad_groups(acct, c["platform_ref"])


async def test_a_creative_swap_makes_a_new_ad_and_pauses_the_old_one(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    newer = await approved_adaptation(t, test_db, copy={"text": "Hills in the rain"})
    # Not while the platform learns.
    early = await decide(t, c, kind="creative_swap", adaptation_id=newer["id"])
    assert problem(early) == (409, "learning_period")
    c = await learned(t, test_db, c)
    # The creative it shows now, or creative not approved, is refused.
    same = await decide(t, c, kind="creative_swap", adaptation_id=c["adaptation_id"])
    assert problem(same) == (422, "creative_unchanged")
    photo = await stored_image(t, test_db, 1080, 1080)
    pending = await adapt(
        t, await approved_master(t), copy={"text": "Wet hills"}, asset_version_ids=[photo]
    )
    refused = await decide(t, c, kind="creative_swap", adaptation_id=pending.json()["id"])
    assert problem(refused) == (409, "creative_not_approved")
    assert problem(await decide(t, c, kind="creative_swap")) == (422, "validation_failed")

    r = await decide(t, c, kind="creative_swap", adaptation_id=newer["id"])
    assert r.status_code == 201, r.text
    d = r.json()
    [old_group] = await ad_groups(t, c)
    [old] = old_group["ads"]
    assert d["change"]["replaces_ad_id"] == old["id"]
    _, asked = await requests_of(test_db, t, c)
    assert (asked.action_type, asked.decision) == ("ads.creative_swap", "allow")
    # It spends nothing new: no spend stated, nothing held.
    assert "spend" not in asked.payload
    assert await holds(test_db, t, asked.id) == []
    assert asked.payload["ad"]["creative"]["text"] == "Hills in the rain"
    assert await run(t, test_db, s3_store, d) == "executed"

    [group] = await ad_groups(t, c)
    before, after = group["ads"]
    assert (before["id"], before["status"], before["replaced_by_id"]) == (
        old["id"],
        "paused",
        after["id"],
    )
    assert (after["status"], after["adaptation_id"], after["decision_id"]) == (
        "active",
        newer["id"],
        d["id"],
    )
    [read] = await platform_groups(t, test_db, account, c)
    assert sorted((x.ref, x.status) for x in read.ads) == sorted(
        [(before["platform_ref"], "paused"), (after["platform_ref"], "active")]
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        kinds = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id.in_([UUID(before["id"]), UUID(after["id"]), UUID(c["id"])]))
            .order_by(AuditEvent.seq)
        )
        assert list(kinds)[-3:] == [
            "ads.campaign.creative_swapped",
            "ads.ad.recorded",
            "ads.ad.replaced",
        ]
    # The old ad's creative cannot be swapped in without a decision naming it again.
    again = await decide(t, await shown(t, c), kind="creative_swap", adaptation_id=newer["id"])
    assert problem(again) == (422, "creative_unchanged")


async def test_an_audience_change_replaces_the_ad_group_s_audience(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    wider = {
        "locations": ["IN-MH/Pune", "AE", "IN-KL"],
        "age_min": 21,
        "age_max": 55,
        "genders": ["female"],
    }
    assert problem(await decide(t, c, kind="audience_change", audience=wider)) == (
        409,
        "learning_period",
    )
    c = await learned(t, test_db, c)
    [group] = await ad_groups(t, c)
    same = await decide(t, c, kind="audience_change", audience=group["audience"])
    assert problem(same) == (422, "audience_unchanged")
    overlapping = wider | {"locations": ["IN", "IN-KL"]}
    bad = await decide(t, c, kind="audience_change", audience=overlapping)
    assert problem(bad) == (422, "validation_failed")
    assert "IN-KL is inside IN" in bad.text
    r = await decide(t, c, kind="audience_change", audience=wider)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["change"]["previous"] == group["audience"]
    _, asked = await requests_of(test_db, t, c)
    assert (asked.action_type, "spend" in asked.payload) == ("ads.audience_change", False)
    assert await run(t, test_db, s3_store, d) == "executed"
    [after] = await ad_groups(t, c)
    assert (after["audience"]["locations"], after["audience"]["genders"], after["version"]) == (
        ["AE", "IN-KL", "IN-MH/Pune"],
        ["female"],
        2,
    )
    [read] = await platform_groups(t, test_db, account, c)
    assert read.audience == after["audience"]


async def test_google_takes_its_own_audiences_and_makes_no_ads_here(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store, "simulated_google_ads", objective="SEARCH")
    c = await learned(t, test_db, c)
    newer = await approved_adaptation(t, test_db)
    swap = await decide(t, c, kind="creative_swap", adaptation_id=newer["id"])
    assert problem(swap) == (409, "ads_not_built")
    odd = GOOGLE_AUDIENCE | {"languages": ["hi"]}
    assert problem(await decide(t, c, kind="audience_change", audience=odd)) == (
        422,
        "audience_not_offered",
    )
    fits = GOOGLE_AUDIENCE | {"age_min": 35, "age_max": 65}
    d = (await decide(t, c, kind="audience_change", audience=fits)).json()
    assert await run(t, test_db, s3_store, d) == "executed"
    [group] = await ad_groups(t, c)
    assert (group["audience"]["age_min"], group["audience"]["age_max"]) == (35, 65)
    # A campaign the product made no ad group for has nothing to change.
    _, sales = await running(t, test_db, s3_store, objective="OUTCOME_SALES", destination_url=None)
    sales = await learned(t, test_db, sales)
    r = await decide(t, sales, kind="audience_change", audience=fits)
    assert problem(r) == (409, "no_ad_group")


async def test_a_lost_swap_is_found_by_the_worker_and_never_made_twice(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    c = await learned(t, test_db, c)
    sim: _SimulatedAds = twin()
    real = sim.execute
    sent: list[str] = []

    async def lose_once(platform_account: Any, action: ApprovedAction) -> ExecutionResult:
        done = await real(platform_account, action)
        if action.action_type == "ads.creative_swap" and not sent:
            sent.append("lost")
            raise TransientError("simulated timeout after the ad was made")
        return done

    monkeypatch.setattr(sim, "execute", lose_once)
    newer = await approved_adaptation(t, test_db, copy={"text": "Hills in the rain"})
    d = (await decide(t, c, kind="creative_swap", adaptation_id=newer["id"])).json()
    assert await run(t, test_db, s3_store, d) == "requested"
    assert await run(t, test_db, s3_store, d) == "executed"
    [read] = await platform_groups(t, test_db, account, c)
    assert len(read.ads) == 2
    [group] = await ad_groups(t, c)
    assert [a["status"] for a in group["ads"]] == ["paused", "active"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = list(
            await session.scalars(
                select(ActionRequest)
                .where(ActionRequest.action_type == "ads.creative_swap")
                .order_by(ActionRequest.created_at)
            )
        )
        assert len(asked) == 2


async def test_another_organization_cannot_change_the_ads(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    c = await learned(t, test_db, c)
    other = await team(t.client, test_db)
    r = await other.call(
        "marketer",
        "POST",
        f"/ad-campaigns/{c['id']}/decisions",
        {
            "kind": "audience_change",
            "version": c["version"],
            "audience": {"locations": ["IN"]},
            "rationale": "Reach more people across the country.",
            "data_refs": ["kpi:cpc"],
            "expected_outcome": {
                "kpi_key": "cpc",
                "direction": "decrease",
                "change_percent": 10,
                "within_days": 7,
            },
        },
    )
    assert problem(r) == (404, "not_found")
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await session.get(AdCampaign, UUID(c["id"])) is not None
