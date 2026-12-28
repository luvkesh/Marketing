"""Ads that open a WhatsApp chat (Chat-Click Ads) or a form inside the ad (Form Funnel): the
draft states where its ads send people, the launch makes the ad set and ad as Meta's docs
describe them (an ad set for conversations or leads, a creative whose call to action opens
the chat or the form, the form made first) and keeps the form's id as Meta reads it back.
Only the practice ad account spends here, and nothing real."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from mos.connectors import ads as ad_rules
from mos.connectors.meta_ads import parse as meta
from mos.connectors.sdk import PermanentError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_campaigns import body, draft
from tests.test_ad_creative_audience import platform_groups
from tests.test_ad_launch import ad_groups, attempt, budget, launched, requests_of, shown
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation, connect

pytestmark = pytest.mark.integration

CHAT = {
    "greeting": "Hi! Ask us anything about Goa this winter.",
    "ice_breakers": ["What does it cost?", "Which dates are free?"],
}
FORM = {
    "fields": ["full_name", "phone"],
    "questions": [{"key": "travel_month", "label": "When do you want to travel?"}],
    "privacy_url": "https://example.com/privacy",
    "thank_you": "Thanks! We will call you today.",
    "consent": "Send me offers on WhatsApp",
    "button": "GET_QUOTE",
}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def drafted(
    t: Team, test_db: DbHandles, whatsapp: bool = True, **fields: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    account = await connect(t, "simulated_meta_ads", f"ads-{uuid7()}")
    if whatsapp:
        await connect(t, "simulated_whatsapp", f"wa-{uuid7()}")
    adaptation = await approved_adaptation(t, test_db)
    fields.setdefault("destination_url", None)
    r = await draft(t, body(account, adaptation, **fields))
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()["campaign"]
    return account, out


def check(c: dict[str, Any], code: str = "ad_ready") -> tuple[bool, str]:
    [found] = [x for x in c["checks"] if x["code"] == code]
    return found["passed"], found["message"]


async def test_the_meta_account_offers_chat_and_form_ads(t: Team) -> None:
    r = await t.client.get(f"/api/v1/orgs/{t.org}/connectors", headers=auth(t.subs["viewer"]))
    assert r.status_code == 200, r.text
    rules = {x["platform"]: x["ads"] for x in r.json() if x.get("ads")}
    assert rules["simulated_meta_ads"]["chat_objectives"] == [
        "OUTCOME_ENGAGEMENT",
        "OUTCOME_LEADS",
        "OUTCOME_SALES",
        "OUTCOME_TRAFFIC",
    ]
    assert rules["simulated_meta_ads"]["form_objectives"] == ["OUTCOME_LEADS"]
    assert rules["simulated_google_ads"]["chat_objectives"] == []
    assert rules["simulated_google_ads"]["form_objectives"] == []


async def test_a_chat_ad_opens_whatsapp_with_its_greeting(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await drafted(
        t, test_db, objective=None, destination="whatsapp", chat=CHAT, kpi_key="cpc"
    )
    # The aim chat ads are made for first, and no link needed.
    assert (c["objective"], c["destination"], c["destination_url"]) == (
        "OUTCOME_ENGAGEMENT",
        "whatsapp",
        None,
    )
    assert c["destination_detail"] == CHAT | {"prefill": None}
    assert check(c) == (True, "the ad is made from the approved creative")
    assert (await launched(t, c)).status_code == 200
    [request] = await requests_of(test_db, t, c)
    creative = request.payload["ad"]["creative"]
    assert creative["link"] == ""
    assert creative["destination"] == {"kind": "whatsapp", **CHAT, "prefill": None}
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    [group] = await ad_groups(t, c)
    [ad] = group["ads"]
    assert (ad["status"], ad["lead_form_ref"]) == ("active", None)
    [read] = await platform_groups(t, test_db, account, c)
    [made] = read.ads
    assert (made.destination, made.form_ref) == ("whatsapp", None)


async def test_a_form_ad_makes_its_form_first_and_keeps_its_id(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await drafted(
        t,
        test_db,
        whatsapp=False,
        objective="OUTCOME_LEADS",
        destination="lead_form",
        lead_form=FORM,
        kpi_key="cpc",
    )
    assert c["destination_detail"]["form"]["name"] == "Monsoon hill stations"
    assert c["destination_detail"]["button"] == "GET_QUOTE"
    assert check(c)[0] is True
    assert (await launched(t, c)).status_code == 200
    [request] = await requests_of(test_db, t, c)
    destination = request.payload["ad"]["creative"]["destination"]
    assert destination["kind"] == "lead_form"
    assert destination["form"]["key"] == f"{request.payload['campaign_key']}:f1"
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    [group] = await ad_groups(t, c)
    [ad] = group["ads"]
    [read] = await platform_groups(t, test_db, account, c)
    [made] = read.ads
    assert made.destination == "lead_form"
    assert made.form_ref is not None
    assert ad["lead_form_ref"] == made.form_ref


async def test_a_chat_or_form_draft_is_checked_for_what_it_needs(
    t: Team, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_meta_ads", f"ads-{uuid7()}")
    adaptation = await approved_adaptation(t, test_db)

    async def refused(**fields: Any) -> tuple[int, str]:
        return problem(await draft(t, body(account, adaptation, destination_url=None, **fields)))

    # A form ad is made for leads only on Meta, and needs its form.
    assert await refused(destination="lead_form", lead_form=FORM) == (
        422,
        "objective_not_for_destination",
    )
    assert await refused(destination="lead_form", objective="OUTCOME_LEADS") == (
        422,
        "invalid_destination",
    )
    assert await refused(destination="whatsapp") == (422, "invalid_destination")
    # A form asks for a phone number or an email address at least.
    no_contact = FORM | {"fields": ["full_name", "city"]}
    assert await refused(
        destination="lead_form", objective="OUTCOME_LEADS", lead_form=no_contact
    ) == (422, "invalid_destination")
    google = await connect(t, "simulated_google_ads", f"ads-{uuid7()}")
    r = await draft(
        t,
        body(
            google,
            adaptation,
            objective="SEARCH",
            destination="whatsapp",
            chat=CHAT,
            audience={"locations": ["IN"], "age_min": 18, "age_max": 65},
        ),
    )
    assert problem(r) == (422, "destination_not_offered")
    # A chat ad needs the brand's WhatsApp number connected before it can launch.
    r = await draft(
        t, body(account, adaptation, destination_url=None, destination="whatsapp", chat=CHAT)
    )
    assert r.status_code == 201, r.text
    c = r.json()["campaign"]
    assert check(c) == (
        False,
        "the ad opens a chat with your WhatsApp number: connect the number first",
    )
    await connect(t, "simulated_whatsapp", f"wa-{uuid7()}")
    rechecked = await t.made("marketer", "POST", f"/ad-campaigns/{c['id']}/checks", None)
    assert check(rechecked) == (True, "the ad is made from the approved creative")
    # Back to a website ad: its detail goes, and it needs its link again.
    r = await t.call(
        "marketer",
        "PATCH",
        f"/ad-campaigns/{c['id']}",
        {"version": rechecked["version"], "destination": "website"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["destination"], r.json()["destination_detail"]) == ("website", None)
    assert check(r.json()) == (False, "the ad needs a destination: where it links to")


def test_meta_reads_chat_and_form_ads_as_its_docs_write_them() -> None:
    chat = ad_rules.read_destination({"kind": "whatsapp", **CHAT})
    creative = ad_rules.Creative("a", "Goa this winter", "", (), chat)
    link = meta.link_data(creative, "hash1")
    assert link["link"] == "https://api.whatsapp.com/send"
    assert link["call_to_action"] == {
        "type": "WHATSAPP_MESSAGE",
        "value": {"app_destination": "WHATSAPP"},
    }
    welcome = link["page_welcome_message"]
    assert (welcome["type"], welcome["version"]) == ("VISUAL_EDITOR", 2)
    assert welcome["text_format"]["customer_action_type"] == "ice_breakers"
    assert welcome["text_format"]["message"]["ice_breakers"] == [
        {"title": "What does it cost?"},
        {"title": "Which dates are free?"},
    ]
    no_breakers = ad_rules.Destination("whatsapp", "Hi!", ())
    filled = meta.welcome_message(no_breakers)["text_format"]
    assert filled["customer_action_type"] == "autofill_message"
    assert filled["message"]["autofill_message"]["content"] == ad_rules.DEFAULT_PREFILL
    assert meta.ad_set_goal("OUTCOME_ENGAGEMENT", "whatsapp") == "CONVERSATIONS"
    assert meta.ad_set_fields("p1", "whatsapp") == {
        "destination_type": "WHATSAPP",
        "promoted_object": {"page_id": "p1"},
    }

    form = ad_rules.read_destination(
        {
            "kind": "lead_form",
            "button": "SIGN_UP",
            "form": FORM | {"key": "k:f1", "name": "Goa", "privacy_text": "Privacy policy"},
        }
    )
    assert form.form is not None
    made = meta.lead_form_body(form.form)
    assert made["questions"] == [
        {"type": "FULL_NAME"},
        {"type": "PHONE"},
        {"type": "CUSTOM", "key": "travel_month", "label": "When do you want to travel?"},
    ]
    assert made["privacy_policy"] == {
        "url": "https://example.com/privacy",
        "link_text": "Privacy policy",
    }
    # The consent box is never ticked for the person.
    [box] = made["custom_disclaimer"]["checkboxes"]
    assert (box["is_checked_by_default"], box["is_required"]) == (False, False)
    with pytest.raises(PermanentError):
        meta.link_data(ad_rules.Creative("a", "Goa", "", (), form), "hash1")
    link = meta.link_data(ad_rules.Creative("a", "Goa", "", (), form), "hash1", "form9")
    assert link["call_to_action"] == {"type": "SIGN_UP", "value": {"lead_gen_form_id": "form9"}}
    assert meta.ad_set_goal("OUTCOME_LEADS", "lead_form") == "LEAD_GENERATION"
    # Read back from Meta's own shape.
    sets = {
        "data": [
            {
                "id": "s1",
                "name": "Goa",
                "campaign_id": "c1",
                "status": "ACTIVE",
                "targeting": {"geo_locations": {"countries": ["IN"]}},
            }
        ]
    }
    listed = {
        "data": [
            {
                "id": "a1",
                "name": "Goa",
                "adset_id": "s1",
                "status": "ACTIVE",
                "creative": {"id": "cr1", "object_story_spec": {"link_data": link}},
            }
        ]
    }
    [group] = meta.ad_sets(json.dumps(sets).encode(), json.dumps(listed).encode(), {})
    [ad] = group.ads
    assert (ad.destination, ad.form_ref) == ("lead_form", "form9")
