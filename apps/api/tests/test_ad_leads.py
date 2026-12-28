"""People ads bring (Form Funnel, Chat-Click Ads): a form ad's leads, read by the Meta ad
account's ``ad_leads`` sync, become the brand's contacts (consent only from a ticked box),
each kept once with its other answers; a WhatsApp chat started from a chat ad is kept once
per ad and person; both reach Lead Hunter, and the campaign
page lists them for people who may read contacts. Only the practice accounts take part,
and nothing real is spent or sent."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import leads as ad_leads
from mos.ads.models import AdLead
from mos.connectors import ads as ad_rules
from mos.connectors.meta_ads import parse as meta
from mos.connectors.sdk import PermanentError
from mos.connectors.whatsapp_cloud import parse as whatsapp_parse
from mos.contacts.models import ConsentEvent, Contact
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.leads import api as lead_signals
from mos.leads.hunter_models import Lead, LeadSignal
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_campaigns import ZONE
from tests.test_ad_chat_and_form_ads import CHAT, FORM, drafted
from tests.test_ad_launch import ad_groups, attempt, budget, launched, shown, system, twin
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_whatsapp_inbox import twin as whatsapp_twin

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
def lead_hunter(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Lead Hunter's hand-over (``mos.leads.api.note_contact_signal``), recording what it was
    given instead of noting it."""
    calls: list[dict[str, Any]] = []

    async def note_contact_signal(
        session: Any, ctx: Any, brand_id: UUID, **kw: Any
    ) -> dict[str, Any]:
        calls.append({"brand_id": brand_id, **kw})
        return {}

    monkeypatch.setattr(lead_signals, "note_contact_signal", note_contact_signal)
    return calls


def noon(day: date) -> datetime:
    return datetime.combine(day, time(12), ZoneInfo(ZONE)).astimezone(UTC)


