"""P4 exit demo (backlog 4.6.1, DEVELOPMENT_ROADMAP.md P4 exit criteria): from an approved
brief, master content and three channel adaptations with assets, through QA.

1. From an approved brief, the copywriter writes master content; a prohibited term fails the
   first version's checks and the revision passes them and the Brand Guardian. A person
   approves it, and the social writer adapts it to three formats with assets: an Instagram
   post showing a JPEG drawn from a brand template, a LinkedIn post showing a generated
   image and an uploaded photo, and an X post with the photo. Each passes QA and a person
   approves it.
2. QA failures become revision tasks that say what failed, and the third failed cycle
   escalates to a person.
3. Asset versions record how they were made, their cost and model, their licence and their
   QA history; the same generation asked again is not made or paid for twice.

The copywriter, the social writer and the Brand Guardian answer from scripts, as in the
workflow tests; everything else is the product's own code."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from temporalio.client import Client

from mos.core.config import Settings
from mos.core.storage import S3ObjectStore
from tests import test_adaptation_production_workflow as adaptations
from tests import test_content_production_workflow as content
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import make_client
from tests.test_asset_qa_history import history
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_generated_assets import generate, made_images
from tests.test_master_content import approved_brief
from tests.test_master_content import move as move_master
from tests.test_qa_reviews import failed, prohibit, reviews
from tests.test_template_renders import LAYOUT, png, render, save, stored

pytestmark = pytest.mark.temporal

temporal_client = content.temporal_client
settings = content.settings


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def version_of(t: Team, version_id: str) -> dict[str, Any]:
    r = await t.call("viewer", "GET", f"/asset-versions/{version_id}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def asset_of(t: Team, asset_id: str) -> dict[str, Any]:
    r = await t.call("viewer", "GET", f"/assets/{asset_id}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_an_approved_brief_becomes_master_content_and_three_adaptations_with_assets(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    brief = await approved_brief(t)
    await prohibit(t, "cheapest")

    # 1a. Master content: the first version fails its checks, the revision passes.
    writer = content.Scripted(
        [content.copy("The cheapest hills"), content.copy()], [content.verdict("pass")]
    )
    production = await content.ask(t, brief)
    report = await content.produce(
        temporal_client, settings, test_db, s3_store, t, production, writer
    )
    assert (report.status, report.cycles) == ("ready", 2)
    row, _, tasks = await content.state_of(test_db, t, production)
    assert tasks["write-1"].state == "revision_required"
    assert (tasks["write-1"].state_reason or "").startswith(
        'Revise: headline: Prohibited term "cheapest"'
    )
    master_id = str(row.master_content_id)
    versions = (await t.call("viewer", "GET", f"/master-content?brief_id={brief['id']}")).json()
    assert [(v["version"], v["status"], v["author_type"]) for v in versions] == [
        (2, "in_qa", "agent"),
        (1, "superseded", "agent"),
    ]
    first = await reviews(t, "master_content", versions[1]["id"])
    assert failed(first[0]) == {
        "prohibited_terms": [("headline", 'Prohibited term "cheapest"')],
    }
    second = await reviews(t, "master_content", master_id)
    # The checks, then the QA team: the Brand Guardian and the content critic.
    assert [(r["stage"], r["outcome"]) for r in second] == [
        ("final", "passed"),
        ("final", "passed"),
        ("draft", "passed"),
    ]
    master = (await move_master(t, "approver", {"id": master_id}, "approved")).json()
    assert master["status"] == "approved"

    # The assets: an uploaded photo and logo, a brand template drawn as a JPEG, and a
    # generated image.
    owned = {"basis": "owned"}
    photo = await stored(t, test_db, s3_store, png((30, 90, 160), (1200, 1200)), licence=owned)
    logo = await stored(
        t, test_db, s3_store, png((200, 20, 20), (120, 40)), kind="logo", licence=owned
    )
    template = (await save(t, layout=LAYOUT)).json()["version"]["id"]
    drawn = await render(t, template, photo, logo, output_format="jpeg")
    assert drawn.status_code == 201, drawn.text
    card = drawn.json()["version"]["id"]
    made = await generate(t, output_format="jpeg")
    assert made.status_code == 201, made.text
    hills = made.json()["version"]["id"]

    # 1b. Three adaptations with assets, through QA, each approved by a person.
    social = adaptations.Scripted(
        [
            adaptations.answer(
                adaptations.adapted("instagram", "post", "Monsoon fares to the hills. Book early."),
                adaptations.adapted("linkedin", "post", "Hill stations are a short hop away."),
                adaptations.adapted("x", "post", "Hills, a short flight away."),
            )
        ],
        [adaptations.verdict("pass")] * 3,
    )
    production = await adaptations.ask(
        t,
        master,
        {"channel": "instagram", "format": "post", "asset_version_ids": [card]},
        {"channel": "linkedin", "format": "post", "asset_version_ids": [hills, photo]},
        {"channel": "x", "format": "post", "asset_version_ids": [photo]},
    )
    done = await adaptations.produce(
        temporal_client, settings, test_db, s3_store, t, production, social
    )
    assert (done.status, done.cycles, done.reason) == ("ready", 1, None)
    made_for = (await t.call("viewer", "GET", f"/adaptations?master_content_id={master_id}")).json()
    assert sorted((a["channel"], a["format"], a["status"]) for a in made_for) == [
        ("instagram", "post", "in_qa"),
        ("linkedin", "post", "in_qa"),
        ("x", "post", "in_qa"),
    ]
    for a in made_for:
        checks = await reviews(t, "channel_adaptation", a["id"])
        assert [(r["stage"], r["outcome"]) for r in checks] == [
            ("final", "passed"),
            ("final", "passed"),
            ("draft", "passed"),
        ]
        assert "text_contrast@1" in checks[2]["check_versions"]
        approved = await move_adaptation(t, "approver", a, "approved")
        assert approved.status_code == 200, approved.text
    by_channel = {a["channel"]: a for a in made_for}
    assert by_channel["instagram"]["asset_version_ids"] == [card]
    assert by_channel["linkedin"]["asset_version_ids"] == [hills, photo]

    # 3. How each asset version was made, what it cost, its licence and its QA history.
    generated = await version_of(t, hills)
    assert (generated["origin"], generated["status"], generated["cost_nanos"]) == (
        "generated",
        "stored",
        40_000_000,
    )
    assert (generated["generation"]["provider"], generated["generation"]["model"]) == (
        "fake",
        "fake-image-1",
    )
    assert (await asset_of(t, generated["asset_id"]))["licence"]["basis"] == "generated"
    rendered = await version_of(t, card)
    assert (rendered["origin"], rendered["detected_type"], rendered["cost_nanos"]) == (
        "rendered",
        "image/jpeg",
        0,
    )
    assert rendered["generation"]["template_version_id"] == template
    assert (rendered["generation"]["logo"], rendered["generation"]["findings"]) == (True, [])
    assert (await asset_of(t, rendered["asset_id"]))["licence_state"] == "valid"

    def shown(entries: list[dict[str, Any]]) -> list[tuple[str, int, str, str]]:
        return sorted(
            (h["channel"], h["position"], h["review"]["stage"], h["review"]["outcome"])
            for h in entries
        )

    assert shown(await history(t, card)) == [
        ("instagram", 0, "draft", "passed"),
        ("instagram", 0, "final", "passed"),
        ("instagram", 0, "final", "passed"),
    ]
    assert shown(await history(t, photo)) == [
        ("linkedin", 1, "draft", "passed"),
        ("linkedin", 1, "final", "passed"),
        ("linkedin", 1, "final", "passed"),
        ("x", 0, "draft", "passed"),
        ("x", 0, "final", "passed"),
        ("x", 0, "final", "passed"),
    ]
    assert {h["adaptation_status"] for h in await history(t, hills)} == {"approved"}

    # The same generation asked again is the same version, made and paid for once.
    again = await generate(t, output_format="jpeg", title="Hills again")
    assert again.status_code == 201, again.text
    assert (again.json()["reused"], again.json()["cost_nanos"]) == (True, 0)
    assert again.json()["version"]["id"] == hills
    assert len(await made_images(t, test_db)) == 1


async def test_failed_qa_cycles_become_revisions_and_the_third_goes_to_a_person(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    brief = await approved_brief(t)
    await prohibit(t, "cheapest")
    issue = {
        "severity": "major",
        "rule": "Too vague",
        "excerpt": "Five hill stations",
        "suggestion": "Name them",
    }
    writer = content.Scripted(
        [content.copy("The cheapest hills"), content.copy("Hills 2"), content.copy("Hills 3")],
        [content.verdict("revise", issue)] * 2,
    )
    production = await content.ask(t, brief)
    report = await content.produce(
        temporal_client, settings, test_db, s3_store, t, production, writer
    )

    assert (report.status, report.cycles) == ("escalated", 3)
    assert (report.reason or "").startswith("3 versions failed their review.")
    assert writer.seen == [
        "creative.copy_request@1",
        "creative.copy_request@1",
        "brand_guardian.request@1",
        "creative.copy_request@1",
        "brand_guardian.request@1",
    ]
    # Each revision was told what failed: the checks, then the Brand Guardian.
    assert writer.inputs[1]["revise"]["problems"][0].startswith(
        'headline: Prohibited term "cheapest"'
    )
    assert writer.inputs[3]["revise"]["problems"] == [
        'body: Too vague ("Five hill stations"). Suggestion: Name them'
    ]
    row, instance, tasks = await content.state_of(test_db, t, production)
    assert [tasks[f"write-{n}"].state for n in (1, 2, 3)] == ["revision_required"] * 3
    assert instance.state == "qa_review"
    # The last version waits in QA with its reviews for a person to decide.
    last = await content.version(test_db, t, row.master_content_id)
    assert last.status == "in_qa"
    assert [r["stage"] for r in await reviews(t, "master_content", str(last.id))] == [
        "final",
        "draft",
    ]
    assert UUID(str(last.brief_id)) == UUID(brief["id"])
