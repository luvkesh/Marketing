"""Conformance kit every connector must pass (backlog 2.5.1).

Platform connectors run it against recorded fixtures; the simulated connector runs it
directly. Checks are written against the contract and the registries, not against any
one platform.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast, get_args
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from mos.connectors import ads
from mos.connectors.sdk import (
    Account,
    AdAccountStatus,
    AdBudget,
    AdsConnector,
    ApprovedAction,
    Connector,
    CrmRecord,
    CrmWriter,
    EmailMessage,
    EmailSender,
    ExecutionResult,
    PermanentError,
    Publisher,
    SiteConnector,
    SyncResult,
    SyncWindow,
    TemplateMessage,
    WhatsAppConnector,
)
from mos.core import site_paths
from mos.governance.catalog import ACTION_TYPES
from mos.measurement.service import metric_units
from mos.whatsapp.models import REVIEWED as TEMPLATE_STATUSES

CHANNEL_PATTERN = "abcdefghijklmnopqrstuvwxyz0123456789_.:-"


def check_profile(connector: Connector) -> None:
    profile = connector.profile
    units = metric_units()
    assert profile.platform
    assert set(profile.channel) <= set(CHANNEL_PATTERN), profile.channel
    assert profile.sync_resources or profile.actions, "a connector reads or acts"
    assert set(profile.metrics) <= units.keys(), set(profile.metrics) - units.keys()
    assert set(profile.actions) <= ACTION_TYPES.keys(), set(profile.actions) - ACTION_TYPES.keys()
    assert all(len(m) == 2 and m.isupper() for m in profile.unavailable_markets)
    if not profile.simulated:
        # CLAUDE.md constraint 14: built from official docs, with the date they were read.
        assert profile.docs, f"{profile.platform} lists no official documentation"
        assert all(d.startswith("https://") for d in profile.docs)
        assert profile.docs_reviewed_on is not None


def check_sync(result: SyncResult, connector: Connector, window: SyncWindow) -> None:
    profile = connector.profile
    units = metric_units()
    assert result.raw, "the raw payload is always kept"
    if result.content_type == "application/json":
        json.loads(result.raw)
    for o in result.observations:
        assert o.metric_key in profile.metrics, o.metric_key
        assert window.start <= o.period_start <= o.period_end <= window.end
        assert (o.value is not None) == (o.value_status == "present"), o
        # The store's limits for entity references (metric_observation).
        assert o.entity_type is None or 0 < len(o.entity_type) <= 40, o.entity_type
        assert o.entity_id is None or 0 < len(o.entity_id) <= 200, o.entity_id
        if units[o.metric_key] == "currency":
            assert o.currency is not None, f"{o.metric_key} needs a currency"
            assert o.value is None or o.value == int(o.value), "money is whole minor units"
        else:
            assert o.currency is None, f"{o.metric_key} is not money"
        if units[o.metric_key] == "count" and o.value is not None:
            assert o.value == int(o.value)
            assert o.value >= 0


def approved(action_type: str, key: str = "idem-1", **payload: object) -> ApprovedAction:
    """Test-only construction. Production code receives ApprovedAction from the gateway."""
    return ApprovedAction(
        action_request_id=uuid4(),
        action_type=action_type,
        payload=payload,
        payload_hash="0" * 64,
        idempotency_key=key,
    )


def approved_batch(key: str, batch: int, **payload: object) -> ApprovedAction:
    """One batch of an allowed email.send (test-only)."""
    return replace(approved("email.send", key, **payload), batch=batch)


def email_message(
    key: str, to: str, domain: str, content_hash: str = "c" * 64, **changes: object
) -> EmailMessage:
    """A well-formed message, as the email engine builds one (test-only)."""
    fields: dict[str, object] = {
        "key": key,
        "to": to,
        "from_address": f"news@{domain}",
        "from_name": "Conformance",
        "subject": "Monsoon fares",
        "text": "Fares to Goa from 2,999.",
        "content_hash": content_hash,
        "headers": {
            "List-Unsubscribe": "<https://app.example.test/u/token>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
        **changes,
    }
    return EmailMessage(**fields)  # type: ignore[arg-type]


async def check_email(connector: EmailSender, account: Account) -> None:
    """Email providers (``profile.email`` set): the sending domain is readable; a batch of
    an allowed ``email.send`` gets one result per message; a message without one-click
    unsubscribe headers, from another domain, with other content than was decided, or a
    batch over ``max_batch`` is refused before anything is sent."""
    email = connector.profile.email
    assert email is not None
    assert connector.profile.actions == ("email.send", "email.test_send")
    assert ACTION_TYPES["email.send"].batched
    assert email.name
    assert email.max_batch > 0
    domain = await connector.domain(account)
    assert domain.ready, domain.detail
    action = approved_batch("conformance-mail", 1, content_hash="c" * 64)
    good = tuple(
        email_message(f"conformance:{n}", f"reader{n}@example.test", domain.domain)
        for n in range(2)
    )
    results = await connector.send(account, action, good)
    assert [r.key for r in results] == [m.key for m in good]
    assert all(r.status == "sent" and r.provider_ref for r in results), results
    assert len({r.provider_ref for r in results}) == len(results)
    refused = [
        email_message("bad:1", "a@example.test", domain.domain, headers={}),
        email_message(
            "bad:2",
            "a@example.test",
            domain.domain,
            headers={"List-Unsubscribe": "<https://app.example.test/u/t>"},
        ),
        email_message("bad:3", "a@example.test", "elsewhere.example.test"),
        email_message("bad:4", "a@example.test", domain.domain, content_hash="d" * 64),
    ]
    for message in refused:
        try:
            await connector.send(account, action, (message,))
        except PermanentError:
            continue
        raise AssertionError(f"{message.key} was sent")
    too_many = tuple(
        email_message(f"many:{n}", f"r{n}@example.test", domain.domain)
        for n in range(email.max_batch + 1)
    )
    try:
        await connector.send(account, action, too_many)
    except PermanentError:
        pass
    else:
        raise AssertionError("a batch over max_batch was sent")
    unbatched = approved("email.send", key="conformance-mail", content_hash="c" * 64)
    try:
        await connector.send(account, unbatched, good)
    except PermanentError:
        pass
    else:
        raise AssertionError("an email.send without a batch was sent")


async def check_publish(
    connector: Publisher, account: Account, media: tuple[tuple[str, str], ...] = ()
) -> None:
    """Publishers (``profile.publishing`` set). Platforms take no client idempotency key, so
    a second send may make a second post; the contract is instead that ``find_published``
    finds what a send made, so the engine can reconcile before any retry. ``media`` (each
    file's type and link) is sent with the post, for a platform whose posts need a file."""
    publishing = connector.profile.publishing
    assert publishing is not None
    assert "content.publish" in connector.profile.actions
    fmt = next(f.format for f in publishing.formats if f.mode == "api")
    assert all(f.reason for f in publishing.formats if f.mode == "assisted")
    assert not media or publishing.fetches_media, "only a platform that fetches files gets links"
    copy = {"text": "Conformance"}
    files = [{"asset_version_id": str(uuid4()), "sha256": "0" * 64, "mime": m} for m, _ in media]
    publish = replace(
        approved("content.publish", key="conformance-publish", format=fmt, copy=copy, media=files),
        media_urls=tuple(url for _, url in media),
    )
    resend = publishing.resend
    before = await connector.find_published(account, publish)
    if resend == "never":
        # Neither searchable nor keyed: the engine must never send again after a lost answer.
        assert before is not None
        assert before.status == "unknown", before
        assert before.platform_ref is None
    else:
        assert before is None
    first = await connector.execute(account, publish)
    assert first.status == "succeeded", first
    assert first.platform_ref is not None
    verified = await connector.verify_execution(account, publish, first)
    assert verified.verified, verified.detail
    found = await connector.find_published(account, publish)
    if resend == "find":
        assert found is not None
        assert found.platform_ref == first.platform_ref
    elif resend == "same_key":
        # The platform keeps our key: sending again returns the first post, not a new one.
        assert found is None
        resent = await connector.execute(account, publish)
        assert resent.status == "succeeded", resent
        assert resent.platform_ref == first.platform_ref
    else:
        assert found is not None
        assert found.status == "unknown", found
    if publishing.read_back:
        assert (await connector.read_post(account, first.platform_ref)).exists
    else:
        with pytest.raises(PermanentError):
            await connector.read_post(account, first.platform_ref)
    if "content.edit_published" in connector.profile.actions:
        edit = approved(
            "content.edit_published",
            key="conformance-edit",
            platform_ref=first.platform_ref,
            copy={"text": "Conformance, edited"},
        )
        edited = await connector.execute(account, edit)
        assert (await connector.verify_execution(account, edit, edited)).verified
    if "community.reply" in connector.profile.actions:
        reply = approved(
            "community.reply",
            key="conformance-reply",
            post_ref=first.platform_ref,
            comment_ref="conformance-comment",
            text="Thank you!",
        )
        assert await connector.find_published(account, reply) is None
        replied = await connector.execute(account, reply)
        assert replied.status == "succeeded", replied
        assert (await connector.verify_execution(account, reply, replied)).verified
        again = await connector.find_published(account, reply)
        assert again is not None
        assert again.platform_ref == replied.platform_ref
    if "content.delete" in connector.profile.actions:
        delete = approved(
            "content.delete", key="conformance-delete", platform_ref=first.platform_ref
        )
        deleted = await connector.execute(account, delete)
        assert (await connector.verify_execution(account, delete, deleted)).verified
        if publishing.read_back:
            assert not (await connector.read_post(account, first.platform_ref)).exists


async def _refused(connector: SiteConnector, account: Account, action: ApprovedAction) -> None:
    with pytest.raises(PermanentError):
        await connector.execute(account, action)


async def check_site(connector: SiteConnector, account: Account) -> None:
    """CMS connectors (``profile.website`` set): a new page and a change are verified by the
    platform's read and the public address; a retried change changes nothing more; a change
    drafted against an older version, and any write to a protected page, is refused; the
    page as it was can be written back (rollback)."""
    website = connector.profile.website
    assert website is not None
    assert {"website.content_update", "website.publish_new_page"} <= set(connector.profile.actions)
    assert set(website.kinds) <= set(website.paths)
    assert not set(website.kinds) & set(website.protected_kinds)
    assert all(site_paths.check_pattern(p) == p for p in website.protected_paths)
    assert website.verified_by
    assert website.name
    info = await connector.site(account)
    assert info.base_url.startswith("https://")

    kind = website.kinds[0]
    fields = {"title": "Conformance", "body": "<p>Conformance</p>"}
    new = approved(
        "website.publish_new_page", key="conformance-new", kind=kind, slug="conformance",
        fields=fields,
    )  # fmt: skip
    assert await connector.find_made(account, new) is None
    made = await connector.execute(account, new)
    assert made.status == "succeeded", made
    assert made.platform_ref is not None
    assert (await connector.verify_execution(account, new, made)).verified
    found = await connector.find_made(account, new)
    assert found is not None
    assert found.platform_ref == made.platform_ref
    page = await connector.read_page(account, made.platform_ref)
    assert page is not None
    assert page.status == "live"
    assert page.path == site_paths.normalize(website.paths[kind].format(slug="conformance"))
    assert (await connector.fetch_public(account, page.path)).status_code == 200
    # Found at once (6.9.4): the CMS's own sitemap lists the new page with its lastmod.
    assert site_paths.normalize(website.sitemap_path) == website.sitemap_path
    sitemap = await connector.read_sitemap(account)
    assert sitemap.url == info.base_url + website.sitemap_path
    listed = [e for e in sitemap.entries if e.loc == page.url]
    assert len(listed) == 1, "the sitemap lists a new page once"
    assert listed[0].lastmod is not None
    if "website.indexnow_notify" in connector.profile.actions:
        # IndexNow (6.9.4): the key file is served at the root, then the endpoint is told.
        assert website.key_files
        key = "conformance-key-0001"
        notify = replace(
            approved("website.indexnow_notify", key="conformance-indexnow"),
            payload={"urls": [page.url], "key": key},
        )
        told = await connector.execute(account, notify)
        assert told.status == "succeeded", told
        assert (await connector.verify_execution(account, notify, told)).verified
        served = await connector.fetch_public(account, f"/{key}.txt")
        assert (served.status_code, served.body.strip()) == (200, key)

    def update(key: str, base: str, changed: Mapping[str, str]) -> ApprovedAction:
        return approved(
            "website.content_update", key=key, ref=page.ref, base_version=base, fields=changed
        )

    change = update("conformance-update", page.version, {"title": "Conformance, updated"})
    changed = await connector.execute(account, change)
    assert (await connector.verify_execution(account, change, changed)).verified
    after = await connector.read_page(account, page.ref)
    assert after is not None
    assert after.version != page.version
    again = await connector.execute(account, change)
    assert again.platform_ref == changed.platform_ref
    unchanged = await connector.read_page(account, page.ref)
    assert unchanged is not None
    assert unchanged.version == after.version
    await _refused(connector, account, update("conformance-stale", page.version, {"title": "X"}))

    # Protected kinds and pages refuse writes, whatever the site's own zones say.
    await _refused(
        connector,
        account,
        approved(
            "website.publish_new_page", key="conformance-theme", kind=website.protected_kinds[0],
            slug="conformance-theme", fields=fields,
        ),
    )  # fmt: skip
    protected = [
        p
        for p in await connector.pages(account)
        if p.kind in website.protected_kinds
        or any(site_paths.matches(pattern, p.path) for pattern in website.protected_paths)
    ]
    assert protected, "a twin or fixture shows at least one protected page"
    for p in protected:
        await _refused(
            connector,
            account,
            approved(
                "website.content_update", key=f"conformance-{p.ref}", ref=p.ref,
                base_version=p.version, fields={"title": "Changed"},
            ),
        )  # fmt: skip

    # Rollback: the page as it was, written back against the version now live.
    back = update("conformance-rollback", after.version, dict(page.fields))
    restored = await connector.execute(account, back)
    assert (await connector.verify_execution(account, back, restored)).verified
    final = await connector.read_page(account, page.ref)
    assert final is not None
    assert final.fields == page.fields

    # A new page is rolled back by taking it off the site; it stays in the CMS as a draft.
    off = approved(
        "website.content_update", key="conformance-unpublish", ref=page.ref,
        base_version=final.version, unpublish=True,
    )  # fmt: skip
    taken = await connector.execute(account, off)
    assert (await connector.verify_execution(account, off, taken)).verified
    hidden = await connector.read_page(account, page.ref)
    assert hidden is not None
    assert hidden.status == "draft"
    assert (await connector.fetch_public(account, page.path)).status_code == 404


async def check_whatsapp(connector: WhatsAppConnector, account: Account) -> None:
    """WhatsApp connectors (``profile.whatsapp`` set): a submitted template is found by name
    and language before anything is sent again, verified by the platform's read and listed
    with a status the product knows; a second one with the same name and language, and one
    with variables or without a body, is refused."""
    whatsapp = connector.profile.whatsapp
    assert whatsapp is not None
    assert whatsapp.name
    assert "whatsapp.template_submit" in connector.profile.actions
    assert set(whatsapp.template_categories) <= {"MARKETING", "UTILITY"}
    body = [{"type": "BODY", "text": "Conformance"}]
    submit = approved(
        "whatsapp.template_submit", key="conformance-template", name="conformance_check",
        language="en", category=whatsapp.template_categories[0], components=body,
    )  # fmt: skip
    assert await connector.find_made(account, submit) is None
    made = await connector.execute(account, submit)
    assert made.status == "succeeded", made
    assert made.platform_ref is not None
    assert (await connector.verify_execution(account, submit, made)).verified
    found = await connector.find_made(account, submit)
    assert found is not None
    assert found.platform_ref == made.platform_ref
    listed = {t.ref: t for t in await connector.templates(account)}
    assert listed[made.platform_ref].name == "conformance_check"
    assert all(t.status in TEMPLATE_STATUSES for t in listed.values())
    with pytest.raises(PermanentError):
        await connector.execute(account, submit)
    for parts in ([{"type": "BODY", "text": "Hello {{1}}"}], [{"type": "FOOTER", "text": "x"}]):
        bad = approved(
            "whatsapp.template_submit", key="conformance-bad", name="conformance_bad",
            language="en", category=whatsapp.template_categories[0], components=parts,
        )  # fmt: skip
        with pytest.raises(PermanentError):
            await connector.execute(account, bad)
    await check_whatsapp_sending(connector, account)


async def check_whatsapp_sending(connector: WhatsAppConnector, account: Account) -> None:
    """A broadcast's batch (backlog 6.6.2): the business reads with its currency and
    messaging limit; an approved template goes to each number with one result per message
    in order; a message of another template, a batch over ``max_batch`` or a batch of
    another action is refused before anything is sent."""
    whatsapp = connector.profile.whatsapp
    assert whatsapp is not None
    assert "whatsapp.broadcast" in connector.profile.actions
    assert ACTION_TYPES["whatsapp.broadcast"].batched
    assert whatsapp.max_batch > 0
    business = await connector.business(account)
    assert len(business.currency) == 3
    assert business.currency.isupper()
    assert business.messaging_limit is None or business.messaging_limit >= 50
    sendable = next(t for t in await connector.templates(account) if t.status == "approved")
    action = replace(
        approved(
            "whatsapp.broadcast", "conformance-broadcast",
            template_name=sendable.name, language=sendable.language,
        ),
        batch=1,
    )  # fmt: skip

    def message(key: str, to: str, name: str = sendable.name) -> TemplateMessage:
        return TemplateMessage(key, to, name, sendable.language)

    good = tuple(message(f"conformance:{n}", f"9198000002{n:02d}") for n in range(2))
    results = await connector.send_templates(account, action, good)
    assert [r.key for r in results] == [m.key for m in good]
    assert all(r.status == "sent" and r.provider_ref for r in results), results
    assert len({r.provider_ref for r in results}) == len(results)
    # What Meta reports on them comes with the messages read, by key and Meta's id only.
    today = datetime.now(UTC).date()
    read = await connector.sync(account, "messages", SyncWindow(today, today + timedelta(days=1)))
    refs = {r.key: r.provider_ref for r in results}
    for status in read.whatsapp_statuses:
        if status.key in refs:
            assert status.platform_message_id == refs[status.key], status
        assert status.status in ("sent", "delivered", "read", "failed")
        assert (status.status == "failed") == (status.error_code is not None), status
        assert status.status != "failed" or status.pricing_type is None, status
    for batch in (
        (message("other:1", "919800000299", name="another_template"),),
        tuple(message(f"many:{n}", f"91980001{n:04d}") for n in range(whatsapp.max_batch + 1)),
    ):
        with pytest.raises(PermanentError):
            await connector.send_templates(account, action, batch)
    reply = replace(approved("whatsapp.reply", "conformance-not-a-batch"), batch=1)
    with pytest.raises(PermanentError):
        await connector.send_templates(account, reply, good[:1])


def ad_campaign(
    rules: Any, key: str, budget: AdBudget, first: date, last: date, zone: str, currency: str
) -> dict[str, Any]:
    """An ``ads.create_campaign`` payload as the ads engine builds one (test-only)."""
    return {
        "campaign_key": key,
        "name": "Conformance",
        "objective": rules.objectives[0],
        "budget": {"kind": budget.kind, "amount_minor": budget.amount_minor},
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "time_zone": zone,
        "spend": ads.exposure(rules, budget, first, last, zone, currency),
    }


async def check_ads(connector: AdsConnector, account: Account) -> None:
    """Ad platforms (``profile.ads`` set): a campaign is made only within what was reserved
    for it, with the platform's cap no higher, found by its tag before anything is made
    again and verified by the platform's read; its budget changes and it pauses as asked;
    spend reads as whole minor units per campaign and day."""
    rules = connector.profile.ads
    assert rules is not None
    assert rules.name
    assert rules.budget_kinds
    assert rules.objectives
    assert set(ads.ACTIONS) <= set(connector.profile.actions)
    assert ads.SPEND in connector.profile.sync_resources
    num, den = rules.day_most
    assert num >= den > 0
    held = await connector.ad_account(account)
    assert len(held.currency) == 3, held.currency
    assert held.currency.isupper(), held.currency
    ZoneInfo(held.time_zone)
    assert held.status in get_args(AdAccountStatus)
    zone, currency = held.time_zone, held.currency
    today = datetime.now(ZoneInfo(zone)).date()
    first, last = today + timedelta(days=1), today + timedelta(days=14)
    budget = AdBudget("daily" if "daily" in rules.budget_kinds else "lifetime", 100_000)
    payload = ad_campaign(rules, "conformance-campaign", budget, first, last, zone, currency)
    create = approved(ads.CREATE, key="conformance-ads-1", **payload)
    assert await connector.find_made(account, create) is None
    # The platform caps too: a reservation below what the budget could spend is refused.
    short = {**payload["spend"], "total_minor": payload["spend"]["total_minor"] - 1}
    with pytest.raises(PermanentError):
        await connector.execute(
            account,
            approved(ads.CREATE, key="conformance-ads-short", **{**payload, "spend": short}),
        )
    other = {**payload["spend"], "currency": "XTS"}
    with pytest.raises(PermanentError):
        await connector.execute(
            account,
            approved(ads.CREATE, key="conformance-ads-xts", **{**payload, "spend": other}),
        )
    made = await connector.execute(account, create)
    assert made.status == "succeeded", made
    assert made.platform_ref is not None
    assert (await connector.verify_execution(account, create, made)).verified
    found = await connector.find_made(account, create)
    assert found is not None
    assert found.platform_ref == made.platform_ref
    listed = {c.ref: c for c in await connector.campaigns(account)}
    campaign = listed[made.platform_ref]
    assert (campaign.status, campaign.budget, campaign.tag) == (
        "active",
        budget,
        ads.tag("conformance-campaign"),
    )
    assert (campaign.first_day, campaign.last_day) == (first, last)
    if rules.spend_cap:
        assert campaign.spend_cap_minor is not None
        assert campaign.spend_cap_minor <= payload["spend"]["total_minor"]
    # Made already: another attempt must find it, not make a second.
    with pytest.raises(PermanentError):
        await connector.execute(account, approved(ads.CREATE, key="conformance-ads-2", **payload))

    lower = AdBudget(budget.kind, 60_000)
    change = approved(
        ads.BUDGET,
        key="conformance-ads-budget",
        campaign_ref=made.platform_ref,
        budget={"kind": lower.kind, "amount_minor": lower.amount_minor},
        first_day=first.isoformat(),
        last_day=last.isoformat(),
        time_zone=zone,
        spend=ads.exposure(rules, lower, first, last, zone, currency),
    )
    assert await connector.find_made(account, change) is None
    changed = await connector.execute(account, change)
    assert changed.status == "succeeded", changed
    assert (await connector.verify_execution(account, change, changed)).verified
    assert await connector.find_made(account, change) is not None
    after = {c.ref: c for c in await connector.campaigns(account)}[made.platform_ref]
    assert after.budget == lower
    pause = approved(ads.PAUSE, key="conformance-ads-pause", campaign_ref=made.platform_ref)
    paused = await connector.execute(account, pause)
    assert paused.status == "succeeded", paused
    assert (await connector.verify_execution(account, pause, paused)).verified
    assert await connector.find_made(account, pause) is not None
    with pytest.raises(PermanentError):
        await connector.execute(
            account, approved(ads.PAUSE, key="conformance-ads-none", campaign_ref="nothing")
        )

    window = SyncWindow(today - timedelta(days=13), today)
    for d in await connector.spend(account, window):
        assert window.start <= d.day <= window.end
        assert isinstance(d.spend_minor, int)
        assert d.spend_minor >= 0
        assert d.impressions is None or d.impressions >= 0
        assert d.clicks is None or d.clicks >= 0
    synced = await connector.sync(account, ads.SPEND, window)
    check_sync(synced, connector, window)
    assert {o.entity_type for o in synced.observations} <= {"ad_campaign"}


async def check_external_reply(connector: Connector, account: Account) -> None:
    """A reply in someone else's community (backlog 6.8.4): found again by its reply id, so
    an attempt after a lost answer never posts twice; read back with its address."""
    reply_id = str(uuid4())
    payload = {"reply_id": reply_id, "thread_ref": "t1", "place": "travel", "text": "Hi."}
    first = await connector.execute(
        account, approved("community.external_reply", f"external-reply:{reply_id}:1", **payload)
    )
    assert first.status == "succeeded", first
    again = await connector.execute(
        account, approved("community.external_reply", f"external-reply:{reply_id}:2", **payload)
    )
    assert again.platform_ref == first.platform_ref
    verified = await connector.verify_execution(
        account, approved("community.external_reply", **payload), first
    )
    assert verified.verified, verified.detail
    assert verified.url is not None
    assert verified.url.startswith("https://")
    with pytest.raises(PermanentError):
        await connector.execute(
            account, approved("community.external_reply", **{**payload, "text": " "})
        )


async def check_sitemap_submit(connector: Connector, account: Account) -> None:
    """Search Console (6.9.4): resubmitting the property's sitemap is verified by Search
    Console listing it as submitted since the send; sending it again is harmless; a sitemap
    off the property is refused."""
    assert connector.profile.channel == "organic_search"
    sitemap = f"https://{account.account_ref}/sitemap.xml"
    since = datetime.now(UTC).isoformat()
    action = approved(
        "website.sitemap_submit", key="conformance-sitemap", sitemap_url=sitemap,
        submitted_after=since,
    )  # fmt: skip
    first = await connector.execute(account, action)
    assert first.status == "succeeded", first
    assert first.platform_ref == sitemap
    again = await connector.execute(account, action)
    assert again.platform_ref == first.platform_ref
    verified = await connector.verify_execution(account, action, first)
    assert verified.verified, verified.detail
    elsewhere = approved(
        "website.sitemap_submit", key="conformance-elsewhere",
        sitemap_url="https://elsewhere.example/sitemap.xml", submitted_after=since,
    )  # fmt: skip
    await _refused(cast("SiteConnector", connector), account, elsewhere)


async def check_execute(connector: Connector, account: Account) -> None:
    if connector.profile.ads is not None:
        await check_ads(cast("AdsConnector", connector), account)
        return
    if connector.profile.publishing is not None:
        await check_publish(cast("Publisher", connector), account)
        return
    if connector.profile.website is not None:
        await check_site(cast("SiteConnector", connector), account)
        return
    if connector.profile.email is not None:
        await check_email(cast("EmailSender", connector), account)
        return
    if connector.profile.whatsapp is not None:
        await check_whatsapp(cast("WhatsAppConnector", connector), account)
        return
    if "community.external_reply" in connector.profile.actions:
        await check_external_reply(connector, account)
        return
    if "integration.crm_sync" in connector.profile.actions:
        await check_crm(cast("CrmWriter", connector), account)
        return
    if "website.sitemap_submit" in connector.profile.actions:
        await check_sitemap_submit(connector, replace(account, account_ref="conformance.example"))
        return
    if "content.listing_post" in connector.profile.actions:
        await check_listing(connector, account)
        return
    for action_type in connector.profile.actions:
        action = approved(action_type, key=f"conformance-{action_type}")
        first = await connector.execute(account, action)
        assert isinstance(first, ExecutionResult)
        assert first.status == "succeeded", first
        again = await connector.execute(account, action)
        # Same idempotency key, same platform object: a retry never duplicates.
        assert again.platform_ref == first.platform_ref
        verified = await connector.verify_execution(account, action, first)
        assert verified.verified, verified.detail


async def check_listing(connector: Connector, account: Account) -> None:
    """A business listing (Google Business Profile): an offer or an update post, the opening
    hours and a photo each succeed, verify, and give the same platform object when asked
    again; what the platform refuses (an offer with no title or days, hours that close
    before they open, a photo too small) is refused before anything is made."""
    today = datetime.now(UTC).date()
    offer: dict[str, object] = {
        "kind": "offer", "title": "Conformance offer", "summary": "Ten percent off.",
        "starts_on": str(today), "ends_on": str(today + timedelta(days=3)),
    }  # fmt: skip
    week = [{"day": "MONDAY", "open": "10:00", "close": "18:00"}]
    photo: dict[str, object] = {
        "kind": "photo", "category": "EXTERIOR", "sha256": "0" * 64,
        "width": 800, "height": 600, "size_bytes": 50_000,
    }  # fmt: skip
    good: list[tuple[str, dict[str, object]]] = [
        ("content.listing_post", offer),
        ("content.listing_post", {"kind": "update", "summary": "We moved next door."}),
        ("content.listing_hours", {"kind": "hours", "periods": week}),
        (
            "content.listing_hours",
            {"kind": "special_hours", "starts_on": str(today), "closed": True},
        ),
        ("content.listing_photo", photo),
    ]
    refs = set()
    for n, (action_type, payload) in enumerate(good):
        assert action_type in connector.profile.actions
        action = approved(action_type, key=f"conformance-listing-{n}", **payload)
        first = await connector.execute(account, action)
        assert first.status == "succeeded", first
        assert first.platform_ref is not None
        assert (await connector.execute(account, action)).platform_ref == first.platform_ref
        assert (await connector.verify_execution(account, action, first)).verified
        refs.add(first.platform_ref)
    assert len(refs) == len(good)
    bad: list[tuple[str, dict[str, object]]] = [
        ("content.listing_post", {"kind": "offer", "summary": "No title, no days."}),
        # Closing before opening is the next day (t3-13); closing at the opening time is not.
        ("content.listing_hours", {"kind": "hours", "periods": [{**week[0], "close": "10:00"}]}),
        ("content.listing_photo", {**photo, "width": 100}),
    ]
    for n, (action_type, payload) in enumerate(bad):
        with pytest.raises(PermanentError):
            await connector.execute(
                account, approved(action_type, key=f"conformance-listing-bad-{n}", **payload)
            )
    for action_type in set(connector.profile.actions) - {a for a, _ in good}:
        action = approved(action_type, key=f"conformance-{action_type}")
        first = await connector.execute(account, action)
        assert first.status == "succeeded", first
        assert (await connector.execute(account, action)).platform_ref == first.platform_ref
        assert (await connector.verify_execution(account, action, first)).verified


async def check_crm(connector: CrmWriter, account: Account) -> None:
    """A CRM upsert matches by email: the same record twice is the same CRM contact, a
    result comes back for every record in order, and nothing is written outside demo."""
    action = approved("integration.crm_sync", key="conformance-crm")
    records = tuple(
        CrmRecord(f"k{i}", f"lead{i}@example.com", f"Lead {i}", None, 40 + i, "warm")
        for i in range(3)
    )
    first = await connector.upsert_contacts(account, action, records)
    assert [r.key for r in first] == ["k0", "k1", "k2"]
    assert all(r.status == "sent" and r.provider_ref for r in first)
    again = await connector.upsert_contacts(account, action, records)
    assert [r.provider_ref for r in again] == [r.provider_ref for r in first]
    with pytest.raises(PermanentError):
        await connector.upsert_contacts(replace(account, realm="live"), action, records)


def recent_window(days: int = 14) -> SyncWindow:
    end = date.today() - timedelta(days=1)
    return SyncWindow(end - timedelta(days=days - 1), end)


def demo_account(ref: str = "acct-1") -> Account:
    return Account(organization_id=uuid4(), brand_id=uuid4(), account_ref=ref, realm="demo")
