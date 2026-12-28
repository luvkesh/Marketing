"""The child side of template rendering (``mos.creative.templates``): run as
``python -I -m mos.creative.render`` with an empty environment. It caps its resources
before reading a byte, reads the layout, texts and images as JSON on stdin, and writes the
PNG (base64) and the contrast findings, or the refusal, as JSON on stdout."""

import base64
import io
import json
import math
import sys
import warnings
from typing import Any, Final

from mos.creative import fonts
from mos.creative.inspect import MAX_PIXELS, MAX_SIDE, _limit_resources
from mos.creative.templates import (
    LARGE_CONTRAST,
    LARGE_TEXT_PX,
    NORMAL_CONTRAST,
    ColourSlot,
    ImageSlot,
    Layout,
    LogoSlot,
    TextSlot,
)

FORMATS: Final = ["PNG", "JPEG", "WEBP"]
SAMPLE_SIDE: Final = 200
PERCENTILE: Final = 0.05
JPEG_QUALITY: Final = 90


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return int(hex_colour[1:3], 16), int(hex_colour[3:5], 16), int(hex_colour[5:7], 16)


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


_LINEAR: Final = [_channel(v) for v in range(256)]


def luminance(rgb: tuple[int, int, int]) -> float:
    """WCAG 2 relative luminance."""
    r, g, b = rgb
    return 0.2126 * _LINEAR[r] + 0.7152 * _LINEAR[g] + 0.0722 * _LINEAR[b]


def ratio(a: float, b: float) -> float:
    light, dark = max(a, b), min(a, b)
    return (light + 0.05) / (dark + 0.05)


def contrast(behind: Any, colour: str) -> float:
    """The 5th percentile of the contrast between the text colour and the pixels behind
    the box (sampled at most ``SAMPLE_SIDE`` pixels a side)."""
    from PIL import Image

    width, height = behind.size
    scale = min(1.0, SAMPLE_SIDE / max(width, height))
    if scale < 1.0:
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        behind = behind.resize(size, Image.Resampling.NEAREST)
    text = luminance(_rgb(colour))
    ratios = sorted(ratio(luminance(p), text) for p in behind.convert("RGB").get_flattened_data())
    return ratios[min(len(ratios) - 1, int(len(ratios) * PERCENTILE))]


def _open(data: bytes) -> Any:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        picture = Image.open(io.BytesIO(data), formats=FORMATS)
        width, height = picture.size
        if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
            raise ValueError("image_too_large")
        picture.load()
    return picture.convert("RGBA")


def _fit(picture: Any, width: int, height: int, fit: str) -> tuple[Any, int, int]:
    """The picture sized for the box, and its offset inside it."""
    from PIL import Image

    pw, ph = picture.size
    scale = max(width / pw, height / ph) if fit == "cover" else min(width / pw, height / ph)
    size = (max(1, math.ceil(pw * scale)), max(1, math.ceil(ph * scale)))
    resized = picture.resize(size, Image.Resampling.LANCZOS)
    if fit == "cover":
        left, top = (size[0] - width) // 2, (size[1] - height) // 2
        return resized.crop((left, top, left + width, top + height)), 0, 0
    return resized, (width - size[0]) // 2, (height - size[1]) // 2


# A logo whose four corners are within this distance of one colour sits on a flat backdrop.
FLAT_CORNERS: Final = 24
# Pixels this close to the backdrop colour become clear; up to twice as far, partly clear.
KNOCK_NEAR: Final = 28
# Below this contrast with what is behind it, a mark is drawn in one colour (WCAG 2 non-text
# contrast, 1.4.11).
MARK_CONTRAST: Final = 3.0
NEAR_BLACK: Final = (17, 17, 17)


def _distance(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))


