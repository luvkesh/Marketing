"""The brand-wide reads of "who can be reached" (the summary, counts, lists with
``reachable_on``/``unreachable_on`` and the CSV export) read consent once for the brand and
the do-not-contact list as one set. They must agree, contact by contact, with the state each
contact's own page shows (read per contact in Python), including lifted entries, another
organization's entries, opt-outs after opt-ins, ties on the consent time and sample contacts."""

import csv
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.contacts import export
from mos.core.ids import uuid7
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration

CHANNELS = ("email", "whatsapp")


def opt_in(channel: str = "email") -> dict[str, Any]:
    return {
        "channel": channel,
        "status": "opted_in",
        "method": "form",
        "evidence": "Sign-up box on the booking page",
        "notice_version": "privacy-2026-01",
    }


def opt_out(channel: str) -> dict[str, Any]:
    return {"channel": channel, "status": "opted_out", "method": "manual"}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def ok(t: Team, method: str, path: str, body: Any = None) -> Any:
    r = await t.call("owner", method, path, body)
    assert r.status_code in (200, 201), r.text
    return r.json()


async def add(t: Team, **body: Any) -> str:
    made = await ok(t, "POST", "/contacts", body)
    return str(made["id"])


async def seed(t: Team, other: Team, test_db: DbHandles) -> None:
    # Reachable on both.
    await add(
        t, email="both@example.com", phone="+919800000001", consent=[opt_in(), opt_in("whatsapp")]
    )
    # No consent; no phone.
    await add(t, email="quiet@example.com")
    # Opted in, then out (the opt-out also suppresses the address).
    later = await add(
        t, email="left@example.com", phone="+919800000002", consent=[opt_in("whatsapp")]
    )
    await ok(t, "POST", f"/contacts/{later}/consent", opt_out("whatsapp"))
    # Suppressed by hand, then lifted, then opted in again: reachable.
    back = await add(t, phone="+919800000003", consent=[opt_in("whatsapp")])
    await ok(t, "POST", f"/contacts/{back}/consent", opt_out("whatsapp"))
    (entry,) = [
        s
        for s in await ok(t, "GET", "/suppressions")
        if s["contact"] and s["contact"]["id"] == back
    ]
    await ok(
        t,
        "POST",
        f"/suppressions/{entry['id']}/lift",
        {"note": "She wrote again: STOP was a mistake"},
    )
    await ok(t, "POST", f"/contacts/{back}/consent", opt_in("whatsapp"))
    # Suppressed in force with a consent on record.
    await ok(
        t,
        "POST",
        "/suppressions",
        {"channel": "email", "address": "blocked@example.com", "note": "Asked by phone"},
    )
    await add(t, email="blocked@example.com", consent=[opt_in()])
    # Another organization's do-not-contact entry never blocks ours.
    await ok(
        other,
        "POST",
        "/suppressions",
        {"channel": "email", "address": "theirs@example.com", "note": "Their customer"},
    )
    await add(t, email="theirs@example.com", consent=[opt_in()])
    # Two events at the same moment, recorded together: the later id wins (an opt-in here).
    tie = await add(t, email="tie@example.com")
    when = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    # Ids made within one millisecond come in no order, so the later one is chosen here.
    first, later_id = sorted((uuid7(), uuid7()))
    async with test_db.owner_engine.begin() as conn:
        for event_id, status in ((first, "opted_out"), (later_id, "opted_in")):
            await conn.execute(
                text(
                    "INSERT INTO consent_event (id, organization_id, brand_id, contact_id,"
                    " channel, purpose, status, occurred_at, recorded_at, notice_version,"
                    " method, evidence) VALUES (:id, :org, :brand, :contact, 'email',"
                    " 'marketing', :status, :when, :when, 'privacy-2026-01', 'form',"
                    " 'Sign-up box')"
                ),
                {
                    "id": event_id,
                    "org": UUID(t.org),
                    "brand": UUID(t.brand),
                    "contact": UUID(tie),
                    "status": status,
                    "when": when,
                },
            )
    # A sample contact: counted apart, never in the live numbers.
    await add(t, email="sample@example.com", consent=[opt_in()], data_realm="demo")


async def test_brand_wide_reads_agree_with_each_contacts_state(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = await team(client, test_db)
    other = await team(client, test_db)
    await seed(t, other, test_db)

    everyone = await ok(t, "GET", "/contacts?limit=200")
    states = {}
    for row in everyone:
        one = await ok(t, "GET", f"/contacts/{row['id']}")
        states[row["id"]] = {c: one["channels"][c]["reachable"] for c in CHANNELS}
    realms = {row["id"]: row["data_realm"] for row in everyone}
    assert len(states) == 8

    for channel in CHANNELS:
        want = sorted(i for i, s in states.items() if s[channel])
        rest = sorted(i for i, s in states.items() if not s[channel])
        reach = await ok(t, "GET", f"/contacts?reachable_on={channel}&limit=200")
        assert sorted(r["id"] for r in reach) == want
        unreach = await ok(t, "GET", f"/contacts?unreachable_on={channel}&limit=200")
        assert sorted(r["id"] for r in unreach) == rest
        assert (await ok(t, "GET", f"/contacts/count?reachable_on={channel}"))["count"] == len(want)
        assert (await ok(t, "GET", f"/contacts/count?unreachable_on={channel}"))["count"] == len(
            rest
        )
    reachable_email = {i for i, s in states.items() if s["email"]}
    assert len(reachable_email) == 4  # both, theirs, tie, sample

    summary = await ok(t, "GET", "/contacts/summary")
    live = [i for i in states if realms[i] == "live"]
    demo = [i for i in states if realms[i] == "demo"]
    assert summary["total"] == len(live) == 7
    assert summary["reachable"] == {c: sum(states[i][c] for i in live) for c in CHANNELS}
    assert summary["demo"] == {
        "total": len(demo),
        "reachable": {c: sum(states[i][c] for i in demo) for c in CHANNELS},
        "tags": {},  # the sample contact here has no tags
    }
    assert summary["reachable"] == {"email": 3, "whatsapp": 2}

    # The export reads in batches; with batches of 2 every row still comes once, newest
    # first, with the same states.
    monkeypatch.setattr(export, "_BATCH", 2)
    r = await t.call("owner", "GET", "/contacts/export")
    assert r.status_code == 200, r.text
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert r.headers["x-contact-rows"] == str(len(everyone))
    by_address = {(row["email"] or None, row["phone"] or None): row for row in rows}
    assert len(by_address) == len(rows) == len(everyone)
    listed_order = [(c["email"], c["phone"]) for c in everyone]
    assert [(row["email"] or None, row["phone"] or None) for row in rows] == listed_order
    for c in everyone:
        row = by_address[(c["email"], c["phone"])]
        for channel in CHANNELS:
            assert (row[f"{channel}_status"] == "can be reached") is states[c["id"]][channel]

    r = await t.call("owner", "GET", "/contacts/export?reachable_on=email")
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert sorted(row["email"] for row in rows) == sorted(
        c["email"] for c in everyone if c["id"] in reachable_email
    )
