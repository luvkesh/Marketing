"""Lead Hunter part 1 (owner, 2026-12-28): leads found in code among the people who already
talk to the brand (``buying-signal@1``), staged by ``lead-stage@1`` until a person stages
them, checked by people, kept apart by data realm and by organization."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.community.models import CommunityComment
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.leads import api as leads_api
from mos.leads import hunter, signals, stages
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_whatsapp_inbox import inbox_of, read

NOW = datetime(2027, 3, 1, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "strength", "first"),
    [
        ("How much is the Kerala package for two?", "buying", "how much"),
        ("Bhai kitne ka hai ye trip?", "buying", "kitne ka"),
        ("इस टूर की कीमत क्या है?", "buying", "कीमत"),
        ("Do you have fares to Shimla this weekend?", "buying", "do you have"),
        ("Interested! Please share details", "interest", "interested"),
        ("DM me", "interest", "dm me"),
        ("We went early in order to see the sunrise", None, None),
        ("Not interested, what is the price anyway", None, None),
        ("STOP", None, None),
        ("Lovely photo 😍", None, None),
        ("Facebook memories", None, None),
    ],
)
def test_buying_words_are_found_in_english_hinglish_and_hindi(
    text: str, strength: str | None, first: str | None
) -> None:
    found = signals.read(text)
    if strength is None:
        assert found is None
        return
    assert found is not None
    assert found.strength == strength
    assert found.matched[0] == first


def facts(**over: Any) -> stages.Facts:
    base: dict[str, Any] = {
        "signal_kinds": frozenset({"buying_words"}),
        "need": None,
        "timing": "unknown",
        "budget": "unknown",
        "reachable": True,
        "bought_at": None,
        "first_seen_at": NOW,
    }
    return stages.Facts(**{**base, **over})


def test_the_stage_rule() -> None:
    assert stages.decide(facts(signal_kinds=frozenset({"interest_words"}))).stage == "watching"
    asked = stages.decide(facts())
    assert asked.stage == "checking"
    assert "what they need and when they want it" in asked.reason
    ready = facts(need="Trip for two", timing="this_month", budget="fits")
    assert stages.decide(ready).stage == "ready"
    # Ready needs a way to reach them, and a budget that is not too low.
    assert stages.decide(facts(need="x", timing="now", reachable=False)).stage == "checking"
    assert stages.decide(facts(need="x", timing="now", budget="too_low")).stage == "lost"
    assert stages.decide(facts(timing="later", need="x")).stage == "checking"
    # Bought after being seen: won. An order from before they were a lead is not.
    assert stages.decide(facts(bought_at=NOW + timedelta(days=1))).stage == "won"
    assert stages.decide(facts(bought_at=NOW - timedelta(days=1))).stage == "checking"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def comment_like(
    t: Team, test_db: DbHandles, like: dict[str, Any], *, channel: str, author: str, text: str
) -> UUID:
    """A comment on another channel, stored as the platforms' reads store them."""
    async with tenant_session(system(t), test_db.app_maker) as session:
        model = await session.get(CommunityComment, UUID(like["id"]))
        assert model is not None
        row = CommunityComment(
            id=uuid7(),
            organization_id=model.organization_id,
            brand_id=model.brand_id,
            integration_account_id=model.integration_account_id,
            channel=channel,
            post_ref="post-1",
            publication_id=None,
            platform_comment_id=f"c-{uuid4().hex}",
            author_ref=author,
            author_name=author.removeprefix("ig-").title(),
            text=text,
            commented_at=datetime.now(UTC),
            sync_run_id=model.sync_run_id,
            data_realm=model.data_realm,
            status="new",
        )
        session.add(row)
        await session.commit()
        return row.id


