"""Finding, tagging, exporting and following contacts: search by part of a name, email
or phone number; filters by who each channel can reach; tags added and removed on many
contacts at once; a CSV export the import reads back; one contact's timeline with the
orders that name their email address or phone number, which also count in their lead
score (``lead-score@3``). Other roles and other organizations see none of it."""

import csv
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration


def opt_in(channel: str = "email", notice: str = "privacy-2026-01") -> dict[str, Any]:
    return {
        "channel": channel,
        "status": "opted_in",
        "method": "form",
        "evidence": f"Newsletter box ({channel})",
        "notice_version": notice,
    }


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def contact(t: Team, **body: Any) -> dict[str, Any]:
    return await t.made("marketer", "POST", "/contacts", body)


async def names(t: Team, query: str, who: str = "marketer") -> list[str]:
    r = await t.call(who, "GET", f"/contacts?{query}")
    assert r.status_code == 200, r.text
    return sorted(c["name"] or c["email"] for c in r.json())


async def count(t: Team, query: str) -> int:
    r = await t.call("marketer", "GET", f"/contacts/count?{query}")
    assert r.status_code == 200, r.text
    found: int = r.json()["count"]
    return found


async def audit_actions(t: Team, test_db: DbHandles, like: str) -> list[AuditEvent]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent).where(AuditEvent.action.like(like)).order_by(AuditEvent.seq)
        )
        return list(rows)


async def some_people(t: Team) -> dict[str, dict[str, Any]]:
    return {
        "asha": await contact(
            t,
            email="asha.rao@example.com",
            name="Asha Rao",
            phone="+919876543210",
            tags=["goa"],
            consent=[opt_in()],
        ),
        "kabir": await contact(t, email="kabir@travel.in", name="Kabir Singh", tags=["goa"]),
        "meera": await contact(t, phone="98200 11122", name="Meera_K", consent=[]),
        "percent": await contact(t, email="100%deal@example.com"),
    }


async def test_search_finds_part_of_a_name_email_or_phone(t: Team) -> None:
    await some_people(t)
    assert await names(t, "q=asha") == ["Asha Rao"]
    assert await names(t, "q=RAO@EXAMPLE") == ["Asha Rao"]
    assert await names(t, "q=travel.in") == ["Kabir Singh"]
    # Digits of a phone number, however they are written.
    assert await names(t, "q=98765") == ["Asha Rao"]
    assert await names(t, "q=%2B91 98200-111") == ["Meera_K"]
    assert await names(t, "q=987") == []  # fewer than four digits is not a phone search
    # LIKE wildcards in a search are taken literally.
    assert await names(t, "q=%25") == ["100%deal@example.com"]
    assert await names(t, "q=a_k") == ["Meera_K"]
    assert await names(t, "q=example.com&tag=goa") == ["Asha Rao"]
    assert await names(t, "q=nobody") == []
    assert await count(t, "q=example.com") == 2
    assert await count(t, "") == 4


async def test_filters_by_who_each_channel_can_reach(t: Team) -> None:
    await some_people(t)
    assert await names(t, "reachable_on=email") == ["Asha Rao"]
    assert await names(t, "unreachable_on=email") == [
        "100%deal@example.com",
        "Kabir Singh",
        "Meera_K",
    ]
    assert await count(t, "unreachable_on=whatsapp&tag=goa") == 2
    assert problem(await t.call("marketer", "GET", "/contacts?reachable_on=sms"))[0] == 422


