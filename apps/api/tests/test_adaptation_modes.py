"""Adaptation modes checked (backlog 5.2.1): a "reuse" keeps the master content's words as
written and a "minor" edit keeps most of them; the other modes are free. A reuse that
changed the text fails QA naming the field. Text-only formats need no media."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from mos.creative import checks, formats
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import adapt, approved_master
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_qa_reviews import failed, reviews

MASTER = (
    "Beat the heat in the hills",
    "Hill stations are a short flight away this monsoon.",
    "Five hill stations within two hours of a metro, and how to plan them.",
)


def found(mode: str, copy: dict[str, Any]) -> list[tuple[str, str]]:
    material = checks.Material(
        subject_type="channel_adaptation",
        texts=[],
        claim_ids=[],
        claim_texts={},
        unusable=[],
        mode=mode,
        copy=copy,
        master_texts=MASTER,
    )
    result = {c["check"]: c for c in checks.run(material).checks}["adaptation_mode"]
    return [(f["field"], f["rule"]) for f in result["findings"]]


def test_reuse_keeps_the_master_s_words_as_written() -> None:
    whole = {
        "text": "Beat the heat in the hills\n\nHill stations are a short flight away this monsoon."
    }
    assert found("reuse", whole) == []
    assert found("reuse", {"posts": ["Beat the heat in the hills", "Five hill stations"]}) == []
    # Tags and buttons are not the master's prose.
    assert found("reuse", {"text": "Beat the heat in the hills", "tags": ["monsoon"]}) == []
    changed = found("reuse", {"title": "Beat the heat", "description": "Beat the heat in hills"})
    assert changed == [("description", checks.REUSE_CHANGED)]
    cased = found("reuse", {"posts": ["beat the heat in the hills"]})
    assert cased == [("posts[0]", checks.REUSE_CHANGED)]


def test_minor_keeps_most_of_the_master_s_words() -> None:
    trimmed = {"text": "Beat the heat in the hills! Hill stations are a short flight away."}
    assert found("minor", trimmed) == []
    tagged = {"text": "Beat the heat in the hills this monsoon #monsoon"}
    assert found("minor", tagged) == []
    rewritten = {"text": "Escape the summer: book a mountain break with us today"}
    assert found("minor", rewritten) == [
        (
            "text",
            '"Small edits" changed 80% of the main version\'s words here, and allows at most 25%. '
            'Pick "Convert to another form" or "Rewritten for the channel", or keep closer to the '
            "main version",
        )
    ]
    for free in ("convert", "redevelop", "original"):
        assert found(free, rewritten) == []


def test_text_only_formats_need_no_media() -> None:
    for channel in ("x", "linkedin", "facebook"):
        limits = formats.limits(channel, "post")
        assert limits is not None
        assert formats.breaches(limits, {"text": "Beat the heat in the hills"}, []) == []


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_a_reuse_that_changed_the_text_fails_qa_naming_the_field(t: Team) -> None:
    master = await approved_master(t)

    async def qa(mode: str, text: str) -> dict[str, list[tuple[str, str]]]:
        made = await adapt(t, master, channel="x", format="post", mode=mode, copy={"text": text})
        assert made.status_code == 201, made.text
        a = made.json()
        assert (await move_adaptation(t, "marketer", a, "in_qa")).status_code == 200
        review = (await reviews(t, "channel_adaptation", a["id"]))[0]
        assert "adaptation_mode@1" in review["check_versions"]
        # Reject it either way, so the next version can be written.
        assert (await move_adaptation(t, "approver", a, "rejected", "Next")).status_code == 200
        return failed(review)

    assert await qa("reuse", "Beat the heat in the hills") == {}
    assert await qa("reuse", "Beat the heat in the mountains") == {
        "adaptation_mode": [("text", checks.REUSE_CHANGED)]
    }
    assert (
        await qa("minor", "Beat the heat in the hills: hill stations are a short flight away.")
        == {}
    )
    assert await qa("convert", "Mountains, cool air and a quick flight: plan it now.") == {}
