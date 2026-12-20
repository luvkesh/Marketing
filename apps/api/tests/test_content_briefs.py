"""Content briefs (backlog 4.1.1): versions of what a calendar entry's content must do,
approved by a person who did not write them, naming only usable approved claims."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def entry(t: Team, **fields: Any) -> dict[str, Any]:
    r = await t.plan(**fields)
    assert r.status_code == 201, r.text
    made: dict[str, Any] = r.json()
    return made


async def claim(t: Team, text_: str, *, approve: bool = True, **fields: Any) -> str:
    body = {"claim_text": text_, "evidence": [{"kind": "internal_data", "ref": "audit.xlsx"}]}
    made = await t.made("marketer", "POST", "/claims", {**body, **fields})
    if approve:
        await t.made("marketer", "POST", f"/claims/{made['id']}/submit", None)
        await t.made("approver", "POST", f"/claims/{made['id']}/decision", {"action": "approve"})
    claim_id: str = made["id"]
    return claim_id


async def brief(t: Team, who: str = "marketer", **body: Any) -> Response:
    return await t.call(who, "POST", "/briefs", body)


async def move(
    t: Team, who: str, b: dict[str, Any], status: str, note: str | None = None
) -> Response:
    return await t.call(who, "POST", f"/briefs/{b['id']}/status", {"status": status, "note": note})


async def ready(t: Team, e: dict[str, Any], who: str = "marketer", **fields: Any) -> dict[str, Any]:
    """A brief for the entry with a key message, sent for review."""
    r = await brief(t, who, calendar_entry_id=e["id"], key_messages=["Book early"], **fields)
    assert r.status_code == 201, r.text
    r = await move(t, who, r.json(), "in_review")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_a_brief_starts_from_its_entry_and_someone_else_approves_it(
    t: Team, test_db: DbHandles
) -> None:
    e = await entry(t, brief="Lead with the hill stations")
    good = await claim(t, "No hidden fees")
    r = await brief(t, calendar_entry_id=e["id"])
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["version"], b["status"], b["topic"], b["notes"]) == (
        1,
        "draft",
        "Monsoon hill-station guide",
        "Lead with the hill stations",
    )
    assert (b["objective_id"], b["kpi_key"], b["channel"], b["format"]) == (
        t.objective,
        "engaged_sessions",
        "instagram",
        "carousel",
    )
    assert problem(await move(t, "marketer", b, "in_review")) == (422, "brief_incomplete")

    r = await t.call(
        "marketer",
        "PATCH",
        f"/briefs/{b['id']}",
        {
            "key_messages": ["  Cool weather,   short trips ", "Book early"],
            "claim_ids": [good],
            "cta": "Plan your trip",
            "due_on": "2027-01-03",
        },
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["key_messages"] == ["Cool weather, short trips", "Book early"]
    assert [c["claim_text"] for c in b["claims"]] == ["No hidden fees"]
    assert b["topic"] == "Monsoon hill-station guide"  # untouched fields keep their value

    r = await move(t, "marketer", b, "in_review")
    assert r.status_code == 200, r.text
    edit = await t.call("marketer", "PATCH", f"/briefs/{b['id']}", {"cta": "Go"})
    assert problem(edit) == (409, "brief_not_draft")
    assert problem(await move(t, "marketer", b, "approved")) == (403, "forbidden")
    r = await move(t, "approver", b, "approved", "Good to go")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    assert r.json()["decision_note"] == "Good to go"
    assert r.json()["decided_by_id"] is not None

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        actions = (
            await s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(b["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert actions == [
        "content_brief.drafted",
        "content_brief.edited",
        "content_brief.submitted",
        "content_brief.approved",
    ]


async def test_the_writer_and_the_submitter_cannot_decide(t: Team) -> None:
    owned = await ready(t, await entry(t), "owner")  # owners may approve, but not their own
    assert problem(await move(t, "owner", owned, "approved")) == (403, "creator_cannot_approve")
    assert problem(await move(t, "owner", owned, "rejected", "no")) == (
        403,
        "creator_cannot_approve",
    )
    # The marketer writes; the owner sends it for review, so the owner cannot decide either.
    second = await entry(t, topic="Goa in the rain")
    r = await brief(t, calendar_entry_id=second["id"], key_messages=["Quiet beaches"])
    submitted = await move(t, "owner", r.json(), "in_review")
    assert submitted.status_code == 200, submitted.text
    assert problem(await move(t, "owner", r.json(), "approved")) == (403, "creator_cannot_approve")
    assert (await move(t, "approver", r.json(), "approved")).status_code == 200


async def test_a_brief_names_only_usable_approved_claims(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    e = await entry(t)  # planned for 2027-01-05 in the brand's time zone
    good = await claim(t, "No hidden fees")
    pending = await claim(t, "Lowest fares", approve=False)
    lapses = await claim(t, "Winter sale", valid_to="2027-01-04")
    later = await claim(t, "Spring sale", valid_from="2027-01-06")
    last_day = await claim(t, "New year sale", valid_to="2027-01-05")
    elsewhere = await team(client, test_db)
    foreign = await claim(elsewhere, "Another brand's claim")

    r = await brief(t, calendar_entry_id=e["id"], claim_ids=[good, pending, lapses, later, foreign])
    assert problem(r) == (422, "claim_not_usable")
    assert {(d["claim_id"], d["reason"]) for d in r.json()["detail"]} == {
        (pending, "not_approved"),
        (lapses, "expired"),
        (later, "not_yet_valid"),
        (foreign, "not_found"),
    }
    assert problem(await brief(t, calendar_entry_id=e["id"], claim_ids=[good, good])) == (
        422,
        "duplicate_claim",
    )
    b = await ready(t, e, claim_ids=[good, last_day])  # valid through the planned day
    assert [c["id"] for c in b["claims"]] == [good, last_day]

    # A claim retired while the brief waits for review stops the approval.
    retired = await t.call("approver", "POST", f"/claims/{good}/decision", {"action": "retire"})
    assert retired.status_code == 200, retired.text
    r = await move(t, "approver", b, "approved")
    assert problem(r) == (409, "claim_not_usable")
    assert r.json()["detail"] == [{"claim_id": good, "reason": "not_approved"}]


async def test_versions_supersede_and_one_is_open_at_a_time(t: Team) -> None:
    e = await entry(t)
    first = await ready(t, e, cta="Plan your trip")
    assert problem(await brief(t, calendar_entry_id=e["id"])) == (409, "brief_in_progress")
    assert problem(await move(t, "approver", first, "rejected")) == (422, "note_required")
    assert problem(await move(t, "approver", first, "draft")) == (422, "note_required")
    returned = await move(t, "approver", first, "draft", "Add the CTA's link")
    assert returned.json()["decision_note"] == "Add the CTA's link"
    taken_back = await move(t, "marketer", first, "in_review")
    assert taken_back.status_code == 200
    assert (await move(t, "marketer", first, "draft")).status_code == 200  # the author, no note
    await move(t, "marketer", first, "in_review")
    assert (await move(t, "approver", first, "approved")).status_code == 200

    r = await brief(t, calendar_entry_id=e["id"], based_on_id=first["id"], topic="Hill stations")
    assert r.status_code == 201, r.text
    second = r.json()
    assert (second["version"], second["based_on_id"], second["topic"]) == (
        2,
        first["id"],
        "Hill stations",
    )
    assert (second["key_messages"], second["cta"]) == (["Book early"], "Plan your trip")
    await move(t, "marketer", second, "in_review")
    assert (await move(t, "approver", second, "rejected", "Off brand")).status_code == 200
    third = await ready(t, e)
    assert (await move(t, "approver", third, "approved")).status_code == 200

    listed = await t.call("viewer", "GET", f"/briefs?calendar_entry_id={e['id']}")
    assert [(b["version"], b["status"]) for b in listed.json()] == [
        (3, "approved"),
        (2, "rejected"),
        (1, "superseded"),
    ]
    assert listed.json()[2]["superseded_by_id"] == third["id"]
    assert problem(await move(t, "approver", first, "approved")) == (409, "invalid_transition")
    other = await entry(t, topic="Goa in the rain")
    r = await brief(t, calendar_entry_id=other["id"], based_on_id=first["id"])
    assert problem(r) == (422, "other_entry")


async def test_fields_are_checked(t: Team) -> None:
    e = await entry(t)
    base = {"calendar_entry_id": e["id"]}
    for body, expected in (
        ({"due_on": "2027-01-06"}, (422, "due_after_planned")),
        ({"due_on": "2020-01-01"}, (422, "due_in_past")),
        ({"key_messages": ["   "]}, (422, "empty_key_message")),
        ({"key_messages": ["Book early", "book  EARLY"]}, (422, "duplicate_key_message")),
        ({"audience_segment_id": str(UUID(int=7))}, (422, "segment_not_found")),
        ({"topic": "  "}, (422, "topic_required")),
    ):
        assert problem(await brief(t, **base, **body)) == expected, body
    for body in ({"key_messages": ["x"] * 6}, {"status": "approved"}, {"cta": "x" * 201}):
        assert (await brief(t, **base, **body)).status_code == 422, body
    assert problem(await brief(t, calendar_entry_id=str(UUID(int=9)))) == (404, "not_found")
    await t.move(e, "cancelled", "Dropped")
    assert problem(await brief(t, **base)) == (409, "entry_cancelled")


async def test_roles_and_isolation(client: AsyncClient, t: Team) -> None:
    e = await entry(t)
    b = (await brief(t, calendar_entry_id=e["id"], key_messages=["Book early"])).json()
    assert (await brief(t, "viewer", calendar_entry_id=e["id"])).status_code == 403
    assert (await t.call("viewer", "GET", f"/briefs/{b['id']}")).status_code == 200
    assert problem(await move(t, "viewer", b, "in_review")) == (403, "forbidden")
    assert (await t.call("viewer", "PATCH", f"/briefs/{b['id']}", {"cta": "x"})).status_code == 403

    outsider = new_sub()
    org = await new_org(client, outsider)
    brands = await client.get(f"/api/v1/orgs/{org['id']}/brands", headers=auth(outsider))
    other = f"/api/v1/orgs/{org['id']}/brands/{brands.json()[0]['id']}"
    assert (
        await client.get(f"{other}/briefs/{b['id']}", headers=auth(outsider))
    ).status_code == 404
    r = await client.post(
        f"{other}/briefs", json={"calendar_entry_id": e["id"]}, headers=auth(outsider)
    )
    assert r.status_code == 404
    assert (await client.get(f"{other}/briefs", headers=auth(outsider))).json() == []


async def test_the_database_keeps_decided_briefs_fixed(t: Team, test_db: DbHandles) -> None:
    e = await entry(t)
    b = await ready(t, e)
    ctx = OrgContext(UUID(t.org), "system", None)
    for statement in (
        "UPDATE content_brief SET topic = 'x' WHERE id = :id",  # in review: content fixed
        "DELETE FROM content_brief WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as s:
                await s.execute(text(statement), {"id": b["id"]})
    await move(t, "approver", b, "approved")
    for statement in (
        "UPDATE content_brief SET cta = 'x' WHERE id = :id",
        "UPDATE content_brief SET status = 'draft', decided_at = NULL WHERE id = :id",
        "UPDATE content_brief SET decision_note = 'changed' WHERE id = :id",
        "UPDATE content_brief SET status = 'in_review' WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as s:
                await s.execute(text(statement), {"id": b["id"]})
