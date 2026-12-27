"""Contacts, consent and leads as customers met them (customer bug hunt, 2026-12-22): live
counts without sample contacts, tags typed with "#", a duplicate that names who has the
address, a phone searched with its trunk 0, the CSV in the brand's own time, an opt-in after
a stop that changes nothing (timeline, lead score), leads that say who asked to stop, one
unsubscribe shown once, and a contact's name and tags kept from other organizations."""

import csv
import io
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration


def opt_in(channel: str = "email", method: str = "form") -> dict[str, Any]:
    return {
        "channel": channel,
        "status": "opted_in",
        "method": method,
        "evidence": f"Newsletter box ({channel})",
        "notice_version": "privacy-2026-01",
    }


OPT_OUT = {"channel": "email", "status": "opted_out", "method": "manual", "evidence": "Phoned"}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def contact(t: Team, **body: Any) -> dict[str, Any]:
    return await t.made("marketer", "POST", "/contacts", body)


async def test_the_summary_counts_live_contacts_and_sample_ones_apart(t: Team) -> None:
    await contact(t, email="asha@example.in", tags=["goa"])
    await contact(t, email="kiran@example.in", tags=["goa"], consent=[opt_in()], data_realm="demo")
    summary = await t.made("marketer", "GET", "/contacts/summary", None)
    assert summary == {
        "total": 1,
        "reachable": {"email": 0, "whatsapp": 0},
        "tags": {"goa": 1},
        "demo": {"total": 1, "reachable": {"email": 1, "whatsapp": 0}, "tags": {"goa": 1}},
    }


async def test_a_tag_typed_with_a_hash_is_kept_without_it(t: Team) -> None:
    asha = await contact(t, email="asha@example.in", tags=["#Hot Lead", "##vip", "goa"])
    assert asha["tags"] == ["hot lead", "vip", "goa"]
    changed = await t.made("marketer", "PATCH", f"/contacts/{asha['id']}", {"tags": ["#goa"]})
    assert changed["tags"] == ["goa"]


async def test_a_duplicate_names_the_address_and_the_contact_that_has_it(t: Team) -> None:
    asha = await contact(t, email="asha@example.in", phone="+91 98450 12345", name="Asha Rao")
    r = await t.call("marketer", "POST", "/contacts", {"email": "Asha@Example.IN"})
    assert problem(r) == (409, "contact_exists")
    assert "email address" in r.json()["title"]
    assert r.json()["detail"] == {"field": "email", "contact_id": asha["id"], "name": "Asha Rao"}
    r = await t.call(
        "marketer", "POST", "/contacts", {"email": "new@example.in", "phone": "098450 12345"}
    )
    assert problem(r) == (409, "contact_exists")
    assert "phone number" in r.json()["title"]
    assert r.json()["detail"]["field"] == "phone"
    # Nothing half-made was kept.
    assert len((await t.call("marketer", "GET", "/contacts")).json()) == 1


async def test_a_phone_is_found_written_with_its_trunk_zero(t: Team) -> None:
    await contact(t, phone="+91 98450 12345", name="Asha")
    for q in ("09845012345", "0091%2098450%2012345", "98450-12345"):
        r = await t.call("marketer", "GET", f"/contacts?q={q}")
        assert [c["name"] for c in r.json()] == ["Asha"], q


