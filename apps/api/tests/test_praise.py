"""Praise Posts (backlog RM.2): a good review becomes a quote only with its writer's yes,
recorded by a person; the words are theirs, word for word; the picture says "on Google" and
draws only what its font can; the public wall shows allowed quotes from real reviews and
nothing once withdrawn; another organization sees none of it."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.creative import fonts, render, renders, templates
from mos.praise import pictures, service
from mos.praise.models import PraiseQuote
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_reviews import synced

REVIEW = "Lovely stay.  The staff were so kind and\nthe breakfast was the best we have had."


# --- the words and the picture (no database) ----------------------------------------------


def test_the_words_are_a_part_of_the_review_word_for_word() -> None:
    assert service.excerpt_problem(REVIEW, "The staff were so kind and the breakfast") is None
    # Reworded, or a word added, is not their words.
    assert service.excerpt_problem(REVIEW, "The staff were very kind") == "not_their_words"
    assert service.excerpt_problem(REVIEW, "The best stay ever") == "not_their_words"
    assert service.excerpt_problem(REVIEW, "Lovely") == "excerpt_length"
    assert service.normal("  a \n b ") == "a b"


def test_the_writer_is_named_as_they_agreed() -> None:
    assert service.shown_name("Asha  Kapoor", "full") == "Asha Kapoor"
    assert service.shown_name("Asha Rani kapoor", "first_initial") == "Asha K."
    assert service.shown_name("Asha", "first_initial") == "Asha"
    assert service.shown_name("Asha Kapoor", "anonymous") is None
    words = service.ask_words("Asha Kapoor", "Sunny Stays")
    assert words.startswith("Thank you so much, Asha!")
    assert "Sunny Stays" in words
    assert "first name only" in words


def test_every_look_is_easy_to_read() -> None:
    for name, look in pictures.LOOKS.items():
        card = render.luminance(render._rgb(look.card))
        for colour in (look.text, look.accent):
            contrast = render.ratio(render.luminance(render._rgb(colour)), card)
            assert contrast >= templates.NORMAL_CONTRAST, (name, colour, contrast)


def _quote(**fields: Any) -> PraiseQuote:
    values: dict[str, Any] = {
        "excerpt": "The staff were so kind",
        "shown_name": "Asha K.",
        "rating": 5,
        "channel": "google_business",
        "status": "allowed",
        "style": "night",
    }
    values.update(fields)
    return PraiseQuote(**values)


def test_the_picture_says_on_google_and_draws_only_latin_letters() -> None:
    words = pictures.texts(_quote(), "Sunny Stays")
    assert words == {
        "rating": "5 out of 5 on Google",
        "quote": "“The staff were so kind”",
        "who": "- Asha K.",
        "brand": "Sunny Stays",
    }
    assert "Google rating" not in " ".join(words.values())
    assert "who" not in pictures.texts(_quote(shown_name=None), "Sunny Stays")
    assert pictures.texts(_quote(rating=4, channel="other"), "S")["rating"] == "4 out of 5"
    # Hindi, emoji and accented Latin are drawn; scripts the fonts do not have are named.
    assert pictures.drawable("“Great trip” - Asha K. · 5 out of 5, Café")
    assert pictures.drawable("बहुत अच्छा अनुभव, धन्यवाद! 🙏👍🏽❤️")
    assert "ன" in pictures.not_drawable("நன்றி great")
    assert not pictures.drawable("நன்றி")


async def test_hindi_and_emoji_are_drawn_shaped() -> None:
    if not fonts.shaping():
        pytest.skip("Pillow here has no Raqm layout")
    words = pictures.texts(_quote(excerpt="बहुत अच्छा अनुभव, धन्यवाद! 🙏", shown_name="आशा क."), "B")
    drawn = await templates.render(pictures.layout("night", False), words, {})
    latin = await templates.render(
        pictures.layout("night", False), pictures.texts(_quote(), "B"), {}
    )
    assert drawn.findings == ()
    assert drawn.content != latin.content


def test_a_layout_saved_before_slots_had_a_font_keeps_its_bytes() -> None:
    slot = templates.TextSlot(name="t", x=0, y=0, w=10, h=10, size=8, colour="#000000")
    layout = templates.Layout(width=64, height=64, background="#ffffff", slots=[slot])
    assert b"font" not in renders.canonical(layout)
    hind = layout.model_copy(update={"slots": [slot.model_copy(update={"font": "hind"})]})
    assert b'"font":"hind"' in renders.canonical(hind)


async def test_the_longest_quote_fits_every_look() -> None:
    longest = ("The staff were so kind and helpful " * 9)[:280].strip()
    hindi = ("स्टाफ़ बहुत अच्छा और मददगार था, धन्यवाद 🙏 " * 9)[:280].strip()
    for style in pictures.LOOKS:
        for long, excerpt in ((False, "So kind!"), (True, longest), (True, hindi)):
            words = pictures.texts(_quote(excerpt=excerpt, style=style), "B")
            drawn = await templates.render(pictures.layout(style, long), words, {})
            assert (drawn.width, drawn.height) == (1080, 1080)
            assert drawn.findings == (), (style, long, drawn.findings)


# --- with the database ---------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def _reviews(t: Team) -> list[dict[str, Any]]:
    await synced(t, "simulated_google_business", "loc-1")
    reviews: list[dict[str, Any]] = (await t.call("viewer", "GET", "/reviews")).json()
    return reviews


def _ask(review: dict[str, Any], **fields: Any) -> dict[str, Any]:
    body = {
        "review_id": review["id"],
        "excerpt": review["text"][:60],
        "name_style": "first_initial",
        "permission_how": "review_reply",
        "permission_note": "Replied 'yes, first name only' under the review on 28 Dec",
    }
    body.update(fields)
    return body


async def _wall(client: AsyncClient, url: str) -> Any:
    token = url.rsplit("/", 1)[1]
    return await client.get(f"/api/v1/pay/love/{token}")


@pytest.mark.integration
async def test_a_good_review_becomes_a_picture_and_a_wall_quote_with_its_writers_yes(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    reviews = await _reviews(t)
    good = [r for r in reviews if r["rating"] >= 4 and len(r["text"]) >= 60]
    poor = next(r for r in reviews if r["rating"] <= 3 and len(r["text"]) >= 20)
    assert good
    praise = (await t.call("viewer", "GET", "/praise")).json()
    assert praise["quotes"] == []
    assert {c["review_id"] for c in praise["candidates"]} <= {r["id"] for r in reviews}
    assert all(c["rating"] >= 4 for c in praise["candidates"])
    assert good[0]["id"] in {c["review_id"] for c in praise["candidates"]}
    assert praise["candidates"][0]["ask_words"].startswith("Thank you so much")
    assert praise["embed_html"].startswith(f'<iframe src="{praise["wall_url"]}"')

    review = good[0]
    # Reading is not enough to record a yes.
    assert (await t.call("viewer", "POST", "/praise", _ask(review))).status_code == 403
    r = await t.call("marketer", "POST", "/praise", _ask(review, excerpt="Simply the best ever!"))
    assert (r.status_code, r.json()["code"]) == (422, "not_their_words")
    r = await t.call("marketer", "POST", "/praise", _ask(poor, excerpt=poor["text"][:20]))
    assert (r.status_code, r.json()["code"]) == (422, "not_good")
    quote = await t.made("marketer", "POST", "/praise", _ask(review))
    assert quote["status"] == "allowed"
    assert quote["excerpt"] == service.normal(review["text"][:60])
    assert quote["shown_name"] == service.shown_name(review["author_name"], "first_initial")
    assert quote["picture_status"] == "none"
    assert quote["data_realm"] == "demo"
    r = await t.call("marketer", "POST", "/praise", _ask(review))
    assert (r.status_code, r.json()["code"]) == (409, "already_made")

    # The picture is a media library image.
    assert quote["picture_drawable"]
    made = await t.made("marketer", "POST", f"/praise/{quote['id']}/picture", None)
    assert made["picture_status"] in ("checking", "ready")
    asset = await t.made("viewer", "GET", f"/assets/{made['picture_asset_id']}", None)
    assert asset["kind"] == "image"
    again = await t.made("marketer", "POST", f"/praise/{quote['id']}/picture", None)
    assert again["picture_asset_id"] == made["picture_asset_id"]

    # Demo reviews never reach the public wall; a real one does.
    assert (await _wall(client, praise["wall_url"])).json()["quotes"] == []
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE praise_quote SET data_realm = 'live' WHERE id = :q"), {"q": quote["id"]}
        )
    wall = (await _wall(client, praise["wall_url"])).json()
    [shown] = wall["quotes"]
    assert shown == {
        "excerpt": quote["excerpt"],
        "shown_name": quote["shown_name"],
        "rating": review["rating"],
        "style": "night",
        "channel_name": "Google",
        "reviewed_at": shown["reviewed_at"],
    }
    assert wall["brand"]
    # Taken off the wall, then the writer changes their mind.
    off = await t.made("marketer", "PATCH", f"/praise/{quote['id']}", {"on_wall": False})
    assert (off["on_wall"], off["version"]) == (False, 2)
    assert (await _wall(client, praise["wall_url"])).json()["quotes"] == []
    await t.made("marketer", "PATCH", f"/praise/{quote['id']}", {"on_wall": True})
    assert len((await _wall(client, praise["wall_url"])).json()["quotes"]) == 1
    gone = await t.made("marketer", "POST", f"/praise/{quote['id']}/withdraw", None)
    assert (gone["status"], gone["on_wall"]) == ("withdrawn", False)
    assert (await _wall(client, praise["wall_url"])).json()["quotes"] == []
    r = await t.call("marketer", "POST", f"/praise/{quote['id']}/picture")
    assert (r.status_code, r.json()["code"]) == (409, "withdrawn")
    r = await t.call("marketer", "PATCH", f"/praise/{quote['id']}", {"on_wall": True})
    assert r.status_code == 409
    # A withdrawn yes is kept as the record, and the review is not offered again.
    praise = (await t.call("viewer", "GET", "/praise")).json()
    assert [q["status"] for q in praise["quotes"]] == ["withdrawn"]
    assert review["id"] not in {c["review_id"] for c in praise["candidates"]}

    # A token changed by one letter, or one made for another page, is not a wall.
    token = praise["wall_url"].rsplit("/", 1)[1]
    other = ("A" if token[0] != "A" else "B") + token[1:]
    assert (await client.get(f"/api/v1/pay/love/{other}")).status_code == 404
    assert (await client.get("/api/v1/pay/love/short")).status_code == 422


@pytest.mark.integration
async def test_an_agent_cannot_record_a_writers_yes(t: Team, test_db: DbHandles) -> None:
    reviews = await _reviews(t)
    review = next(r for r in reviews if r["rating"] >= 4 and len(r["text"]) >= 20)
    ctx = OrgContext(UUID(t.org), "agent", uuid4(), permissions=frozenset({"creative.write"}))
    body = service.PraiseQuoteIn.model_validate(_ask(review, excerpt=review["text"][:20]))
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as caught:
            await service.create(session, ctx, UUID(t.brand), body)
    assert caught.value.code == "people_only"


@pytest.mark.integration
async def test_another_organization_sees_no_quote(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    reviews = await _reviews(t)
    review = next(r for r in reviews if r["rating"] >= 4 and len(r["text"]) >= 20)
    quote = await t.made("marketer", "POST", "/praise", _ask(review, excerpt=review["text"][:20]))
    other = await team(client, test_db)
    praise = (await other.call("viewer", "GET", "/praise")).json()
    assert (praise["quotes"], praise["candidates"]) == ([], [])
    assert praise["wall_url"] != (await t.call("viewer", "GET", "/praise")).json()["wall_url"]
    r = await other.call("marketer", "PATCH", f"/praise/{quote['id']}", {"on_wall": False})
    assert r.status_code == 404
    assert (
        await other.call("marketer", "POST", f"/praise/{quote['id']}/withdraw")
    ).status_code == 404
    assert (
        await other.call("marketer", "POST", f"/praise/{quote['id']}/picture")
    ).status_code == 404
    r = await other.call("marketer", "POST", "/praise", _ask(review, excerpt=review["text"][:20]))
    assert r.status_code == 404
