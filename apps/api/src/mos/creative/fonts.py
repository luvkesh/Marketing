"""The ``hind`` text of brand templates: Latin and Devanagari letters in Hind SemiBold, emoji
in Noto Emoji (one colour, the text's own), both bundled in ``video_fonts`` (SIL Open Font
License). Devanagari needs shaping (vowel signs, conjuncts), so ``hind`` text is drawn only
where Pillow has its Raqm layout; without it a render is refused rather than drawn wrong.

A line is cut into runs, each drawn with the font that has its letters: emoji (and the
joiners and selectors inside an emoji sequence) with Noto Emoji, the rest with Hind. Both
are placed on one baseline. PIL is imported only when a font is first needed.
"""

from functools import cache
from pathlib import Path
from typing import Any, Final

FONT_DIR: Final = Path(__file__).parent / "video_fonts"
HIND: Final = FONT_DIR / "Hind-SemiBold.ttf"
EMOJI: Final = FONT_DIR / "NotoEmoji-wght.ttf"
EMOJI_WEIGHT: Final = 500
# Joiners, selectors and keycap marks belong to the emoji they sit in.
_EMOJI_JOINERS: Final = frozenset({0x200D, 0xFE0E, 0xFE0F, 0x20E3})


def is_emoji(char: str) -> bool:
    o = ord(char)
    return (
        0x1F000 <= o <= 0x1FAFF
        or 0x2600 <= o <= 0x27BF
        or 0x2300 <= o <= 0x23FF
        or 0x2B00 <= o <= 0x2BFF
        or 0xE0020 <= o <= 0xE007F
        or o in _EMOJI_JOINERS
    )


def shaping() -> bool:
    """Whether Devanagari can be shaped here (Pillow with Raqm, which needs FriBiDi)."""
    from PIL import features

    return bool(features.check("raqm"))


@cache
def _font(path: Path, size: int) -> Any:
    from PIL import ImageFont

    font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.RAQM)
    if path == EMOJI:
        font.set_variation_by_axes([EMOJI_WEIGHT])
    return font


def runs(text: str) -> list[tuple[str, bool]]:
    """The text as runs of (letters, is emoji), in order."""
    out: list[tuple[str, bool]] = []
    for char in text:
        emoji = is_emoji(char)
        if out and out[-1][1] == emoji:
            out[-1] = (out[-1][0] + char, emoji)
        else:
            out.append((char, emoji))
    return out


class MixedFont:
    """Measures and draws ``hind`` text at one size (``getlength`` as a PIL font has)."""

    def __init__(self, size: int) -> None:
        self.text = _font(HIND, size)
        self.emoji = _font(EMOJI, size)

    def _of(self, emoji: bool) -> Any:
        return self.emoji if emoji else self.text

    def getlength(self, text: str) -> float:
        return float(sum(self._of(e).getlength(part) for part, e in runs(text)))

    def draw(self, draw: Any, xy: tuple[float, float], text: str, fill: Any) -> None:
        """Draws a line whose top is at ``xy``, every run on the Hind baseline."""
        x, y = xy
        baseline = y + self.text.getmetrics()[0]
        for part, emoji in runs(text):
            font = self._of(emoji)
            draw.text((x, baseline), part, font=font, fill=fill, anchor="ls")
            x += font.getlength(part)


@cache
def _blank(path: Path) -> bytes:
    # The mask of a letter the font does not have (U+10FFFD is never assigned).
    mask = _font(path, 40).getmask(chr(0x10FFFD))
    return bytes(mask) + bytes(str(mask.size), "ascii")


@cache
def _has(path: Path, char: str) -> bool:
    mask = _font(path, 40).getmask(char)
    return bytes(mask) + bytes(str(mask.size), "ascii") != _blank(path)


def missing(text: str) -> list[str]:
    """The letters neither font can draw, each once, in order of code point."""
    out = set()
    for char in set(text):
        if char.isspace() or ord(char) in _EMOJI_JOINERS:
            continue
        if not _has(EMOJI if is_emoji(char) else HIND, char):
            out.add(char)
    return sorted(out)
