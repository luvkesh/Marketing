"""Brand safety rules and look-alike accounts (backlog H.7.1, H.7.3)."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from mos.brand_safety.lookalike import distance, match
from mos.community.models import CommunityThread
from mos.core.db import tenant_session
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_community_mentions import system, thread, watched

OWN = ["skyways_in", "x:SkywaysHelp"]
NAMES = ["Skyways"]


@pytest.mark.parametrize(
    ("handle", "platform", "reason"),
    [
        ("skyways_in", "instagram", None),
        ("@Skyways_IN", "reddit", None),
        ("SkywaysHelp", "x", None),
        ("traveller_1", "reddit", None),
        ("sky", "reddit", None),
        ("Skyways", "reddit", "same_name"),
        ("SkywaysHelp", "instagram", "same_name"),
        ("skyvvays", "instagram", "swapped_characters"),
        ("sky\u0445ays", "x", "near_spelling"),
        ("5kyway5", "x", "swapped_characters"),
        ("sk\u0443ways", "x", "swapped_characters"),
        ("skyways_official_support", "instagram", "extra_words"),
        ("Skyways Customer Care", "facebook", "extra_words"),
        ("realskyways", "x", "extra_words"),
        ("skywaysholidays", "x", None),
        ("skywayz", "instagram", "near_spelling"),
        ("skwyays", "instagram", "near_spelling"),
    ],
)
def test_lookalikes_never_include_the_brands_own_handles(
    handle: str, platform: str, reason: str | None
) -> None:
    found = match(handle, platform, OWN, NAMES)
    assert (found.reason if found else None) == reason, found


def test_a_swap_of_neighbours_is_one_edit() -> None:
    assert distance("skyways", "skwyays") == 1
    assert distance("skyways", "skyway") == 1
    assert distance("skyways", "skyways") == 0


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def by(t: Team, test_db: DbHandles, source: str, handle: str) -> UUID:
    made = await thread(t, test_db, source, "Refund help", "DM me for your refund")
    async with tenant_session(system(t), test_db.app_maker) as session:
        await session.execute(
            update(CommunityThread).where(CommunityThread.id == made).values(author_handle=handle)
        )
    return made


RULES: dict[str, Any] = {
    "names": NAMES,
    "own_handles": OWN,
    "avoid_topics": ["gambling", "adult"],
    "avoid_domains": ["www.Example-Bad.com", "com.example.app"],
}


@pytest.mark.integration
async def test_rules_are_versioned_and_a_scan_alerts_once_per_account(
    t: Team, test_db: DbHandles
) -> None:
    assert (await t.call("viewer", "GET", "/brand-safety/rules")).json() is None
    assert problem(await t.call("marketer", "POST", "/brand-safety/scans")) == (409, "no_rules")
    assert problem(await t.call("viewer", "POST", "/brand-safety/rules", RULES)) == (
        403,
        "forbidden",
    )
    bad = {**RULES, "avoid_domains": ["not a domain"]}
    assert (await t.call("marketer", "POST", "/brand-safety/rules", bad)).status_code == 422
    first = await t.made("marketer", "POST", "/brand-safety/rules", RULES)
    assert first["version"] == 1
    assert first["avoid_domains"] == ["example-bad.com", "com.example.app"]
    second = await t.made("marketer", "POST", "/brand-safety/rules", {**RULES, "avoid_topics": []})
    assert second["version"] == 2
    assert (await t.call("viewer", "GET", "/brand-safety/rules")).json()["version"] == 2

    source = str((await watched(t, "refund"))["id"])
    fake = await by(t, test_db, source, "Skyways_Support")
    await by(t, test_db, source, "skyways_support")
    await by(t, test_db, source, "skyways_in")
    await by(t, test_db, source, "traveller_1")

    scanned = (await t.call("marketer", "POST", "/brand-safety/scans")).json()
    assert scanned["new_alerts"] == 1
    assert scanned["rules_version"] == 2
    alerts = (await t.call("viewer", "GET", "/safety-alerts")).json()
    assert len(alerts) == 1
    alert = alerts[0]
    assert (alert["platform"], alert["reason"], alert["looks_like"]) == (
        "reddit",
        "extra_words",
        "Skyways",
    )
    assert alert["status"] == "new"
    assert alert["report_page"] is None
    assert str(fake) in {s["id"] for s in alert["sources"]}
    assert len(alert["sources"]) == 2

    again = (await t.call("marketer", "POST", "/brand-safety/scans")).json()
    assert (again["new_alerts"], again["seen_again"]) == (0, 1)
    assert len((await t.call("viewer", "GET", "/safety-alerts")).json()) == 1

    decide = f"/safety-alerts/{alert['id']}/decision"
    assert problem(await t.call("viewer", "POST", decide, {"status": "reported"})) == (
        403,
        "forbidden",
    )
    reported = await t.call("marketer", "POST", decide, {"status": "reported", "note": "sent"})
    assert reported.status_code == 200, reported.text
    assert reported.json()["status"] == "reported"
    assert problem(await t.call("marketer", "POST", decide, {"status": "dismissed"})) == (
        409,
        "already_decided",
    )
    await t.call("marketer", "POST", "/brand-safety/scans")
    kept = (await t.call("viewer", "GET", f"/safety-alerts/{alert['id']}")).json()
    assert kept["status"] == "reported"
    assert (await t.call("viewer", "GET", "/safety-alerts?status=new")).json() == []