def by_name(listed: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {lead["display_name"]: lead for lead in listed["leads"]}


@pytest.mark.integration
async def test_leads_are_found_checked_and_staged(t: Team, test_db: DbHandles) -> None:
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    messages = await inbox_of(t)
    asha = messages["Do you have fares to Shimla this weekend?"]

    # People's details: viewers and approvers neither list nor hunt.
    assert problem(await t.call("viewer", "GET", "/lead-hunter/leads")) == (403, "forbidden")
    assert problem(await t.call("approver", "POST", "/lead-hunter/hunts")) == (403, "forbidden")

    await comment_like(
        t, test_db, asha, channel="instagram", author="ig-meera", text="How much for 2 people?"
    )
    await comment_like(t, test_db, asha, channel="instagram", author="ig-kabir", text="Interested")
    await comment_like(t, test_db, asha, channel="instagram", author="ig-zoya", text="Lovely!")

    run = await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    assert (run["found"], run["rule"]) == (3, signals.RULE)
    # The twin's messages are sample data: listed only in their own realm.
    realm = asha["data_realm"]
    assert realm != "live"
    assert (await t.made("marketer", "GET", "/lead-hunter/leads", None))["leads"] == []
    in_realm = f"/lead-hunter/leads?realm={realm}"
    listed = await t.made("marketer", "GET", in_realm, None)
    leads = by_name(listed)
    # Ravi's STOP and Zoya's compliment are not leads.
    assert set(leads) == {"Asha", "Meera", "Kabir"}
    assert leads["Asha"]["stage"] == "checking"
    assert leads["Asha"]["contact_id"] == asha["contact_id"]
    assert leads["Meera"]["stage"] == "checking"
    assert leads["Kabir"]["stage"] == "watching"
    assert listed["counts"][realm]["checking"] == 2
    assert leads["Meera"]["last_excerpt"] == "How much for 2 people?"
    assert listed["last_hunt"]["id"] == run["id"]

    # A second hunt starts where the first stopped: nothing new, nothing doubled.
    again = await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    assert (again["read"], again["found"]) == (0, 0)
    await comment_like(
        t, test_db, asha, channel="instagram", author="ig-kabir", text="What are the rates?"
    )
    third = await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    assert (third["read"], third["found"], third["updated"]) == (1, 0, 1)
    kabir = by_name(await t.made("marketer", "GET", in_realm, None))["Kabir"]
    assert (kabir["stage"], kabir["signals"]) == ("checking", 2)

    # Checking Asha: she needs it this month, the budget fits, she wrote on WhatsApp.
    lead_path = f"/lead-hunter/leads/{leads['Asha']['id']}"
    checked = await t.made(
        "marketer",
        "PATCH",
        lead_path,
        {"need": "Shimla weekend for two", "timing": "this_month", "budget": "fits"},
    )
    assert (checked["stage"], checked["stage_by"]) == ("ready", "rule")
    assert checked["recent_signals"][0]["matched"][0] == "do you have"
    assert checked["recent_signals"][0]["excerpt"] == "Do you have fares to Shimla this weekend?"

    # A person's stage stays until they hand it back.
    lost = await t.made(
        "marketer", "PATCH", lead_path, {"stage": "lost", "stage_note": "Went with a friend"}
    )
    assert (lost["stage"], lost["stage_by"], lost["stage_reason"]) == (
        "lost",
        "person",
        "Went with a friend",
    )
    still = await t.made("marketer", "PATCH", lead_path, {"timing": "now"})
    assert still["stage"] == "lost"
    back = await t.made("marketer", "PATCH", lead_path, {"stage": "auto"})
    assert (back["stage"], back["stage_by"]) == ("ready", "rule")
    # Booked comes from a booked call, never typed.
    assert (await t.call("marketer", "PATCH", lead_path, {"stage": "booked"})).status_code == 422

    async with tenant_session(system(t), test_db.app_maker) as session:
        actions = set(
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.organization_id == UUID(t.org))
            )
        )
    assert {"lead_hunt.ran", "lead.updated"} <= actions


