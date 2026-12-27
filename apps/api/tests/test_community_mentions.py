"""Unlinked brand mentions (backlog 6.10.5): found threads that name the brand without a link
to its sites become outreach drafts for a person, kept once per thread, and a draft never
sends itself."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from mos.audit.models import AuditEvent
from mos.community import mentions
from mos.community.mentions import Brandmarks
from mos.community.models import CommunityThread
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.governance.models import ActionRequest
from mos.tenancy.models import Brand
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_sources import RULES

MARKS = Brandmarks("Aero Saver", ("aerosaver.example",), "https://aerosaver.example/")


def test_a_text_that_repeats_its_title_is_scanned_once() -> None:
    title = "Does anyone know a good way to sort out Jaipur Yatra"
    text = "Does anyone know a good way to sort out Jaipur Yatra? First time doing this."
    assert mentions.scanned(title, text) == text
    assert mentions.scanned("Fort tips", "Go early.") == "Fort tips\nGo early."
    assert mentions.scanned("Fort tips", "") == "Fort tips"
    assert mentions.scanned(None, "Go early.") == "Go early."


def test_a_mention_is_the_name_or_a_domain_outside_an_address() -> None:
    assert mentions.named(MARKS, "Tried aero  saver last week.") == ("name:Aero Saver", 6, 17)
    assert mentions.named(MARKS, "Booked on aerosaver.example, fine.")[0] == (  # type: ignore[index]
        "domain:aerosaver.example"
    )
    # Whole words only, and an address alone names nothing.
    assert mentions.named(MARKS, "aero savers club") is None
    assert mentions.named(MARKS, "see https://aerosaver.example/deals") is None
    assert mentions.named(MARKS, "mail.aerosaver.example.org") is None


def test_a_link_is_an_address_on_a_site_domain_or_its_subdomain() -> None:
    domains = MARKS.domains
    assert mentions.links_to("Aero Saver https://aerosaver.example/x", domains)
    assert mentions.links_to("at HTTP://Blog.AeroSaver.Example:443/post", domains)
    assert not mentions.links_to("https://aerosaver.example.evil.test/x", domains)
    assert not mentions.links_to("https://notaerosaver.example/x", domains)
    assert not mentions.links_to("aerosaver.example without a scheme", domains)


def test_the_excerpt_keeps_the_words_around_it() -> None:
    text = "x" * 300 + " Aero Saver " + "y" * 300
    hit = mentions.named(MARKS, text)
    assert hit is not None
    got = mentions.excerpt(text, hit[1], hit[2])
    assert got.startswith("…")
    assert got.endswith("…")
    assert "Aero Saver" in got
    assert len(got) <= 400


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    org = UUID(t.org)
    return OrgContext(org_id=org, actor_type="system", actor_id=org)


async def brand_name(t: Team, test_db: DbHandles) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        brand = await session.get(Brand, UUID(t.brand))
        assert brand is not None
        return brand.name


async def watched(t: Team, *terms: str) -> dict[str, object]:
    body = {
        "name": f"r/travel-{uuid4().hex[:6]}",
        "platform": "reddit",
        "realm": "demo",
        "place": "travel",
        "terms": list(terms),
        "rules": RULES,
    }
    return await t.made("marketer", "POST", "/community-sources", body)


async def thread(t: Team, test_db: DbHandles, source_id: str, title: str, text: str) -> UUID:
    now = datetime.now(UTC)
    row = CommunityThread(
        id=uuid7(),
        organization_id=UUID(t.org),
        brand_id=UUID(t.brand),
        source_id=UUID(source_id),
        platform="reddit",
        platform_ref=f"t-{uuid4().hex[:10]}",
        url="https://simulated.invalid/reddit/r/travel/comments/x",
        title=title,
        text=text,
        author_handle="traveller_1",
        posted_at=now,
        engagement={},
        first_seen_at=now,
        last_seen_at=now,
        page_read=False,
        relevance=40,
        intent="discussing",
        matched=[],
        score_rule="topics@1",
        status="new",
        data_realm="demo",
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        session.add(row)
    return row.id


@pytest.mark.integration
async def test_unlinked_mentions_become_drafts_once(t: Team, test_db: DbHandles) -> None:
    name = await brand_name(t, test_db)
    site = {"name": "Main", "base_url": f"https://b{uuid4().hex[:6]}.example"}
    made = await t.made("owner", "POST", "/sites", site)
    domain = str(made["domain"])
    source = await watched(t, name)
    sid = str(source["id"])
    await t.made("marketer", "POST", f"/community-sources/{sid}/discover", {"days": 10})
    linked = await thread(
        t, test_db, sid, f"{name} review", f"Loved it: https://www.{domain}/deals worked."
    )
    by_domain = await thread(t, test_db, sid, "Tips", f"I always check {domain} before I fly.")
    unrelated = await thread(t, test_db, sid, "Desk setup", "Show your desk this week.")

    first = await t.made("marketer", "POST", "/brand-mentions/find", {})
    assert first["new"] > 1
    assert first["linked"] == 1
    again = await t.made("marketer", "POST", "/brand-mentions/find", {})
    assert again["new"] == 0  # kept once per thread

    rows = (await t.call("viewer", "GET", "/brand-mentions")).json()
    assert len(rows) == first["new"]
    threads = {r["thread_id"] for r in rows}
    assert str(by_domain) in threads
    assert str(linked) not in threads
    assert str(unrelated) not in threads
    assert {r["status"] for r in rows} == {"open"}
    top = next(r for r in rows if r["thread_id"] == str(by_domain))
    assert top["matched"] == f"domain:{domain}"
    assert domain in top["excerpt"]
    assert top["link_url"] == made["base_url"]
    assert f"I work on the {name} team" in top["draft"]
    assert made["base_url"] in top["draft"]
    assert (top["rule"], top["data_realm"]) == ("unlinked-mention@1", "demo")
    named = [r for r in rows if r["matched"] == f"name:{name}"]
    assert named

    # Nothing was sent: no action reached the gateway.
    async with tenant_session(system(t), test_db.app_maker) as session:
        sent = await session.scalar(select(func.count()).select_from(ActionRequest))
    assert sent == 0

    path = f"/brand-mentions/{top['id']}"
    assert (await t.call("viewer", "PUT", f"{path}/draft", {"draft": "x"})).status_code == 403
    edited = await t.made("marketer", "PUT", f"{path}/draft", {"draft": "  Hi, thanks!  "})
    assert edited["draft"] == "Hi, thanks!"
    assert edited["edited_by"] is not None
    contacted = await t.made(
        "marketer", "POST", f"{path}/status", {"status": "contacted", "note": "replied there"}
    )
    assert (contacted["status"], contacted["note"]) == ("contacted", "replied there")
    assert contacted["decided_by"] is not None
    r = await t.call("marketer", "PUT", f"{path}/draft", {"draft": "later"})
    assert (r.status_code, r.json()["code"]) == (409, "mention_decided")
    reopened = await t.made("marketer", "POST", f"{path}/status", {"status": "open"})
    assert (reopened["status"], reopened["decided_at"]) == ("open", None)
    listed = (await t.call("viewer", "GET", "/brand-mentions?status=open")).json()
    assert len(listed) == len(rows)

    async with tenant_session(system(t), test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("community.mention%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "community.mentions.found",
        "community.mentions.found",
        "community.mention.edited",
        "community.mention.decided",
        "community.mention.decided",
    ]


@pytest.mark.integration
async def test_a_draft_never_sends_itself(t: Team, test_db: DbHandles) -> None:
    name = await brand_name(t, test_db)
    source = await watched(t, "visa")
    tid = await thread(t, test_db, str(source["id"]), "Booking", f"Used {name} twice.")
    found = await t.made("marketer", "POST", "/brand-mentions/find", {})
    assert found["new"] == 1
    (row,) = (await t.call("viewer", "GET", "/brand-mentions")).json()
    assert row["thread_id"] == str(tid)
    # Without a site the draft asks for a link to the website, naming none.
    assert row["link_url"] is None
    assert "linking to our website" in row["draft"]

    # Only a person says it was sent; the system cannot.
    async with tenant_session(system(t), test_db.app_maker) as session:
        with pytest.raises(ProblemError) as e:
            await mentions.decide(session, system(t), UUID(t.brand), UUID(row["id"]), "contacted")
    assert e.value.code == "person_required"
    again = (await t.call("viewer", "GET", f"/brand-mentions/{row['id']}")).json()
    assert again["status"] == "open"


@pytest.mark.integration
async def test_another_organization_sees_no_mention(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    name = await brand_name(t, test_db)
    source = await watched(t, "visa")
    await thread(t, test_db, str(source["id"]), "Booking", f"Used {name} twice.")
    await t.made("marketer", "POST", "/brand-mentions/find", {})
    (row,) = (await t.call("viewer", "GET", "/brand-mentions")).json()
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/brand-mentions")).json() == []
    path = f"/brand-mentions/{row['id']}"
    assert (await other.call("viewer", "GET", path)).status_code == 404
    r = await other.call("marketer", "PUT", f"{path}/draft", {"draft": "x"})
    assert r.status_code == 404
    r = await other.call("marketer", "POST", f"{path}/status", {"status": "dismissed"})
    assert r.status_code == 404
    found = await other.made("marketer", "POST", "/brand-mentions/find", {})
    assert found == {"new": 0, "linked": 0, "scanned": 0}
