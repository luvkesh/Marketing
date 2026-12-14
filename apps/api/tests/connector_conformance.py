"""Conformance kit every connector must pass (backlog 2.5.1).

Platform connectors run it against recorded fixtures; the simulated connector runs it
directly. Checks are written against the contract and the registries, not against any
one platform.
"""

import json
from datetime import date, timedelta
from typing import cast
from uuid import uuid4

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    Connector,
    ExecutionResult,
    Publisher,
    SyncResult,
    SyncWindow,
)
from mos.governance.catalog import ACTION_TYPES
from mos.measurement.service import metric_units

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


async def check_execute(connector: Connector, account: Account) -> None:
    if connector.profile.publishing is not None:
        await check_publish(cast("Publisher", connector), account)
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
