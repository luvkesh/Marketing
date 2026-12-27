"""Landing page tests (growth backlog EG.3): a live page against variants drafted as new
pages with the original as their canonical address, published as any site change, read
page by page from Google Analytics (its simulated twin here) and judged in code."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.page_tests import service
from mos.page_tests.models import PageTest
from mos.website.models import SiteChange
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_site_changes import act, page_at
from tests.test_site_publishing import ask, send, site_at, wordpress


def test_the_counted_days_are_whole_days_in_the_brands_zone() -> None:
    ist = ZoneInfo("Asia/Kolkata")
    # Started at 02:00 IST on 23 Dec (20:30 UTC on 22 Dec): 22 Dec, before the variant was
    # live, is not counted, and neither is the part day of 23 Dec.
    started = datetime(2026, 12, 22, 20, 30, tzinfo=UTC)
    assert service.full_days(started, None, ist, date(2026, 12, 30), 28) == (
        date(2026, 12, 24),
        date(2026, 12, 29),
    )
    # The next morning nothing whole has passed yet.
    first, last = service.full_days(started, None, ist, date(2026, 12, 24), 28)
    assert last < first
    # Started at midnight IST: that day is whole, so it counts.
    midnight = datetime(2026, 12, 22, 18, 30, tzinfo=UTC)
    assert service.full_days(midnight, None, ist, date(2026, 12, 25), 28)[0] == date(2026, 12, 23)
    # Ended at 01:00 IST on 28 Dec (19:30 UTC on 27 Dec): the last day is 27 Dec in IST.
    ended = datetime(2026, 12, 27, 19, 30, tzinfo=UTC)
    assert service.full_days(started, ended, ist, date(2026, 12, 31), 28)[1] == date(2026, 12, 27)
    # At most max_days.
    assert service.full_days(started, None, ist, date(2027, 3, 1), 14)[1] == date(2027, 1, 6)


def test_only_a_conversion_share_of_a_pages_sessions_judges_a_test() -> None:
    assert service.conversion_kpi("landing_key_event_rate").key == "landing_key_event_rate"
    for key, code in [
        (None, "kpi_required"),
        ("", "kpi_required"),
        ("page_ctr", "not_a_conversion_kpi"),  # clicks per impression, not per session
        ("landing_sessions", "not_a_conversion_kpi"),  # a count
        ("conversion_rate", "not_a_conversion_kpi"),  # not a page's
        ("no_such_kpi", "unknown_kpi"),
    ]:
        with pytest.raises(ProblemError) as caught:
            service.conversion_kpi(key)
        assert caught.value.code == code, key


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def setup(
    t: Team, ref: str | None = None
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A simulated WordPress site with a simulated Analytics property linked to it."""
    site = await site_at(t, ref or f"wp-{uuid4().hex[:8]}")
    traffic = await connect(t, "simulated_analytics", f"prop-{uuid4().hex[:8]}")
    await t.made(
        "owner", "PUT", f"/sites/{site['id']}/page-accounts", {"account_ids": [traffic["id"]]}
    )
    about = await page_at(t, site, "/about")
    return site, traffic, about


def design(site: dict[str, Any], about: dict[str, Any], **over: Any) -> dict[str, Any]:
    return {
        "name": "About page headline",
        "hypothesis": "A headline that names the offer gets more enquiries.",
        "site_id": site["id"],
        "page_ref": about["ref"],
        "kpi_key": "landing_key_event_rate",
        "baseline": "5",
        "minimum_detectable_effect": "20",
        "max_days": 28,
    } | over


async def publish(
    t: Team, test_db: DbHandles, store: S3ObjectStore, site: dict[str, Any], change_id: str
) -> None:
    change = {"id": change_id}
    assert (await act(t, site, "marketer", change, "submit")).status_code == 200
    decided = await act(t, site, "approver", change, "decision", {"decision": "approved"})
    assert decided.status_code == 200, decided.text
    assert (await act(t, site, "marketer", change, "publish", ask())).status_code == 202
    assert await send(t, test_db, store, change_id) == "published"


async def started_days_ago(test_db: DbHandles, test_id: str, days: int) -> None:
    when = datetime.now(UTC) - timedelta(days=days)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            update(PageTest).where(PageTest.id == UUID(test_id)).values(started_at=when)
        )