@pytest.mark.integration
async def test_signups_hand_additions_and_notes_make_leads(t: Team, test_db: DbHandles) -> None:
    now = datetime.now(UTC)
    signup = {
        "channel": "email",
        "status": "opted_in",
        "method": "form",
        "evidence": "Newsletter box on the trips page",
        "notice_version": "privacy-2026-01",
        "occurred_at": now.isoformat(),
    }
    nisha = await t.made(
        "marketer",
        "POST",
        "/contacts",
        {"email": "nisha@example.com", "name": "Nisha", "consent": [signup]},
    )
    walk_in = await t.made("marketer", "POST", "/contacts", {"email": "walkin@example.com"})
    await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    leads = by_name(await t.made("marketer", "GET", "/lead-hunter/leads", None))
    assert leads["Nisha"]["contact_id"] == nisha["id"]
    assert leads["Nisha"]["stage"] == "checking"
    assert "walkin@example.com" not in leads

    added = await t.made(
        "marketer",
        "POST",
        "/lead-hunter/leads",
        {"contact_id": walk_in["id"], "note": "Asked about Goa at the counter"},
    )
    assert (added["stage"], added["recent_signals"][0]["kind"]) == ("checking", "person")
    # Adding them again keeps the one lead.
    again = await t.made("marketer", "POST", "/lead-hunter/leads", {"contact_id": walk_in["id"]})
    assert again["id"] == added["id"]

    # First Hello's note after it answers a message is one more signal.
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    stop = (await inbox_of(t))["STOP"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        lead = await leads_api.note_signal(
            session,
            system(t),
            UUID(t.brand),
            comment_id=UUID(stop["id"]),
            reason="Asked whether the Goa trip has seats",
            now=now,
        )
        await session.commit()
    noted = await t.made("marketer", "GET", f"/lead-hunter/leads/{lead.id}", None)
    assert noted["recent_signals"][0]["kind"] == "reply_note"
    assert noted["stage"] == "checking"

    # A finished quiz or an ad's lead form, about a contact: kept once per source.
    response_id = uuid4()
    async with tenant_session(system(t), test_db.app_maker) as session:
        for _ in range(2):
            quiz = await leads_api.note_contact_signal(
                session,
                system(t),
                UUID(t.brand),
                contact_id=UUID(walk_in["id"]),
                kind="quiz_completed",
                source_id=response_id,
                reason="Result: beach holiday",
                now=now,
            )
        await session.commit()
    assert quiz.id == UUID(added["id"])
    quizzed = await t.made("marketer", "GET", f"/lead-hunter/leads/{quiz.id}", None)
    assert [s["kind"] for s in quizzed["recent_signals"]].count("quiz_completed") == 1
    assert quizzed["signals"] == 2


@pytest.mark.integration
async def test_leads_stay_in_their_organization(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    other = await team(client, test_db)
    walk_in = await t.made("marketer", "POST", "/contacts", {"email": "a@example.com"})
    lead = await t.made("marketer", "POST", "/lead-hunter/leads", {"contact_id": walk_in["id"]})
    path = f"/lead-hunter/leads/{lead['id']}"
    assert (await other.call("owner", "GET", path)).status_code == 404
    assert (await other.call("owner", "PATCH", path, {"need": "x"})).status_code == 404
    assert (await other.made("owner", "GET", "/lead-hunter/leads", None))["leads"] == []
    # Another organization's contact cannot be added, nor its member made the lead's owner.
    theirs = await other.made("marketer", "POST", "/contacts", {"email": "b@example.com"})
    assert (
        await t.call("marketer", "POST", "/lead-hunter/leads", {"contact_id": theirs["id"]})
    ).status_code == 404
    stranger = (await client.get("/api/v1/me", headers=auth(other.subs["owner"]))).json()["id"]
    r = await t.call("marketer", "PATCH", path, {"owner_id": stranger})
    assert problem(r) == (422, "not_a_member")


@pytest.mark.integration
async def test_follow_ups_come_due_and_alert_once(t: Team, test_db: DbHandles) -> None:
    walk_in = await t.made("marketer", "POST", "/contacts", {"email": "f@example.com"})
    lead = await t.made("marketer", "POST", "/lead-hunter/leads", {"contact_id": walk_in["id"]})
    path = f"/lead-hunter/leads/{lead['id']}"
    # A note needs a time, and a time needs its zone.
    r = await t.call("marketer", "PATCH", path, {"follow_up_note": "Send the Goa prices"})
    assert problem(r) == (422, "follow_up_time_required")
    r = await t.call("marketer", "PATCH", path, {"follow_up_at": "2027-01-05T10:00:00"})
    assert problem(r) == (422, "time_zone_required")

    soon = datetime.now(UTC) + timedelta(hours=2)
    later = await t.made(
        "marketer",
        "PATCH",
        path,
        {"follow_up_at": soon.isoformat(), "follow_up_note": "Send the Goa prices"},
    )
    assert later["follow_up_note"] == "Send the Goa prices"
    listed = await t.made("marketer", "GET", "/lead-hunter/leads?due=true", None)
    assert (listed["leads"], listed["due"]) == ([], {})

    async with tenant_session(system(t), test_db.app_maker) as session:
        # Nothing new in the last day and nothing due yet: the scheduled job skips it.
        assert UUID(t.org) not in await hunter.due_orgs(session)
        nothing = await hunter.round_(session, system(t), datetime.now(UTC))
        assert nothing.alerted == 0
        # Two hours later the follow-up is due: the marketer and owner (who manage contacts)
        # get one alert each, and the next pass sends none again.
        first = await hunter.round_(session, system(t), soon + timedelta(minutes=1))
        again = await hunter.round_(session, system(t), soon + timedelta(minutes=16))
        await session.commit()
    assert first.alerted >= 2
    assert again.alerted == 0

    # A follow-up already due brings the organization into the scheduled job.
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    await t.made("marketer", "PATCH", path, {"follow_up_at": past})
    due_now = await t.made("marketer", "GET", "/lead-hunter/leads?due=true", None)
    assert [x["id"] for x in due_now["leads"]] == [lead["id"]]
    assert sum(due_now["due"].values()) == 1
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert UUID(t.org) in await hunter.due_orgs(session)

    # Done: clearing the time clears the note too.
    cleared = await t.made("marketer", "PATCH", path, {"follow_up_at": None})
    assert (cleared["follow_up_at"], cleared["follow_up_note"]) == (None, None)


@pytest.mark.integration
async def test_a_message_taken_back_leaves_no_piece_of_it_behind(
    t: Team, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    asha = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    said = await comment_like(
        t, test_db, asha, channel="instagram", author="ig-meera", text="How much for 2 people?"
    )
    await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    in_realm = f"/lead-hunter/leads?realm={asha['data_realm']}"
    meera = by_name(await t.made("marketer", "GET", in_realm, None))["Meera"]
    assert meera["last_excerpt"] == "How much for 2 people?"

    # Meera unsends it: First Hello keeps the row dismissed with no text.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(CommunityComment, said)
        assert row is not None
        row.status, row.text, row.decided_at = "dismissed", "", datetime.now(UTC)
        await session.commit()
    run = await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    meera = by_name(await t.made("marketer", "GET", in_realm, None))["Meera"]
    # She stays a lead (what she did still counted), but nothing she wrote is kept.
    assert meera["last_excerpt"] is None
    detail = await t.made("marketer", "GET", f"/lead-hunter/leads/{meera['id']}", None)
    assert all(s["excerpt"] is None for s in detail["recent_signals"])
    async with tenant_session(system(t), test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "lead_hunt.ran", AuditEvent.entity_id == UUID(run["id"])
            )
        )
        assert event is not None
        assert event.data["excerpts_forgotten"] == 1
