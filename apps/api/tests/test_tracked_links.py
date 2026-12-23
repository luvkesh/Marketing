"""Tracked links and the brand's link page (backlog P.1.5)."""

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text

from mos.audit.models import AuditEvent
from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.paylinks import links, tokens
from mos.paylinks.models import ShortAddress
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_campaigns import YEAR

SITE = "https://hillstays.example/offers/diwali?room=2&utm_source=old"


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def link(**fields: Any) -> dict[str, Any]:
    return {"name": "Diwali offers", "placement": "instagram", "url": SITE, **fields}


def api_path(url: str) -> str:
    """The API path behind a short public address (the web app sits in front of it)."""
    base, code = url.rsplit("/", 1)
    assert base == "http://localhost:3000/l"
    assert len(code) == 8
    return f"/api/v1/pay/short/{code}"


def long_token(t: Team, target: str, purpose: bytes) -> str:
    key = get_settings().payment_link_token_key
    return tokens.token(key, UUID(t.org), UUID(target), purpose)


@pytest.mark.parametrize(
    "bad",
    [
        "http://hillstays.example/",
        "javascript:alert(1)//aaaaaaa",
        "https://user:secret@hillstays.example/",
        "https://localhost/offers",
        "https://hillstays.example:8443/",
        "https://hill stays.example/",
        "ftp://hillstays.example/file",
        # Bug t6-8: addresses written as numbers, inside or metadata addresses.
        "https://169.254.169.254/latest",
        "https://127.0.0.1/x",
        "https://10.0.0.1/",
        "https://8.8.8.8/",
        "https://[::1]/x",
        "https://0x7f.0.0.1/",
        "https://printer.local/",
        "https://db.internal/",
        "https://app.localhost/",
    ],
)
def test_only_a_plain_https_address_of_a_public_site_is_a_destination(bad: str) -> None:
    with pytest.raises(ProblemError) as refused:
        links.destination(bad)
    assert refused.value.code == "invalid_url"


def test_a_public_site_whose_name_has_numbers_is_still_a_destination() -> None:
    for good in ("https://123.example/", "https://hillstays.example/", "https://a1.b2.in/x"):
        assert links.destination(good) == good
    assert links.safe_destination("https://hillstays.example/")
    assert not links.safe_destination("https://169.254.169.254/latest")


def test_a_token_for_one_purpose_is_not_read_for_another() -> None:
    key, org, thing = b"k" * 32, uuid4(), uuid4()
    go = tokens.token(key, org, thing, tokens.GO_PURPOSE)
    assert tokens.read(key, go, tokens.GO_PURPOSE) == (org, thing)
    assert tokens.read(key, go) is None
    assert tokens.read(key, go, tokens.BIO_PURPOSE) is None
    assert tokens.read(key, tokens.token(key, org, thing), tokens.GO_PURPOSE) is None


