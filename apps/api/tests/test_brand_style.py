"""Brand style and the brand card: every writer, the Brand Guardian and every picture
prompt read where the brand sits, its personality and its main and niche customers."""

from collections.abc import AsyncIterator
from datetime import date
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.agent_context import builder
from mos.brand import style
from mos.brand.schemas import BrandStyle
from mos.core.db import OrgContext, tenant_session
from mos.creative import checks
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team
from tests.test_master_content import approved_brief, move, written
from tests.test_qa_reviews import failed, reviews

GYM = BrandStyle(
    tier="premium",
    traits=["youthful", "bold", "youthful"],
    in_their_words="Strong at every age",
    picture_look="real members training, morning light",
    never=["before and after body shots"],
)
YOUTH = style.AudienceNote(
    "Young professionals", "core", "age 22-32; Pune", "short, upbeat", "training together"
)
ELDERS = style.AudienceNote(
    "Members over 60", "niche", "age 60+", "respectful, encouraging", None, "younger and strong"
)


# --- the card, in code --------------------------------------------------------------------


def test_the_card_names_position_personality_and_main_and_niche_customers() -> None:
    assert GYM.traits == ["youthful", "bold"]  # each trait once
    card = style.card_text("Iron Club", GYM, [ELDERS, YOUTH], industry="Fitness")
    assert card is not None
    lines = card.splitlines()
    assert lines[1] == "Industry: Fitness."
    assert lines[2].startswith("Position: Premium. Write: Polished and confident.")
    assert lines[3].startswith("Personality: youthful (energetic")
    assert '"Strong at every age"' in card
    core = lines.index("Main customers (most posts speak to them first):")
    assert lines[core + 1] == (
        "- Young professionals (age 22-32; Pune); speak to them: short, upbeat; "
        "show them: training together"
    )
    assert any(line.startswith("Niche customers") for line in lines)
    assert "make them feel: younger and strong" in card
    assert "Never: before and after body shots." in card
    assert "keep only the idea" in card  # inspirations are remade, never copied
    assert "never a plain greeting with a logo" in card  # wishes are creative
    bare = style.card_text("Iron Club", None, [])
    assert bare.startswith("Quality rules for every post of Iron Club.")
    assert "keep only the idea" in bare
    assert "Position:" not in bare


def test_the_picture_look_is_short_and_fits_in_the_prompt() -> None:
    look = style.picture_look(GYM, [YOUTH])
    assert look is not None
    assert look.startswith("real members training, morning light; clean, well lit")
    assert "people: training together" in look
    long = BrandStyle(tier="luxury", picture_look="x " * 299)
    assert len(style.picture_look(long, []) or "") <= style.MAX_LOOK
    prompt = style.with_look("A gym at dawn", look, 2_000)
    assert prompt == f"A gym at dawn\n\nBrand look: {look}"
    assert len(style.with_look("p" * 1_900, look, 2_000)) <= 2_000
    assert style.with_look("p" * 1_990, look, 2_000) == "p" * 1_990  # no room: left out
    assert style.with_avoid(None, "clutter", 2_000) == "clutter"
    assert style.with_avoid("blur", "clutter", 2_000) == "blur, clutter"


def _fit(tier: str | None, *texts: str) -> list[tuple[str, str]]:
    material = checks.Material(
        subject_type="master_content",
        texts=[(f"t{i}", t) for i, t in enumerate(texts)],
        claim_ids=[],
        claim_texts={},
        unusable=[],
        tier=tier,
    )
    result = {c["check"]: c for c in checks.run(material).checks}["brand_fit"]
    return [(f["field"], f["rule"]) for f in result["findings"]]


def test_brand_fit_holds_luxury_copy_to_its_position() -> None:
    loud = "Hurry! Our CHEAPEST suites ever!! \U0001f525\U0001f525"
    assert _fit("ultra_luxury", loud, "A quiet suite above the lake.") == [
        ("t0", '"cheapest" does not suit an ultra luxury brand'),
        ("t0", '"hurry" does not suit an ultra luxury brand'),
        ("t0", "3 exclamation marks; an ultra luxury brand uses at most 0"),
        ("t0", "2 emoji; an ultra luxury brand uses at most 0"),
    ]
    assert _fit("luxury", "Arrive at last!") == []
    assert [r for _, r in _fit("premium", "Hurry, rock-bottom prices!")] == [
        '"rock bottom" does not suit a premium brand'
    ]
    assert _fit("budget", loud) == []
    assert _fit(None, loud) == []


# --- through the API ----------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_style_and_groups_make_the_card_every_writer_reads(
    t: Team, test_db: DbHandles
) -> None:
    empty = await t.made("viewer", "GET", "/style", None)
    assert (empty["style"], empty["picture_look"]) == (None, None)
    assert empty["card"].startswith("Quality rules for every post of")

    await t.made("owner", "PUT", "/profile", {"industry": "Fitness"})
    body = GYM.model_dump(mode="json")
    assert problem(await t.call("viewer", "PUT", "/style", body))[0] == 403
    saved = await t.made("owner", "PUT", "/style", body)
    assert saved["style"]["tier"] == "premium"
    assert saved["profile_version"] == 2
    assert "Industry: Fitness." in saved["card"]

    group = {
        "name": "Members over 60",
        "definition": {
            "role": "niche",
            "age_range": "60+",
            "how_to_speak": "respectful",
            "make_them_feel": "younger",
        },
    }
    await t.made("owner", "POST", "/audiences", group)
    bad = {"name": "Students", "definition": {"role": "main"}}
    assert problem(await t.call("owner", "POST", "/audiences", bad)) == (
        422,
        "sensitive_attribute",
    )
    now = await t.made("viewer", "GET", "/style", None)
    assert (now["core_groups"], now["niche_groups"]) == (0, 1)
    assert "- Members over 60 (age 60+); speak to them: respectful" in now["card"]

    # A profile saved without the style keeps it; the company form never sends it.
    kept = await t.made("owner", "PUT", "/profile", {"industry": "Gyms"})
    assert kept["content"]["brand_style"]["tier"] == "premium"

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        items = await builder.guidelines(session, UUID(t.brand), date(2027, 1, 1))
    assert items[0].title == "brand_style"
    assert items[0].ref == "brand_card@1:profile@v3"
    assert "Industry: Gyms." in items[0].text


@pytest.mark.integration
async def test_another_organization_cannot_read_or_set_the_style(
    client: AsyncClient, t: Team
) -> None:
    outsider = new_sub()
    await new_org(client, outsider)
    for method, body in (("GET", None), ("PUT", {"tier": "budget"})):
        r = await client.request(method, f"{t.base}/style", json=body, headers=auth(outsider))
        assert r.status_code in (403, 404), r.text
    assert (await t.made("viewer", "GET", "/style", None))["style"] is None


@pytest.mark.integration
async def test_luxury_master_content_with_bargain_words_fails_qa(t: Team) -> None:
    await t.made("owner", "PUT", "/style", {"tier": "luxury"})
    b = await approved_brief(t)
    m = await written(t, b, headline="Hurry, our cheapest suites!")
    await move(t, "marketer", m, "in_qa")
    [review] = await reviews(t, "master_content", m["id"])
    assert failed(review) == {
        "brand_fit": [
            ("headline", '"cheapest" does not suit a luxury brand'),
            ("headline", '"hurry" does not suit a luxury brand'),
        ]
    }
