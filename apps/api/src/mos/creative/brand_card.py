"""The brand card of a brand (``mos.brand.style``) from its current profile and its
confirmed customer groups: what every writer reads with the guidelines, what the Brand
Guardian checks against, and the look added to picture and video prompts."""

from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.brand import service as brand_service
from mos.brand import style as rules
from mos.brand.schemas import BrandStyle
from mos.tenancy.models import Brand

MAX_GROUPS: Final = 8
MAX_PART: Final = 300
ROLES: Final = ("core", "niche")


@dataclass(frozen=True)
class BrandCard:
    style: BrandStyle | None
    audiences: list[rules.AudienceNote]
    # None only when the brand is not visible here (another organization's, or gone).
    text: str | None
    look: str | None
    avoid: str | None
    # Where the card comes from, for the context item's provenance.
    ref: str

    @property
    def tier(self) -> str | None:
        return None if self.style is None else self.style.tier


def _part(value: Any) -> str | None:
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if v)
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.split())[:MAX_PART]


def note(segment: AudienceSegment) -> rules.AudienceNote:
    d = segment.definition or {}
    who = [
        p
        for p in (
            _part(d.get("age_range")) and f"age {_part(d.get('age_range'))}",
            _part(d.get("geographies")),
            _part(segment.description),
            _part(d.get("needs")) and f"needs: {_part(d.get('needs'))}",
        )
        if p
    ]
    role = d.get("role")
    return rules.AudienceNote(
        name=" ".join(segment.name.split())[:200],
        role=role if role in ROLES else None,
        who="; ".join(who)[:600],
        how_to_speak=_part(d.get("how_to_speak")),
        how_to_show=_part(d.get("how_to_show")),
        make_them_feel=_part(d.get("make_them_feel")),
    )


def style_of(content: dict[str, Any] | None) -> BrandStyle | None:
    raw = (content or {}).get("brand_style")
    if not isinstance(raw, dict):
        return None
    try:
        return BrandStyle.model_validate(raw)
    except ValidationError:
        return None


async def load(session: AsyncSession, brand_id: UUID) -> BrandCard:
    brand = await session.get(Brand, brand_id)
    profile = await brand_service.current_profile(session, brand_id)
    content = profile.content if profile is not None else None
    style = style_of(content)
    rows = await session.scalars(
        select(AudienceSegment)
        .where(AudienceSegment.brand_id == brand_id, AudienceSegment.status == "confirmed")
        .order_by(AudienceSegment.name)
    )
    # Only groups marked main or niche, or told how to be spoken to, shown or made to feel:
    # the rest reach agents as audience insights, not as the brand's voice.
    notes = [
        n
        for n in (note(s) for s in rows)
        if n.role is not None or n.how_to_speak or n.how_to_show or n.make_them_feel
    ]
    # Main groups first, then niche, then the rest, so the cap drops the least important.
    notes.sort(key=lambda n: ROLES.index(n.role) if n.role in ROLES else len(ROLES))
    notes = notes[:MAX_GROUPS]
    industry = (content or {}).get("industry")
    text = (
        None
        if brand is None
        else rules.card_text(
            brand.name,
            style,
            notes,
            industry=industry if isinstance(industry, str) else None,
        )
    )
    return BrandCard(
        style=style,
        audiences=notes,
        text=text,
        look=rules.picture_look(style, notes),
        avoid=rules.pictures_avoid(style),
        ref=f"brand_card@{rules.CARD_VERSION}:profile@v{profile.version if profile else 0}",
    )


async def tier_of(session: AsyncSession, brand_id: UUID) -> str | None:
    """The brand's position alone (the ``brand_fit`` QA check reads it)."""
    profile = await brand_service.current_profile(session, brand_id)
    style = style_of(profile.content if profile is not None else None)
    return None if style is None else style.tier
