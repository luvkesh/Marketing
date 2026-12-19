"""Learning records (backlog 8.5.1): a finding proposed in code from an accepted experiment
analysis or a decision's observed outcome; ``causal`` only from an accepted analysis
labelled experimental; accepted by a person who is not its creator; promoted into the
brand's confirmed facts with provenance; promoted learnings reach agents through
``mos.agent_context``. An unaccepted or observational finding is never promoted as causal."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from mos.agent_context.builder import build
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.knowledge import facts
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_campaigns import launch
from tests.test_ad_launch import attempt as ad_attempt
from tests.test_ad_launch import budget, drafted, launched, system
from tests.test_ad_outcomes import judged, sync_until
from tests.test_agent_context import scoped
from tests.test_calendar import Team, team
from tests.test_experiment_results import body, post_numbers
from tests.test_publications import approved_adaptation

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def realm(test_db: DbHandles, t: Team, value: str) -> None:
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = :r WHERE id = :o"), {"r": value, "o": t.org}
        )


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    made = await team(client, test_db)
    # Simulated platforms give demo numbers: only a demo organization's experiments count.
    await realm(test_db, made, "demo")
    return made


async def accepted_analysis(
    t: Team, test_db: DbHandles, store: S3ObjectStore, *, posts_before_start: bool
) -> dict[str, Any]:
    """A concluded content test with a small planned sample, its analysis accepted by an
    approver (the owner designed it). Posts published before the start make the analysis
    observational."""
    a = await approved_adaptation(t, test_db)
    b = await approved_adaptation(t, test_db, copy={"text": "Cooler hills?"})
    arms = [
        {"name": "Statement", "is_control": True, "adaptation_id": a["id"]},
        {"name": "Question", "adaptation_id": b["id"]},
    ]
    design = {**body(arms), "minimum_detectable_effect": "50"}
    made = await t.made("owner", "POST", "/experiments", design)
    if posts_before_start:
        await post_numbers(t, test_db, store, a)
        await post_numbers(t, test_db, store, b)
    started = await t.made("owner", "POST", f"/experiments/{made['id']}/start", None)
    assert started["decision"] == "allow", started
    if not posts_before_start:
        await post_numbers(t, test_db, store, a)
        await post_numbers(t, test_db, store, b)
    base = f"/experiments/{made['id']}/analyses"
    found = await t.made("marketer", "POST", base, None)
    assert found["sample_reached"], found
    assert found["conclusion"] in ("winner", "no_difference"), found
    expected = "observational" if posts_before_start else "experimental"
    assert found["classification"] == expected, found["classification_reason"]
    review = f"{base}/{found['id']}/review"
    return await t.made("approver", "POST", review, {"decision": "accept"})


def propose(source: str, source_id: str) -> dict[str, Any]:
    return {"source": source, "source_id": source_id}


async def test_an_accepted_experiment_becomes_a_causal_confirmed_fact_agents_read(
    client: AsyncClient, t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    analysis = await accepted_analysis(t, test_db, s3_store, posts_before_start=False)
    made = await t.made(
        "owner", "POST", "/learnings", propose("experiment_analysis", analysis["id"])
    )
    assert (made["source_kind"], made["classification"], made["status"]) == (
        "experiment",
        "causal",
        "proposed",
    )
    assert made["statement"].startswith('Test "Caption A/B": ')
    assert "Question against Statement" in made["statement"]
    arm = next(x for x in made["figures"]["arms"] if not x["is_control"])
    result = next(r for r in analysis["results"] if not r["is_control"])
    assert (arm["effect"], arm["p_adjusted"]) == (result["effect"], result["p_adjusted"])
    assert f"experiment_analysis:{analysis['id']}" in made["evidence_refs"]
    assert made["scope"]["channel"] == "instagram"
    again = await t.call(
        "owner", "POST", "/learnings", propose("experiment_analysis", analysis["id"])
    )
    assert (again.status_code, again.json()["code"]) == (409, "already_proposed")

    path = f"/learnings/{made['id']}"
    # Unaccepted: never promoted.
    early = await t.call("owner", "POST", f"{path}/promote")
    assert (early.status_code, early.json()["code"]) == (409, "not_accepted")
    # Its creator cannot accept it; a marketer may not review at all.
    own = await t.call("owner", "POST", f"{path}/accept", {})
    assert (own.status_code, own.json()["code"]) == (403, "creator_cannot_review")
    assert (await t.call("marketer", "POST", f"{path}/accept", {})).status_code == 403
    assert (await t.call("approver", "POST", f"{path}/reject", {})).status_code == 422
    accepted = await t.made("approver", "POST", f"{path}/accept", {"note": "Clear"})
    assert (accepted["status"], accepted["review_note"]) == ("accepted", "Clear")
    twice = await t.call("approver", "POST", f"{path}/accept", {})
    assert (twice.status_code, twice.json()["code"]) == (409, "not_proposed")
    assert (await t.call("marketer", "POST", f"{path}/promote")).status_code == 403

    promoted = await t.made("owner", "POST", f"{path}/promote", None)
    assert (promoted["status"], promoted["fact_key"]) == (
        "promoted",
        f"learning.{UUID(made['id']).hex}",
    )
    assert (await t.call("owner", "POST", f"{path}/promote")).json()["code"] == "already_promoted"
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        fact = await facts.current_fact(session, UUID(t.brand), promoted["fact_key"])
        assert fact is not None
        assert (fact.status, fact.source_ref) == ("confirmed", f"learning_record:{made['id']}")
        assert fact.value["classification"] == "causal"
        assert fact.value["statement"] == made["statement"]
        items = await build(session, ctx, scoped("experiment_results"), UUID(t.brand))
    [item] = items
    assert (item.scope, item.trust, item.ref) == (
        "experiment_results",
        "confirmed",
        f"learning:{made['id']}",
    )
    assert made["statement"] in item.text.replace('\\"', '"')

    listed = (await t.call("viewer", "GET", "/learnings?status=promoted")).json()
    assert [x["id"] for x in listed] == [made["id"]]
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action FROM audit_event WHERE organization_id = :o "
                "AND action LIKE 'learning.%' ORDER BY seq"
            ),
            {"o": t.org},
        )
        assert list(rows.scalars()) == [
            "learning.proposed",
            "learning.accepted",
            "learning.promoted",
        ]

    # Another organization sees and changes none of it.
    other = await team(client, test_db)
    assert (await other.call("owner", "GET", path)).status_code == 404
    assert (await other.call("owner", "GET", "/learnings")).json() == []
    for verb in ("accept", "reject", "promote"):
        r = await other.call("owner", "POST", f"{path}/{verb}", {"note": "x"})
        assert r.status_code == 404, verb
    foreign = await other.call(
        "owner", "POST", "/learnings", propose("experiment_analysis", analysis["id"])
    )
    assert foreign.status_code == 404
    other_ctx = system(other)
    async with tenant_session(other_ctx, test_db.app_maker) as session:
        assert (
            await build(session, other_ctx, scoped("experiment_results"), UUID(other.brand)) == []
        )
    mine = f"/api/v1/orgs/{other.org}/brands/{t.brand}/learnings/{made['id']}"
    r = await client.get(mine, headers=auth(other.subs["owner"]))
    assert r.status_code in (403, 404)


async def test_an_observational_finding_is_never_promoted_as_causal(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    analysis = await accepted_analysis(t, test_db, s3_store, posts_before_start=True)
    made = await t.made(
        "marketer", "POST", "/learnings", propose("experiment_analysis", analysis["id"])
    )
    assert made["classification"] == "observational"
    assert "not proven" in made["statement"]
    assert made["classification_reason"].startswith("the analysis is observational")
    path = f"/learnings/{made['id']}"
    rejected = await t.made("approver", "POST", f"{path}/reject", {"note": "Posted too early"})
    assert rejected["status"] == "rejected"
    refused = await t.call("owner", "POST", f"{path}/promote")
    assert (refused.status_code, refused.json()["code"]) == (409, "not_accepted")

    # Labelled causal behind the service's back, promotion still refuses it.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE learning_record SET status = 'accepted', classification = 'causal' "
                "WHERE id = :i"
            ),
            {"i": made["id"]},
        )
    refused = await t.call("owner", "POST", f"{path}/promote")
    assert (refused.status_code, refused.json()["code"]) == (409, "not_causal")


async def test_the_database_refuses_causal_decisions_and_self_review(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    analysis = await accepted_analysis(t, test_db, s3_store, posts_before_start=False)
    made = await t.made(
        "marketer", "POST", "/learnings", propose("experiment_analysis", analysis["id"])
    )
    async with test_db.owner_engine.connect() as conn:
        creator = await conn.scalar(
            text("SELECT created_by FROM learning_record WHERE id = :i"), {"i": made["id"]}
        )
        for change in (
            "source_kind = 'decision_outcome'",
            f"status = 'accepted', reviewed_by = '{creator}', reviewed_at = now()",
        ):
            with pytest.raises(IntegrityError):
                await conn.execute(
                    text(f"UPDATE learning_record SET {change} WHERE id = :i"),  # noqa: S608
                    {"i": made["id"]},
                )
            await conn.rollback()


async def test_an_ad_decisions_outcome_is_observational_and_stays_in_its_realm(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = await team(client, test_db)  # a live organization
    await budget(t, test_db)
    expected = {"kpi_key": "cpc", "direction": "at_most", "target": "100000", "within_days": 7}
    account, c = await drafted(t, test_db, launch=launch(expected_outcome=expected))
    [d] = (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")).json()
    waiting = await t.call("marketer", "POST", "/learnings", propose("ad_decision", d["id"]))
    assert (waiting.status_code, waiting.json()["code"]) == (409, "not_observed")

    assert (await launched(t, c)).status_code == 200
    assert await ad_attempt(t, test_db, s3_store, c) == "active"
    first = date.fromisoformat(c["first_day"])
    settled = first + timedelta(days=11)
    await sync_until(t, test_db, s3_store, account, first, settled, monkeypatch)
    assert (await judged(t, test_db, account, settled)).evaluated == 1

    made = await t.made("marketer", "POST", "/learnings", propose("ad_decision", d["id"]))
    assert (made["source_kind"], made["classification"]) == ("decision_outcome", "observational")
    assert made["statement"].startswith('Ad decision "launch" on campaign ')
    assert "(expected: at most 100000); met." in made["statement"]
    assert made["data_realm"] == "demo"
    assert made["scope"]["audience"] is not None
    assert any(r.startswith("observation:") for r in made["evidence_refs"])
    path = f"/learnings/{made['id']}"
    await t.made("approver", "POST", f"{path}/accept", {})
    # Twin numbers are demo: they never join a live organization's knowledge.
    mixed = await t.call("owner", "POST", f"{path}/promote")
    assert (mixed.status_code, mixed.json()["code"]) == (409, "realm_mismatch")
    await realm(test_db, t, "demo")
    promoted = await t.made("approver", "POST", f"{path}/promote", None)
    async with tenant_session(system(t), test_db.app_maker) as session:
        fact = await facts.current_fact(session, UUID(t.brand), promoted["fact_key"])
        assert fact is not None
        assert fact.value["classification"] == "observational"
        assert "not proven" in fact.value["meaning"]


async def test_a_learning_needs_a_known_source_of_the_brand(t: Team) -> None:
    missing = await t.call(
        "marketer", "POST", "/learnings", propose("optimization_decision", str(UUID(int=7)))
    )
    assert missing.status_code == 404
    unknown = await t.call("marketer", "POST", "/learnings", propose("guess", str(UUID(int=7))))
    assert unknown.status_code == 422
    assert (
        await t.call("viewer", "POST", "/learnings", propose("ad_decision", str(UUID(int=7))))
    ).status_code == 403