@pytest.mark.integration
async def test_a_page_test_runs_on_live_canonical_variants_and_ends_through_the_gateway(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site, traffic, about = await setup(t, ref)
    # A test with no conversion KPI is refused.
    assert problem(
        await t.call("marketer", "POST", "/page-tests", design(site, about, kpi_key=None))
    ) == (
        422,
        "kpi_required",
    )
    assert problem(
        await t.call("marketer", "POST", "/page-tests", design(site, about, kpi_key="page_ctr"))
    ) == (422, "not_a_conversion_kpi")
    assert (await t.call("viewer", "POST", "/page-tests", design(site, about))).status_code == 403
    made = await t.made("marketer", "POST", "/page-tests", design(site, about))
    assert made["status"] == "draft"
    assert made["original_path"] == "/about"
    original = made["original_url"]
    variants = f"/page-tests/{made['id']}/variants"

    # A variant's canonical address is the original's; it cannot point elsewhere.
    wrong = {"name": "B", "slug": "about-b", "fields": {"canonical": f"{site['base_url']}/x"}}
    assert problem(await t.call("marketer", "POST", variants, wrong)) == (
        422,
        "canonical_is_original",
    )
    with_b = await t.made(
        "marketer",
        "POST",
        variants,
        {"name": "B", "slug": "about-b", "fields": {"title": "Plan your trip with us"}},
    )
    (b,) = with_b["variants"]
    # WordPress takes no canonical address from the product: a person sets it there.
    assert b["canonical"] is None
    assert b["change_status"] == "draft"
    assert b["path"].endswith("about-b")

    # Not live yet: it cannot start.
    start = f"/page-tests/{made['id']}/start"
    assert problem(await t.call("marketer", "POST", start)) == (409, "variant_not_live")
    await publish(t, test_db, s3_store, site, b["site_change_id"])
    # Live, but its public page names no canonical address: still refused, never cloaked.
    none = await t.call("marketer", "POST", start)
    assert problem(none) == (409, "variant_not_canonical")
    assert "names no canonical address" in none.text
    assert "none;" not in none.text
    wordpress().set_canonical_on_site(ref, b["path"], f"{site['base_url']}/elsewhere")
    other = await t.call("marketer", "POST", start)
    assert problem(other) == (409, "variant_not_canonical")
    assert f"shows the canonical address {site['base_url']}/elsewhere;" in other.text
    wordpress().set_canonical_on_site(ref, b["path"], original)
    running = await t.made("marketer", "POST", start, None)
    assert running["status"] == "running"
    assert running["required_sessions"] > 0
    assert running["variants"][0]["change_status"] == "published"
    # The original is read page by page by the site's Analytics account from now on.
    accounts: list[dict[str, Any]] = (await t.call("viewer", "GET", "/integrations")).json()
    tracked = next(a for a in accounts if a["id"] == traffic["id"])["tracked_urls"]
    assert original in tracked
    assert running["variants"][0]["url"] in tracked
    assert problem(await t.call("marketer", "POST", variants, wrong | {"name": "C"})) == (
        409,
        "test_started",
    )

    results = f"/page-tests/{made['id']}/results"
    now = await t.made("viewer", "GET", results, None)
    assert now["conclusion"] == "unavailable"
    assert now["reason"] == "No full day has passed since the test started."

    # Ten days later, with each day read: sessions and key events per page, judged in code.
    await started_days_ago(test_db, made["id"], 10)
    today = datetime.now(UTC).date()
    await t.made(
        "owner",
        "POST",
        f"/integrations/{traffic['id']}/sync",
        {
            "resource": "page_traffic",
            "window_start": (today - timedelta(days=10)).isoformat(),
            "window_end": (today - timedelta(days=1)).isoformat(),
        },
    )
    read = await t.made("viewer", "GET", results, None)
    assert read["method"] == "page-test@1"
    assert [p["name"] for p in read["pages"]] == ["Original", "B"]
    for p in read["pages"]:
        assert p["sessions"]["status"] == "ok", p
        assert p["rate"]["classification"] == "calculated"
    assert read["conclusion"] in {"inconclusive", "variant_better", "no_difference"}, read
    assert read["pages"][1]["p_value"] is not None or read["conclusion"] == "inconclusive"

    # Only the winner the results name may be accepted, and not by the test's creator.
    end = f"/page-tests/{made['id']}/end"
    if read["conclusion"] == "variant_better":
        creator = await t.call("marketer", "POST", end, {"accept_variant_id": b["id"]})
        assert problem(creator) == (403, "creator_cannot_accept")
    else:
        other = await t.call("owner", "POST", end, {"accept_variant_id": b["id"]})
        assert problem(other) == (409, "not_the_winner")
    accept = b["id"] if read["conclusion"] == "variant_better" else None
    ended = await t.made("owner", "POST", end, {"accept_variant_id": accept})
    assert ended["status"] == "ended"
    assert ended["conclusion"]["conclusion"] == read["conclusion"]
    removal = ended["variants"][0]["removal_change_id"]
    assert removal is not None
    assert problem(await t.call("owner", "POST", end, {})) == (409, "not_running")
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = await session.get(SiteChange, UUID(removal))
        assert asked is not None
        assert (asked.kind, asked.status) == ("rollback", "queued")
        if accept:
            assert ended["winner_change_id"] is not None
            copy = await session.get(SiteChange, UUID(ended["winner_change_id"]))
            assert copy is not None
            assert copy.kind == "update"
            assert copy.fields["title"] == "Plan your trip with us"
            assert "canonical" not in copy.fields
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(made["id"]))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "page_test.created",
        "page_test.variant_added",
        "page_test.started",
        "page_test.ended",
    ]


