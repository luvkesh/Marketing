"""Brand templates part 3 (backlog 4.2.3, 4.4.1): QA reads what the renderer measured.
An adaptation showing a rendered image fails ``text_contrast@1`` for pale text and
``logo_present@1`` without the brand's logo, and the text drawn on it is checked with the
copy."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.creative import checks
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import adapt, approved_master, move
from tests.test_qa_reviews import failed, prohibit, reviews
from tests.test_template_renders import LAYOUT, png, render, save, stored

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_each_render_finding_names_the_image_and_slot() -> None:
    material = checks.Material(
        subject_type="channel_adaptation",
        texts=[],
        claim_ids=[],
        claim_texts={},
        unusable=[],
        renders=[
            checks.RenderFacts(0, [("headline", "Text contrast 1.1:1 is below 3.0:1")], True),
            checks.RenderFacts(2, [], False),
        ],
    )
    result = checks.run(material)
    by_check = {c["check"]: c for c in result.checks}
    assert by_check["text_contrast"]["findings"] == [
        {
            "field": "asset_version_ids[0].headline",
            "rule": "Text contrast 1.1:1 is below 3.0:1",
            "excerpt": None,
        }
    ]
    assert by_check["logo_present"]["findings"] == [
        {
            "field": "asset_version_ids[2]",
            "rule": "Rendered without the brand's logo",
            "excerpt": None,
        }
    ]
    plain = checks.run(
        checks.Material(
            subject_type="channel_adaptation", texts=[], claim_ids=[], claim_texts={}, unusable=[]
        )
    )
    assert {c["check"]: c["outcome"] for c in plain.checks}["text_contrast"] == "passed"


async def in_qa(
    t: Team, master: dict[str, Any], version: str, channel: str = "instagram"
) -> dict[str, list[tuple[str, str]]]:
    """An adaptation showing the version, in QA (one open per channel and format)."""
    a = await adapt(
        t, master, channel=channel, copy={"text": "Cool hills"}, asset_version_ids=[version]
    )
    assert a.status_code == 201, a.text
    assert (await move(t, "marketer", a.json(), "in_qa")).status_code == 200
    review = (await reviews(t, "channel_adaptation", a.json()["id"]))[0]
    assert "text_contrast@1" in review["check_versions"]
    assert "logo_present@1" in review["check_versions"]
    return failed(review)


async def test_qa_fails_pale_text_a_missing_logo_and_prohibited_words_on_renders(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    master = await approved_master(t)
    owned = {"basis": "owned"}
    photo = await stored(t, test_db, s3_store, png((30, 90, 160)), licence=owned)
    logo = await stored(
        t, test_db, s3_store, png((200, 20, 20), (120, 40)), kind="logo", licence=owned
    )
    template = (await save(t, layout=LAYOUT)).json()["version"]["id"]

    good = await render(t, template, photo, logo, output_format="jpeg")
    assert good.status_code == 201, good.text
    assert await in_qa(t, master, good.json()["version"]["id"]) == {}

    pale_slots = [LAYOUT["slots"][0], {**LAYOUT["slots"][1], "colour": "#eeeeee"}]
    pale_template = (await save(t, layout={**LAYOUT, "slots": pale_slots})).json()["version"]
    pale = await t.call(
        "marketer",
        "POST",
        "/assets/renders",
        {
            "template_version_id": pale_template["id"],
            "title": "Pale",
            "texts": {"headline": "Monsoon fares to Goa"},
            "images": {"photo": photo},
            "output_format": "jpeg",
        },
    )
    assert pale.status_code == 201, pale.text
    problems = await in_qa(t, master, pale.json()["version"]["id"], "linkedin")
    assert set(problems) == {"text_contrast", "logo_present"}
    [(field, rule)] = problems["text_contrast"]
    assert field == "asset_version_ids[0].headline"
    assert rule.startswith("Text contrast 1.1:1 is below 3.0:1")
    assert problems["logo_present"] == [
        ("asset_version_ids[0]", "Rendered without the brand's logo")
    ]

    await prohibit(t, "guaranteed")
    loud = await render(
        t, template, photo, logo, texts={"headline": "Guaranteed sunshine"}, output_format="jpeg"
    )
    assert loud.status_code == 201, loud.text
    assert await in_qa(t, master, loud.json()["version"]["id"], "x") == {
        "prohibited_terms": [("asset_version_ids[0].headline", 'Prohibited term "guaranteed"')]
    }
