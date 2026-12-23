"""Voice of customer (growth backlog G.8.1): what customers wrote is counted by the brand's
themes in code (``voc@1``); a period with no messages is unavailable, not zero; demo never
mixes with live; each count links to its messages; another organization sees nothing."""

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.voc import themes as voc
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_reviews import synced


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_terms_match_whole_words_and_counts_compare_periods() -> None:
    slow = voc.Theme("a", "Slow", ("slow", "booking failed"))
    now = datetime.now(UTC)

    def m(text: str, flags: tuple[str, ...] = ()) -> voc.Message:
        return voc.Message("review", uuid4(), "google_play", text, now, flags)

    assert voc.matches(slow, m("The app was SLOW."))
    assert voc.matches(slow, m("Booking   failed twice"))
    assert not voc.matches(slow, m("It was slower than before"))
    assert voc.matches(voc.Theme("flag:complaint", "C", ()), m("x", ("complaint",)))
    result = voc.count([slow], [m("slow"), m("fine")], [m("slow"), m("slow")])
    (theme, complaint, urgent) = result.counts
    assert (theme.count, theme.previous, result.total) == (1, 2, 2)
    assert voc.share(1, 2) == 50
    assert voc.change(1, 2) == -50
    assert voc.share(0, 0) is None
    assert voc.change(3, 0) is None
    assert (complaint.count, urgent.count) == (0, 0)


@pytest.mark.integration
async def test_customers_messages_are_counted_by_theme(t: Team) -> None:
    body = {"name": "Slow or failed booking", "terms": ["Slow", "booking  failed", "slow"]}
    assert problem(await t.call("viewer", "POST", "/voc-themes", body)) == (403, "forbidden")
    theme = await t.made("marketer", "POST", "/voc-themes", body)
    assert theme["terms"] == ["slow", "booking failed"]
    again = await t.call(
        "marketer", "POST", "/voc-themes", {**body, "name": "slow OR failed booking"}
    )
    assert problem(again) == (409, "theme_exists")
    # A built-in theme (review flags) keeps its name to itself.
    built_in = {"name": "complaints (REVIEW flags)", "terms": ["bad"]}
    assert problem(await t.call("marketer", "POST", "/voc-themes", built_in)) == (
        409,
        "theme_exists",
    )

    # Nothing written yet: unavailable, never a zero.
    empty = (await t.call("viewer", "GET", "/voice-of-customer?realm=demo")).json()
    assert empty["messages"]["status"] == "unavailable"
    assert empty["messages"]["reason"] == voc.NO_MESSAGES
    assert all(x["count"]["status"] == "unavailable" for x in empty["themes"])

    await synced(t, "simulated_google_play", "com.example.app")
    # The period ends now: a twin review stamped later today is not in it yet.
    now = datetime.now(UTC)
    reviews = [
        r
        for r in (await t.call("viewer", "GET", "/reviews")).json()
        if now - timedelta(days=8) <= datetime.fromisoformat(r["reviewed_at"]) < now
    ]
    word = re.compile(r"(?<!\w)(slow|booking\s+failed)(?!\w)")
    expected = sorted(r["id"] for r in reviews if word.search(r["text"].lower()))
    complaints = sorted(r["id"] for r in reviews if "complaint" in r["flags"])

    out = (await t.call("viewer", "GET", "/voice-of-customer?realm=demo&days=8")).json()
    assert out["method"] == "voc@1"
    assert out["messages"]["value"] == str(len(reviews))
    assert out["by_source"] == {"review": len(reviews)}
    by_key = {x["key"]: x for x in out["themes"]}
    mine = by_key[theme["id"]]
    assert mine["count"]["value"] == str(len(expected))
    assert mine["count"]["classification"] == "measured"
    assert mine["share"]["value"] == str(voc.share(len(expected), len(reviews)))
    # The 8 days before had nothing: no change can be said.
    assert mine["previous"]["status"] == "unavailable"
    assert mine["change"]["status"] == "unavailable"
    assert mine["change"]["reason"] == voc.NONE_BEFORE
    assert by_key["flag:complaint"]["count"]["value"] == str(len(complaints))

    # Each count links to its messages.
    listed = await t.call(
        "viewer", "GET", f"/voice-of-customer/messages?theme={theme['id']}&realm=demo&days=8"
    )
    assert sorted(m["id"] for m in listed.json()) == expected
    flagged = await t.call(
        "viewer", "GET", "/voice-of-customer/messages?theme=flag:complaint&realm=demo&days=8"
    )
    assert sorted(m["id"] for m in flagged.json()) == complaints

    # Demo never mixes into live.
    live = (await t.call("viewer", "GET", "/voice-of-customer?days=8")).json()
    assert live["messages"]["status"] == "unavailable"

    # Edited and archived by a person; archived themes are no longer counted.
    changed = await t.call(
        "marketer", "PUT", f"/voc-themes/{theme['id']}", {"name": "Speed", "terms": ["slow"]}
    )
    assert changed.json()["name"] == "Speed", changed.text
    gone = await t.call("marketer", "DELETE", f"/voc-themes/{theme['id']}")
    assert gone.status_code == 204
    after = (await t.call("viewer", "GET", "/voice-of-customer?realm=demo&days=8")).json()
    assert theme["id"] not in {x["key"] for x in after["themes"]}
    assert problem(await t.call("viewer", "GET", f"/voc-themes/{theme['id']}"))[0] == 404


@pytest.mark.integration
async def test_another_organization_sees_no_theme(client: AsyncClient, test_db: DbHandles) -> None:
    a, b = await team(client, test_db), await team(client, test_db)
    theme: dict[str, Any] = await a.made(
        "marketer", "POST", "/voc-themes", {"name": "Price", "terms": ["price"]}
    )
    assert problem(await b.call("owner", "GET", f"/voc-themes/{theme['id']}"))[0] == 404
    r = await b.call("owner", "PUT", f"/voc-themes/{theme['id']}", {"name": "x", "terms": ["y"]})
    assert problem(r)[0] == 404
    assert (await b.call("owner", "GET", "/voc-themes")).json() == []
    listed = await b.call("owner", "GET", f"/voice-of-customer/messages?theme={theme['id']}")
    assert problem(listed)[0] == 404
