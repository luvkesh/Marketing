"""Paid campaigns (backlog 7.4.1): a draft from approved creative on one of the brand's ad
accounts, with its objective, hypothesis, KPI, budget in the account's currency, days in
the account's time zone and audience; its launch is a decision with a rationale, data refs
that exist and an expected outcome, or the draft is refused (422); its policy checks are
stored and run again; drafts change by version and are cancelled, never deleted."""

from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from mos.ads import campaigns
from mos.ads.models import CAMPAIGN_STATUSES, AdDecision
from mos.api.ads_routes import CampaignStatus
from mos.audit.models import AuditEvent
from mos.budget.models import SpendRecord
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.measurement.models import MetricObservation
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub, user_id_of
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master, move, stored_image
from tests.test_publications import approved_adaptation, connect

pytestmark = pytest.mark.integration

ZONE = "Asia/Kolkata"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def today() -> date:
    return datetime.now(ZoneInfo(ZONE)).date()


def launch(**fields: Any) -> dict[str, Any]:
    return {
        "rationale": "Hill-station posts drew the most saves this month; test them as ads.",
        "data_refs": ["kpi:cpc"],
        "expected_outcome": {
            "kpi_key": "cpc",
            "direction": "at_most",
            "target": "12.50",
            "within_days": 14,
        },
        **fields,
    }


def body(account: dict[str, Any], adaptation: dict[str, Any], **fields: Any) -> dict[str, Any]:
    first = today() + timedelta(days=1)
    return {
        "integration_account_id": account["id"],
        "adaptation_id": adaptation["id"],
        "name": "Monsoon hill stations",
        "objective": "OUTCOME_TRAFFIC",
        "hypothesis": "Saved hill-station posts bring cheap clicks from Mumbai and Pune.",
        "kpi_key": "cpc",
        "audience": {"locations": ["in"], "age_min": 21, "age_max": 45, "languages": ["en"]},
        "destination_url": "https://example.com/monsoon",
        "budget_kind": "daily",
        "budget_minor": 200_000,
        "currency": "INR",
        "first_day": first.isoformat(),
        "last_day": (first + timedelta(days=13)).isoformat(),
        "launch": launch(),
        **fields,
    }


async def ready(t: Team, test_db: DbHandles) -> tuple[dict[str, Any], dict[str, Any]]:
    adaptation = await approved_adaptation(t, test_db)
    account = await connect(t, "simulated_meta_ads", f"ads-{uuid7()}")
    return account, adaptation


async def many(t: Team, path: str, who: str = "marketer") -> list[dict[str, Any]]:
    r = await t.call(who, "GET", path)
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def draft(t: Team, b: dict[str, Any], who: str = "marketer") -> Response:
    return await t.call(who, "POST", "/ad-campaigns", b)


def test_the_route_s_statuses_are_the_table_s() -> None:
    assert set(CampaignStatus.__args__) == set(CAMPAIGN_STATUSES)  # type: ignore[attr-defined]


async def test_a_draft_comes_with_its_launch_decision_and_its_checks(
    t: Team, test_db: DbHandles
) -> None:
    account, adaptation = await ready(t, test_db)
    for who in ("viewer", "approver"):
        assert problem(await draft(t, body(account, adaptation), who)) == (403, "forbidden")
    r = await draft(t, body(account, adaptation))
    assert r.status_code == 201, r.text
    c, decision = r.json()["campaign"], r.json()["launch"]
    assert (c["status"], c["channel"], c["currency"], c["time_zone"], c["data_realm"]) == (
        "draft",
        "meta_ads",
        "INR",
        ZONE,
        "demo",
    )
    assert c["audience"] == {
        "locations": ["IN"],
        "age_min": 21,
        "age_max": 45,
        "genders": [],
        "languages": ["en"],
        "interests": [],
    }
    assert c["destination_url"] == "https://example.com/monsoon"
    # Meta may spend 25% over a daily budget on a day: 14 days at ₹2,000 could cost ₹35,000.
    assert c["most_minor"] == 200_000 * 14 * 5 // 4
    assert [(x["code"], x["passed"]) for x in c["checks"]] == [
        ("account_active", True),
        ("creative_approved", True),
        ("creative_qa_passed", True),
        ("ad_ready", True),
        ("starts_ahead", True),
    ]
    assert c["checks_passed"] is True
    assert (decision["kind"], decision["status"], decision["data_refs"]) == (
        "launch",
        "proposed",
        ["kpi:cpc"],
    )
    assert decision["expected_outcome"] == {
        "kpi_key": "cpc",
        "direction": "at_most",
        "change_percent": None,
        "target": "12.50",
        "within_days": 14,
    }
    assert decision["proposed_by_type"] == "user"

    listed = await many(t, "/ad-campaigns", "viewer")
    assert [x["id"] for x in listed] == [c["id"]]
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions", "viewer")
    assert [d["id"] for d in decisions] == [decision["id"]]

    ctx = OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == UUID(c["id"]))
                .order_by(AuditEvent.seq)
            )
        )
    assert [e.action for e in events] == ["ads.campaign.drafted"]
    assert events[0].data["launch_decision_id"] == decision["id"]
    assert events[0].data["most_minor"] == c["most_minor"]


