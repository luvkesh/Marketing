"""Brand languages and language versions of approved content (backlog H.6.1, H.6.2)."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from mos.creative import formats
from mos.languages.service import check
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation

ORIGINAL = {"text": "Fly with Skyways from 2,999 this Diwali"}
HINDI = {"text": "इस दिवाली Skyways के साथ 2,999 से उड़ान भरें"}


def test_checks_find_lost_glossary_terms_figures_fields_and_format_limits() -> None:
    limits = formats.limits("instagram", "post")
    ok = check(ORIGINAL, HINDI, limits, ["Skyways"])
    assert ok["passed"] is True
    assert set(ok["checks"]) == {
        "fields_match@1",
        "format_limits@1",
        "glossary_kept@1",
        "figures_kept@1",
    }

    lost = check(ORIGINAL, {"text": "इस दिवाली स्काईवेज़ के साथ उड़ान भरें"}, limits, ["Skyways"])
    assert lost["passed"] is False
    assert lost["checks"]["glossary_kept@1"] == ["Skyways: not kept as written"]
    assert lost["checks"]["figures_kept@1"] == ["2,999: missing"]

    extra = check(ORIGINAL, {**HINDI, "title": "x"}, limits, [])
    assert extra["checks"]["fields_match@1"] == ["title: not in the original"]

    too_long = check(ORIGINAL, {"text": HINDI["text"] + " " + "अ" * 2300}, limits, [])
    assert too_long["checks"]["format_limits@1"], too_long


@pytest.fixture
async def client(test_db: DbHandles, s3_store: Any) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def set_languages(t: Team, **extra: Any) -> dict[str, Any]:
    body = {
        "languages": ["en-IN", "hi-IN", "ta-IN"],
        "main_language": "en-IN",
        "glossary": [{"term": "Skyways", "note": "brand name, never translated"}],
        **extra,
    }
    r = await t.call("marketer", "PUT", "/languages", body)
    assert r.status_code in (200, 201), r.text
    out: dict[str, Any] = r.json()
    return out


@pytest.mark.integration
async def test_languages_are_set_once_per_brand_and_changed_in_place(t: Team) -> None:
    assert (await t.call("viewer", "GET", "/languages")).json() is None
    body = {"languages": ["en-IN", "hi-IN"], "main_language": "en-IN"}
    assert problem(await t.call("viewer", "PUT", "/languages", body)) == (403, "forbidden")
    bad = {"languages": ["en-IN"], "main_language": "hi-IN"}
    assert (await t.call("marketer", "PUT", "/languages", bad)).status_code == 422
    first = await t.call("marketer", "PUT", "/languages", body)
    assert first.status_code == 201, first.text
    again = await t.call("marketer", "PUT", "/languages", {**body, "languages": ["en-IN"]})
    assert again.status_code == 200
    assert again.json()["languages"] == ["en-IN"]
    assert "pa-IN" in again.json()["supported"]


@pytest.mark.integration
async def test_a_language_version_is_checked_and_approved_by_someone_else(
    t: Team, test_db: DbHandles
) -> None:
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    path = f"/adaptations/{a['id']}/translations"
    hindi = {"language": "hi-IN", "copy": HINDI}
    assert problem(await t.call("marketer", "POST", path, hindi)) == (422, "language_not_used")
    await set_languages(t)
    english = {"language": "en-IN", "copy": ORIGINAL}
    assert problem(await t.call("marketer", "POST", path, english)) == (422, "main_language")

    lost = await t.made(
        "marketer", "POST", path, {"language": "hi-IN", "copy": {"text": "उड़ान भरें"}}
    )
    assert lost["version"] == 1
    assert lost["checks"]["passed"] is False
    decide = f"/translations/{lost['id']}/decision"
    assert problem(await t.call("approver", "POST", decide, {"decision": "approve"})) == (
        409,
        "checks_failed",
    )

    good = await t.made("marketer", "POST", path, hindi)
    assert good["version"] == 2
    assert good["checks"]["passed"] is True
    assert (await t.call("viewer", "GET", f"/translations/{lost['id']}")).json()[
        "status"
    ] == "superseded"

    by_owner = await t.made("owner", "POST", path, {"language": "ta-IN", "copy": ORIGINAL})
    assert problem(
        await t.call(
            "owner", "POST", f"/translations/{by_owner['id']}/decision", {"decision": "approve"}
        )
    ) == (403, "creator_cannot_review")

    decide = f"/translations/{good['id']}/decision"
    assert problem(await t.call("marketer", "POST", decide, {"decision": "approve"})) == (
        403,
        "forbidden",
    )
    approved = await t.call("approver", "POST", decide, {"decision": "approve"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["copy"] == HINDI
    reject = {"decision": "reject", "note": "too formal"}
    assert problem(await t.call("approver", "POST", decide, reject)) == (409, "already_decided")

    newer = await t.made("marketer", "POST", path, hindi)
    approved_again = await t.call(
        "approver", "POST", f"/translations/{newer['id']}/decision", {"decision": "approve"}
    )
    assert approved_again.status_code == 200, approved_again.text
    listed = (await t.call("viewer", "GET", path)).json()
    by_version = {(r["language"], r["version"]): r["status"] for r in listed}
    assert by_version[("hi-IN", 2)] == "superseded"
    assert by_version[("hi-IN", 3)] == "approved"
