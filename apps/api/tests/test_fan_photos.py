"""Fan Photos: a customer's post is reused only after its owner says yes, the record keeps
what they were asked and their own words, and a change of mind stops every post that shows
the photo."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.community import fan_photos
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.creative import licences
from mos.creative.models import AssetLicense, AssetVersion
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import stored_image

POST = "https://www.instagram.com/p/C1fanpost1/"


def test_the_platform_comes_from_the_link() -> None:
    assert fan_photos.platform_of(POST) == "instagram"
    assert fan_photos.platform_of("https://m.facebook.com/story.php?id=1") == "facebook"
    assert fan_photos.platform_of("https://youtu.be/abc") == "youtube"
    assert fan_photos.platform_of("https://twitter.com/a/status/1") == "x"
    assert fan_photos.platform_of("https://instagram.com.evil.test/p/1") == "other"
    assert fan_photos.platform_of("https://notinstagram.com/p/1") == "other"


def test_links_and_handles_are_checked() -> None:
    with pytest.raises(ProblemError):
        fan_photos.clean_url("http://www.instagram.com/p/1")
    with pytest.raises(ProblemError):
        fan_photos.clean_url("instagram.com/p/1")
    assert fan_photos.clean_handle("  @goa_trips ") == "goa_trips"
    with pytest.raises(ProblemError):
        fan_photos.clean_handle("two words")


def test_the_yes_words_and_the_ask() -> None:
    assert fan_photos.agree_tag("Aero saver") == "#YesAeroSaver"
    assert fan_photos.agree_tag("!!!") == "#YesPlease"
    ask = fan_photos.draft_ask("Aero Saver", "goa_trips", "#YesAeroSaver", "posts_and_ads")
    assert "@goa_trips" in ask
    assert "#YesAeroSaver" in ask
    assert "in our ads" in ask
    assert "change your mind" in ask
    assert "in our ads" not in fan_photos.draft_ask("A", "b", "#YesA", "posts")


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    org = UUID(t.org)
    return OrgContext(org_id=org, actor_type="system", actor_id=org)


async def added(t: Team, url: str = POST, **fields: Any) -> dict[str, Any]:
    body = {"post_url": url, "author_handle": "@goa_trips", **fields}
    return await t.made("marketer", "POST", "/fan-photos", body)


async def asked(t: Team, row: dict[str, Any]) -> dict[str, Any]:
    path = f"/fan-photos/{row['id']}"
    ask = (await t.call("viewer", "GET", f"{path}/ask?scope=posts_and_ads")).json()["text"]
    body = {"request": ask, "via": "comment", "scope": "posts_and_ads"}
    return await t.made("marketer", "POST", f"{path}/asked", body)


async def agreed(t: Team, row: dict[str, Any]) -> dict[str, Any]:
    body = {
        "yes": True,
        "words": f"Sure, go ahead! {row['agree_tag']}",
        "via": "comment",
        "from_owner": True,
        "proof_url": POST,
    }
    return await t.made("marketer", "POST", f"/fan-photos/{row['id']}/answer", body)


async def asset_of(test_db: DbHandles, t: Team, version_id: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as s:
        version = await s.get(AssetVersion, UUID(version_id))
        assert version is not None
        return str(version.asset_id)


async def licence_state(test_db: DbHandles, t: Team, asset_id: str) -> tuple[str, str]:
    async with tenant_session(system(t), test_db.app_maker) as s:
        current = (await licences.current(s, [UUID(asset_id)]))[UUID(asset_id)]
        on = await licences.today(s, UUID(t.brand))
        return licences.state(current, on), current.reference or ""


@pytest.mark.integration
async def test_a_photo_is_usable_only_after_its_owner_says_yes(t: Team, test_db: DbHandles) -> None:
    row = await added(t, caption="Sunset at Baga with my Aero Saver deal")
    assert (row["platform"], row["author_handle"], row["status"]) == (
        "instagram",
        "goa_trips",
        "found",
    )
    assert row["agree_tag"].startswith("#Yes")
    r = await t.call("marketer", "POST", "/fan-photos", {"post_url": POST, "author_handle": "x"})
    assert (r.status_code, r.json()["code"]) == (409, "already_added")

    version = await stored_image(t, test_db, 1080, 1080, licensed=False)
    asset = await asset_of(test_db, t, version)
    path = f"/fan-photos/{row['id']}"

    # No yes before an ask, and no file before a yes.
    r = await t.call("marketer", "POST", f"{path}/answer", {"yes": True, "via": "comment"})
    assert (r.status_code, r.json()["code"]) == (409, "fan_photo_state")
    r = await t.call("marketer", "POST", f"{path}/photo", {"asset_id": asset})
    assert (r.status_code, r.json()["code"]) == (409, "fan_photo_state")

    # The ask must keep the yes words.
    r = await t.call(
        "marketer",
        "POST",
        f"{path}/asked",
        {"request": "Can we use it?", "via": "comment", "scope": "posts"},
    )
    assert (r.status_code, r.json()["code"]) == (422, "tag_missing")
    row = await asked(t, row)
    assert (row["status"], row["scope"]) == ("asked", "posts_and_ads")
    assert row["agree_tag"] in row["request"]

    # A yes comes from who posted it, in their own words; in a comment, with the yes words.
    bad = {"yes": True, "words": "ok", "via": "comment", "from_owner": True}
    r = await t.call("marketer", "POST", f"{path}/answer", bad)
    assert (r.status_code, r.json()["code"]) == (422, "tag_missing")
    r = await t.call("marketer", "POST", f"{path}/answer", {**bad, "from_owner": False})
    assert (r.status_code, r.json()["code"]) == (422, "owner_required")
    r = await t.call("viewer", "POST", f"{path}/answer", {**bad, "words": row["agree_tag"]})
    assert r.status_code == 403
    row = await agreed(t, row)
    assert row["status"] == "agreed"

    kept = await t.made("marketer", "POST", f"{path}/photo", {"asset_id": asset})
    assert kept["asset_id"] == asset
    assert (kept["photo_version_id"], kept["photo_type"]) == (version, "image/jpeg")
    state, reference = await licence_state(test_db, t, asset)
    assert (state, reference) == ("valid", f"fan-photo:{row['id']}")
    async with tenant_session(system(t), test_db.app_maker) as s:
        lic = await s.scalar(
            select(AssetLicense)
            .where(AssetLicense.asset_id == UUID(asset))
            .order_by(AssetLicense.created_at.desc())
        )
        assert lic is not None
        assert lic.basis == "licensed"
        assert lic.licensor == "@goa_trips on Instagram"
        assert "Sure, go ahead!" in (lic.terms or "")
        assert "What they were asked" in (lic.terms or "")
        assert "ads" in (lic.scope or "")
        assert lic.source_url == POST
    files = (await t.call("viewer", "GET", f"/assets/{asset}")).json()
    assert "fan-photo" in files["tags"]

    # One file is one fan photo.
    other = await asked(t, await added(t, "https://www.instagram.com/p/C2other/"))
    other = await agreed(t, other)
    r = await t.call("marketer", "POST", f"/fan-photos/{other['id']}/photo", {"asset_id": asset})
    assert (r.status_code, r.json()["code"]) == (409, "asset_taken")

    detail = (await t.call("viewer", "GET", path)).json()
    assert [e["kind"] for e in detail["history"]] == ["added", "asked", "agreed", "photo_kept"]
    assert detail["history"][1]["words"] == row["request"]
    assert detail["history"][2]["words"].startswith("Sure, go ahead!")
    assert detail["uses"] == []

    # Nothing was sent: no action reached the gateway.
    async with tenant_session(system(t), test_db.app_maker) as s:
        sent = await s.scalar(select(func.count()).select_from(ActionRequest))
    assert sent == 0


@pytest.mark.integration
async def test_a_change_of_mind_ends_the_licence_and_archives_the_file(
    t: Team, test_db: DbHandles
) -> None:
    row = await agreed(t, await asked(t, await added(t)))
    version = await stored_image(t, test_db, 1080, 1350, licensed=False)
    asset = await asset_of(test_db, t, version)
    path = f"/fan-photos/{row['id']}"
    await t.made("marketer", "POST", f"{path}/photo", {"asset_id": asset})

    body = {"words": "Please take it down", "via": "message"}
    gone = await t.made("marketer", "POST", f"{path}/withdrawn", body)
    assert gone["status"] == "withdrawn"
    assert gone["history"][-1]["kind"] == "withdrawn"
    assert gone["history"][-1]["words"] == "Please take it down"
    state, reference = await licence_state(test_db, t, asset)
    assert (state, reference) == ("expired", f"fan-photo:{row['id']}")
    files = (await t.call("viewer", "GET", f"/assets/{asset}")).json()
    assert files["status"] == "archived"
    # The yes stays in the record, and nothing can be answered again.
    assert [e["kind"] for e in gone["history"]].count("agreed") == 1
    r = await t.call("marketer", "POST", f"{path}/withdrawn", body)
    assert (r.status_code, r.json()["code"]) == (409, "fan_photo_state")

    counts = (await t.call("viewer", "GET", "/fan-photos/counts")).json()["counts"]
    assert counts["withdrawn"] == 1
    assert counts["found"] == 0
    listed = (await t.call("viewer", "GET", "/fan-photos?status=withdrawn")).json()
    assert [r["id"] for r in listed] == [row["id"]]

    async with tenant_session(system(t), test_db.app_maker) as s:
        actions = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("fan_photo.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "fan_photo.added",
        "fan_photo.asked",
        "fan_photo.agreed",
        "fan_photo.photo_kept",
        "fan_photo.withdrawn",
    ]


@pytest.mark.integration
async def test_no_and_dismiss(t: Team) -> None:
    row = await asked(t, await added(t))
    no = {"yes": False, "words": "No thanks", "via": "message"}
    said = await t.made("marketer", "POST", f"/fan-photos/{row['id']}/answer", no)
    assert said["status"] == "declined"
    other = await added(t, "https://www.facebook.com/photo/?fbid=1")
    assert other["platform"] == "facebook"
    path = f"/fan-photos/{other['id']}/dismiss"
    assert (await t.made("marketer", "POST", path, {}))["status"] == "dismissed"
    assert (await t.made("marketer", "POST", path, {"back": True}))["status"] == "found"


@pytest.mark.integration
async def test_only_a_person_records_an_answer(t: Team, test_db: DbHandles) -> None:
    row = await asked(t, await added(t))
    async with tenant_session(system(t), test_db.app_maker) as s:
        with pytest.raises(ProblemError) as e:
            await fan_photos.answered(
                s,
                system(t),
                UUID(t.brand),
                UUID(row["id"]),
                yes=True,
                words=row["agree_tag"],
                via="comment",
                from_owner=True,
            )
    assert e.value.code == "person_required"


@pytest.mark.integration
async def test_the_record_cannot_be_changed(t: Team, test_db: DbHandles) -> None:
    row = await agreed(t, await asked(t, await added(t)))
    async with tenant_session(system(t), test_db.app_maker) as s:
        with pytest.raises(DBAPIError):
            await s.execute(
                text("UPDATE fan_photo_event SET words = 'changed' WHERE fan_photo_id = :id"),
                {"id": row["id"]},
            )
    async with tenant_session(system(t), test_db.app_maker) as s:
        with pytest.raises(DBAPIError):
            await s.execute(
                text("DELETE FROM fan_photo_event WHERE fan_photo_id = :id"), {"id": row["id"]}
            )


@pytest.mark.integration
async def test_another_organization_sees_no_fan_photo(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    row = await asked(t, await added(t))
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/fan-photos")).json() == []
    path = f"/fan-photos/{row['id']}"
    assert (await other.call("viewer", "GET", path)).status_code == 404
    assert (await other.call("viewer", "GET", f"{path}/ask")).status_code == 404
    for step, body in (
        ("asked", {"request": row["request"], "via": "comment", "scope": "posts"}),
        ("answer", {"yes": False, "via": "comment"}),
        ("photo", {"asset_id": row["id"]}),
        ("withdrawn", {"via": "message"}),
        ("dismiss", {}),
    ):
        r = await other.call("marketer", "POST", f"{path}/{step}", body)
        assert r.status_code == 404, step
    counts = (await other.call("viewer", "GET", "/fan-photos/counts")).json()["counts"]
    assert sum(counts.values()) == 0
    # The same link can be added by another business.
    assert (await added(other))["status"] == "found"