async def test_a_launch_without_rationale_data_refs_or_expected_outcome_is_refused(
    t: Team, test_db: DbHandles
) -> None:
    account, adaptation = await ready(t, test_db)
    outcome = launch()["expected_outcome"]
    refused: list[dict[str, Any]] = [
        {k: v for k, v in launch().items() if k != "rationale"},
        launch(rationale="   because   "),
        {k: v for k, v in launch().items() if k != "data_refs"},
        launch(data_refs=[]),
        launch(data_refs=["a hunch"]),
        {k: v for k, v in launch().items() if k != "expected_outcome"},
        launch(expected_outcome={**outcome, "target": None}),
        launch(expected_outcome={**outcome, "direction": "increase"}),
        launch(expected_outcome={**outcome, "within_days": 0}),
        launch(expected_outcome={**outcome, "target": "12.5e3"}),
    ]
    for decision in refused:
        r = await draft(t, body(account, adaptation, launch=decision))
        assert r.status_code == 422, (decision, r.text)
    # Refs must name what the organization has.
    for ref in ("kpi:no_such_kpi", f"observation:{uuid4()}", "spend:not-an-id"):
        r = await draft(t, body(account, adaptation, launch=launch(data_refs=[ref])))
        assert problem(r) == (422, "unknown_data_ref"), r.text
    assert await many(t, "/ad-campaigns") == []

    # The database refuses one too, whoever writes it.
    made = await draft(t, body(account, adaptation))
    assert made.status_code == 201, made.text
    ctx = OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None)
    with pytest.raises(IntegrityError):
        async with tenant_session(ctx, test_db.app_maker) as session:
            session.add(
                AdDecision(
                    organization_id=UUID(t.org),
                    brand_id=UUID(t.brand),
                    ad_campaign_id=UUID(made.json()["campaign"]["id"]),
                    kind="pause",
                    change={},
                    rationale="Spend ran ahead of clicks.",
                    data_refs=[],
                    expected_outcome={"kpi_key": "cpc", "within_days": 3},
                    status="proposed",
                    proposed_by_type="user",
                    proposed_by_ref="someone",
                )
            )


async def test_a_draft_is_refused_when_the_platform_would_refuse_it(
    t: Team, test_db: DbHandles
) -> None:
    account, adaptation = await ready(t, test_db)
    instagram = await connect(t, "simulated_instagram", f"ig-{uuid7()}")
    cases = [
        (body(instagram, adaptation), (422, "not_an_ad_account")),
        (body(account, adaptation, currency="USD"), (422, "currency_mismatch")),
        (body(account, adaptation, objective="MORE_LIKES"), (422, "unknown_objective")),
        (body(account, adaptation, kpi_key="vibes"), (422, "unknown_kpi")),
        (
            body(account, adaptation, last_day=today().isoformat()),
            (422, "invalid_schedule"),
        ),
        (
            body(account, adaptation, last_day=(today() + timedelta(days=400)).isoformat()),
            (422, "invalid_schedule"),
        ),
        (body(account, adaptation, adaptation_id=str(uuid4())), (404, "not_found")),
        (body(account, adaptation, campaign_id=str(uuid4())), (404, "not_found")),
    ]
    for b, expected in cases:
        assert problem(await draft(t, b)) == expected, b
    # Ages run up, and locations are countries.
    bad_audiences: list[dict[str, Any]] = [
        {"locations": [], "age_min": 18, "age_max": 65},
        {"locations": ["India"]},
        {"locations": ["IN"], "age_min": 50, "age_max": 30},
        {"locations": ["IN"], "age_min": 12},
    ]
    for audience in bad_audiences:
        r = await draft(t, body(account, adaptation, audience=audience))
        assert r.status_code == 422, (audience, r.text)


