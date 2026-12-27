"""QA reviews (backlog 4.4.1): deterministic checks, in code and versioned, run when a brief
is sent for review and when master content is sent to QA; a failing check names the field
and the rule, and approval needs the version's newest review to have passed."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.core.db import OrgContext, tenant_session
from mos.creative import checks
from mos.creative.claims import Unusable
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub, qa_team_reads
from tests.test_calendar import Team, problem, team
from tests.test_content_briefs import brief, claim, entry
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import approved_brief, move, write, written

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def prohibit(t: Team, terms: str) -> None:
    body = {"content": {"text": terms}}
    await t.made("owner", "PUT", "/guidelines/prohibited_terminology", body)


async def reviews(t: Team, subject_type: str, subject_id: str) -> list[dict[str, Any]]:
    query = f"subject_type={subject_type}&subject_id={subject_id}"
    r = await t.call("viewer", "GET", f"/qa-reviews?{query}")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


def failed(review: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    return {
        c["check"]: [(f["field"], f["rule"]) for f in c["findings"]]
        for c in review["checks"]
        if c["outcome"] == "failed"
    }


# --- the checks themselves -----------------------------------------------------------------


def test_each_finding_names_the_field_and_the_rule() -> None:
    kept, outside, lapsed = uuid4(), uuid4(), uuid4()
    material = checks.Material(
        subject_type="master_content",
        texts=[
            ("headline", "Gu​aranteed sun in the hills"),  # hidden character
            ("body", "Save 30% today, 2x the views, from ₹2,999. Sky-rocketed demand."),
            ("cta", "Book now"),
        ],
        claim_ids=[kept, outside, lapsed],
        claim_texts={kept: "Up to 30% off hill stays", lapsed: "Fares from Rs 2999"},
        unusable=[Unusable(lapsed, "expired")],
        allowed_claim_ids=frozenset({kept, lapsed}),
        banned_terms=["guaranteed", "sky rocketed"],
    )
    result = checks.run(material)
    assert not result.passed
    assert result.registry == [
        "brand_fit@1",
        "claims_usable@1",
        "disclosures_present@1",
        "figures_from_claims@1",
        "prohibited_terms@1",
    ]
    by_check = {c["check"]: c for c in result.checks}
    assert [(f["field"], f["rule"]) for f in by_check["prohibited_terms"]["findings"]] == [
        ("headline", 'Prohibited term "guaranteed"'),
        ("body", 'Prohibited term "sky rocketed"'),
    ]
    assert [(f["field"], f["rule"]) for f in by_check["claims_usable"]["findings"]] == [
        ("claim_ids[1]", "Claim not in the brief"),
        ("claim_ids[2]", "Claim expired"),
    ]
    # 30% is in a usable named claim; the price's claim expired, and 2x is in none.
    figures = by_check["figures_from_claims"]["findings"]
    assert [(f["field"], f["rule"]) for f in figures] == [
        ("body", "Figure not in the claims this content names"),
        ("body", "Price not in the claims this content names"),
    ]
    assert "2x" in figures[0]["excerpt"]
    assert "\u20b92,999" in figures[1]["excerpt"]

    clean = checks.run(
        checks.Material(
            subject_type="content_brief",
            texts=[("key_messages[0]", "Up to 30% off hill stays")],
            claim_ids=[kept],
            claim_texts={kept: "Up to 30% off hill stays"},
            unusable=[],
            banned_terms=["guaranteed"],
        )
    )
    assert clean.passed
    assert {c["outcome"] for c in clean.checks} == {"passed"}


# --- through the API -----------------------------------------------------------------------


async def test_a_failing_brief_review_blocks_approval_until_fixed(t: Team) -> None:
    await prohibit(t, "- guaranteed\n- skyrocketed")
    e = await entry(t)
    b = (
        await brief(t, calendar_entry_id=e["id"], key_messages=["Sun is GUARANTEED", "Book early"])
    ).json()
    assert (await move_brief(t, "marketer", b, "in_review")).status_code == 200
    [review] = await reviews(t, "content_brief", b["id"])
    assert (review["outcome"], review["stage"]) == ("failed", "brief")
    assert failed(review) == {
        "prohibited_terms": [("key_messages[0]", 'Prohibited term "guaranteed"')]
    }
    assert problem(await move_brief(t, "approver", b, "approved")) == (409, "qa_not_passed")
    # Home and Approvals list only what a person may approve now.
    listed = await t.call("approver", "GET", "/briefs?status=in_review")
    assert [(x["id"], x["checks_passed"]) for x in listed.json()] == [(b["id"], False)]

    await move_brief(t, "marketer", b, "draft")
    await t.call("marketer", "PATCH", f"/briefs/{b['id']}", {"key_messages": ["Cool hills"]})
    await move_brief(t, "marketer", b, "in_review")
    newest, older = await reviews(t, "content_brief", b["id"])
    assert (newest["outcome"], older["outcome"]) == ("passed", "failed")
    listed = await t.call("approver", "GET", "/briefs?status=in_review")
    assert [(x["id"], x["checks_passed"]) for x in listed.json()] == [(b["id"], True)]
    assert (await t.call("approver", "GET", f"/briefs/{b['id']}")).json()["checks_passed"]
    assert (await move_brief(t, "approver", b, "approved")).status_code == 200
    shown = (await t.call("approver", "GET", f"/briefs/{b['id']}")).json()
    assert (shown["status"], shown["checks_passed"]) == ("approved", False)


async def test_master_content_with_an_unclaimed_figure_fails_qa(t: Team) -> None:
    offer = await claim(t, "Up to 30% off hill stays")
    b = await approved_brief(t, claim_ids=[offer])
    first = await written(t, b, body="Save 40% on hill stays this monsoon.", claim_ids=[offer])
    await move(t, "marketer", first, "in_qa")
    [review] = await reviews(t, "master_content", first["id"])
    assert (review["outcome"], review["stage"]) == ("failed", "draft")
    assert failed(review) == {
        "figures_from_claims": [("body", "Figure not in the claims this content names")]
    }
    assert "40%" in review["checks"][2]["findings"][0]["excerpt"]
    assert problem(await move(t, "approver", first, "approved")) == (409, "qa_not_passed")
    shown = (await t.call("approver", "GET", f"/master-content/{first['id']}")).json()
    assert (shown["status"], shown["checks_passed"]) == ("in_qa", False)

    await move(t, "marketer", first, "draft")
    second = await written(
        t, b, based_on_id=first["id"], body="Save up to 30% on hill stays.", claim_ids=[offer]
    )
    await move(t, "marketer", second, "in_qa")
    [review] = await reviews(t, "master_content", second["id"])
    assert review["outcome"] == "passed"
    listed = await t.call("approver", "GET", "/master-content?status=in_qa")
    # Its checks passed, but the QA team has not read it yet (t5-03).
    assert [(x["id"], x["checks_passed"]) for x in listed.json()] == [(second["id"], False)]
    assert t.maker is not None
    await qa_team_reads(t.maker, UUID(t.org), UUID(second["id"]))
    listed = await t.call("approver", "GET", "/master-content?status=in_qa")
    assert [(x["id"], x["checks_passed"]) for x in listed.json()] == [(second["id"], True)]
    assert (await move(t, "approver", second, "approved")).status_code == 200


async def test_checks_run_again_on_request(client: AsyncClient, t: Team) -> None:
    b = await approved_brief(t)
    m = await written(t, b, headline="Skyrocketing demand for the hills")
    await move(t, "marketer", m, "in_qa")
    assert (await reviews(t, "master_content", m["id"]))[0]["outcome"] == "passed"

    await prohibit(t, "skyrocketing")  # the rules change while it waits
    body = {"subject_type": "master_content", "subject_id": m["id"]}
    assert (await t.call("viewer", "POST", "/qa-reviews", body)).status_code == 403
    r = await t.call("marketer", "POST", "/qa-reviews", body)
    assert r.status_code == 201, r.text
    assert failed(r.json()) == {
        "prohibited_terms": [("headline", 'Prohibited term "skyrocketing"')]
    }
    assert [x["outcome"] for x in await reviews(t, "master_content", m["id"])] == [
        "failed",
        "passed",
    ]
    assert problem(await move(t, "approver", m, "approved")) == (409, "qa_not_passed")

    listed = await t.call("viewer", "GET", "/qa-checks")
    assert [(c["check"], c["version"], c["subjects"]) for c in listed.json()] == [
        ("prohibited_terms", 1, ["channel_adaptation", "content_brief", "master_content"]),
        ("claims_usable", 1, ["channel_adaptation", "content_brief", "master_content"]),
        ("figures_from_claims", 1, ["channel_adaptation", "content_brief", "master_content"]),
        ("format_limits", 1, ["channel_adaptation"]),
        ("assets_usable", 1, ["channel_adaptation"]),
        ("disclosures_present", 1, ["channel_adaptation", "master_content"]),
        ("licences_valid", 1, ["channel_adaptation"]),
        ("text_contrast", 1, ["channel_adaptation"]),
        ("logo_present", 1, ["channel_adaptation"]),
        ("adaptation_mode", 1, ["channel_adaptation"]),
        ("brand_fit", 1, ["channel_adaptation", "master_content"]),
    ]

    outsider = new_sub()
    org = await new_org(client, outsider)
    brands = await client.get(f"/api/v1/orgs/{org['id']}/brands", headers=auth(outsider))
    other = f"/api/v1/orgs/{org['id']}/brands/{brands.json()[0]['id']}"
    hidden = await client.post(f"{other}/qa-reviews", json=body, headers=auth(outsider))
    assert hidden.status_code == 404
    seen = await client.get(
        f"{other}/qa-reviews?subject_type=master_content&subject_id={m['id']}",
        headers=auth(outsider),
    )
    assert seen.json() == []


async def test_the_database_keeps_reviews(t: Team, test_db: DbHandles) -> None:
    b = await approved_brief(t)
    [review] = await reviews(t, "content_brief", b["id"])
    ctx = OrgContext(UUID(t.org), "system", None)
    for statement, values in (
        ("UPDATE qa_review SET outcome = 'passed' WHERE id = :id", {"id": review["id"]}),
        ("DELETE FROM qa_review WHERE id = :id", {"id": review["id"]}),
        (
            "INSERT INTO qa_review (id, organization_id, brand_id, subject_type, stage, outcome,"
            " checks, check_versions, requested_by_type) VALUES (gen_random_uuid(), :org,"
            " :brand, 'master_content', 'draft', 'passed', '[]', '{}', 'system')",
            {"org": t.org, "brand": t.brand},  # names no subject
        ),
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as s:
                await s.execute(text(statement), values)
    assert problem(await write(t, b, headline="   ")) == (422, "headline_required")
