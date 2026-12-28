"""Lucky Draw (``mos.giveaways``): free entry by comment, the platforms' rules in the rules
text, and a draw anyone can work out again from what the public record shows."""

from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.community import service as community
from mos.connectors.sdk import CommentDraft
from mos.connectors.simulated.publishing import POST_METRICS
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.giveaways import draw
from mos.integrations.models import IntegrationAccount
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community import published

T0 = datetime(2027, 1, 10, 10, 0, tzinfo=UTC)
RULES = draw.Rules(T0, T0 + timedelta(days=3), "#goa", 1, ["staffer"], "brand-account")


def c(n: int, who: str, words: str, hours: float = 1, parent: str | None = None) -> draw.Comment:
    return draw.Comment(f"c-{n}", who, who.title(), words, T0 + timedelta(hours=hours), parent)


def test_entries_follow_the_rules_one_per_person_in_order() -> None:
    comments = [
        c(1, "asha", "#Goa with @ravi", 2),
        c(2, "asha", "#goa again @neha", 3),  # her second comment adds no chance
        c(3, "ravi", "#goa", 1),  # no mention
        c(4, "neha", "lovely @asha", 1),  # no keyword
        c(5, "staffer", "#goa @x", 1),  # left out by name
        c(6, "brand-account", "#goa @x", 1),  # the brand's own account
        c(7, "vik", "#goa @x", -1),  # before entries opened
        c(8, "meera", "#goa @x", 72),  # at the close: too late
        c(9, "dev", "#goa @x", 4, parent="c-1"),  # a reply is not an entry
        c(10, "zoya", "#GOA @sam", 0.5),
        c(11, "ravi", "#goa @asha", 5),  # his later comment qualifies
    ]
    picked = draw.entries(comments, RULES)
    assert [e.platform_comment_id for e in picked] == ["c-10", "c-1", "c-11"]


def test_the_draw_is_the_same_every_time_and_fair() -> None:
    seed = "ab" * 32
    digest = draw.entries_hash([draw.entry_hash(f"c-{i}") for i in range(5)])
    first = [draw.pick(seed, digest, r, [1, 2, 3, 4, 5]) for r in range(1, 4)]
    assert first == [draw.pick(seed, digest, r, [5, 4, 3, 2, 1]) for r in range(1, 4)]
    # Another secret or another list gives another draw, and each entry is about as likely.
    counts = Counter(draw.pick(f"{i:064x}", digest, 1, [1, 2, 3, 4, 5]) for i in range(5000))
    assert set(counts) == {1, 2, 3, 4, 5}
    assert all(850 < n < 1150 for n in counts.values())
    assert draw.seed_hash(seed) == draw.seed_hash(seed) != draw.seed_hash("cd" * 32)
    with pytest.raises(ValueError, match="nothing left"):
        draw.pick(seed, digest, 1, [])


def test_names_on_the_record_are_shortened() -> None:
    assert draw.masked("@ashaR_travels") == "as******s"
    assert draw.masked("Ravi") == "Ra*i"
    assert draw.masked("Jo") == "J**"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for cl in make_client(test_db, store=s3_store):
        yield cl


def body(pub: dict[str, Any], **fields: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "title": "Goa getaway giveaway",
        "prize": "Two nights in Goa for two",
        "prize_value_minor": 2_500_000,
        "publication_id": pub["id"],
        "opens_at": (now - timedelta(hours=1)).isoformat(),
        "closes_at": (now + timedelta(days=2)).isoformat(),
        "keyword": "#goa",
        "winners": 2,
        "excluded": ["@staffer"],
        **fields,
    }


def record_path(row: dict[str, Any]) -> str:
    base, token = row["record_url"].rsplit("/", 1)
    assert base.endswith("/pay/draw")
    return f"/api/v1/pay/draw/{token}"


async def comment(t: Team, test_db: DbHandles, pub: dict[str, Any], post: str) -> None:
    """Comments on the post, read in by a sync of the account (as the platform said them)."""
    now = datetime.now(UTC)
    said = now - timedelta(minutes=30)
    people = ["asha", "ravi", "neha", "vik", "zoya", "dev"]
    drafts = [
        CommentDraft(f"g-{i}", post, who, who.title(), f"#goa please {i}", said)
        for i, who in enumerate(people)
    ]
    drafts.append(CommentDraft("g-x", post, "staffer", "Staffer", "#goa me too", said))
    drafts.append(CommentDraft("g-y", post, "meera", "Meera", "count me in", said))
    today = str(now.date())
    window = {"resource": POST_METRICS, "window_start": today, "window_end": today}
    synced = await t.made(
        "owner", "POST", f"/integrations/{pub['integration_account_id']}/sync", window
    )
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        account = await session.get(IntegrationAccount, UUID(pub["integration_account_id"]))
        assert account is not None
        await community.ingest(session, ctx, account, UUID(synced["sync_run_id"]), drafts)


