"""QA checks, part 2 (backlog 4.4.1): a claim's required disclosure must appear wherever the
claim is used, and every asset an adaptation shows needs a licence that holds on the day it
goes out. Both name the field and the rule, and a failing check blocks approval."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from mos.creative import checks
from mos.creative.licences import Shown
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master, stored_image
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_content_briefs import claim
from tests.test_master_content import approved_brief, written
from tests.test_master_content import move as move_master
from tests.test_qa_reviews import failed, reviews


def found(material: checks.Material, check: str) -> list[tuple[str, str]]:
    result = {c["check"]: c for c in checks.run(material).checks}[check]
    return [(f["field"], f["rule"]) for f in result["findings"]]


def test_a_disclosure_is_found_in_any_case_and_spacing_in_one_field() -> None:
    offer, plain, other = uuid4(), uuid4(), uuid4()

    def material(*texts: tuple[str, str], subject: str = "master_content") -> checks.Material:
        return checks.Material(
            subject_type=subject,
            texts=texts,
            claim_ids=[plain, offer, other],
            claim_texts={},
            unusable=[],
            disclosures={offer: "T&Cs apply.", other: "Fares exclude taxes"},
        )

    assert (
        found(
            material(("body", "Hills. t&cs\n APPLY"), ("cta", "fares exclude taxes.")),
            ("disclosures_present"),
        )
        == []
    )
    # Split across fields, or only in part, it is missing.
    assert found(
        material(("body", "T&Cs"), ("cta", "apply. Fares exclude")), ("disclosures_present")
    ) == [
        ("claim_ids[1]", 'Required disclosure missing: "T&Cs apply."'),
        ("claim_ids[2]", 'Required disclosure missing: "Fares exclude taxes"'),
    ]
    adaptation = material(("footer", "T&Cs apply"), subject="channel_adaptation")
    assert found(adaptation, "disclosures_present") == [
        ("claim_ids[2]", 'Required disclosure missing: "Fares exclude taxes"')
    ]
    brief = checks.run(material(subject="content_brief"))
    assert "disclosures_present@1" not in brief.registry


def test_a_licence_must_hold_on_the_day_it_goes_out() -> None:
    material = checks.Material(
        subject_type="channel_adaptation",
        texts=[],
        claim_ids=[],
        claim_texts={},
        unusable=[],
        licences=[
            Shown(0, "valid", None, None),
            Shown(1, "expiring", None, date(2027, 1, 20)),
            Shown(2, "missing", None, None),
            Shown(3, "expired", None, date(2026, 12, 31)),
            Shown(5, "not_started", date(2027, 2, 1), None),
        ],
    )
    assert found(material, "licences_valid") == [
        (
            "asset_version_ids[2]",
            "No right to use this picture is recorded: record it on its page in the Media library",
        ),
        (
            "asset_version_ids[3]",
            "The right to use it ends before the day it goes out (31 Dec 2026)",
        ),
        (
            "asset_version_ids[5]",
            "The right to use it starts after the day it goes out (1 Feb 2027)",
        ),
    ]


integration = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@integration
async def test_content_naming_a_claim_carries_its_disclosure(t: Team, test_db: DbHandles) -> None:
    offer = await claim(t, "Up to 20% off hill hotels", disclosure="  T&Cs\n apply. ")
    got = (await t.call("viewer", "GET", "/claims")).json()
    assert [c["disclosure"] for c in got if c["id"] == offer] == ["T&Cs apply."]
    # An approved claim, disclosure included, is no longer edited.
    locked = await t.call("marketer", "PATCH", f"/claims/{offer}", {"disclosure": None})
    assert problem(locked) == (409, "claim_locked")
    draft = await claim(t, "Free cancellation", approve=False, disclosure=" ")
    cleared = await t.call("viewer", "GET", "/claims")
    assert [c["disclosure"] for c in cleared.json() if c["id"] == draft] == [None]
    too_long = await t.call("marketer", "PATCH", f"/claims/{draft}", {"disclosure": "x" * 501})
    assert problem(too_long) == (422, "validation_failed")

    brief = await approved_brief(t, claim_ids=[offer])
    m = await written(t, brief, body="Up to 20% off hill hotels this monsoon.", claim_ids=[offer])
    assert (await move_master(t, "marketer", m, "in_qa")).status_code == 200
    review = (await reviews(t, "master_content", m["id"]))[0]
    assert failed(review) == {
        "disclosures_present": [("claim_ids[0]", 'Required disclosure missing: "T&Cs apply."')]
    }
    assert problem(await move_master(t, "approver", m, "approved")) == (409, "qa_not_passed")
    assert (await move_master(t, "approver", m, "rejected", "Add the T&Cs")).status_code == 200

    fixed = await written(
        t,
        brief,
        body="Up to 20% off hill hotels. T&Cs apply.",
        claim_ids=[offer],
        based_on_id=m["id"],
    )
    assert (await move_master(t, "marketer", fixed, "in_qa")).status_code == 200
    r = await move_master(t, "approver", fixed, "approved")
    assert r.status_code == 200, r.text

    # Every channel version carries it too.
    photo = await stored_image(t, test_db, 1080, 1080)
    bare = (
        await adapt(t, r.json(), copy={"text": "20% off hill hotels"}, asset_version_ids=[photo])
    ).json()
    assert (await move_adaptation(t, "marketer", bare, "in_qa")).status_code == 200
    review = (await reviews(t, "channel_adaptation", bare["id"]))[0]
    assert failed(review) == {
        "disclosures_present": [("claim_ids[0]", 'Required disclosure missing: "T&Cs apply."')]
    }
    assert (
        await move_adaptation(t, "approver", bare, "rejected", "Add the T&Cs")
    ).status_code == 200
    good = await adapt(
        t,
        r.json(),
        copy={"text": "20% off hill hotels. T&Cs apply"},
        asset_version_ids=[photo],
        based_on_id=bare["id"],
    )
    assert good.status_code == 201, good.text
    assert (await move_adaptation(t, "marketer", good.json(), "in_qa")).status_code == 200
    assert (await reviews(t, "channel_adaptation", good.json()["id"]))[0]["outcome"] == "passed"


@integration
async def test_an_asset_shown_needs_a_licence_on_the_day_it_goes_out(
    t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1080, licensed=False)
    asset_id = (await t.call("viewer", "GET", f"/asset-versions/{photo}")).json()["asset_id"]

    async def qa(**licence: Any) -> dict[str, list[tuple[str, str]]]:
        """Records the licence, if given, then sends a new version to QA and rejects it."""
        if licence:
            r = await t.call("owner", "POST", f"/assets/{asset_id}/licences", licence)
            assert r.status_code == 201, r.text
        made = await adapt(t, master, copy={"text": "Cool hills"}, asset_version_ids=[photo])
        assert made.status_code == 201, made.text
        a = made.json()
        assert (await move_adaptation(t, "marketer", a, "in_qa")).status_code == 200
        review = (await reviews(t, "channel_adaptation", a["id"]))[0]
        assert (await move_adaptation(t, "approver", a, "rejected", "Next")).status_code == 200
        return failed(review)

    missing = "No right to use this picture is recorded: record it on its page in the Media library"
    assert await qa() == {"licences_valid": [("asset_version_ids[0]", missing)]}
    # The entry goes out on 2027-01-05: a licence ending before then, or starting after, fails.
    ends = await qa(basis="owned", expires_on="2026-12-31")
    assert ends == {
        "licences_valid": [
            (
                "asset_version_ids[0]",
                "The right to use it ends before the day it goes out (31 Dec 2026)",
            )
        ]
    }
    starts = await qa(basis="owned", starts_on="2027-02-01")
    assert starts == {
        "licences_valid": [
            (
                "asset_version_ids[0]",
                "The right to use it starts after the day it goes out (1 Feb 2027)",
            )
        ]
    }
    assert await qa(basis="owned", expires_on="2027-01-20") == {}