async def form_campaign(
    t: Team, test_db: DbHandles, store: S3ObjectStore, **form: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    await budget(t, test_db)
    account, c = await drafted(
        t,
        test_db,
        whatsapp=False,
        objective="OUTCOME_LEADS",
        destination="lead_form",
        lead_form=FORM | form,
        kpi_key="cpl",
    )
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    return account, await shown(t, c)


async def read_leads(t: Team, account: dict[str, Any], first: date, last: date) -> dict[str, Any]:
    body = {
        "resource": ad_rules.LEADS,
        "window_start": first.isoformat(),
        "window_end": last.isoformat(),
    }
    r = await t.call("owner", "POST", f"/integrations/{account['id']}/sync", body)
    assert r.status_code in (200, 201), r.text
    return dict(r.json())


async def rows(test_db: DbHandles, t: Team) -> list[AdLead]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return list(
            await session.scalars(
                select(AdLead)
                .where(AdLead.brand_id == UUID(t.brand))
                .order_by(AdLead.received_at, AdLead.id)
            )
        )


async def test_form_leads_become_contacts_once_with_consent_only_when_ticked(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
    lead_hunter: list[dict[str, Any]],
) -> None:
    account, c = await form_campaign(t, test_db, s3_store)
    first = date.fromisoformat(c["first_day"])
    monkeypatch.setattr(twin(), "clock", lambda: noon(first + timedelta(days=10)))
    await read_leads(t, account, first, first + timedelta(days=9))
    kept = await rows(test_db, t)
    assert kept, "ten days of a form ad bring some leads"
    assert {x.kind for x in kept} == {"form"}
    assert {x.ad_campaign_id for x in kept} == {UUID(c["id"])}
    [group] = await ad_groups(t, c)
    [ad] = group["ads"]
    assert {x.form_ref for x in kept} == {ad["lead_form_ref"]}
    assert {x.data_realm for x in kept} == {"demo"}
    # Contact details live on the contact; the lead keeps the form's own answers.
    assert all(set(x.answers) == {"travel_month"} for x in kept)
    assert all(x.contact_id is not None for x in kept)
    async with tenant_session(system(t), test_db.app_maker) as session:
        people = {
            p.id: p
            for p in await session.scalars(
                select(Contact).where(Contact.id.in_([x.contact_id for x in kept]))
            )
        }
        consents = list(
            await session.scalars(
                select(ConsentEvent)
                .where(ConsentEvent.contact_id.in_(list(people)))
                .order_by(ConsentEvent.occurred_at, ConsentEvent.id)
            )
        )
    assert {p.source for p in people.values()} == {"ad_form"}
    assert all(p.phone is not None and p.phone.startswith("+9198") for p in people.values())
    # Consent only for the ones who ticked the box, on WhatsApp, from the form.
    ticked = {x.contact_id for x in kept if x.consented}
    assert {e.contact_id for e in consents} == ticked
    assert all(x.consented is not None for x in kept)
    for e in consents:
        assert (e.channel, e.status, e.method) == ("whatsapp", "opted_in", "form")
        assert e.notice_version is not None
        assert e.notice_version.startswith("ad-form:")
        assert e.notice_version.endswith(":f1")
        assert e.source_ref is not None
        assert e.source_ref.startswith("meta_lead:")
        assert "Send me offers on WhatsApp" in e.evidence
    # Lead Hunter heard of each, once.
    assert [x["source_id"] for x in lead_hunter] == [x.id for x in kept]
    assert {x["kind"] for x in lead_hunter} == {"ad_form"}
    assert lead_hunter[0]["reason"] == 'Sent the form in the ad campaign "Monsoon hill stations"'

    # Read again: nothing twice.
    await read_leads(t, account, first, first + timedelta(days=9))
    assert [x.id for x in await rows(test_db, t)] == [x.id for x in kept]
    assert len(lead_hunter) == len(kept)

    # The campaign page, for people who may read contacts.
    r = await t.call("marketer", "GET", f"/ad-campaigns/{c['id']}/leads")
    assert r.status_code == 200, r.text
    shown_leads = r.json()
    assert (shown_leads["forms"], shown_leads["chats"]) == (len(kept), 0)
    assert sum(d["count"] for d in shown_leads["days"]) == len(kept)
    newest = shown_leads["leads"][0]
    assert newest["has_phone"] is True
    assert newest["name"]
    assert newest["answers"] == {"travel_month": newest["answers"]["travel_month"]}
    assert (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/leads")).status_code == 403


async def test_a_form_without_a_consent_box_records_no_consent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    account, c = await form_campaign(t, test_db, s3_store, consent=None)
    first = date.fromisoformat(c["first_day"])
    monkeypatch.setattr(twin(), "clock", lambda: noon(first + timedelta(days=10)))
    await read_leads(t, account, first, first + timedelta(days=9))
    kept = await rows(test_db, t)
    assert kept
    assert {x.consented for x in kept} == {None}
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.scalar(
            select(ConsentEvent).where(ConsentEvent.contact_id.in_([x.contact_id for x in kept]))
        )
    assert found is None


async def test_a_chat_from_a_chat_ad_is_kept_once_per_person(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    lead_hunter: list[dict[str, Any]],
) -> None:
    await budget(t, test_db)
    ref = f"wa-{uuid7()}"
    number = await connect(t, "simulated_whatsapp", ref)
    _, c = await drafted(
        t,
        test_db,
        whatsapp=False,
        objective=None,
        destination="whatsapp",
        chat=CHAT,
        kpi_key="cpc",
    )
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    [group] = await ad_groups(t, await shown(t, c))
    [ad] = group["ads"]
    now = datetime.now(UTC) - timedelta(minutes=5)
    whatsapp_twin().receive(
        ref, "919845012345", "Kiran", "Hi, prices?", now, ad_ref=ad["platform_ref"]
    )
    whatsapp_twin().receive(ref, "919845012345", "Kiran", "For two?", now + timedelta(minutes=1))
    whatsapp_twin().receive(ref, "919845067890", "Sara", "Hello", now, ad_ref="ad-from-ads-manager")
    today = datetime.now(UTC).date()
    body = {
        "resource": "messages",
        "window_start": (today - timedelta(days=1)).isoformat(),
        "window_end": today.isoformat(),
    }
    for _ in range(2):
        r = await t.call("owner", "POST", f"/integrations/{number['id']}/sync", body)
        assert r.status_code in (200, 201), r.text
    kept = await rows(test_db, t)
    assert sorted((x.kind, x.ad_ref) for x in kept) == sorted(
        [("chat", ad["platform_ref"]), ("chat", "ad-from-ads-manager")]
    )
    mine = {x.ad_ref: x for x in kept}
    assert mine[ad["platform_ref"]].ad_campaign_id == UUID(c["id"])
    # An ad made outside the product is kept with no campaign.
    assert mine["ad-from-ads-manager"].ad_campaign_id is None
    assert all(x.contact_id is not None and x.consented is None for x in kept)
    assert sorted(x["kind"] for x in lead_hunter) == ["ad_chat", "ad_chat"]
    r = await t.call("marketer", "GET", f"/ad-campaigns/{c['id']}/leads")
    assert (r.json()["forms"], r.json()["chats"]) == (0, 1)


async def test_another_brands_campaign_leads_are_not_found(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, c = await form_campaign(t, test_db, s3_store)
    other = await team(client, test_db)
    assert problem(await other.call("owner", "GET", f"/ad-campaigns/{c['id']}/leads")) == (
        404,
        "not_found",
    )
    # And no lead of one organization is seen from another's session.
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert (await session.scalars(select(AdLead))).first() is None


async def test_lead_hunter_notes_each_lead_and_a_refusal_keeps_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    account, c = await form_campaign(t, test_db, s3_store)
    first = date.fromisoformat(c["first_day"])
    monkeypatch.setattr(twin(), "clock", lambda: noon(first + timedelta(days=5)))
    await read_leads(t, account, first, first + timedelta(days=4))
    kept = await rows(test_db, t)
    assert kept
    # The real Lead Hunter: one buying sign per lead, on the lead of its contact.
    async with tenant_session(system(t), test_db.app_maker) as session:
        signs = list(
            await session.scalars(
                select(LeadSignal)
                .where(LeadSignal.kind == "ad_form")
                .order_by(LeadSignal.source_id)
            )
        )
        people = {
            lead.id: lead.contact_id
            for lead in await session.scalars(
                select(Lead).where(Lead.id.in_([x.lead_id for x in signs]))
            )
        }
    assert sorted(x.source_id for x in signs) == sorted(x.id for x in kept)
    assert set(people.values()) == {x.contact_id for x in kept}

    # Refused by Lead Hunter: logged, and the lead is still kept.
    async def refuses(*_: Any, **__: Any) -> None:
        raise ProblemError(404, "not_found", "no such contact")

    monkeypatch.setattr(lead_signals, "note_contact_signal", refuses)
    # 0 to 3 leads a day: nine more days so a run of empty days can't hide the check.
    monkeypatch.setattr(twin(), "clock", lambda: noon(first + timedelta(days=14)))
    await read_leads(t, account, first + timedelta(days=5), first + timedelta(days=13))
    assert len(await rows(test_db, t)) > len(kept)


def test_leads_read_as_metas_docs_give_them() -> None:
    item = {
        "id": "lead1",
        "created_time": "2026-12-28T07:12:09+0000",
        "ad_id": "ad1",
        "form_id": "form1",
        "field_data": [
            {"name": "full_name", "values": ["Asha Rao"]},
            {"name": "phone_number", "values": ["+919845000001"]},
            {"name": "travel_month", "values": ["March"]},
        ],
        "custom_disclaimer_responses": [{"checkbox_key": "marketing", "is_checked": "1"}],
    }
    [lead] = meta.leads(json.dumps({"data": [item]}).encode(), "form1")
    assert lead.answers == {
        "full_name": "Asha Rao",
        "phone": "+919845000001",
        "travel_month": "March",
    }
    assert (lead.ad_ref, lead.consented) == ("ad1", True)
    assert lead.created_at == datetime(2026, 12, 28, 7, 12, 9, tzinfo=UTC)
    no_box = meta.lead({k: v for k, v in item.items() if k != "custom_disclaimer_responses"})
    assert no_box.consented is None
    with pytest.raises(PermanentError):
        meta.leads(json.dumps({"data": [item]}).encode(), "form2")
    webhook = {
        "object": "page",
        "entry": [
            {
                "id": "p1",
                "time": 1766900000,
                "changes": [
                    {
                        "field": "leadgen",
                        "value": {
                            "leadgen_id": "lead1",
                            "page_id": "p1",
                            "form_id": "form1",
                            "adgroup_id": "ad1",
                            "ad_id": "ad1",
                            "created_time": 1766900000,
                        },
                    }
                ],
            }
        ],
    }
    assert meta.leadgen_ids(json.dumps(webhook).encode()) == (("lead1", "p1", "form1"),)
    # A WhatsApp message sent through a chat ad names the ad.
    body = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "w1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": "n1"},
                            "contacts": [{"profile": {"name": "Asha"}, "wa_id": "919845000001"}],
                            "messages": [
                                {
                                    "from": "919845000001",
                                    "id": "wamid.1",
                                    "timestamp": "1766900000",
                                    "type": "text",
                                    "text": {"body": "Hi"},
                                    "referral": {
                                        "source_url": "https://fb.me/x",
                                        "source_id": "ad1",
                                        "source_type": "ad",
                                        "ctwa_clid": "clid1",
                                    },
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    [m] = whatsapp_parse.inbound(json.dumps(body).encode())
    assert (m.ad_ref, m.ad_click_ref) == ("ad1", "clid1")
    assert ad_leads.SIGNALS == {"form": "ad_form", "chat": "ad_chat"}
