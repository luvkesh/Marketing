"""Contacts, consent and the suppression list over the API (backlog 6.5.1, 6.5.2): a contact
is reachable only with a recorded opt-in and an address not suppressed; an opt-out
suppresses the address for the whole organization; an import needs consent evidence per
row and never lifts a suppression; contacts are people's details, kept from other roles
and other organizations."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.contacts.models import Suppression
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration

OPT_IN = {
    "channel": "email",
    "status": "opted_in",
    "method": "form",
    "evidence": "Newsletter box on the checkout page",
    "notice_version": "privacy-2026-01",
}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def contact(t: Team, who: str = "marketer", **body: Any) -> dict[str, Any]:
    return await t.made(who, "POST", "/contacts", body)


async def many(t: Team, who: str, path: str) -> list[dict[str, Any]]:
    r = await t.call(who, "GET", path)
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def audit_rows(t: Team, test_db: DbHandles) -> list[AuditEvent]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent).where(AuditEvent.action.like("contacts.%")).order_by(AuditEvent.seq)
        )
        return list(rows)


async def test_a_contact_is_reachable_only_with_a_recorded_opt_in(t: Team) -> None:
    asha = await contact(
        t,
        email=" Asha.Rao@Example.COM ",
        name="Asha Rao",
        tags=["Newsletter", "Goa trips", "newsletter"],
        consent=[OPT_IN],
    )
    assert asha["email"] == "asha.rao@example.com"
    assert asha["tags"] == ["newsletter", "goa trips"]
    assert asha["channels"]["email"]["reachable"] is True
    assert asha["channels"]["email"]["consent"]["notice_version"] == "privacy-2026-01"
    assert asha["channels"]["whatsapp"] == {
        "reachable": False,
        "why": "no_address",
        "consent": None,
        "suppressed": None,
        "suppressed_by_person": False,
    }
    ravi = await contact(t, email="ravi@example.com", phone="98765 43210")
    assert ravi["phone"] == "+919876543210"
    assert ravi["channels"]["email"]["why"] == "no_consent"
    assert ravi["channels"]["whatsapp"]["why"] == "no_consent"

    reachable = await t.call("viewer", "GET", "/contacts?reachable_on=email")
    assert reachable.status_code == 403  # people's details: not for viewers
    reachable = await t.call("marketer", "GET", "/contacts?reachable_on=email")
    assert [c["id"] for c in reachable.json()] == [asha["id"]]
    listed = await t.call("owner", "GET", "/contacts")
    assert [c["id"] for c in listed.json()] == [ravi["id"], asha["id"]]
    tagged = await t.call("owner", "GET", "/contacts?tag=Goa%20Trips")
    assert [c["id"] for c in tagged.json()] == [asha["id"]]
    found = await t.call("owner", "GET", "/contacts?q=ASHA.RAO@example.com")
    assert [c["id"] for c in found.json()] == [asha["id"]]
    by_phone = await t.call("owner", "GET", "/contacts?q=%2B91%2098765%2043210")
    assert [c["id"] for c in by_phone.json()] == [ravi["id"]]
    summary = await t.made("marketer", "GET", "/contacts/summary", None)
    assert summary == {
        "total": 2,
        "reachable": {"email": 1, "whatsapp": 0},
        "tags": {"goa trips": 1, "newsletter": 1},
        "demo": {"total": 0, "reachable": {"email": 0, "whatsapp": 0}, "tags": {}},
    }

    # The same address again, in another case, is the same contact.
    again = await t.call("marketer", "POST", "/contacts", {"email": "ASHA.rao@example.com"})
    assert problem(again) == (409, "contact_exists")


async def test_an_opt_in_needs_its_notice_and_evidence(t: Team) -> None:
    ravi = await contact(t, email="ravi@example.com")
    path = f"/contacts/{ravi['id']}/consent"
    for missing in ({"evidence": ""}, {"notice_version": None}):
        r = await t.call("marketer", "POST", path, {**OPT_IN, **missing})
        assert problem(r) == (422, "consent_evidence_required")
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = await t.call("marketer", "POST", path, {**OPT_IN, "occurred_at": future})
    assert problem(r) == (422, "consent_in_future")
    r = await t.call("marketer", "POST", path, {**OPT_IN, "channel": "whatsapp"})
    assert problem(r) == (409, "no_address")
    r = await t.call("marketer", "POST", path, {**OPT_IN, "method": "import"})
    assert r.status_code == 422  # imports record their own consent
    r = await t.call("marketer", "POST", "/contacts", {"email": "Ravi <r@example.com>"})
    assert problem(r) == (422, "invalid_email")
    r = await t.call("marketer", "POST", "/contacts", {"phone": "12345"})
    assert problem(r) == (422, "invalid_phone")
    r = await t.call("marketer", "POST", "/contacts", {"name": "No address"})
    assert problem(r) == (422, "address_required")

    when = "2026-02-01T09:00:00+05:30"
    done = await t.made("marketer", "POST", path, {**OPT_IN, "occurred_at": when})
    assert done["channels"]["email"]["reachable"] is True
    assert done["history"][0]["occurred_at"] == "2026-02-01T03:30:00Z"
    assert done["history"][0]["method"] == "form"


async def test_an_opt_out_suppresses_the_address_in_every_brand(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    asha = await contact(t, email="asha@example.com", phone="+919876543210", consent=[OPT_IN])
    path = f"/contacts/{asha['id']}/consent"
    out = await t.made(
        "marketer",
        "POST",
        path,
        {"channel": "email", "status": "opted_out", "method": "manual"},
    )
    assert out["channels"]["email"]["why"] == "suppressed"
    assert out["channels"]["email"]["suppressed"] == "unsubscribe"
    assert [e["status"] for e in out["history"]] == ["opted_out", "opted_in"]
    # WhatsApp is another channel: the phone number is not suppressed.
    assert out["channels"]["whatsapp"]["why"] == "no_consent"

    # A later opt-in does not lift the suppression.
    again = await t.made("marketer", "POST", path, OPT_IN)
    assert again["channels"]["email"]["why"] == "suppressed"
    assert again["history"][0]["status"] == "opted_in"

    # Another brand of the organization cannot mail it either.
    second = await client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    assert second.status_code == 201, second.text
    other = f"/api/v1/orgs/{t.org}/brands/{second.json()['id']}"
    made = await client.post(
        f"{other}/contacts",
        json={"email": "Asha@example.com", "consent": [OPT_IN]},
        headers=auth(t.subs["owner"]),
    )
    assert made.status_code == 201, made.text
    assert made.json()["channels"]["email"]["why"] == "suppressed"

    listed = await many(t, "marketer", "/suppressions")
    assert [(s["channel"], s["reason"]) for s in listed] == [("email", "unsubscribe")]
    assert listed[0]["contact"]["id"] == asha["id"]
    assert listed[0]["source"] == "opt-out recorded (manual)"
    # Seen from the second brand, with that brand's own contact for the address.
    from_second = await client.get(f"{other}/suppressions", headers=auth(t.subs["owner"]))
    assert from_second.json()[0]["contact"]["email"] == "asha@example.com"
    assert from_second.json()[0]["contact"]["id"] == made.json()["id"]

    events = await audit_rows(t, test_db)
    assert [e.action for e in events] == [
        "contacts.contact_added",
        "contacts.consent_recorded",
        "contacts.consent_recorded",
        "contacts.suppressed",
        "contacts.consent_recorded",
        "contacts.contact_added",
        "contacts.consent_recorded",
    ]
    # Audit events never hold an address.
    assert "@" not in json.dumps([e.data for e in events])
    assert "9876543210" not in json.dumps([e.data for e in events])


async def test_a_person_suppresses_an_address_by_hand(t: Team) -> None:
    r = await t.call(
        "marketer",
        "POST",
        "/suppressions",
        {"channel": "whatsapp", "address": "098765 43210", "note": "Asked by phone to stop"},
    )
    assert r.status_code == 201, r.text
    assert r.json() == {"added": True}
    again = await t.made(
        "owner",
        "POST",
        "/suppressions",
        {"channel": "whatsapp", "address": "+91 98765 43210", "note": "Twice"},
    )
    assert again == {"added": False}
    bad = await t.call(
        "marketer",
        "POST",
        "/suppressions",
        {"channel": "email", "address": "nope", "note": "x"},
    )
    assert problem(bad) == (422, "invalid_email")
    listed = await many(t, "owner", "/suppressions")
    assert [(s["channel"], s["reason"], s["contact"]) for s in listed] == [
        ("whatsapp", "manual", None)
    ]
    # A contact added later with that number is suppressed on WhatsApp, not on email.
    later = await contact(
        t,
        email="meera@example.com",
        phone="+919876543210",
        consent=[OPT_IN, {**OPT_IN, "channel": "whatsapp"}],
    )
    assert later["channels"]["whatsapp"]["why"] == "suppressed"
    assert later["channels"]["whatsapp"]["suppressed"] == "manual"
    assert later["channels"]["email"]["reachable"] is True
    r = await t.call(
        "approver", "POST", "/suppressions", {"channel": "email", "address": "a@b.co", "note": "n"}
    )
    assert r.status_code == 403


async def test_a_person_lifts_a_stop_sent_by_mistake_with_a_note_of_proof(
    t: Team, test_db: DbHandles
) -> None:
    """Owner 2026-12-23: a customer who sent STOP by mistake can be taken off the
    do-not-contact list with a note of proof. The entry is kept; consent is unchanged."""
    asha = await contact(t, phone="+919845012345", consent=[{**OPT_IN, "channel": "whatsapp"}])
    r = await t.call(
        "marketer",
        "POST",
        f"/contacts/{asha['id']}/consent",
        {"channel": "whatsapp", "status": "opted_out", "method": "manual"},
    )
    assert r.status_code in (200, 201), r.text
    (entry,) = await many(t, "owner", "/suppressions")
    path = f"/suppressions/{entry['id']}/lift"

    short = await t.call("marketer", "POST", path, {"note": "oops"})
    assert short.status_code == 422
    assert (
        await t.call("approver", "POST", path, {"note": "She wrote again to book"})
    ).status_code == 403

    proof = "Asha wrote on 23 Dec: STOP was a mistake, please keep sending offers"
    lifted = await t.made("marketer", "POST", path, {"note": proof})
    assert lifted["id"] == entry["id"]
    assert await many(t, "owner", "/suppressions") == []
    assert problem(await t.call("owner", "POST", path, {"note": proof})) == (409, "already_lifted")
    # Off the list, but her last word is still "stop": marketing waits for her to agree again.
    now = await t.made("owner", "GET", f"/contacts/{asha['id']}", None)
    assert now["channels"]["whatsapp"]["suppressed"] is None
    assert now["channels"]["whatsapp"]["reachable"] is False
    assert now["channels"]["whatsapp"]["why"] == "opted_out"
    # She can be put on the list again later; the lifted entry stays as a record.
    again = await t.made(
        "owner",
        "POST",
        "/suppressions",
        {"channel": "whatsapp", "address": "+91 98450 12345", "note": "Asked again to stop"},
    )
    assert again == {"added": True}
    async with test_db.owner_engine.connect() as conn:
        notes = (
            await conn.execute(
                select(Suppression.lift_note).where(Suppression.organization_id == UUID(t.org))
            )
        ).scalars()
        assert sorted(n or "" for n in notes) == ["", proof]
    lifts = [e for e in await audit_rows(t, test_db) if e.action == "contacts.suppression_lifted"]
    assert [e.data["reason"] for e in lifts] == ["whatsapp_opt_out"]


async def test_a_bounce_or_a_spam_complaint_stays_on_the_list(t: Team, test_db: DbHandles) -> None:
    await t.made(
        "owner",
        "POST",
        "/suppressions",
        {"channel": "email", "address": "gone@example.com", "note": "Bounced"},
    )
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(Suppression)
            .where(Suppression.organization_id == UUID(t.org))
            .values(reason="hard_bounce")
        )
    (entry,) = await many(t, "owner", "/suppressions")
    r = await t.call(
        "owner", "POST", f"/suppressions/{entry['id']}/lift", {"note": "The customer says it works"}
    )
    assert problem(r) == (409, "not_liftable")
    other = f"/suppressions/{uuid4()}/lift"
    assert problem(await t.call("owner", "POST", other, {"note": "No such entry at all"}))[0] == 404


HEADER = "Email,Phone,Name,Tags,email_opt_in_at,whatsapp_opt_in_at,consent_evidence,notice_version"
CSV = f"""{HEADER},Shoe size
asha@example.com,,Asha,vip;goa,2026-01-10,,Checkout box,,9
ravi@example.com,+91 98765 43210,Ravi,,2026-01-11,2026-01-11T10:00:00+05:30,Event sign-up sheet,,8
meera@example.com,,Meera,"bulk, test",2026-01-12,,,,7
not-an-address,,Broken,,,,,,6
,,Nobody,,,,,,5
ASHA@example.com,,,beach,,,,,4
kiran@example.com,,Kiran,,2026-01-13,,Old list,,3
"""


async def test_an_import_needs_consent_evidence_per_row(t: Team, test_db: DbHandles) -> None:
    await t.made(
        "marketer",
        "POST",
        "/suppressions",
        {"channel": "email", "address": "kiran@example.com", "note": "Complained by email"},
    )
    body = {"csv": CSV, "notice_version": "privacy-2026-01", "tags": ["Imported Jan"]}
    result = await t.made("marketer", "POST", "/contacts/import", body)
    assert {k: v for k, v in result.items() if k != "import_id"} == {
        "rows": 7,
        "created": 4,
        # The second Asha row adds a tag to the contact the first one made.
        "updated": 0,
        "unchanged": 0,
        # ...so that row is counted as repeated: 4 + 0 + 0 + 1 + 2 skipped = 7 rows.
        "repeated": 1,
        "consented": {"email": 3, "whatsapp": 1},
        "without_evidence": 1,
        "suppressed": 1,
        "invalid": [
            {"line": 5, "reason": "that is not a plain email address"},
            {"line": 6, "reason": "the row has no email address or phone number"},
        ],
        "invalid_count": 2,
        "ignored_columns": ["Shoe size"],
    }
    listed = {c["email"]: c for c in await many(t, "owner", "/contacts")}
    assert set(listed) == {
        "asha@example.com",
        "ravi@example.com",
        "meera@example.com",
        "kiran@example.com",
    }
    asha = listed["asha@example.com"]
    assert asha["tags"] == ["vip", "goa", "imported jan", "beach"]
    # Commas separate tags too, as the app's tag boxes say.
    assert listed["meera@example.com"]["tags"] == ["bulk", "test", "imported jan"]
    assert asha["source"] == "import"
    assert asha["channels"]["email"]["reachable"] is True
    assert asha["channels"]["email"]["consent"]["method"] == "import"
    assert asha["channels"]["email"]["consent"]["source_ref"] == f"import:{result['import_id']}"
    # A date without a zone is the brand's day: midnight in Asia/Kolkata, not in UTC.
    opted_at = datetime.fromisoformat(asha["channels"]["email"]["consent"]["occurred_at"])
    assert opted_at == datetime(2026, 1, 9, 18, 30, tzinfo=UTC)
    assert listed["ravi@example.com"]["channels"]["whatsapp"]["reachable"] is True
    # An opt-in date without evidence imports the contact, who cannot be reached.
    assert listed["meera@example.com"]["channels"]["email"]["why"] == "no_consent"
    # A suppressed address in a later import stays suppressed (6.5.2).
    assert listed["kiran@example.com"]["channels"]["email"]["why"] == "suppressed"

    # The same file again changes nothing.
    again = await t.made("marketer", "POST", "/contacts/import", body)
    counts = (again["created"], again["updated"], again["unchanged"], again["repeated"])
    assert counts == (0, 0, 4, 1)
    assert again["consented"] == {"email": 0, "whatsapp": 0}
    detail = await t.made("owner", "GET", f"/contacts/{asha['id']}", None)
    assert len(detail["history"]) == 1

    # A file with new evidence for Meera, and a row giving Ravi another phone number.
    more = (
        "email,phone,email_opt_in_at,consent_evidence\n"
        "meera@example.com,,2026-01-20,Confirmed by double opt-in\n"
        "ravi@example.com,+91 90000 00000,,\n"
    )
    third = await t.made(
        "marketer", "POST", "/contacts/import", {"csv": more, "notice_version": "privacy-2026-01"}
    )
    assert (third["created"], third["updated"]) == (0, 1)
    assert third["invalid"] == [
        {"line": 3, "reason": "it gives another address for a contact the brand already has"}
    ]
    meera = await t.made("owner", "GET", f"/contacts/{listed['meera@example.com']['id']}", None)
    assert meera["channels"]["email"]["reachable"] is True

    imported = [e for e in await audit_rows(t, test_db) if e.action == "contacts.imported"]
    assert [e.data["created"] for e in imported] == [4, 0, 0]
    assert "@" not in json.dumps([e.data for e in imported])


async def test_importing_the_apps_own_export_changes_nothing(t: Team) -> None:
    """The export is importable again: an opt-in already current on a channel is not recorded
    a second time, however it was recorded and with whatever evidence the file gives."""
    csv = (
        "email,phone,name,email_opt_in_at,consent_evidence\n"
        "asha@example.com,+91 98765 43210,Asha,2026-01-10T10:15:30.250000+05:30,Newsletter box\n"
    )
    first = await t.made(
        "marketer", "POST", "/contacts/import", {"csv": csv, "notice_version": "privacy-2026-01"}
    )
    assert first["consented"] == {"email": 1, "whatsapp": 0}
    (asha,) = await many(t, "owner", "/contacts")
    await t.made(
        "marketer",
        "POST",
        f"/contacts/{asha['id']}/consent",
        {**OPT_IN, "channel": "whatsapp", "method": "manual", "evidence": "Said yes on phone"},
    )
    r = await t.call("owner", "GET", "/contacts/export")
    assert r.status_code == 200, r.text
    again = await t.made(
        "marketer", "POST", "/contacts/import", {"csv": r.text, "notice_version": "privacy-2026-01"}
    )
    assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 1)
    assert again["consented"] == {"email": 0, "whatsapp": 0}
    detail = await t.made("owner", "GET", f"/contacts/{asha['id']}", None)
    assert sorted((e["channel"], e["method"]) for e in detail["history"]) == [
        ("email", "import"),
        ("whatsapp", "manual"),
    ]

    # A newer opt-in date in a file is still recorded.
    newer = "email,email_opt_in_at,consent_evidence\nasha@example.com,2026-02-01,Re-confirmed\n"
    third = await t.made(
        "marketer", "POST", "/contacts/import", {"csv": newer, "notice_version": "privacy-2026-01"}
    )
    assert third["consented"] == {"email": 1, "whatsapp": 0}


async def test_a_file_without_an_address_column_or_too_big_is_refused(t: Team) -> None:
    r = await t.call("marketer", "POST", "/contacts/import", {"csv": "name\nAsha\n"})
    assert problem(r) == (422, "address_column_required")
    big = "email\n" + "".join(f"p{i}@example.com\n" for i in range(10_001))
    r = await t.call("marketer", "POST", "/contacts/import", {"csv": big})
    assert problem(r) == (413, "too_many_rows")
    r = await t.call("viewer", "POST", "/contacts/import", {"csv": "email\na@b.co\n"})
    assert r.status_code == 403


async def test_name_and_tags_change_and_addresses_do_not(t: Team, test_db: DbHandles) -> None:
    asha = await contact(t, email="asha@example.com", tags=["a"])
    changed = await t.made(
        "marketer", "PATCH", f"/contacts/{asha['id']}", {"name": " Asha  Rao ", "tags": ["B"]}
    )
    assert (changed["name"], changed["tags"]) == ("Asha Rao", ["b"])
    events = [e.action for e in await audit_rows(t, test_db)]
    assert events == ["contacts.contact_added", "contacts.contact_updated"]

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        # The app may add a missing phone number, never change an address.
        await session.execute(
            text(
                "UPDATE contact SET phone = '+919876543210', phone_hash = repeat('a', 64) "
                "WHERE id = :id"
            ),
            {"id": asha["id"]},
        )
    for statement in (
        "UPDATE contact SET email = 'other@example.com' WHERE id = :id",
        "DELETE FROM contact WHERE id = :id",
        "UPDATE consent_event SET status = 'opted_in' WHERE contact_id = :id",
        "DELETE FROM suppression",
        "INSERT INTO consent_event (id, organization_id, brand_id, contact_id, channel, "
        "purpose, status, occurred_at, method, evidence) SELECT gen_random_uuid(), "
        "organization_id, brand_id, id, 'email', 'marketing', 'opted_in', now(), 'manual', "
        "'' FROM contact WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": asha["id"]})


async def test_other_organizations_never_see_a_contact(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    asha = await contact(t, email="asha@example.com", consent=[OPT_IN])
    other = await team(client, test_db)
    r = await client.get(
        f"/api/v1/orgs/{other.org}/brands/{other.brand}/contacts/{asha['id']}",
        headers=auth(other.subs["owner"]),
    )
    assert r.status_code == 404
    # The same address in another organization is its own contact, not suppressed by ours.
    await t.made(
        "marketer",
        "POST",
        f"/contacts/{asha['id']}/consent",
        {"channel": "email", "status": "opted_out", "method": "manual"},
    )
    theirs = await other.made(
        "marketer", "POST", "/contacts", {"email": "asha@example.com", "consent": [OPT_IN]}
    )
    assert theirs["channels"]["email"]["reachable"] is True
    assert await many(other, "owner", "/suppressions") == []
    for who in ("approver", "viewer"):
        r = await t.call(who, "GET", f"/contacts/{asha['id']}")
        assert r.status_code == 403


async def test_a_sample_import_never_changes_a_real_contact_nor_the_other_way(t: Team) -> None:
    """tester-e #3 and #4 (rule 8): rows only change contacts of their own realm, and the
    list and its count follow the same realm choice as the summary."""
    real = await contact(t, phone="98000 00003", name="Real person")
    sample = await contact(t, email="a5@demo.test", data_realm="demo")
    opt_in = "whatsapp_opt_in_at,consent_evidence"
    demo_csv = f"phone,tags,{opt_in}\n+919800000003,sample,2026-12-03,sample form\n"
    body = {"csv": demo_csv, "notice_version": "privacy-2026-01", "data_realm": "demo"}
    result = await t.made("marketer", "POST", "/contacts/import", body)
    assert (result["created"], result["updated"], result["consented"]["whatsapp"]) == (0, 0, 0)
    assert result["invalid"] == [
        {"line": 2, "reason": "a real contact has this address, and sample contacts never "
         "change real ones"}
    ]  # fmt: skip
    after = await t.made("owner", "GET", f"/contacts/{real['id']}", None)
    assert after["tags"] == []
    assert after["channels"]["whatsapp"]["reachable"] is False
    # A real import over a sample contact does not put a real person's consent in the
    # sample realm, nor make the sample contact real.
    live_csv = "email,email_opt_in_at,consent_evidence\na5@demo.test,2026-12-03,form\n"
    body = {"csv": live_csv, "notice_version": "privacy-2026-01"}
    result = await t.made("marketer", "POST", "/contacts/import", body)
    assert (result["updated"], result["consented"]["email"]) == (0, 0)
    assert result["invalid"][0]["reason"].startswith("a sample contact has this address")
    kept = await t.made("owner", "GET", f"/contacts/{sample['id']}", None)
    assert (kept["data_realm"], kept["channels"]["email"]["reachable"]) == ("demo", False)

    # The list and its count can follow the summary's realm.
    summary = await t.made("owner", "GET", "/contacts/summary", None)
    assert (summary["total"], summary["demo"]["total"]) == (1, 1)
    live = await many(t, "owner", "/contacts?data_realm=live")
    demo = await many(t, "owner", "/contacts?data_realm=demo")
    assert ([c["id"] for c in live], [c["id"] for c in demo]) == ([real["id"]], [sample["id"]])
    assert len(await many(t, "owner", "/contacts")) == 2
    counted = await t.made("owner", "GET", "/contacts/count?data_realm=live", None)
    assert counted == {"count": summary["total"]}
