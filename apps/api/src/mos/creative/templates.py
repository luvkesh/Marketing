"""Brand templates (backlog 4.2.3, part 1): a layout with text, image, logo and colour slots,
rendered to a PNG or JPEG in a resource-limited child process, with its text contrast measured.

A ``Layout`` is the editable source: a canvas in a brand colour and slots drawn in order.
Text slots wrap words to their box and never cut: text that does not fit in the box or in
its line count refuses the render, naming the slot. Image slots fill their box (``cover``,
centred crop) or fit inside it (``contain``); logo slots always fit inside. The same layout
and inputs render the same bytes.

Contrast is measured, not guessed: for each text slot the child samples the pixels behind
the box before the text is drawn and takes the 5th percentile of their contrast ratio with
the text colour (WCAG 2 relative luminance), so a dark patch in a photo is not averaged
away. Below 4.5:1, or 3:1 for text of 24 px and more, it is a finding naming the slot. The
render is still made; QA decides on findings.

Images are decoded as in ``mos.creative.inspect``: in ``python -I -m
mos.creative.render`` with an empty environment and capped memory, CPU time, file writes
and processes.
"""

import asyncio
import base64
import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_SIDE: Final = 4096
MAX_SLOTS: Final = 30
MAX_TEXT: Final = 2_000
WALL_SECONDS: Final = 60
# WCAG 2: 4.5:1 for normal text, 3:1 for large text (18 pt, 24 px).
NORMAL_CONTRAST: Final = 4.5
LARGE_CONTRAST: Final = 3.0
LARGE_TEXT_PX: Final = 24
OutputFormat = Literal["png", "jpeg"]
MIME: Final = {"png": "image/png", "jpeg": "image/jpeg"}
Hex = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class _Box(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    x: int = Field(ge=0, le=MAX_SIDE)
    y: int = Field(ge=0, le=MAX_SIDE)
    w: int = Field(ge=1, le=MAX_SIDE)
    h: int = Field(ge=1, le=MAX_SIDE)


class TextSlot(_Box):
    kind: Literal["text"] = "text"
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    size: int = Field(ge=8, le=400, description="Font size in pixels.")
    colour: Hex
    align: Literal["left", "center", "right"] = "left"
    max_lines: int = Field(default=3, ge=1, le=20)
    line_height: float = Field(default=1.2, ge=1.0, le=2.0)
    required: bool = True
    font: Literal["default", "hind"] = Field(
        default="default",
        description="default: the renderer's Latin font. hind: Hind for Latin and Devanagari "
        "(Hindi, Marathi...) with emoji from Noto Emoji in the text's colour "
        "(mos.creative.fonts).",
    )


class ImageSlot(_Box):
    kind: Literal["image"] = "image"
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    fit: Literal["cover", "contain"] = "cover"
    required: bool = True


class LogoSlot(_Box):
    """``blend`` natural (owner, 2026-12-21: logos "should not be like a patch"): a flat
    background around the mark is taken away, and a mark that would not stand out from the
    picture behind it is drawn in one colour, white or near-black, whichever reads better.
    ``as_is`` pastes the logo file unchanged."""

    kind: Literal["logo"] = "logo"
    name: str = Field(default="logo", pattern=r"^[a-z][a-z0-9_]{0,29}$")
    required: bool = True
    blend: Literal["natural", "as_is"] = "natural"


class ColourSlot(_Box):
    kind: Literal["colour"] = "colour"
    colour: Hex


Slot = Annotated[TextSlot | ImageSlot | LogoSlot | ColourSlot, Field(discriminator="kind")]


class Layout(BaseModel):
    """A template's canvas and slots, drawn in order (later slots on top)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    width: int = Field(ge=64, le=MAX_SIDE)
    height: int = Field(ge=64, le=MAX_SIDE)
    background: Hex
    slots: list[Slot] = Field(min_length=1, max_length=MAX_SLOTS)

    @model_validator(mode="after")
    def _fits(self) -> "Layout":
        names: set[str] = set()
        for slot in self.slots:
            if slot.x + slot.w > self.width or slot.y + slot.h > self.height:
                where = getattr(slot, "name", slot.kind)
                raise ValueError(f"slot {where} goes outside the canvas")
            name = getattr(slot, "name", None)
            if name is not None:
                if name in names:
                    raise ValueError(f"slot name {name} is used twice")
                names.add(name)
        return self


class RenderError(Exception):
    """The render was refused; ``detail`` names each slot and why."""

    def __init__(self, code: str, detail: list[dict[str, str]] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail or []


@dataclass(frozen=True)
class Finding:
    slot: str
    rule: str


@dataclass(frozen=True)
class Rendered:
    content: bytes
    mime: str
    width: int
    height: int
    findings: tuple[Finding, ...]


def check_inputs(layout: Layout, texts: Mapping[str, str], images: Mapping[str, Any]) -> None:
    """Every input names a slot of its kind, and every required slot has one."""
    text_slots = {s.name: s for s in layout.slots if isinstance(s, TextSlot)}
    image_slots = {s.name: s for s in layout.slots if isinstance(s, ImageSlot | LogoSlot)}
    problems = [
        {"slot": n, "rule": "No text slot of that name"} for n in texts if n not in text_slots
    ]
    problems += [
        {"slot": n, "rule": "No image or logo slot of that name"}
        for n in images
        if n not in image_slots
    ]
    problems += [
        {"slot": n, "rule": f"Over {MAX_TEXT} characters"}
        for n, v in texts.items()
        if len(v) > MAX_TEXT
    ]
    problems += [
        {"slot": n, "rule": "Required text missing"}
        for n, s in text_slots.items()
        if s.required and not (texts.get(n) or "").strip()
    ]
    problems += [
        {"slot": n, "rule": f"Required {s.kind} missing"}
        for n, s in image_slots.items()
        if s.required and n not in images
    ]
    if problems:
        raise RenderError("inputs_invalid", problems)


async def render(
    layout: Layout,
    texts: Mapping[str, str],
    images: Mapping[str, bytes],
    timeout_seconds: float = WALL_SECONDS,
    output_format: OutputFormat = "png",
) -> Rendered:
    """Renders in the child; ``RenderError`` when inputs or text do not fit, or an image
    cannot be read."""
    check_inputs(layout, texts, images)
    payload = json.dumps(
        {
            "layout": layout.model_dump(mode="json"),
            "texts": dict(texts),
            "images": {k: base64.b64encode(v).decode() for k, v in images.items()},
            "output_format": output_format,
        }
    ).encode()
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.creative.render",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(payload), timeout_seconds)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise RenderError("render_timeout") from None
    if proc.returncode != 0:
        raise RenderError("render_failed")
    try:
        result = json.loads(out)
    except ValueError:
        raise RenderError("render_failed") from None
    if not result.get("ok"):
        raise RenderError(str(result.get("error", "render_failed")), result.get("detail"))
    return Rendered(
        base64.b64decode(result["image"]),
        MIME[output_format],
        layout.width,
        layout.height,
        tuple(Finding(f["slot"], f["rule"]) for f in result["findings"]),
    )