async def test_tags_change_on_many_contacts_at_once(t: Team, test_db: DbHandles) -> None:
    people = await some_people(t)
    ids = [people["asha"]["id"], people["kabir"]["id"], str(uuid4())]
    done = await t.made(
        "marketer",
        "POST",
        "/contacts/tags",
        {"contact_ids": ids, "add": ["Monsoon", "vip"], "remove": ["goa"]},
    )
    assert done == {
        "matched": 2,
        "changed": 2,
        "unchanged": 0,
        "too_many_tags": 0,
        "not_found": 1,
    }
    assert await names(t, "tag=monsoon") == ["Asha Rao", "Kabir Singh"]
    assert await names(t, "tag=goa") == []

    # Everyone a search covers, without naming them.
    done = await t.made(
        "marketer",
        "POST",
        "/contacts/tags",
        {"matching": {"q": "example.com"}, "add": ["vip"]},
    )
    assert (done["matched"], done["changed"], done["unchanged"]) == (2, 1, 1)
    assert await names(t, "tag=vip") == ["100%deal@example.com", "Asha Rao", "Kabir Singh"]

    # A contact that would pass 20 tags is left as it was.
    full = await contact(t, email="full@example.com", tags=[f"t{i}" for i in range(20)])
    done = await t.made(
        "marketer", "POST", "/contacts/tags", {"contact_ids": [full["id"]], "add": ["one more"]}
    )
    assert (done["changed"], done["too_many_tags"]) == (0, 1)

    for body in (
        {"contact_ids": ids, "add": ["x"], "remove": ["x"]},
        {"contact_ids": ids},
        {"add": ["x"]},
        {"contact_ids": ids, "matching": {}, "add": ["x"]},
    ):
        assert problem(await t.call("marketer", "POST", "/contacts/tags", body)) == (
            422,
            "validation_failed",
        )
    for who in ("approver", "viewer"):
        r = await t.call(who, "POST", "/contacts/tags", {"contact_ids": ids, "add": ["x"]})
        assert r.status_code == 403

    events = await audit_actions(t, test_db, "contacts.tags_changed")
    assert [e.data["changed"] for e in events] == [2, 1, 0]
    assert events[0].data["added"] == ["monsoon", "vip"]
    assert "example.com" not in str([e.data for e in events])


