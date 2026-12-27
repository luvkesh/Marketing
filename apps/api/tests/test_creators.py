"""Influencer finder (growth backlog EG.4): creators found by search or added by handle on
the twin, engagement and fit computed in code (missing counts are unavailable, never 0),
and outreach drafted for a person to send themselves, with the ASCI label named."""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creators import labels, service
from mos.creators.models import Creator
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team


def test_asci_labels_are_found_upfront_only() -> None:
    assert labels.label_in("Advertisement: our trip to Goa") == "Advertisement"
    assert labels.label_in("Ad | Monsoon offers") == "Ad"
    assert labels.label_in("In collaboration with @brand") == "Collaboration"
    assert labels.label_in("free GIFT from the hotel") == "Free gift"
    # #ad is not on ASCI's list; a label at the end is not upfront; "Adventure" is no label.
    assert labels.label_in("Great stay #ad") is None
    assert labels.label_in("Adventure time in Manali") is None
    assert labels.label_in("x" * 100 + " Sponsored") is None
    # A denial, a compound or a label further in is no disclosure.
    for text in (
        "Not an ad, I paid for this stay myself",
        "This is not sponsored, just love Jaipur",
        "Ad-free review of Amber Fort",
        "Our employee discount was nice",
        "#Sponsored stay in Udaipur",
    ):
        assert labels.label_in(text) is None, text
    assert labels.label_in("\u2728 Paid partnership with the hotel") == "Partnership"
    assert labels.label_in("[Ad] Monsoon in Kerala") == "Ad"


def test_engagement_and_fit_leave_out_what_is_unknown() -> None:
    assert service.engagement(10_000, 250, 50) == (Decimal("3.0000"), None)
    rate, reason = service.engagement(None, None, None)
    assert rate is None
    assert reason == "The platform returned no follower or post counts."
    assert service.engagement(0, 0, 0)[0] is None

    score, parts = service.fit(["travel", "food"], ["travel"], Decimal(3), None, "IN", ["IN"])
    # Half the topics (25 of 50), engagement 30 of 30, country 20 of 20.
    assert score == 75
    assert parts["topics"]["shared"] == ["travel"]
    # Unknown parts are left out of the score and its maximum.
    score, parts = service.fit(["travel"], ["travel"], None, "no counts", None, ["IN"])
    assert score == 100
    assert parts["engagement"] == {"points": None, "reason": "no counts"}
    assert parts["country"]["points"] is None
    assert service.fit([], [], None, "no counts", None, [])[0] is None

    # Topics in common are whole topics or whole words, never part of a word.
    parts = service.fit(
        ["car rental", "art", "tea"], ["skincare", "party", "steak"], None, "", None, []
    )[1]
    assert parts["topics"]["shared"] == []
    wanted = ["jaipur", "heritage travel", "rajasthan food"]
    parts = service.fit(wanted, ["Jaipur", "budget travel", "travel"], None, "", None, [])[1]
    assert parts["topics"]["shared"] == ["jaipur"]
    parts = service.fit(["travel"], ["budget travel"], None, "", None, [])[1]
    assert parts["topics"]["shared"] == ["travel"]


