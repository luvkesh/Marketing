"""Contact search and tags read the same letters the same way (B06): composed and
decomposed forms, Turkish İ and German ß."""

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.contacts.service import fold, tag_text, tags_of
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team

NFD_NAME = "Jose\u0301 Nin\u0303o"


def test_tags_are_composed_and_have_no_stray_dot() -> None:
    assert tags_of(["İSTANBUL", "#Cafe\u0301", "café"]) == ["istanbul", "café"]
    assert tag_text("Straße") == "straße"
    assert fold("İSTANBUL Straße") == "istanbul strasse"
    assert fold(NFD_NAME) == "josé niño"


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def _names(t: Team, query: str) -> list[str]:
    r = await t.call("marketer", "GET", f"/contacts?q={quote(query)}")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return sorted(c["name"] for c in out)


@pytest.mark.integration
async def test_search_finds_names_in_either_form_and_case(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    jose = await t.made(
        "marketer", "POST", "/contacts", {"email": "j@example.com", "name": NFD_NAME}
    )
    assert jose["name"] == "José Niño"  # composed when saved
    await t.made(
        "marketer",
        "POST",
        "/contacts",
        {"email": "i@example.com", "name": "İSTANBUL Straße", "tags": ["İSTANBUL"]},
    )
    # A name saved before names were composed.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE contact SET name = :n WHERE id = :id"), {"n": NFD_NAME, "id": jose["id"]}
        )
    for query in ("José", "josé", "JOSÉ", NFD_NAME):
        assert await _names(t, query) == [NFD_NAME], query
    for query in ("İstanbul", "istanbul", "ISTANBUL", "strasse", "STRASSE", "straße"):
        assert await _names(t, query) == ["İSTANBUL Straße"], query

    r = await t.call("marketer", "GET", f"/contacts?tag={quote('İstanbul')}")
    assert r.status_code == 200, r.text
    assert [c["tags"] for c in r.json()] == [["istanbul"]]
