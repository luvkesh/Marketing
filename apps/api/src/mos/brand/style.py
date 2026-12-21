"""The brand card: one text every writer, the Brand Guardian and every picture prompt read,
so each post carries the brand's position, personality and audiences (owner ask,
2026-12-21: "superb quality content ... right the very first time").

Everything here is fixed rules and the business's own words; no model decides any of it.
The rules per tier and per personality trait are written once, here, and versioned with
the code (``CARD_VERSION``). The card is composed in ``mos.creative.brand_card``, which
reads the profile and the customer groups (this module cannot reach ``mos.audience``).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from mos.brand.schemas import BrandStyle

CARD_VERSION: Final = 1
# Picture and video prompts are capped at 2,000 characters (mos.model_gateway.media), so the
# look added to them stays short.
MAX_LOOK: Final = 600


@dataclass(frozen=True)
class TierRule:
    label: str
    write: str
    avoid: str
    pictures: str
    # What a picture of this tier must never look like (added to the negative prompt).
    pictures_avoid: str


TIERS: Final[dict[str, TierRule]] = {
    "ultra_luxury": TierRule(
        label="Ultra luxury",
        write=(
            "Understated, assured and sparing. Short, calm sentences with rich, exact detail "
            "(craft, material, place, provenance, the people behind it). Let the product speak; "
            "imply exclusivity, never announce it"
        ),
        avoid=(
            "discounts, deals, urgency, exclamation marks, emoji, superlatives such as 'best "
            "ever', price-first lines and crowded calls to action"
        ),
        pictures=(
            "editorial and restrained, generous empty space, soft directional or natural light, "
            "a muted refined palette, real textures and fine detail, one clear subject"
        ),
        pictures_avoid="clutter, price stickers, loud colours, cheesy stock smiles, busy text",
    ),
    "luxury": TierRule(
        label="Luxury",
        write=(
            "Refined, warm and confident. Specific sensory detail and craft; quality shown, "
            "not claimed. Unhurried rhythm"
        ),
        avoid="bargain words, urgency, shouting, more than one emoji, cluttered offers",
        pictures=(
            "polished editorial look, soft light, rich but calm colours, premium materials, "
            "elegant composition with room to breathe"
        ),
        pictures_avoid="clutter, price stickers, garish colours, cheap-looking props",
    ),
    "premium": TierRule(
        label="Premium",
        write=(
            "Polished and confident. Lead with the benefit and the quality behind it; value "
            "comes from quality, not from price"
        ),
        avoid="'cheap', bargain-bin wording and hard-sell pressure",
        pictures="clean, well lit and aspirational but real, considered colour, tidy styling",
        pictures_avoid="clutter, harsh flash, low-quality props",
    ),
    "mid_market": TierRule(
        label="Mid-market",
        write=("Friendly, clear and helpful. Balance quality and value; make the next step easy"),
        avoid="jargon and empty hype",
        pictures="bright, natural and relatable, real people in everyday settings",
        pictures_avoid="over-staged or cold scenes",
    ),
    "value": TierRule(
        label="Value for money",
        write=(
            "Smart-choice tone: show clearly what people get for their money and why it is a "
            "good decision. Prices and offers are welcome when an approved claim gives them"
        ),
        avoid="anything that sounds cheap in quality, vague promises",
        pictures="bright and clear, the product and what it includes in focus, honest settings",
        pictures_avoid="dark moody scenes, luxury props the brand does not offer",
    ),
    "budget": TierRule(
        label="Budget friendly",
        write=(
            "Upbeat, direct and energetic. Put the saving and the price first when an approved "
            "claim gives them; short lines, a clear call to action"
        ),
        avoid="snobbish or exclusive wording, long slow copy",
        pictures="bold, bright and high contrast, product and offer clear at a glance",
        pictures_avoid="dull muted scenes, luxury props the brand does not offer",
    ),
}


@dataclass(frozen=True)
class TraitRule:
    write: str
    pictures: str


TRAITS: Final[dict[str, TraitRule]] = {
    "youthful": TraitRule(
        "energetic and current, quick rhythm, today's words used lightly (never forced slang)",
        "movement, young energy, bold colour",
    ),
    "modern": TraitRule("fresh and simple, no old-fashioned phrasing", "clean modern spaces"),
    "cool": TraitRule(
        "relaxed and self-assured, a little wit, never trying too hard",
        "effortless styling, confident poses",
    ),
    "classic": TraitRule(
        "timeless and assured, proper grammar, no fads", "timeless styling, warm classic tones"
    ),
    "playful": TraitRule("light, fun and a little cheeky", "colour, smiles, playful angles"),
    "bold": TraitRule("strong verbs, short punchy lines, a clear point of view", "strong contrast"),
    "calm": TraitRule("gentle and reassuring, slower rhythm", "soft light, quiet scenes"),
    "warm": TraitRule("kind, personal and human, speaks like a friend", "warm light, real people"),
    "expert": TraitRule(
        "knowledgeable and precise, explains clearly without jargon",
        "craft, detail and people at work",
    ),
    "elegant": TraitRule("graceful and refined wording", "elegant lines and composition"),
    "rebellious": TraitRule(
        "challenges the usual way, confident and edgy (never rude)", "raw, gritty, unexpected"
    ),
    "minimal": TraitRule("few words, every one earns its place", "minimal, lots of empty space"),
    "family": TraitRule("inclusive and caring, for every age at home", "families and togetherness"),
    "sporty": TraitRule("active, motivating, results-minded", "action, sweat, motion"),
    "eco": TraitRule(
        "honest and grounded about nature; no green claim without an approved claim",
        "natural light and materials, greenery",
    ),
    "quirky": TraitRule("unexpected, witty and original", "surprising, characterful details"),
    "local": TraitRule(
        "rooted in its place, local references and pride", "recognisable local places"
    ),
    "global": TraitRule("worldly and open, travelled", "international settings"),
}


@dataclass(frozen=True)
class AudienceNote:
    """One confirmed customer group as the card shows it. ``role`` is "core" (most posts
    speak to them first), "niche" (spoken to in posts made for them) or None."""

    name: str
    role: str | None
    who: str
    how_to_speak: str | None = None
    how_to_show: str | None = None
    make_them_feel: str | None = None


def _sentence(text: str) -> str:
    text = " ".join(text.split()).rstrip(".")
    return f"{text}."


def _audience_line(a: AudienceNote) -> str:
    parts = [a.name + (f" ({a.who})" if a.who else "")]
    if a.how_to_speak:
        parts.append(f"speak to them: {a.how_to_speak}")
    if a.how_to_show:
        parts.append(f"show them: {a.how_to_show}")
    if a.make_them_feel:
        parts.append(f"make them feel: {a.make_them_feel}")
    return "- " + "; ".join(" ".join(p.split()) for p in parts)


def card_text(
    brand_name: str,
    style: BrandStyle | None,
    audiences: Sequence[AudienceNote],
    *,
    industry: str | None = None,
) -> str:
    """The card. Without a style or groups it still carries the quality rules every post
    follows (inspirations, occasions, platforms)."""
    if style is None and not audiences:
        lines = [
            f"Quality rules for every post of {brand_name}. The business has not set its "
            "brand style yet: follow its confirmed guidelines."
        ]
    else:
        lines = [
            f"Brand style of {brand_name}, set by the business. Follow it in every word, "
            "picture and video, for every platform."
        ]
    if industry:
        lines.append(f"Industry: {' '.join(industry.split())}.")
    if style is not None and style.tier is not None:
        rule = TIERS[style.tier]
        lines.append(f"Position: {rule.label}. Write: {_sentence(rule.write)} Avoid: {rule.avoid}.")
    if style is not None and style.traits:
        traits = "; ".join(f"{t} ({TRAITS[t].write})" for t in style.traits)
        lines.append(f"Personality: {traits}.")
    if style is not None and style.in_their_words:
        lines.append(f'In their own words: "{" ".join(style.in_their_words.split())}"')
    core = [a for a in audiences if a.role == "core"]
    niche = [a for a in audiences if a.role == "niche"]
    other = [a for a in audiences if a.role not in ("core", "niche")]
    if core:
        lines.append("Main customers (most posts speak to them first):")
        lines += [_audience_line(a) for a in core]
    if niche:
        lines.append(
            "Niche customers (speak to them directly in posts made for them, and never make "
            "them feel left out of general posts):"
        )
        lines += [_audience_line(a) for a in niche]
    if other:
        lines.append("Other customer groups:")
        lines += [_audience_line(a) for a in other]
    look = picture_look(style, audiences)
    if look:
        lines.append(f"Pictures and video: {look}")
    if style is not None and style.never:
        lines.append("Never: " + "; ".join(" ".join(n.split()) for n in style.never) + ".")
    lines.append(
        "Inspirations, trends and other brands' posts: keep only the idea. Remake it in this "
        "brand's position, personality, industry and words for its customers; never copy "
        "another brand's words, look, logo, characters or claims."
    )
    lines.append(
        "Festivals, occasions and wishes: never a plain greeting with a logo. Tie the "
        "occasion to this brand's products, industry and customers with one creative idea (a "
        "product moment, a visual play, a ritual its customers know), in its style. Aim for "
        "the craft of the best-performing posts and design showcases, for ideas and styles "
        "only, never copied."
    )
    lines.append(
        "Platforms: write natively for each platform and format (its length, rhythm and "
        "habits) while staying unmistakably this brand."
    )
    return "\n".join(lines)


def picture_look(style: BrandStyle | None, audiences: Sequence[AudienceNote]) -> str | None:
    """The look added to picture and video prompts, at most ``MAX_LOOK`` characters."""
    parts: list[str] = []
    if style is not None and style.picture_look:
        parts.append(" ".join(style.picture_look.split()))
    if style is not None and style.tier is not None:
        parts.append(TIERS[style.tier].pictures)
    if style is not None and style.traits:
        parts.append(", ".join(TRAITS[t].pictures for t in style.traits[:3]))
    shown = [a.how_to_show for a in audiences if a.role == "core" and a.how_to_show]
    if shown:
        parts.append("people: " + "; ".join(" ".join(s.split()) for s in shown[:2]))
    if not parts:
        return None
    text = "; ".join(parts)
    return _sentence(text if len(text) <= MAX_LOOK - 1 else text[: MAX_LOOK - 2].rstrip() + "…")


def pictures_avoid(style: BrandStyle | None) -> str | None:
    if style is None or style.tier is None:
        return None
    return TIERS[style.tier].pictures_avoid


def with_look(prompt: str, look: str | None, limit: int) -> str:
    """The prompt with the brand's look after it, within ``limit`` characters: the look is
    cut first, then left out when the person's prompt already fills the limit."""
    if not look:
        return prompt
    room = limit - len(prompt) - len("\n\nBrand look: ")
    if room < 40:
        return prompt
    if len(look) > room:
        look = look[: room - 1].rstrip() + "…"
    return f"{prompt}\n\nBrand look: {look}"


