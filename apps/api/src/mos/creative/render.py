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
            fitted, dx, dy = _fit(picture, slot.w, slot.h, fit)
            canvas.paste(fitted, (slot.x + dx, slot.y + dy), fitted)
        elif isinstance(slot, TextSlot):
            value = (texts.get(slot.name) or "").strip()
            if not value:
                continue
            font = ImageFont.load_default(slot.size)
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