def knock_out(logo: Any) -> Any:
    """The logo without a flat backdrop (a white or coloured box around the mark), so it
    sits in the picture rather than on a patch. A logo already transparent, or without a
    flat backdrop, is returned unchanged."""

    alpha = logo.getchannel("A")
    if alpha.getextrema()[0] < 250:
        return logo  # it has transparency of its own
    w, h = logo.size
    rgb = logo.convert("RGB")
    corners = [rgb.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    if any(_distance(c, corners[0]) > FLAT_CORNERS for c in corners):
        return logo
    bg = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    # Per pixel, how far it is from the backdrop (largest channel difference), as alpha.
    channels = [
        band.point(lambda v, k=k: abs(v - k)) for band, k in zip(rgb.split(), bg, strict=True)
    ]
    clear = _max(channels).point(_clearness)
    if clear.getextrema()[1] < 255:
        return logo  # all one colour: the whole file is the mark
    out = logo.copy()
    out.putalpha(clear)
    return out


def _clearness(d: int) -> int:
    if d <= KNOCK_NEAR:
        return 0
    if d >= 2 * KNOCK_NEAR:
        return 255
    return (d - KNOCK_NEAR) * 255 // KNOCK_NEAR


def _max(bands: list[Any]) -> Any:
    from PIL import ImageChops

    out = bands[0]
    for band in bands[1:]:
        out = ImageChops.lighter(out, band)
    return out


def settle(mark: Any, behind: Any) -> Any:
    """The mark in one colour (white or near-black, whichever stands out more) when its own
    colours would not stand out from the picture behind it; otherwise unchanged."""
    from PIL import Image

    alpha = mark.getchannel("A")
    if alpha.getextrema()[1] == 0:
        return mark
    shown = Image.new("RGBA", mark.size, (0, 0, 0, 0))
    shown.paste(mark, (0, 0), mark)
    ink = _mean(shown.convert("RGB"), alpha)
    under = _mean(behind.convert("RGB"), alpha)
    if ratio(luminance(ink), luminance(under)) >= MARK_CONTRAST:
        return mark
    white, dark = (255, 255, 255), NEAR_BLACK
    colour = (
        white
        if ratio(luminance(white), luminance(under)) >= ratio(luminance(dark), luminance(under))
        else dark
    )
    solid = Image.new("RGBA", mark.size, (*colour, 255))
    solid.putalpha(alpha)
    return solid


def _mean(picture: Any, mask: Any) -> tuple[int, int, int]:
    from PIL import ImageStat

    r, g, b = (round(v) for v in ImageStat.Stat(picture, mask).mean[:3])
    return r, g, b


def wrap(text: str, font: Any, width: int) -> list[str] | None:
    """Words wrapped to ``width`` pixels, keeping the text's own line breaks; None when a
    word alone is wider."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            if font.getlength(word) > width:
                return None
            candidate = f"{line} {word}" if line else word
            if font.getlength(candidate) <= width:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def run(payload: dict[str, Any]) -> dict[str, Any]:
    from PIL import Image, ImageDraw, ImageFont

    layout = Layout.model_validate(payload["layout"])
    texts: dict[str, str] = payload.get("texts", {})
    images = {k: base64.b64decode(v) for k, v in payload.get("images", {}).items()}
    canvas = Image.new("RGB", (layout.width, layout.height), _rgb(layout.background))
    draw = ImageDraw.Draw(canvas)
    findings: list[dict[str, str]] = []
    overflow: list[dict[str, str]] = []
    for slot in layout.slots:
        box = (slot.x, slot.y, slot.x + slot.w, slot.y + slot.h)
        if isinstance(slot, ColourSlot):
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=_rgb(slot.colour))
        elif isinstance(slot, ImageSlot | LogoSlot):
            data = images.get(slot.name)
            if data is None:
                continue
            try:
                picture = _open(data)
            except Exception:
                return {
                    "ok": False,
                    "error": "unreadable_image",
                    "detail": [{"slot": slot.name, "rule": "The image cannot be read"}],
                }
            fit = slot.fit if isinstance(slot, ImageSlot) else "contain"
            if isinstance(slot, LogoSlot) and slot.blend == "natural":
                picture = knock_out(picture)
            fitted, dx, dy = _fit(picture, slot.w, slot.h, fit)
            if isinstance(slot, LogoSlot) and slot.blend == "natural":
                at = (slot.x + dx, slot.y + dy)
                fitted = settle(
                    fitted, canvas.crop((*at, at[0] + fitted.width, at[1] + fitted.height))
                )
            canvas.paste(fitted, (slot.x + dx, slot.y + dy), fitted)
        elif isinstance(slot, TextSlot):
            value = (texts.get(slot.name) or "").strip()
            if not value:
                continue
            mixed = slot.font == "hind"
            if mixed and not fonts.shaping():
                return {
                    "ok": False,
                    "error": "shaping_unavailable",
                    "detail": [{"slot": slot.name, "rule": "Devanagari cannot be shaped here"}],
                }
            font: Any = fonts.MixedFont(slot.size) if mixed else ImageFont.load_default(slot.size)
            lines = wrap(value, font, slot.w)
            step = round(slot.size * slot.line_height)
            if lines is None:
                overflow.append({"slot": slot.name, "rule": "A word is wider than the box"})
                continue
            if len(lines) > slot.max_lines or step * len(lines) > slot.h:
                most = min(slot.max_lines, slot.h // step)
                rule = f"Text needs {len(lines)} lines; the box takes {most}"
                overflow.append({"slot": slot.name, "rule": rule})
                continue
            measured = contrast(canvas.crop(box), slot.colour)
            needed = LARGE_CONTRAST if slot.size >= LARGE_TEXT_PX else NORMAL_CONTRAST
            if measured < needed:
                findings.append(
                    {
                        "slot": slot.name,
                        "rule": f"Text contrast {math.floor(measured * 10) / 10}:1 is below"
                        f" {needed}:1",
                    }
                )
            for i, line in enumerate(lines):
                width = font.getlength(line)
                x = (
                    slot.x
                    + {
                        "left": 0,
                        "center": (slot.w - width) / 2,
                        "right": slot.w - width,
                    }[slot.align]
                )
                if mixed:
                    font.draw(draw, (x, slot.y + i * step), line, _rgb(slot.colour))
                else:
                    draw.text((x, slot.y + i * step), line, font=font, fill=_rgb(slot.colour))
    if overflow:
        return {"ok": False, "error": "text_overflow", "detail": overflow}
    out = io.BytesIO()
    if payload.get("output_format") == "jpeg":
        canvas.save(out, "JPEG", quality=JPEG_QUALITY, optimize=False)
    else:
        canvas.save(out, "PNG", optimize=False)
    return {"ok": True, "image": base64.b64encode(out.getvalue()).decode(), "findings": findings}


def main() -> None:
    _limit_resources()
    sys.stdout.write(json.dumps(run(json.loads(sys.stdin.buffer.read()))))


if __name__ == "__main__":
    main()