@pytest.mark.integration
async def test_a_link_saved_to_an_inside_address_before_the_check_sends_nobody_on(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Bug t6-8: /l/<code> sent visitors to 169.254.169.254."""
    t = await team(client, test_db)
    made = await t.made("marketer", "POST", "/tracked-links", link())
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE tracked_link SET url = :u WHERE id = :i"),
            {"u": "https://169.254.169.254/latest", "i": made["id"]},
        )
    followed = await client.post(api_path(made["go_url"]))
    assert followed.status_code == 404, followed.text


@pytest.mark.integration
async def test_a_link_sends_visitors_on_with_its_own_utm_values_and_counts_clicks(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    campaign = await t.made(
        "marketer", "POST", "/campaigns", {"name": "Diwali", "campaign_type": "seasonal", **YEAR}
    )
    assert (await t.call("viewer", "POST", "/tracked-links", link())).status_code == 403
    bad = await t.call("marketer", "POST", "/tracked-links", link(url="http://hillstays.example/"))
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_url")
    unknown = await t.call("marketer", "POST", "/tracked-links", link(campaign_id=str(uuid4())))
    assert (unknown.status_code, unknown.json()["code"]) == (422, "unknown_campaign")

    made = await t.made("marketer", "POST", "/tracked-links", link(campaign_id=campaign["id"]))
    assert (made["clicks"], made["status"], made["on_bio"]) == (0, "active", False)
    sent = dict(parse_qsl(urlsplit(made["destination"]).query))
    # The page's own values stay; its old UTM values give way to ours.
    assert sent == {
        "room": "2",
        "utm_source": "instagram",
        "utm_medium": "link",
        "utm_campaign": f"mos-{campaign['id']}",
        "utm_content": made["code"],
    }
    assert made["destination"].startswith("https://hillstays.example/offers/diwali?")
    go = api_path(made["go_url"])
    sent_on = {"kind": "go", "url": made["destination"], "token": None}
    for path in (go, go.lower()):
        followed = await client.post(path)
        assert (followed.status_code, followed.json()) == (200, sent_on)
    # The long, signed address of the same link keeps working.
    long_go = f"/api/v1/pay/go/{long_token(t, made['id'], tokens.GO_PURPOSE)}"
    followed = await client.post(long_go)
    assert (followed.status_code, followed.json()) == (200, {"url": made["destination"]})
    # A HEAD request or a link-preview bot is not a person: sent on, not counted.
    peek = await client.post(f"{go}?count=false")
    assert (peek.status_code, peek.json()) == (200, sent_on)
    peek = await client.post(f"{long_go}?count=false")
    assert (peek.status_code, peek.json()) == (200, {"url": made["destination"]})
    shown = await t.made("viewer", "GET", f"/tracked-links/{made['id']}", None)
    assert (shown["clicks"], shown["go_url"]) == (3, made["go_url"])
    listed = await t.call("viewer", "GET", "/tracked-links")
    assert [(row["id"], row["clicks"]) for row in listed.json()] == [(made["id"], 3)]

    # An unknown code, a link's token used as a pay page and an archived link lead nowhere.
    unknown_code = go[:-2] + ("AA" if not go.endswith("AA") else "BB")
    assert (await client.post(unknown_code)).status_code == 404
    assert (await client.post("/api/v1/pay/short/ab-12345")).status_code == 422
    assert (await client.get(long_go.replace("/pay/go/", "/pay/"))).status_code == 404
    assert (
        await t.call("viewer", "POST", f"/tracked-links/{made['id']}/archive")
    ).status_code == 403
    gone = await t.made("marketer", "POST", f"/tracked-links/{made['id']}/archive", None)
    assert (gone["status"], gone["clicks"]) == ("archived", 3)
    again = await t.made("marketer", "POST", f"/tracked-links/{made['id']}/archive", None)
    assert again["archived_at"] == gone["archived_at"]
    assert (await client.post(go)).status_code == 404
    assert (await client.post(long_go)).status_code == 404
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        actions = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.action.like("tracked_link.%"),
                    AuditEvent.organization_id == UUID(t.org),
                )
                .order_by(AuditEvent.seq)
            )
        )
        made_short = await s.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.action == "short_address.created",
                AuditEvent.organization_id == UUID(t.org),
            )
        )
    assert actions == ["tracked_link.created", "tracked_link.archived"]
    assert made_short == 1


@pytest.mark.integration
async def test_the_link_page_shows_the_chosen_links_in_the_order_added(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    first = await t.made(
        "marketer", "POST", "/tracked-links", link(name="Book a stay", on_bio=True)
    )
    hidden = await t.made("marketer", "POST", "/tracked-links", link(name="Staff rota"))
    second = await t.made("marketer", "POST", "/tracked-links", link(name="Our menu", on_bio=True))
    page = await t.made("viewer", "GET", "/link-page", None)
    assert [row["name"] for row in page["links"]] == ["Book a stay", "Our menu"]

    # The page's short address is the same every time, and stands for its long address.
    assert (await t.made("viewer", "GET", "/link-page", None))["url"] == page["url"]
    behind = await client.post(api_path(page["url"]))
    assert (behind.status_code, behind.json()["kind"]) == (200, "bio")
    assert behind.json()["token"] == long_token(t, t.brand, tokens.BIO_PURPOSE)
    bio = f"/api/v1/pay/links/{behind.json()['token']}"
    public = await client.get(bio)
    assert public.status_code == 200, public.text
    assert public.json()["brand"]
    assert public.json()["links"] == [
        {"name": "Book a stay", "go_url": first["go_url"]},
        {"name": "Our menu", "go_url": second["go_url"]},
    ]
    # The page's address is not a link's address, and the other way round.
    assert (await client.post(bio.replace("/links/", "/go/"))).status_code == 404

    denied = await t.call("viewer", "PUT", f"/tracked-links/{hidden['id']}/bio", {"on_bio": True})
    assert denied.status_code == 403
    await t.made("marketer", "PUT", f"/tracked-links/{hidden['id']}/bio", {"on_bio": True})
    await t.made("marketer", "PUT", f"/tracked-links/{first['id']}/bio", {"on_bio": False})
    await t.made("marketer", "POST", f"/tracked-links/{second['id']}/archive", None)
    late = await t.call("marketer", "PUT", f"/tracked-links/{second['id']}/bio", {"on_bio": True})
    assert (late.status_code, late.json()["code"]) == (409, "link_archived")
    names = [row["name"] for row in (await client.get(bio)).json()["links"]]
    assert names == ["Staff rota"]

    for n in range(links.MAX_ON_BIO - 1):
        await t.made("marketer", "POST", "/tracked-links", link(name=f"Link {n}", on_bio=True))
    full = await t.call("marketer", "POST", "/tracked-links", link(name="One more", on_bio=True))
    assert (full.status_code, full.json()["code"]) == (409, "bio_full")
    full = await t.call("marketer", "PUT", f"/tracked-links/{first['id']}/bio", {"on_bio": True})
    assert (full.status_code, full.json()["code"]) == (409, "bio_full")


@pytest.mark.integration
async def test_another_organization_reaches_no_tracked_link(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a = await team(client, test_db)
    b = await team(client, test_db)
    theirs = await b.made("marketer", "POST", "/tracked-links", link(on_bio=True))
    for method, path, body in (
        ("GET", f"/tracked-links/{theirs['id']}", None),
        ("POST", f"/tracked-links/{theirs['id']}/archive", None),
        ("PUT", f"/tracked-links/{theirs['id']}/bio", {"on_bio": False}),
    ):
        assert (await a.call("marketer", method, path, body)).status_code == 404
    assert (await a.call("viewer", "GET", "/tracked-links")).json() == []
    assert (await a.made("viewer", "GET", "/link-page", None))["links"] == []
    # A token signed for organization A that names B's link finds nothing.
    forged = tokens.token(
        get_settings().payment_link_token_key, UUID(a.org), UUID(theirs["id"]), tokens.GO_PURPOSE
    )
    assert (await client.post(f"/api/v1/pay/go/{forged}")).status_code == 404
    # A short code is found whoever asks, but each organization lists only its own.
    async with tenant_session(OrgContext(UUID(a.org), "system", None), test_db.app_maker) as s:
        mine = list(await s.scalars(select(ShortAddress.kind)))
    assert mine == ["bio"]  # A's own link page, made when it was read above
    async with tenant_session(OrgContext(UUID(b.org), "system", None), test_db.app_maker) as s:
        from mos.paylinks.models import TrackedLinkClickDay

        assert await s.scalar(select(func.count()).select_from(TrackedLinkClickDay)) == 0