def with_avoid(negative: str | None, avoid: str | None, limit: int) -> str | None:
    if not avoid:
        return negative
    joined = avoid if not negative else f"{negative}, {avoid}"
    return joined if len(joined) <= limit else negative


# --- brand fit (QA check brand_fit@1, mos.creative.checks) -----------------------------------

_BARGAIN: Final = (
    "cheap",
    "cheapest",
    "dirt cheap",
    "bargain",
    "bargains",
    "rock bottom",
    "lowest price",
    "lowest prices",
    "clearance",
    "mega sale",
)
_PRESSURE: Final = (
    "hurry",
    "grab it",
    "grab yours",
    "don't miss out",
    "don\u2019t miss out",
    "flash sale",
    "huge discount",
    "massive discount",
    "steal deal",
    "limited time only",
    "buy now",
)


@dataclass(frozen=True)
class FitRule:
    """What a tier's copy may not hold: words or phrases (whole, any case), and at most so
    many exclamation marks and emoji in one field (None: no limit)."""

    words: tuple[str, ...]
    max_exclamations: int | None
    max_emoji: int | None


FIT: Final[dict[str, FitRule]] = {
    "ultra_luxury": FitRule(_BARGAIN + _PRESSURE, 0, 0),
    "luxury": FitRule(_BARGAIN + _PRESSURE, 1, 1),
    "premium": FitRule(_BARGAIN, None, None),
}