async def test_an_audience_is_refused_where_the_platform_does_not_take_it(
    t: Team, test_db: DbHandles
) -> None:
    """Google targets ages in its ranges and takes no languages or interests here; Meta
    takes genders, languages and its own interest ids. Nothing is dropped silently."""
    meta, adaptation = await ready(t, test_db)
    google = await connect(t, "simulated_google_ads", f"ads-{uuid7()}")
    on_google = {"objective": "SEARCH"}
    refused = [
        {"locations": ["IN"], "age_min": 21, "age_max": 45},
        {"locations": ["IN"], "age_min": 25, "age_max": 44, "languages": ["hi"]},
        {"locations": ["IN"], "interests": [{"id": "6003139266461", "name": "Travel"}]},
    ]
    for audience in refused:
        r = await draft(t, body(google, adaptation, audience=audience, **on_google))
        assert problem(r) == (422, "audience_not_offered"), audience
    r = await draft(t, body(google, adaptation, audience=refused[0], **on_google))
    assert (
        "targets ages in ranges (18-24, 25-34, 35-44, 45-54, 55-64, 65+)"
        in r.json()["detail"]["refused"][0]
    )
    fits = {"locations": ["IN"], "age_min": 25, "age_max": 44, "genders": ["female"]}
    r = await draft(t, body(google, adaptation, audience=fits, **on_google))
    assert r.status_code == 201, r.text
    everyone = {
        "locations": ["IN", "ae"],
        "age_min": 18,
        "age_max": 65,
        "genders": ["male", "female"],
        "languages": ["hi", "en"],
        "interests": [{"id": "6003139266461", "name": "Travel"}],
    }
    r = await draft(t, body(meta, adaptation, audience=everyone))
    assert r.status_code == 201, r.text
    assert r.json()["campaign"]["audience"] == {
        "locations": ["AE", "IN"],
        "age_min": 18,
        "age_max": 65,
        "genders": [],
        "languages": ["en", "hi"],
        "interests": [{"id": "6003139266461", "name": "Travel"}],
    }


async def test_an_ad_needs_a_destination_and_stored_images(t: Team, test_db: DbHandles) -> None:
    account, adaptation = await ready(t, test_db)
    r = await draft(t, body(account, adaptation, destination_url=None))
    failing = {x["code"]: x["message"] for x in r.json()["campaign"]["checks"] if not x["passed"]}
    assert failing == {"ad_ready": "the ad needs a destination: where it links to"}
    c = r.json()["campaign"]
    change = {"version": c["version"], "destination_url": "https://example.com/hills"}
    changed = await t.made("marketer", "PATCH", f"/ad-campaigns/{c['id']}", change)
    assert changed["checks_passed"] is True
    # Objectives the product makes no ads for yet say so, and pass.
    r = await draft(t, body(account, adaptation, objective="OUTCOME_SALES", destination_url=None))
    [ready_check] = [x for x in r.json()["campaign"]["checks"] if x["code"] == "ad_ready"]
    assert ready_check["passed"] is True
    assert "not built for this aim yet" in ready_check["message"]
    assert "OUTCOME_SALES" not in ready_check["message"]
    assert problem(await draft(t, body(account, adaptation, destination_url="http://x.in"))) == (
        422,
        "validation_failed",
    )


