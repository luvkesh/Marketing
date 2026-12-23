"""Autonomy settings (backlog 2.4.3): resolution rules, the preview a person acknowledges
before raising a level, and the API that needs that acknowledgement and MFA step-up."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.governance import autonomy
from mos.governance.autonomy import Proposed, behaviour, preview, preview_removal, resolve
from mos.governance.catalog import ACTION_TYPES
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, set_level
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

ORGANIC = [
    "content.publish",
    "content.edit_published",
    "content.delete",
    "content.listing_post",
    "content.listing_hours",
    "content.listing_photo",
    "whatsapp.broadcast",
]
ORGANIC_ALL = [*ORGANIC, "whatsapp.template_submit", "whatsapp.reply"]
BRAND = uuid4()


@dataclass(frozen=True)
class S:
    level: int
    brand_id: UUID | None = None
    department: str | None = None
    channel: str | None = None
    action_type: str | None = None


# --- resolution (AUTONOMY_POLICY.md §2) ----------------------------------------------------


def test_the_most_specific_setting_wins_except_where_lower_is_safer() -> None:
    settings = [
        S(4, department="organic_social"),
        S(2, department="organic_social", channel="instagram"),
        S(5, department="content_strategy"),
        S(3, BRAND, department="content_strategy"),
    ]
    publish = ("organic_social", "content.publish")
    assert resolve(settings, BRAND, publish[0], "instagram", publish[1]) == 2
    assert resolve(settings, BRAND, publish[0], "facebook", publish[1]) == 4
    assert resolve(settings, BRAND, "community", None, "community.reply") == 1  # default
    # Internal actions: the most specific wins, higher or lower.
    assert resolve(settings, BRAND, "content_strategy", None, "calendar.revise_future") == 3
    assert resolve(settings, uuid4(), "content_strategy", None, "calendar.revise_future") == 5
    # Public-facing: an enclosing L2 holds even under a more specific L5.
    tighter = [S(2), S(5, department="organic_social", action_type="content.publish")]
    assert resolve(tighter, BRAND, *publish[:1], None, publish[1]) == 2


@pytest.mark.parametrize(
    ("action", "levels"),
    [
        ("content.publish", ["advisory", "prepare", "approval", "routine", "autonomous"]),
        ("ads.create_campaign", ["advisory", "prepare", "approval", "approval", "autonomous"]),
        ("strategy.revise", ["advisory", "prepare", "approval", "approval", "autonomous"]),
        # Entries within 48 hours always need a person, so L5 adds nothing.
        ("calendar.revise_future", ["advisory", "prepare", "approval", "routine", "routine"]),
    ],
)
def test_what_each_level_lets_agents_do(action: str, levels: list[str]) -> None:
    assert [behaviour(ACTION_TYPES[action], n) for n in range(1, 6)] == levels


# --- preview -------------------------------------------------------------------------------


def test_raising_a_department_lists_what_it_unlocks() -> None:
    changes = preview([], Proposed(3, department="organic_social"))
    assert [c.action_type for c in changes] == ORGANIC_ALL
    assert {(c.brand_id, c.department, c.channel) for c in changes} == {
        (None, "organic_social", None)
    }
    assert all((c.before, c.after, c.unlocks, c.raises) == (1, 3, True, True) for c in changes)
    assert {c.after_behaviour for c in changes} == {"approval"}
    # Always-human actions never appear: no level lets an agent request them.
    everything = preview([], Proposed(5))
    assert "integration.connect" not in {c.action_type for c in everything}
    assert len(everything) == sum(
        len(a.departments) for a in ACTION_TYPES.values() if not a.always_human
    )


def test_places_with_their_own_settings_are_listed_separately() -> None:
    settings = [
        S(4, department="organic_social"),
        S(2, department="organic_social", channel="instagram"),
        S(1, BRAND, department="community"),
    ]
    changes = preview(settings, Proposed(5, department="organic_social"))
    # Instagram stays at its lower L2 for these public-facing actions: nothing changes there.
    assert {c.channel for c in changes} == {None}
    assert {(c.brand_id, c.before, c.after) for c in changes} == {(None, 4, 5), (BRAND, 4, 5)}
    community = preview(settings, Proposed(3, department="community"))
    # The brand with its own L1 keeps it (public-facing: lowest wins); other brands rise.
    assert {c.brand_id for c in community} == {None}


def test_lowering_raises_nothing_and_the_digest_tracks_the_situation() -> None:
    current = [S(3, department="organic_social")]
    lower = preview(current, Proposed(2, department="organic_social"))
    assert lower
    assert not any(c.raises or c.unlocks for c in lower)
    raise_it = Proposed(4, department="organic_social")
    first = autonomy.digest(raise_it, preview(current, raise_it))
    assert first == autonomy.digest(raise_it, preview(current, raise_it))
    # Someone else changed a level since the preview: the same request now means more.
    moved = [S(2, department="organic_social")]
    assert autonomy.digest(raise_it, preview(moved, raise_it)) != first


def test_setting_the_current_level_changes_nothing() -> None:
    assert (
        preview([S(3, department="organic_social")], Proposed(3, department="organic_social")) == []
    )


def test_a_channel_setting_never_concerns_actions_that_cannot_happen_there() -> None:
    instagram = [S(5, channel="instagram")]
    # A test email, a sitemap or a test never goes out on Instagram, so its setting is not theirs.
    assert resolve(instagram, BRAND, "website_seo", "instagram", "email.test_send") == 1
    assert resolve(instagram, BRAND, "experimentation", "instagram", "experiment.start") == 1
    assert resolve(instagram, BRAND, "organic_social", "instagram", "content.publish") == 5
    shown = {c.action_type for c in preview([], Proposed(5, channel="instagram"))}
    assert "content.publish" in shown
    for elsewhere in (
        "email.test_send",
        "website.sitemap_submit",
        "website.indexnow_notify",
        "experiment.start",
        "calendar.plan_month",
        "whatsapp.reply",
    ):
        assert elsewhere not in shown
    assert {c.action_type for c in preview([], Proposed(4, channel="email"))} >= {
        "email.send",
        "email.test_send",
    }


def test_removing_a_setting_previews_the_fall_back_to_the_broader_ones() -> None:
    org_wide = S(4)
    brand = S(2, BRAND)
    settings = [org_wide, brand]
    back = preview_removal(settings, brand)
    assert back
    assert {(c.brand_id, c.before, c.after) for c in back} == {(BRAND, 2, 4)}
    assert all(c.raises for c in back)
    # Taking away the higher, broader one lowers the other brands and raises nothing.
    lower = preview_removal(settings, org_wide)
    assert lower
    assert {c.brand_id for c in lower} == {None}
    assert not any(c.raises for c in lower)
    # A removal is never acknowledged as a set of the same scope.
    removal = autonomy.removal(brand)
    assert autonomy.digest(removal, back) != autonomy.digest(Proposed(4, BRAND), back)


# --- the API -------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def body(level: int, **scope: Any) -> dict[str, Any]:
    return {"level": level, **scope}


async def preview_of(client: AsyncClient, org: Org, **scope: Any) -> dict[str, Any]:
    r = await client.post(
        f"{org.base}/governance/autonomy/preview", json=scope, headers=auth(org.owner)
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


async def autonomy_events(test_db: DbHandles, org: Org) -> list[AuditEvent]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "governance.autonomy.set")
            .order_by(AuditEvent.seq)
        )
        return list(rows)


@pytest.mark.integration
async def test_raising_needs_the_preview_acknowledged_and_a_second_factor(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url = f"{org.base}/governance/autonomy"
    scope = body(3, department="organic_social")
    shown = await preview_of(client, org, **scope)
    assert (shown["current_level"], shown["raises"]) == (None, True)
    assert [c["action_type"] for c in shown["changes"]] == ORGANIC_ALL
    assert shown["changes"][0] | {"action_type": None} == {
        "brand_id": None,
        "department": "organic_social",
        "channel": None,
        "action_type": None,
        "before": 1,
        "after": 3,
        "before_behaviour": "advisory",
        "after_behaviour": "approval",
        "unlocks": True,
    }
    change = {**scope, "reason": "Pilot with approvals"}
    missing = await client.put(url, json=change, headers=auth(org.owner, mfa=True))
    assert (missing.status_code, missing.json()["code"]) == (409, "acknowledgement_required")
    assert missing.json()["detail"]["preview_hash"] == shown["preview_hash"]
    wrong = await client.put(
        url, json={**change, "preview_hash": "0" * 64}, headers=auth(org.owner, mfa=True)
    )
    assert (wrong.status_code, wrong.json()["code"]) == (409, "preview_outdated")
    acknowledged = {**change, "preview_hash": shown["preview_hash"]}
    no_mfa = await client.put(url, json=acknowledged, headers=auth(org.owner))
    assert (no_mfa.status_code, no_mfa.json()["code"]) == (401, "insufficient_user_authentication")
    assert await autonomy_events(test_db, org) == []

    saved = await client.put(url, json=acknowledged, headers=auth(org.owner, mfa=True))
    assert saved.status_code == 200, saved.text
    assert (saved.json()["changed"], saved.json()["setting"]["level"]) == (True, 3)
    (event,) = await autonomy_events(test_db, org)
    assert event.data["raises"] is True
    assert event.data["acknowledged"] == shown["preview_hash"]
    assert (event.data["unlocks"], event.data["changes"]) == (len(ORGANIC_ALL), len(ORGANIC_ALL))
    listed = (await client.get(url, headers=auth(org.owner))).json()
    assert [(s["department"], s["level"]) for s in listed["settings"]] == [("organic_social", 3)]

    # The same level again changes nothing and asks for nothing.
    again = await client.put(url, json=change, headers=auth(org.owner))
    assert (again.status_code, again.json()["changed"]) == (200, False)
    # Lowering applies at once, without a preview or a second factor.
    lower = await client.put(
        url, json={**body(2, department="organic_social"), "reason": "Too fast"},
        headers=auth(org.owner),
    )  # fmt: skip
    assert (lower.status_code, lower.json()["setting"]["level"]) == (200, 2)
    assert len(await autonomy_events(test_db, org)) == 2


@pytest.mark.integration
async def test_a_preview_goes_stale_when_levels_change(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url = f"{org.base}/governance/autonomy"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 3, department="organic_social")
    shown = await preview_of(client, org, **body(4, department="organic_social"))
    # Meanwhile someone lowers organic social to L2: the same request would now jump from
    # L2, not L3, so what was acknowledged no longer describes it.
    r = await client.put(
        url,
        json={**body(2, department="organic_social"), "reason": "Slow down"},
        headers=auth(org.owner),
    )
    assert r.status_code == 200, r.text
    late = await client.put(
        url,
        json={
            **body(4, department="organic_social"),
            "reason": "go now",
            "preview_hash": shown["preview_hash"],
        },
        headers=auth(org.owner, mfa=True),
    )
    assert (late.status_code, late.json()["code"]) == (409, "preview_outdated")


@pytest.mark.integration
async def test_who_may_change_levels(client: AsyncClient, test_db: DbHandles, org: Org) -> None:
    url = f"{org.base}/governance/autonomy"
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer")
    for r in (
        await client.post(f"{url}/preview", json=body(2), headers=auth(marketer)),
        await client.put(url, json={**body(1), "reason": "x" * 3}, headers=auth(marketer)),
    ):
        assert r.status_code == 403
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin", [org.brand_id])
    whole_org = await client.post(f"{url}/preview", json=body(2), headers=auth(admin))
    # A specific reason, so the page can say it is about brands, not the role (t5-06).
    assert (whole_org.status_code, whole_org.json()["code"]) == (403, "all_brands_required")
    other = await client.post(
        f"{url}/preview", json=body(2, brand_id=str(uuid4())), headers=auth(admin)
    )
    assert (other.status_code, other.json()["code"]) == (403, "exceeds_own_brands")
    own = await client.post(
        f"{url}/preview", json=body(2, brand_id=str(org.brand_id)), headers=auth(admin)
    )
    assert own.status_code == 200


@pytest.mark.integration
@pytest.mark.parametrize(
    "bad",
    [
        body(6),
        body(0),
        body(2, department="marketing"),
        body(2, action_type="content.teleport"),
        body(2, channel="Not A Channel"),
        body(2, colour="red"),
    ],
)
async def test_changes_are_validated(client: AsyncClient, org: Org, bad: dict[str, Any]) -> None:
    r = await client.post(
        f"{org.base}/governance/autonomy/preview", json=bad, headers=auth(org.owner)
    )
    assert (r.status_code, r.json()["code"]) == (422, "validation_failed")


@pytest.mark.integration
async def test_other_organizations_cannot_see_or_change_levels(
    client: AsyncClient, org: Org
) -> None:
    stranger = await make_org(client)
    url = f"{org.base}/governance/autonomy"
    assert (await client.get(url, headers=auth(stranger.owner))).status_code in (403, 404)
    r = await client.post(f"{url}/preview", json=body(2), headers=auth(stranger.owner))
    assert r.status_code in (403, 404)


async def removal_events(test_db: DbHandles, org: Org) -> list[AuditEvent]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "governance.autonomy.removed")
            .order_by(AuditEvent.seq)
        )
        return list(rows)


@pytest.mark.integration
async def test_a_choice_is_removed_and_a_removal_that_raises_is_confirmed(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url = f"{org.base}/governance/autonomy"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 3)
        await set_level(session, org.ctx(), 2, brand_id=org.brand_id)
    listed = (await client.get(url, headers=auth(org.owner))).json()["settings"]
    own = next(s for s in listed if s["brand_id"] == str(org.brand_id))
    everyone = next(s for s in listed if s["brand_id"] is None)

    # The brand's own L2 goes: the brand follows All brands' L3 again, which is a raise.
    shown = await client.post(f"{url}/{own['id']}/removal-preview", headers=auth(org.owner))
    assert shown.status_code == 200, shown.text
    found = shown.json()
    assert found["raises"] is True
    assert {(c["before"], c["after"]) for c in found["changes"]} == {(2, 3)}
    missing = await client.post(f"{url}/{own['id']}/remove", json={}, headers=auth(org.owner))
    assert (missing.status_code, missing.json()["code"]) == (409, "acknowledgement_required")
    confirmed = {"reason": "Follow All brands", "preview_hash": found["preview_hash"]}
    no_mfa = await client.post(f"{url}/{own['id']}/remove", json=confirmed, headers=auth(org.owner))
    assert (no_mfa.status_code, no_mfa.json()["code"]) == (401, "insufficient_user_authentication")
    assert await removal_events(test_db, org) == []
    removed = await client.post(
        f"{url}/{own['id']}/remove", json=confirmed, headers=auth(org.owner, mfa=True)
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["setting"]["id"] == own["id"]
    left = (await client.get(url, headers=auth(org.owner))).json()["settings"]
    assert [s["id"] for s in left] == [everyone["id"]]
    (event,) = await removal_events(test_db, org)
    assert (event.entity_id, event.data["raises"], event.data["reason"]) == (
        UUID(own["id"]),
        True,
        "Follow All brands",
    )
    gone = await client.post(f"{url}/{own['id']}/remove", json={}, headers=auth(org.owner))
    assert gone.status_code == 404

    # Removing All brands' L3 only lowers: no preview or second factor needed.
    lowered = await client.post(f"{url}/{everyone['id']}/remove", json={}, headers=auth(org.owner))
    assert lowered.status_code == 200, lowered.text
    assert (await client.get(url, headers=auth(org.owner))).json()["settings"] == []


@pytest.mark.integration
async def test_only_managers_of_this_organization_remove_choices(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url = f"{org.base}/governance/autonomy"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 2)
    (setting,) = (await client.get(url, headers=auth(org.owner))).json()["settings"]
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer")
    for path in ("removal-preview", "remove"):
        r = await client.post(f"{url}/{setting['id']}/{path}", json={}, headers=auth(marketer))
        assert r.status_code == 403
    # An admin limited to one brand cannot take away the All brands choice.
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin", [org.brand_id])
    r = await client.post(f"{url}/{setting['id']}/remove", json={}, headers=auth(admin))
    assert r.status_code in (403, 404)
    # Another organization's owner neither sees nor removes it, by its id or their own org.
    stranger = await make_org(client)
    for base in (url, f"{stranger.base}/governance/autonomy"):
        r = await client.post(
            f"{base}/{setting['id']}/remove", json={}, headers=auth(stranger.owner, mfa=True)
        )
        assert r.status_code in (403, 404)
    assert len((await client.get(url, headers=auth(org.owner))).json()["settings"]) == 1
