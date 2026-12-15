"""Conformance kit every connector must pass (backlog 2.5.1).

Platform connectors run it against recorded fixtures; the simulated connector runs it
directly. Checks are written against the contract and the registries, not against any
one platform.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import cast
from uuid import uuid4

import pytest

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    Connector,
    EmailMessage,
    EmailSender,
    ExecutionResult,
    PermanentError,
    Publisher,
    SiteConnector,
    SyncResult,
    SyncWindow,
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
    assert connector.profile.actions == ("email.send",)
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


async def check_publish(connector: Publisher, account: Account) -> None:
    """Publishers (``profile.publishing`` set). Platforms take no client idempotency key, so
    a second send may make a second post; the contract is instead that ``find_published``
    finds what a send made, so the engine can reconcile before any retry."""
    publishing = connector.profile.publishing
    assert publishing is not None
    assert "content.publish" in connector.profile.actions
    fmt = next(f.format for f in publishing.formats if f.mode == "api")
    assert all(f.reason for f in publishing.formats if f.mode == "assisted")
    copy = {"text": "Conformance"}
    publish = approved("content.publish", key="conformance-publish", format=fmt, copy=copy)
    assert await connector.find_published(account, publish) is None
    first = await connector.execute(account, publish)
    assert first.status == "succeeded", first
    assert first.platform_ref is not None
    verified = await connector.verify_execution(account, publish, first)
    assert verified.verified, verified.detail
    found = await connector.find_published(account, publish)
    assert found is not None
    assert found.platform_ref == first.platform_ref
    assert (await connector.read_post(account, first.platform_ref)).exists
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


async def check_execute(connector: Connector, account: Account) -> None:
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


def recent_window(days: int = 14) -> SyncWindow:
    end = date.today() - timedelta(days=1)
    return SyncWindow(end - timedelta(days=days - 1), end)


def demo_account(ref: str = "acct-1") -> Account:
    return Account(organization_id=uuid4(), brand_id=uuid4(), account_ref=ref, realm="demo")
