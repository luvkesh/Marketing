"""Praise pictures (backlog RM.2): a quote drawn as a square post picture.

Each picture is drawn from a built-in brand template (``layout``): the quote, the writer as
they agreed to be named, the stars as words ("5 out of 5 on Google": Google's guidance is to
say "on Google" and to put no stars beside its name), and the brand's name. The template is
kept as the brand's ``template`` asset and the picture as an ``image`` asset through
``mos.creative.renders``, so it goes through the upload checks, shows in the media library
and can be used in any post. The same quote and style give the same picture.

Words are drawn in Hind (Latin and Devanagari, so Hindi and Marathi quotes too) with emoji
in Noto Emoji (``mos.creative.fonts``). A quote with letters neither has (Tamil, Bengali,
Urdu...) is refused for a picture (``picture_letters``), naming them, and still shows on the
wall.
"""

from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.creative import fonts, renders, templates
from mos.praise.models import PraiseQuote
from mos.reputation.replies import CHANNEL_NAMES

SIDE: Final = 1080
LONG: Final = 140


@dataclass(frozen=True)
class Look:
    background: str
    card: str
    text: str
    accent: str


# Each pair is checked for contrast in the tests (WCAG 4.5:1 for every text colour).
LOOKS: Final = {
    "night": Look("#1d1d1f", "#2c2c2e", "#ffffff", "#ffd60a"),
    "paper": Look("#f5f1e8", "#ffffff", "#1d1d1f", "#8a4b00"),
    "sky": Look("#0a3d91", "#0f4fb5", "#ffffff", "#ffe08a"),
    "leaf": Look("#0d4d3a", "#13614a", "#ffffff", "#d9f99d"),
}


def not_drawable(text: str) -> list[str]:
    return fonts.missing(text)


def drawable(text: str) -> bool:
    return not not_drawable(text)


def layout(style: str, long: bool) -> templates.Layout:
    look = LOOKS[style]
    quote_size, quote_lines = (46, 9) if long else (64, 6)
    return templates.Layout(
        width=SIDE,
        height=SIDE,
        background=look.background,
        slots=[
            templates.ColourSlot(x=60, y=60, w=960, h=960, colour=look.card),
            templates.ColourSlot(x=120, y=150, w=120, h=10, colour=look.accent),
            templates.TextSlot(
                name="rating", x=120, y=190, w=840, h=50, size=36, colour=look.accent, font="hind"
            ),
            templates.TextSlot(
                name="quote",
                x=120,
                y=270,
                w=840,
                h=540,
                size=quote_size,
                colour=look.text,
                max_lines=quote_lines,
                line_height=1.3,
                font="hind",
            ),
            templates.TextSlot(
                name="who",
                x=120,
                y=830,
                w=840,
                h=50,
                size=36,
                colour=look.text,
                required=False,
                font="hind",
            ),
            templates.TextSlot(
                name="brand", x=120, y=900, w=840, h=50, size=30, colour=look.accent, font="hind"
            ),
        ],
    )


def texts(quote: PraiseQuote, brand: str) -> dict[str, str]:
    stars = "5 out of 5" if quote.rating == 5 else f"{quote.rating} out of 5"
    name = CHANNEL_NAMES.get(quote.channel)
    where = f" on {name}" if name else ""
    out = {
        "rating": f"{stars}{where}",
        "quote": f"“{quote.excerpt}”",
        "brand": brand,
    }
    if quote.shown_name:
        out["who"] = f"- {quote.shown_name}"
    return out


async def make(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    brand_id: UUID,
    brand: str,
    quote: PraiseQuote,
    *,
    max_image_bytes: int,
) -> renders.Made:
    """Draws the quote as a picture and keeps it as the quote's latest. 409 ``withdrawn``;
    422 ``picture_letters``. The new version is ``verifying``: run ``assets.verify``
    after the transaction commits."""
    if quote.status != "allowed":
        raise ProblemError(409, "withdrawn", "the writer took their permission back")
    words = texts(quote, brand)
    odd = not_drawable("".join(words.values()))
    if odd:
        raise ProblemError(
            422,
            "picture_letters",
            "the picture draws Latin and Devanagari letters and emoji; pick words without these",
            [{"letters": "".join(odd)}],
        )
    long = len(quote.excerpt) > LONG
    saved = await renders.save_template(
        session,
        ctx,
        store,
        brand_id,
        layout(quote.style, long),
        title=f"Praise picture ({quote.style}{', long' if long else ''})",
        tags=["praise"],
    )
    made = await renders.render(
        session,
        ctx,
        store,
        brand_id,
        saved.version.id,
        words,
        {},
        title=f"Praise: {quote.excerpt[:60]}",
        tags=["praise", "review"],
        max_image_bytes=max_image_bytes,
    )
    if quote.picture_asset_id != made.asset.id:
        quote.picture_asset_id = made.asset.id
        await session.flush()
    await audit.record(
        session,
        ctx,
        "praise_quote.picture_made",
        "praise_quote",
        quote.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(made.asset.id),
            "reused": made.reused,
            "style": quote.style,
        },
    )
    return made
