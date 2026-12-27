"""Channel adaptations (backlog 4.2.2, part 1): approved master content adapted to a channel
format, refused with every breach named when over the format's limits (never cut), checked
in QA with the format and asset checks, approved by someone else, and never edited."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub, qa_team_reads
from tests.test_calendar import Team, problem, team
from tests.test_master_content import approved_brief, written
from tests.test_master_content import move as move_master
from tests.test_qa_reviews import failed, prohibit, reviews

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def approved_master(t: Team, **fields: Any) -> dict[str, Any]:
    m = await written(t, await approved_brief(t), **fields)
    assert (await move_master(t, "marketer", m, "in_qa")).status_code == 200
    r = await move_master(t, "approver", m, "approved")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def stored_image(
    t: Team,
    test_db: DbHandles,
    width: int,
    height: int,
    mime: str = "image/jpeg",
    size: int = 400_000,
    *,
    licensed: bool = True,
) -> str:
    """An asset version as the upload pipeline would leave it once stored and measured,
    its asset owned by the brand (a licence) unless ``licensed`` is false."""
    r = await t.call(
        "owner",
        "POST",
        "/assets",
        {"title": "Hills", "filename": "hills.jpg", "content_type": "image/png", "size_bytes": 1},
    )
    assert r.status_code == 201, r.text
    version_id: str = r.json()["version"]["id"]
    system = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(system, test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE asset_version SET status = 'stored', scan_status = 'clean',"
                " sha256 = :sha, detected_type = :mime, size_bytes = :size,"
                " width = :width, height = :height WHERE id = :id"
            ),
            {
                "sha": uuid4().hex * 2,
                "mime": mime,
                "size": size,
                "width": width,
                "height": height,
                "id": version_id,
            },
        )
    if licensed:
        asset_id = r.json()["asset"]["id"]
        owned = {"basis": "owned"}
        recorded = await t.call("owner", "POST", f"/assets/{asset_id}/licences", owned)
        assert recorded.status_code == 201, recorded.text
    return version_id


async def adapt(
    t: Team,
    master: dict[str, Any],
    who: str = "marketer",
    *,
    channel: str = "instagram",
    format: str = "post",
    mode: str = "convert",
    **fields: Any,
) -> Response:
    body = {
        "master_content_id": master["id"],
        "channel": channel,
        "format": format,
        "mode": mode,
        **fields,
    }
    return await t.call(who, "POST", "/adaptations", body)


async def move(
    t: Team, who: str, a: dict[str, Any], status: str, note: str | None = None
) -> Response:
    if status == "approved" and t.maker is not None:
        # The QA team reads a person's version before anyone may approve it.
        await qa_team_reads(t.maker, UUID(t.org), UUID(a["id"]))
    body = {"status": status, "note": note}
    return await t.call(who, "POST", f"/adaptations/{a['id']}/status", body)


async def test_an_adaptation_fits_its_format_or_every_breach_is_named(
    t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1350)
    caption = "Five hill stations within two hours. #monsoon #travel"
    r = await adapt(t, master, copy={"text": caption}, asset_version_ids=[photo])
    assert r.status_code == 201, r.text
    a = r.json()
    assert (a["version"], a["status"], a["mode"], a["author_type"]) == (
        1,
        "draft",
        "convert",
        "user",
    )
    assert (a["copy"], a["asset_version_ids"], a["brief_id"]) == (
        {"text": caption},
        [photo],
        master["brief_id"],
    )

    # Over the limits: refused with every breach, nothing cut or stored.
    tall_png = await stored_image(t, test_db, 1000, 2000, "image/png", 9_000_000)
    r = await adapt(t, master, copy={"text": "x" * 2_201}, asset_version_ids=[tall_png])
    assert problem(r) == (422, "over_format_limit")
    assert [(d["field"], d["rule"]) for d in r.json()["detail"]] == [
        ("text", "Over 2,200 characters (2,201)"),
        ("media[0]", "Type image/png not accepted"),
        ("media[0]", "File larger than 8 MB"),
        ("media[0]", "Aspect ratio 1000:2000 outside 4:5 to 1.91:1"),
    ]
    thread = await adapt(
        t, master, channel="x", format="thread", mode="convert", copy={"posts": ["ok", "日" * 141]}
    )
    assert problem(thread) == (422, "over_format_limit")
    assert thread.json()["detail"] == [{"field": "posts[1]", "rule": "Over 280 characters (282)"}]

    # Only the format's own fields, in their shape, for a calendar format.
    assert problem(await adapt(t, master, copy={"title": "Hills"})) == (422, "unknown_field")
    tags = await adapt(t, master, channel="youtube", format="short", copy={"tags": "hills"})
    assert problem(tags) == (422, "list_expected")
    assert problem(await adapt(t, master, format="tweet")) == (422, "unknown_format")
    assert problem(await adapt(t, master, mode="copy")) == (422, "validation_failed")
    pending = await t.call(
        "owner",
        "POST",
        "/assets",
        {"title": "Draft", "filename": "d.png", "content_type": "image/png", "size_bytes": 1},
    )
    unstored = pending.json()["version"]["id"]
    r = await adapt(t, master, asset_version_ids=[unstored])
    assert problem(r) == (422, "asset_not_usable")
    assert r.json()["detail"] == [unstored]

    # Only approved master content is adapted.
    draft = await written(t, await approved_brief(t))
    assert problem(await adapt(t, draft)) == (409, "master_not_approved")
    # One open version per brief and format; a new one starts from it.
    again = await adapt(t, master, copy={"text": "Other words"}, asset_version_ids=[photo])
    assert problem(again) == (409, "adaptation_in_progress")
    v2 = await adapt(
        t, master, copy={"text": "Hills, closer"}, asset_version_ids=[photo], based_on_id=a["id"]
    )
    assert v2.status_code == 201, v2.text
    assert v2.json()["version"] == 2
    old = (await t.call("viewer", "GET", f"/adaptations/{a['id']}")).json()
    assert (old["status"], old["superseded_by_id"]) == ("superseded", v2.json()["id"])


async def test_qa_checks_the_format_and_assets_and_someone_else_approves(
    t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1080)
    a = (await adapt(t, master, copy={"text": "Cool hills"}, asset_version_ids=[photo])).json()
    assert (await move(t, "marketer", a, "in_qa")).status_code == 200
    review = (await reviews(t, "channel_adaptation", a["id"]))[0]
    assert review["outcome"] == "passed", review
    assert review["check_versions"] == [
        "adaptation_mode@1",
        "assets_usable@1",
        "brand_fit@1",
        "claims_usable@1",
        "disclosures_present@1",
        "figures_from_claims@1",
        "format_limits@1",
        "licences_valid@1",
        "logo_present@1",
        "prohibited_terms@1",
        "text_contrast@1",
    ]
    assert review["channel_adaptation_id"] == a["id"]
    assert problem(await move(t, "marketer", a, "approved")) == (403, "forbidden")
    listed = await t.call("approver", "GET", "/adaptations?status=in_qa")
    assert [(x["id"], x["checks_passed"]) for x in listed.json()] == [(a["id"], True)]
    r = await move(t, "approver", a, "approved")
    assert r.status_code == 200, r.text
    assert r.json()["decided_by_id"] is not None

    # The rules change, or the asset is archived: QA fails, naming the field and the rule.
    await prohibit(t, "cheapest")
    v2 = (
        await adapt(
            t,
            master,
            copy={"text": "The cheapest hills, 50% off"},
            asset_version_ids=[photo],
        )
    ).json()
    asset_id = (await t.call("viewer", "GET", f"/asset-versions/{photo}")).json()["asset_id"]
    archived = await t.call("owner", "POST", f"/assets/{asset_id}/status", {"status": "archived"})
    assert archived.status_code == 200, archived.text
    assert (await move(t, "marketer", v2, "in_qa")).status_code == 200
    review = (await reviews(t, "channel_adaptation", v2["id"]))[0]
    found = failed(review)
    assert found["prohibited_terms"] == [("text", 'Prohibited term "cheapest"')]
    assert found["figures_from_claims"] == [("text", "Figure not in the claims this content names")]
    assert found["assets_usable"] == [
        ("asset_version_ids[0]", "Asset version not stored, or its asset archived")
    ]
    # The archived asset no longer counts as media: the post now lacks its image.
    assert found["format_limits"] == [("media", "Needs at least 1 picture or video (has 0)")]
    assert problem(await move(t, "approver", v2, "approved")) == (409, "qa_not_passed")
    shown = (await t.call("approver", "GET", f"/adaptations/{v2['id']}")).json()
    assert (shown["status"], shown["checks_passed"]) == ("in_qa", False)
    r = await move(t, "approver", v2, "rejected", "Fix the wording")
    assert r.status_code == 200, r.text
    first = (await t.call("viewer", "GET", f"/adaptations/{a['id']}")).json()
    assert first["status"] == "approved"


async def test_versions_never_change_and_stay_in_their_organization(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    story = await stored_image(t, test_db, 1080, 1920)
    made = await adapt(t, master, format="story", mode="redevelop", asset_version_ids=[story])
    assert made.status_code == 201, made.text
    a = made.json()
    assert a["copy"] == {}
    assert problem(await adapt(t, master, "viewer")) == (403, "forbidden")
    system = OrgContext(UUID(t.org), "system", None)
    with pytest.raises(DBAPIError, match="never edited"):
        async with tenant_session(system, test_db.app_maker) as s:
            await s.execute(
                text('UPDATE channel_adaptation SET copy = \'{"text": "x"}\' WHERE id = :id'),
                {"id": a["id"]},
            )
    with pytest.raises(DBAPIError, match="names_its_author"):
        async with tenant_session(system, test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO channel_adaptation (id, organization_id, brand_id,"
                    " master_content_id, brief_id, calendar_entry_id, channel, format, mode,"
                    " version, status, copy, asset_version_ids, data_realm, author_type)"
                    " SELECT gen_random_uuid(), organization_id, brand_id, master_content_id,"
                    " brief_id, calendar_entry_id, channel, format, mode, 9, 'superseded',"
                    " copy, asset_version_ids, data_realm, 'user' FROM channel_adaptation"
                    " WHERE id = :id"
                ),
                {"id": a["id"]},
            )

    stranger = new_sub()
    await new_org(client, stranger)
    for path in ("/adaptations", f"/adaptations/{a['id']}"):
        r = await client.get(f"{t.base}{path}", headers=auth(stranger))
        assert r.status_code in (403, 404), r.text
    listed = (
        await t.call("viewer", "GET", f"/adaptations?master_content_id={master['id']}")
    ).json()
    assert [x["id"] for x in listed] == [a["id"]]