async def test_the_csv_has_the_brands_own_time(t: Team) -> None:
    r = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands",
        json={"name": "Rao Holidays", "timezone": "Asia/Kolkata"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 201, r.text
    brand = f"/api/v1/orgs/{t.org}/brands/{r.json()['id']}"
    h = auth(t.subs["owner"])
    made = await t.client.post(
        f"{brand}/contacts", json={"email": "asha@example.in", "consent": [opt_in()]}, headers=h
    )
    assert made.status_code == 201, made.text
    r = await t.client.get(f"{brand}/contacts/export", headers=h)
    (row,) = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert row["added_at"].endswith("+05:30")
    assert row["email_opt_in_at"].endswith("+05:30")


async def test_an_opt_in_after_a_stop_shows_so_and_earns_no_points(t: Team) -> None:
    asha = await contact(t, email="asha@example.in", name="Asha", consent=[opt_in()])
    await t.made("marketer", "POST", f"/contacts/{asha['id']}/consent", OPT_OUT)
    again = await t.made("marketer", "POST", f"/contacts/{asha['id']}/consent", opt_in())
    assert again["channels"]["email"]["why"] == "suppressed"
    # A person recorded the stop: a later opt-in (now the newest consent) does not make it
    # look like the unsubscribe link (t2-13, t4-28).
    assert again["channels"]["email"]["suppressed_by_person"] is True
    listed_contact = (await t.call("marketer", "GET", "/contacts")).json()
    assert [c["channels"]["email"]["suppressed_by_person"] for c in listed_contact] == [True]

    found = await t.made("marketer", "GET", f"/contacts/{asha['id']}/timeline", None)
    consent = [i for i in found["items"] if i["kind"] == "consent"]
    assert [(i["title"], i["status"]) for i in consent] == [
        ("Agreed to marketing on email, but stays on the do-not-contact list", "still_suppressed"),
        ("Stopped marketing on email", "opted_out"),
        ("Agreed to marketing on email", "opted_in"),
    ]

    lead = await t.made("marketer", "GET", f"/leads/{asha['id']}", None)
    # Only the first sign-up counts: the second came after the stop.
    assert [f["kind"] for f in lead["facts"]] == ["form_signup"]
    assert lead["channels"]["email"] == {
        "reachable": False,
        "why": "suppressed",
        "suppressed": "unsubscribe",
        "suppressed_by_person": True,
    }
    assert lead["channels"]["whatsapp"]["why"] == "no_address"
    (listed,) = (await t.call("marketer", "GET", "/leads")).json()
    assert listed["channels"]["email"]["why"] == "suppressed"


async def test_a_name_and_tags_change_only_in_their_own_organization(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    asha = await contact(t, email="asha@example.in", name="Asah")
    other = await team(client, test_db)
    r = await client.patch(
        f"/api/v1/orgs/{other.org}/brands/{other.brand}/contacts/{asha['id']}",
        json={"name": "Taken"},
        headers=auth(other.subs["owner"]),
    )
    assert r.status_code == 404
    for who in ("approver", "viewer"):
        r = await t.call(who, "PATCH", f"/contacts/{asha['id']}", {"name": "Asha"})
        assert r.status_code == 403
    fixed = await t.made("marketer", "PATCH", f"/contacts/{asha['id']}", {"name": "Asha Rao"})
    assert fixed["name"] == "Asha Rao"


async def test_one_unsubscribe_shows_once_on_the_timeline(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    from tests.test_email_campaigns import ask, campaign, email_adaptation, recipients, until_done
    from tests.test_email_campaigns import contact as mail_contact
    from tests.test_email_events import page
    from tests.test_publications import connect

    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    await mail_contact(t, "asha@example.test")
    adaptation = await email_adaptation(t, test_db)
    sent = await campaign(t, adaptation, account)
    assert (await ask(t, sent)).status_code == 202
    assert await until_done(t, test_db, s3_store, sent) == "sent"
    message = (await recipients(t, sent))["asha@example.test"]
    r = await client.post(f"/api/v1/unsubscribe/{page(t, message['id'])}", json={})
    assert r.status_code == 200, r.text

    found = await t.made("marketer", "GET", f"/contacts/{message['contact_id']}/timeline", None)
    stops = [
        i
        for i in found["items"]
        if i["status"] in ("opted_out", "unsubscribe") and i["channel"] == "email"
    ]
    assert [(i["kind"], i["title"]) for i in stops] == [("consent", "Stopped marketing on email")]
    assert stops[0]["detail"] == "by the unsubscribe link · Monsoon newsletter"
    assert UUID(stops[0]["ref_id"])


async def test_a_sample_contacts_timeline_says_only_sample_orders_match(t: Team) -> None:
    """t5-7: a sample contact never matches a live order, and its page says so."""
    live = await contact(t, email="asha@example.in")
    sample = await contact(t, email="kiran@example.in", data_realm="demo")
    shown = await t.made("marketer", "GET", f"/contacts/{live['id']}/timeline", None)
    assert shown["orders_note"].startswith("Orders are matched by the contact's email")
    shown = await t.made("marketer", "GET", f"/contacts/{sample['id']}/timeline", None)
    assert "only sample (demo) orders" in shown["orders_note"]