def test_outreach_draft_names_topics_or_leaves_them_out() -> None:
    def creator(topics: list[str], own: list[str]) -> Any:
        return Creator(display_name="Goa Trips", topics=topics, creator_topics=own)

    # The brand's topics first, then the creator's own; with neither, no topic is named.
    assert "your posts about beaches and" not in service.draft_text("Acme", creator([], []))
    assert "We like your posts and would like" in service.draft_text("Acme", creator([], []))
    assert "your posts about travel, tech and" in service.draft_text(
        "Acme", creator([], ["travel", "tech"])
    )
    assert "your posts about beaches and" in service.draft_text(
        "Acme", creator(["beaches"], ["travel"])
    )


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_creators_are_found_scored_and_written_to_by_a_person(
    t: Team, test_db: DbHandles
) -> None:
    # A live brand has no reader until it connects an account with the access.
    live = {"platform": "instagram", "handle": "@goa_trips"}
    refused = await t.call("marketer", "POST", "/creators", live)
    assert problem(refused) == (422, "no_read_connector")
    # Adding reads one creator: the message says so, not that it searches.
    assert refused.json()["title"] == service.LIVE_READ_NEEDS
    looked = await t.call("marketer", "POST", "/creators/search", {"keywords": ["travel"]})
    assert looked.json()["title"] == service.LIVE_NEEDS
    # Handles are at most 30 characters on Instagram and YouTube.
    too_long = {"platform": "instagram", "handle": "@" + "a" * 31, "realm": "demo"}
    assert problem(await t.call("marketer", "POST", "/creators", too_long)) == (
        422,
        "invalid_handle",
    )
    added = await t.made(
        "marketer",
        "POST",
        "/creators",
        {"platform": "instagram", "handle": "@Goa_Trips", "topics": ["Travel"], "realm": "demo"},
    )
    assert added["handle"] == "goa_trips"
    assert added["engagement_rate"]["status"] == "ok"
    assert added["engagement_rate"]["classification"] == "calculated"
    # Shown to two decimals, however finely it is stored.
    assert len(added["engagement_rate"]["value"].split(".")[1]) == 2
    assert added["fit_rule"] == "creator-fit@1"
    again = {"platform": "instagram", "handle": "goa_trips", "realm": "demo"}
    assert problem(await t.call("marketer", "POST", "/creators", again)) == (409, "creator_exists")
    private = {"platform": "instagram", "handle": "kid_private", "realm": "demo"}
    assert problem(await t.call("marketer", "POST", "/creators", private)) == (
        404,
        "creator_not_readable",
    )
    # A creator with no counts has no engagement rate: unavailable, with the reason.
    bare = await t.made(
        "marketer",
        "POST",
        "/creators",
        {"platform": "youtube", "handle": "vlogs_nocounts", "realm": "demo"},
    )
    assert bare["followers"] is None
    assert bare["engagement_rate"]["status"] == "unavailable"
    assert bare["engagement_rate"]["value"] is None
    assert bare["engagement_rate"]["reason"] == "The platform returned no follower or post counts."
    assert (await t.call("viewer", "POST", "/creators", again)).status_code == 403

    search = {"keywords": ["beaches", "food"], "limit": 5, "realm": "demo"}
    first = await t.call("marketer", "POST", "/creators/search", search)
    assert first.status_code == 200, first.text
    found: list[dict[str, Any]] = first.json()
    assert len(found) == 5
    assert all(c["found_by"] == "search" for c in found)
    scores = [c["fit_score"] for c in found]
    assert scores == sorted(scores, reverse=True)
    # Searching again finds the same creators: nothing new is kept twice.
    assert (await t.call("marketer", "POST", "/creators/search", search)).json() == []

    pick = found[0]["id"]
    shortlisted = await t.made(
        "marketer", "POST", f"/creators/{pick}/decision", {"status": "shortlisted"}
    )
    assert shortlisted["status"] == "shortlisted"
    drafted = await t.made("marketer", "POST", f"/creators/{pick}/outreach", None)
    assert drafted["status"] == "draft"
    assert "ASCI" in drafted["message"]
    assert drafted["label"] == "Advertisement"
    edited = await t.made(
        "marketer",
        "PATCH",
        f"/creator-outreach/{drafted['id']}",
        {"message": "Hello! Would you like to work with us?"},
    )
    assert edited["message"] == "Hello! Would you like to work with us?"
    # The person sends it from their own account and marks it sent; the creator is contacted.
    sent = await t.made(
        "marketer", "PATCH", f"/creator-outreach/{drafted['id']}", {"status": "sent"}
    )
    assert sent["status"] == "sent"
    assert sent["sent_by"] is not None
    assert (await t.made("viewer", "GET", f"/creators/{pick}", None))["status"] == "contacted"
    assert problem(
        await t.call("marketer", "PATCH", f"/creator-outreach/{drafted['id']}", {"status": "sent"})
    ) == (409, "already_decided")
    refreshed = await t.made("marketer", "POST", f"/creators/{pick}/read", None)
    assert refreshed["read_at"] is not None

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = set(
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.action.like("creator.%"))
            )
        )
    assert {
        "creator.added",
        "creator.searched",
        "creator.shortlisted",
        "creator.outreach_drafted",
        "creator.outreach_edited",
        "creator.outreach_sent",
        "creator.read",
    } <= actions


@pytest.mark.integration
async def test_one_open_message_and_a_contacted_creator_stays_contacted(t: Team) -> None:
    added = await t.made(
        "marketer",
        "POST",
        "/creators",
        {"platform": "instagram", "handle": "goa_trips", "topics": ["travel"], "realm": "demo"},
    )
    pick = added["id"]
    # Before the brand lists a market, the country part is left out.
    assert added["fit_detail"]["country"]["points"] is None
    first = await t.made("marketer", "POST", f"/creators/{pick}/outreach", None)
    second = await t.made("marketer", "POST", f"/creators/{pick}/outreach", None)
    assert second["id"] == first["id"]
    await t.made("marketer", "PATCH", f"/creator-outreach/{first['id']}", {"status": "sent"})
    path = f"/creators/{pick}/decision"
    assert (await t.made("marketer", "POST", path, {"status": "dismissed"}))[
        "status"
    ] == "dismissed"
    back = await t.made("marketer", "POST", path, {"status": "new"})
    assert back["status"] == "contacted"

    # A market added under Products counts at once, without reading the creator again.
    await t.made(
        "owner",
        "POST",
        "/markets",
        {"country": added["audience_country"], "currency": "INR", "languages": ["hi-IN"]},
    )
    listed = (await t.call("viewer", "GET", "/creators")).json()
    (row,) = [c for c in listed if c["id"] == pick]
    assert row["fit_detail"]["country"]["points"] == 20
    one = await t.made("viewer", "GET", f"/creators/{pick}", None)
    assert one["fit_detail"]["country"]["points"] == 20
    assert one["fit_score"] == row["fit_score"]


@pytest.mark.integration
async def test_creators_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    made = await t.made(
        "marketer",
        "POST",
        "/creators",
        {"platform": "instagram", "handle": "goa_trips", "realm": "demo"},
    )
    drafted = await t.made("marketer", "POST", f"/creators/{made['id']}/outreach", None)
    other = await team(client, test_db)
    for method, path, body in [
        ("GET", f"/creators/{made['id']}", None),
        ("POST", f"/creators/{made['id']}/read", None),
        ("POST", f"/creators/{made['id']}/decision", {"status": "dismissed"}),
        ("POST", f"/creators/{made['id']}/outreach", None),
        ("PATCH", f"/creator-outreach/{drafted['id']}", {"status": "sent"}),
    ]:
        assert (await other.call("owner", method, path, body)).status_code == 404, path
    assert (await other.call("viewer", "GET", "/creators")).json() == []
    assert (await other.call("viewer", "GET", "/creator-outreach")).json() == []