async def test_checks_say_what_is_missing_and_run_again_on_changes(
    t: Team, test_db: DbHandles
) -> None:
    account, approved = await ready(t, test_db)
    # Content still waiting for its approver (its QA passed), starting yesterday: drafted,
    # with both checks failing.
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1080)
    made = await adapt(t, master, copy={"text": "Cool hills"}, asset_version_ids=[photo])
    assert made.status_code == 201, made.text
    pending = made.json()
    assert (await move(t, "marketer", pending, "in_qa")).status_code == 200
    yesterday = today() - timedelta(days=1)
    r = await draft(
        t,
        body(account, pending, first_day=yesterday.isoformat(), last_day=today().isoformat()),
    )
    assert r.status_code == 201, r.text
    c = r.json()["campaign"]
    failing = {x["code"]: x["message"] for x in c["checks"] if not x["passed"]}
    assert failing == {
        "creative_approved": "the creative is not approved",
        "starts_ahead": f"its first day, {campaigns.day_label(yesterday)}, has already passed",
    }
    assert c["checks_passed"] is False
    # Content never reviewed has no passing QA either.
    unreviewed = await adapt(
        t, await approved_master(t), copy={"text": "Cooler hills"}, asset_version_ids=[photo]
    )
    assert unreviewed.status_code == 201, unreviewed.text
    r = await draft(t, body(account, unreviewed.json()))
    assert r.status_code == 201, r.text
    assert [x["code"] for x in r.json()["campaign"]["checks"] if not x["passed"]] == [
        "creative_approved",
        "creative_qa_passed",
    ]

    # Approved since: the checks run again on request.
    assert (await move(t, "approver", pending, "approved")).status_code == 200
    rechecked = await t.made("marketer", "POST", f"/ad-campaigns/{c['id']}/checks", None)
    assert [x["code"] for x in rechecked["checks"] if not x["passed"]] == ["starts_ahead"]

    # A change names the version it read, and runs them again.
    first = today() + timedelta(days=2)
    change = {"version": 1, "first_day": first.isoformat(), "last_day": first.isoformat()}
    changed = await t.made("marketer", "PATCH", f"/ad-campaigns/{c['id']}", change)
    assert (changed["version"], changed["checks_passed"]) == (2, True)
    stale = await t.call("marketer", "PATCH", f"/ad-campaigns/{c['id']}", {"version": 1})
    assert problem(stale) == (409, "version_conflict")
    cheaper = {"version": 2, "budget_kind": "lifetime", "budget_minor": 500_000}
    changed = await t.made("marketer", "PATCH", f"/ad-campaigns/{c['id']}", cheaper)
    assert (changed["budget_kind"], changed["most_minor"]) == ("lifetime", 500_000)
    unknown = await t.call(
        "marketer", "PATCH", f"/ad-campaigns/{c['id']}", {"version": 3, "objective": "FAME"}
    )
    assert problem(unknown) == (422, "unknown_objective")
    assert approved["id"] != pending["id"]


async def test_a_cancelled_draft_withdraws_its_launch_and_stays_on_record(
    t: Team, test_db: DbHandles
) -> None:
    account, adaptation = await ready(t, test_db)
    c = (await draft(t, body(account, adaptation))).json()["campaign"]
    path = f"/ad-campaigns/{c['id']}"
    assert problem(await t.call("marketer", "POST", f"{path}/cancel", {"version": 9})) == (
        409,
        "version_conflict",
    )
    cancelled = await t.made("marketer", "POST", f"{path}/cancel", {"version": 1})
    assert (cancelled["status"], cancelled["version"]) == ("cancelled", 2)
    assert cancelled["cancelled_at"] is not None
    decisions = await many(t, f"{path}/decisions")
    assert [d["status"] for d in decisions] == ["withdrawn"]
    for method, sub, b in (
        ("POST", "/cancel", {"version": 2}),
        ("PATCH", "", {"version": 2, "name": "Again"}),
        ("POST", "/checks", None),
    ):
        assert problem(await t.call("marketer", method, f"{path}{sub}", b)) == (
            409,
            "not_a_draft",
        )
    listed = await many(t, "/ad-campaigns?status=cancelled")
    assert [x["id"] for x in listed] == [c["id"]]