@pytest.mark.integration
async def test_page_tests_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    site, _, about = await setup(t)
    made = await t.made("marketer", "POST", "/page-tests", design(site, about))
    other = await team(client, test_db)
    for method, path, body in [
        ("GET", f"/page-tests/{made['id']}", None),
        ("GET", f"/page-tests/{made['id']}/results", None),
        ("POST", f"/page-tests/{made['id']}/variants", {"name": "B", "slug": "b", "fields": {}}),
        ("POST", f"/page-tests/{made['id']}/start", None),
        ("POST", f"/page-tests/{made['id']}/end", {}),
    ]:
        assert (await other.call("owner", method, path, body)).status_code == 404, path
    listed = await other.call("viewer", "GET", "/page-tests")
    assert listed.json() == []
    # Another organization's site cannot hold a test.
    elsewhere = design(site, about) | {"site_id": site["id"]}
    assert (await other.call("owner", "POST", "/page-tests", elsewhere)).status_code == 404


@pytest.mark.integration
async def test_a_protected_page_is_never_tested(t: Team) -> None:
    site, _, _ = await setup(t)
    cart = await page_at(t, site, "/cart")
    refused = await t.call("marketer", "POST", "/page-tests", design(site, cart, name="Cart"))
    assert problem(refused) == (409, "protected_zone")


@pytest.mark.integration
async def test_a_variant_never_takes_the_address_of_another_open_draft(t: Team) -> None:
    site, _, about = await setup(t)
    first = await t.made("marketer", "POST", "/page-tests", design(site, about, name="Headline"))
    second = await t.made("marketer", "POST", "/page-tests", design(site, about, name="Photo"))
    b = {"name": "B", "slug": "about-b", "fields": {"title": "Plan your trip with us"}}
    await t.made("marketer", "POST", f"/page-tests/{first['id']}/variants", b)
    # Another test's version at the same address is refused, naming the test that holds it,
    # and the first test's draft stays a draft.
    taken = await t.call("marketer", "POST", f"/page-tests/{second['id']}/variants", b)
    assert problem(taken) == (409, "path_in_use")
    assert "Headline" in taken.text
    first_variants = f"/page-tests/{first['id']}/variants"
    same = await t.call("marketer", "POST", first_variants, b | {"name": "C"})
    assert problem(same) == (409, "path_in_use")
    assert "of this test" in same.text
    kept = await t.made("viewer", "GET", f"/page-tests/{first['id']}", None)
    assert [v["change_status"] for v in kept["variants"]] == ["draft"]
    # A free address is taken.
    other = await t.made(
        "marketer", "POST", f"/page-tests/{second['id']}/variants", b | {"slug": "about-photo-b"}
    )
    assert other["variants"][0]["change_status"] == "draft"

    # A version whose page draft was replaced on the Website page cannot go live: the start
    # says to add it again, and adding it again drafts its page afresh in its place.
    replaced = await t.call(
        "marketer",
        "POST",
        f"/sites/{site['id']}/changes",
        {"page_kind": "page", "slug": "about-b", "fields": {"title": "A person's own page"}},
    )
    assert replaced.status_code == 201, replaced.text
    now = await t.made("viewer", "GET", f"/page-tests/{first['id']}", None)
    assert now["variants"][0]["change_status"] == "superseded"
    start = await t.call("marketer", "POST", f"/page-tests/{first['id']}/start")
    assert problem(start) == (409, "variant_not_live")
    assert "add version B again" in start.text
    again = await t.made(
        "marketer", "POST", f"/page-tests/{first['id']}/variants", b | {"slug": "about-b2"}
    )
    assert [(v["name"], v["change_status"]) for v in again["variants"]] == [("B", "draft")]
    assert again["variants"][0]["path"].endswith("about-b2")