@pytest.mark.integration
async def test_a_giveaway_opens_draws_fairly_and_keeps_every_redraw_on_record(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await team(client, test_db)
    pub, post = await published(t, test_db, s3_store, days=0)
    assert (await t.call("viewer", "POST", "/giveaways", body(pub))).status_code == 403
    posts = (await t.call("viewer", "GET", "/giveaway-posts")).json()
    assert pub["id"] in [p["id"] for p in posts]
    # The post's own words, not the fields they are kept in.
    assert all(p["caption"] and "{" not in p["caption"] for p in posts), posts
    # The post's picture comes along, for the page to show; the giveaway carries it too.
    picture = next(p["picture_version_id"] for p in posts if p["id"] == pub["id"])
    assert picture is not None

    g = await t.made("marketer", "POST", "/giveaways", body(pub))
    assert (g["status"], g["entries"], g["picks"]) == ("open", 0, [])
    assert g["picture_version_id"] == picture
    rules = g["rules_text"]
    for words in (
        "No purchase or payment is needed",
        "One entry per person",
        "release Instagram",
        "not sponsored, endorsed or administered by, or associated with, Instagram",
        "Income-tax Act, 2025",
        "(India time)",
        g["seed_hash"],
        g["record_url"],
    ):
        assert words in rules, words
    # Before the draw the record shows the rules and the fingerprint, never the secret.
    before = (await client.get(record_path(g))).json()
    assert (before["seed"], before["seed_hash"], before["entries"]) == (None, g["seed_hash"], [])

    early = await t.call("marketer", "POST", f"/giveaways/{g['id']}/draw")
    assert (early.status_code, early.json()["code"]) == (409, "entries_still_open")

    await comment(t, test_db, pub, post)
    # Entries close; the comments were read after that (the sync above).
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE giveaway SET closes_at = now() - interval '1 minute' WHERE id = :i"),
            {"i": g["id"]},
        )
    drawn = await t.made("marketer", "POST", f"/giveaways/{g['id']}/draw", None)
    assert (drawn["status"], drawn["entries"], len(drawn["picks"])) == ("drawn", 6, 2)
    again = await t.call("marketer", "POST", f"/giveaways/{g['id']}/draw")
    assert (again.status_code, again.json()["code"]) == (409, "giveaway_not_open")

    # Anyone can work the winners out again from the record alone.
    record = (await client.get(record_path(drawn))).json()
    assert draw.seed_hash(record["seed"]) == record["seed_hash"]
    hashes = [e["entry_hash"] for e in record["entries"]]
    assert draw.entries_hash(hashes) == record["entries_hash"]
    left = [e["position"] for e in record["entries"]]
    expected = []
    for r in (1, 2):
        p = draw.pick(record["seed"], record["entries_hash"], r, left)
        expected.append(p)
        left.remove(p)
    assert [p["position"] for p in record["picks"]] == expected
    assert all("*" in e["name"] for e in record["entries"])

    # The first winner does not answer: set aside, and round 3 comes from the same secret.
    first = drawn["picks"][0]
    no_reason = await t.call(
        "marketer", "POST", f"/giveaways/{g['id']}/picks/{first['id']}", {"confirm": False}
    )
    assert no_reason.status_code == 422
    after = await t.made(
        "marketer",
        "POST",
        f"/giveaways/{g['id']}/picks/{first['id']}",
        {"confirm": False, "reason": "No answer in 7 days"},
    )
    assert [p["status"] for p in after["picks"]] == ["set_aside", "picked", "picked"]
    assert after["picks"][2]["position"] == draw.pick(
        record["seed"], record["entries_hash"], 3, left
    )
    second = after["picks"][1]
    await t.made(
        "marketer", "POST", f"/giveaways/{g['id']}/picks/{second['id']}", {"confirm": True}
    )
    final = (await client.get(record_path(drawn))).json()
    assert [(p["status"], p["set_aside_reason"]) for p in final["picks"]] == [
        ("set_aside", "No answer in 7 days"),
        ("confirmed", None),
        ("picked", None),
    ]
    # A set-aside winner's name is shortened on the record; a winner's is in full.
    assert "*" in final["picks"][0]["name"]
    assert "*" not in final["picks"][1]["name"]


@pytest.mark.integration
async def test_a_giveaway_needs_a_published_post_and_fair_dates(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await team(client, test_db)
    pub, _ = await published(t, test_db, s3_store, days=0)
    now = datetime.now(UTC)
    past = body(pub, closes_at=(now - timedelta(minutes=5)).isoformat())
    assert (await t.call("marketer", "POST", "/giveaways", past)).status_code == 422
    long = body(pub, closes_at=(now + timedelta(days=120)).isoformat())
    assert (await t.call("marketer", "POST", "/giveaways", long)).status_code == 422
    other = await team(client, test_db)
    theirs = await other.call("marketer", "POST", "/giveaways", body(pub))
    assert (theirs.status_code, theirs.json()["code"]) == (422, "unknown_post")
    g = await t.made("marketer", "POST", "/giveaways", body(pub, prize_value_minor=500_000))
    assert "Income-tax" not in g["rules_text"]
    off = await t.made(
        "marketer", "POST", f"/giveaways/{g['id']}/cancel", {"reason": "Typo in prize"}
    )
    assert off["status"] == "cancelled"
    shown = (await client.get(record_path(off))).json()
    assert (shown["status"], shown["cancel_reason"], shown["seed"]) == (
        "cancelled",
        "Typo in prize",
        None,
    )
    assert (await other.call("marketer", "GET", f"/giveaways/{g['id']}")).status_code == 404