async def test_export_is_a_csv_the_import_reads_back(t: Team, test_db: DbHandles) -> None:
    await contact(
        t,
        email="asha.rao@example.com",
        phone="+919876543210",
        name="=HYPERLINK(1)",
        tags=["goa", "vip"],
        consent=[opt_in(), opt_in("whatsapp", "privacy-2026-02")],
    )
    await contact(t, email="kabir@travel.in", name="Kabir", consent=[opt_in()])
    await contact(t, email="quiet@example.com", name="Quiet")

    for who in ("marketer", "approver", "viewer"):
        assert (await t.call(who, "GET", "/contacts/export")).status_code == 403
    r = await t.call("owner", "GET", "/contacts/export?q=example.com")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert [row["email"] for row in rows] == ["quiet@example.com", "asha.rao@example.com"]
    asha = rows[1]
    assert asha["name"] == "'=HYPERLINK(1)"  # never run as a formula
    assert asha["phone"] == "+919876543210"  # a phone number is left as it is
    assert asha["tags"] == "goa;vip"
    assert asha["email_status"] == "can be reached"
    assert asha["whatsapp_status"] == "can be reached"
    assert asha["email_opt_in_at"]
    assert asha["whatsapp_opt_in_at"]
    # Two notices: none is pinned on both channels, both are named in the evidence.
    assert asha["notice_version"] == ""
    assert "privacy-2026-02" in asha["consent_evidence"]
    assert rows[0]["email_status"] == "no consent"
    assert rows[0]["email_opt_in_at"] == ""

    everyone = await t.call("owner", "GET", "/contacts/export")
    text = everyone.content.decode("utf-8-sig")
    assert everyone.headers["x-contact-rows"] == "3"

    # Importing the file into another brand brings the same people back.
    r = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    assert r.status_code == 201, r.text
    second = f"/api/v1/orgs/{t.org}/brands/{r.json()['id']}"
    r = await t.client.post(
        f"{second}/contacts/import", json={"csv": text}, headers=auth(t.subs["owner"])
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert (result["created"], result["invalid_count"]) == (3, 0)
    assert result["consented"] == {
        "email": 1,
        "whatsapp": 0,
    }  # Kabir; Asha's two notices come back unpinned
    assert result["without_evidence"] == 1
    r = await t.client.get(f"{second}/contacts?q=asha", headers=auth(t.subs["owner"]))
    assert r.json()[0]["name"] == "=HYPERLINK(1)"
    assert r.json()[0]["tags"] == ["goa", "vip"]

    events = await audit_actions(t, test_db, "contacts.exported")
    assert [(e.data["rows"], e.data["filtered"]) for e in events] == [(2, True), (3, False)]


async def upload_orders(t: Team, rows: str) -> None:
    r = await t.call(
        "owner",
        "POST",
        "/orders/import",
        {"kind": "orders", "csv": f"order_id,ordered_at,currency,value,email,phone\n{rows}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["invalid_count"] == 0, r.json()


async def test_a_contacts_timeline_shows_what_happened_and_their_orders(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    asha = await contact(
        t, email="asha.rao@example.com", phone="+919876543210", name="Asha", consent=[opt_in()]
    )
    before = await t.made("marketer", "GET", f"/contacts/{asha['id']}/timeline", None)
    assert before["orders_matchable"] is False  # no order has named a customer yet
    assert before["orders"] == []
    assert [i["kind"] for i in before["items"]] == ["consent", "contact_added"]
    assert before["items"][0]["title"] == "Agreed to marketing on email"

    day = datetime.now(UTC) - timedelta(days=2)
    upload_day = day.date().isoformat()
    await upload_orders(
        t,
        f"A-1,{upload_day},INR,1250.50,Asha.Rao@Example.com,\n"
        f"A-2,{upload_day}T10:00:00,INR,500,,+91 98765 43210\n"
        f"A-3,{upload_day},USD,20,asha.rao@example.com,\n"
        f"Z-1,{upload_day},INR,999,someone@else.com,\n",
    )
    found = await t.made("marketer", "GET", f"/contacts/{asha['id']}/timeline", None)
    assert found["orders_matchable"] is True
    orders = [i for i in found["items"] if i["kind"] == "order"]
    assert sorted((o["currency"], o["value_minor"]) for o in orders) == [
        ("INR", 50000),
        ("INR", 125050),
        ("USD", 2000),
    ]
    assert all(o["ref_type"] == "customer_order" and o["status"] == "paid" for o in orders)
    totals = {o["currency"]: o for o in found["orders"]}
    assert (totals["INR"]["orders"], totals["INR"]["net_minor"]) == (2, 175050)
    assert totals["USD"]["net_minor"] == 2000
    assert totals["INR"]["classification"] == "measured"
    stamps = [i["at"] for i in found["items"]]
    assert stamps == sorted(stamps, reverse=True)

    # Orders now count in the lead score.
    lead = await t.made("marketer", "GET", f"/leads/{asha['id']}", None)
    assert lead["rule"] == "lead-score@3"
    # A lead says who it is even without a name (the list falls back to the address).
    assert lead["email"] == asha["email"]
    assert lead["score"]["version"] == 3
    kinds = [f["kind"] for f in lead["facts"]]
    assert kinds.count("purchase") == 2  # at most two orders count
    assert "form_signup" in kinds
    r = await t.call("marketer", "GET", "/leads")
    assert r.json()[0]["contact_id"] == asha["id"]

    # Someone else's order is on nobody's timeline here; another organization sees none.
    kabir = await contact(t, email="kabir@travel.in")
    theirs = await t.made("marketer", "GET", f"/contacts/{kabir['id']}/timeline", None)
    assert [i["kind"] for i in theirs["items"]] == ["contact_added"]
    other = await team(client, test_db)
    r = await client.get(
        f"/api/v1/orgs/{other.org}/brands/{other.brand}/contacts/{asha['id']}/timeline",
        headers=auth(other.subs["owner"]),
    )
    assert r.status_code == 404
    for who in ("approver", "viewer"):
        assert (await t.call(who, "GET", f"/contacts/{asha['id']}/timeline")).status_code == 403


async def test_demo_orders_never_reach_a_live_contact(t: Team) -> None:
    r = await t.call("owner", "POST", "/orders/demo", {"days": 7})
    assert r.status_code == 200, r.text
    live = await contact(t, email="live@example.com")
    found = await t.made("marketer", "GET", f"/contacts/{live['id']}/timeline", None)
    assert [i["kind"] for i in found["items"]] == ["contact_added"]
