"""Twin state is shared between processes through Redis (mos.connectors.simulated.shared).

Two twin objects stand in for the API's and the connectors worker's: what one publishes,
submits or changes, the other reads. Uses the running Redis (settings.redis_url) under a key
prefix of its own."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from mos.connectors import registry
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated import shared
from mos.connectors.simulated.email import SimulatedEmail
from mos.connectors.simulated.publishing import POST_METRICS, SimulatedPublisher
from mos.connectors.simulated.website import SimulatedSite
from mos.connectors.simulated.whatsapp import TEMPLATES, SimulatedWhatsApp
from mos.core.config import get_settings
from tests.connector_conformance import approved, demo_account

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
async def sharing(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    prefix = f"mos:test-twin:{uuid4().hex[:8]}"
    monkeypatch.setattr(shared, "KEY_PREFIX", prefix)
    monkeypatch.setattr(shared, "enabled", lambda: True)
    yield
    redis = Redis.from_url(str(get_settings().redis_url))
    keys = [k async for k in redis.scan_iter(f"{prefix}:*")]
    if keys:
        await redis.delete(*keys)
    await redis.aclose()


def window_today() -> SyncWindow:
    today = datetime.now(UTC).date()
    return SyncWindow(today - timedelta(days=1), today)


async def test_a_post_the_worker_published_has_numbers_in_the_api() -> None:
    worker, api = SimulatedPublisher("linkedin"), SimulatedPublisher("linkedin")
    account = demo_account(f"li-{uuid4().hex[:6]}")
    action = approved("content.publish", "pub-1", format="post", copy={"text": "Monsoon fares"})
    made = await worker.execute(account, action)
    assert made.status == "succeeded"
    assert api.posts(account.account_ref) == []  # nothing read yet in this process

    result = await api.sync(account, POST_METRICS, window_today())
    assert {d.entity_id for d in result.observations} == {made.platform_ref}
    verified = await api.verify_execution(account, action, made)
    assert verified.verified


async def test_a_page_the_worker_changed_reads_changed_in_the_api() -> None:
    worker, api = SimulatedSite("wordpress"), SimulatedSite("wordpress")
    account = demo_account(f"site-{uuid4().hex[:6]}")
    page = next(p for p in await api.pages(account) if p.path == "/about")
    change = approved(
        "website.content_update",
        key="chg-1",
        ref=page.ref,
        base_version=page.version,
        fields={"title": "About Fares"},
        change_id="chg-1",
    )
    assert (await worker.execute(account, change)).status == "succeeded"
    after = await api.read_page(account, page.ref)
    assert after is not None
    assert after.fields["title"] == "About Fares"
    assert after.version != page.version


async def test_a_template_the_worker_submitted_is_listed_in_the_api() -> None:
    worker, api = SimulatedWhatsApp(), SimulatedWhatsApp()
    account = demo_account(f"wa-{uuid4().hex[:6]}")
    submit = approved(
        "whatsapp.template_submit",
        key="tpl-1",
        name="monsoon_fares",
        language="en",
        category="MARKETING",
        components=[{"type": "BODY", "text": "Fares to Goa from 2,999."}],
    )
    assert (await worker.execute(account, submit)).status == "succeeded"
    names = {t.name for t in await api.templates(account)}
    assert {"hello_world", "monsoon_fares"} <= names
    assert (await api.sync(account, TEMPLATES, window_today())).raw


async def test_email_state_round_trips() -> None:
    twin = SimulatedEmail()
    account = demo_account(f"mail-{uuid4().hex[:6]}")
    await twin.domain(account)
    stored = shared.dump(twin, ("_provider",))
    shared.load(SimulatedEmail(), ("_provider",), stored)


def test_stored_state_builds_only_twin_classes() -> None:
    class Evil:
        pass

    with pytest.raises(shared.StateError):
        shared.dump(type("T", (), {"_provider": Evil()})(), ("_provider",))
    for foreign in ("os:system", "subprocess:Popen", "builtins:eval", "mos.core.config:Settings"):
        stored = json.dumps({"_provider": {"$dc": foreign, "f": {}}}).encode()
        with pytest.raises(shared.StateError):
            shared.load(SimulatedEmail(), ("_provider",), stored)
    # A twin module's name that is not a class (a function) is refused as well.
    func = json.dumps({"_provider": {"$dc": "mos.connectors.simulated.shared:dump", "f": {}}})
    with pytest.raises(shared.StateError):
        shared.load(SimulatedEmail(), ("_provider",), func.encode())


async def test_a_page_a_person_edits_in_the_cms_reads_edited_everywhere() -> None:
    script, api = SimulatedSite("wordpress"), SimulatedSite("wordpress")
    account = demo_account(f"site-{uuid4().hex[:6]}")
    page = next(p for p in await api.pages(account) if p.path == "/about")
    script.edit_on_site(account.account_ref, "/about", title="About the team")
    after = await api.read_page(account, page.ref)
    assert after is not None
    assert after.fields["title"] == "About the team"
    assert after.version != page.version


async def test_starting_over_empties_a_platform_a_process_already_read() -> None:
    """A film's ad campaigns must not show in the next film's account of the same ID."""
    api = SimulatedPublisher("linkedin")
    account = demo_account(f"li-{uuid4().hex[:6]}")
    action = approved("content.publish", "pub-1", format="post", copy={"text": "Monsoon fares"})
    made = await api.execute(account, action)
    assert made.status == "succeeded"

    just_made = [SimulatedPublisher("linkedin"), SimulatedEmail(), object()]
    assert shared.start_over(just_made) == ["simulated_linkedin", "simulated_email"]

    # The same process that published reads the empty platform, not its own copy.
    result = await api.sync(account, POST_METRICS, window_today())
    assert not result.observations
    assert api.posts(account.account_ref) == []


def test_every_shared_twin_can_start_over() -> None:
    twins = registry.connectors().values()
    shares = {t.profile.platform for t in twins if hasattr(type(t), "__twin_attrs__")}
    assert {"simulated_meta_ads", "simulated_google_ads", "simulated_whatsapp"} <= shares
    assert set(shared.start_over(twins)) == shares