async def test_data_refs_name_the_organization_s_own_numbers(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    account, adaptation = await ready(t, test_db)
    end = today() - timedelta(days=1)
    synced = await t.call(
        "owner",
        "POST",
        f"/integrations/{account['id']}/sync",
        {
            "resource": "campaign_spend",
            "window_start": (end - timedelta(days=6)).isoformat(),
            "window_end": end.isoformat(),
        },
    )
    assert synced.status_code == 201, synced.text
    ctx = OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        observation = await session.scalar(select(MetricObservation.id).limit(1))
        spend = await session.scalar(select(SpendRecord.id).limit(1))
    assert observation is not None
    assert spend is not None
    refs = [f"observation:{observation}", f"spend:{spend}", "kpi:cpc"]
    r = await draft(t, body(account, adaptation, launch=launch(data_refs=refs)))
    assert r.status_code == 201, r.text
    assert r.json()["launch"]["data_refs"] == refs
    first = r.json()["campaign"]["id"]
    r = await draft(t, body(account, adaptation, launch=launch(data_refs=[f"ad_campaign:{first}"])))
    assert r.status_code == 201, r.text

    # Another organization's numbers are not this one's evidence.
    other = await team(client, test_db)
    theirs_account, theirs_adaptation = await ready(other, test_db)
    r = await draft(
        other,
        body(theirs_account, theirs_adaptation, launch=launch(data_refs=[f"spend:{spend}"])),
    )
    assert problem(r) == (422, "unknown_data_ref")
    r = await draft(
        other,
        body(theirs_account, theirs_adaptation, launch=launch(data_refs=[f"ad_campaign:{first}"])),
    )
    assert problem(r) == (422, "unknown_data_ref")


async def test_campaigns_stay_in_their_organization_and_brand(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    account, adaptation = await ready(t, test_db)
    c = (await draft(t, body(account, adaptation))).json()["campaign"]
    other = new_sub()
    elsewhere = await new_org(client, other)
    for path in (f"{t.base}/ad-campaigns/{c['id']}", f"{t.base}/ad-campaigns"):
        r = await client.get(path, headers=auth(other))
        assert r.status_code in (403, 404), r.text
    r = await client.get(
        f"/api/v1/orgs/{elsewhere['id']}/brands/{t.brand}/ad-campaigns/{c['id']}",
        headers=auth(other),
    )
    assert r.status_code in (403, 404), r.text
    made = await client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    assert made.status_code == 201, made.text
    second = made.json()
    owner_id = await user_id_of(client, t.subs["owner"])
    sub, _ = await add_member(test_db, UUID(t.org), owner_id, "marketer", [UUID(second["id"])])
    r = await client.get(f"{t.base}/ad-campaigns/{c['id']}", headers=auth(sub))
    assert r.status_code in (403, 404), r.text
    # Another brand's account is not this brand's.
    theirs = await client.post(
        f"/api/v1/orgs/{t.org}/brands/{second['id']}/integrations",
        json={
            "platform": "simulated_meta_ads",
            "account_ref": f"ads-{uuid7()}",
            "display_name": "B",
        },
        headers=auth(t.subs["owner"]),
    )
    assert theirs.status_code == 201, theirs.text
    assert problem(await draft(t, body(theirs.json(), adaptation))) == (404, "not_found")


@pytest.mark.integration
async def test_connectors_list_what_a_draft_may_pick(t: Team) -> None:
    """The draft form's lists come from here: each platform's aims, which of them make an ad
    from the post, its budget kinds and the numbers a campaign can be judged on."""
    listed = await t.client.get(f"/api/v1/orgs/{t.org}/connectors", headers=auth(t.subs["viewer"]))
    assert listed.status_code == 200, listed.text
    by = {c["platform"]: c["ads"] for c in listed.json()}
    meta, google = by["simulated_meta_ads"], by["simulated_google_ads"]
    assert by["simulated_social"] is None
    assert "OUTCOME_TRAFFIC" in meta["objectives"]
    assert meta["ad_objectives"] == ["OUTCOME_AWARENESS", "OUTCOME_TRAFFIC"]
    assert set(meta["ad_objectives"]) <= set(meta["objectives"])
    assert google["objectives"][0] == "SEARCH"
    assert google["ad_objectives"] == []
    assert google["ad_group_objectives"] == ["SEARCH"]
    assert google["age_steps"]
    assert meta["age_steps"] is None
    assert meta["budget_kinds"] == ["daily", "lifetime"]
    assert {"cpc", "ctr", "cpm"} <= set(meta["kpis"])
    assert "cpa" not in meta["kpis"]
    assert meta["kpis"] == google["kpis"]
