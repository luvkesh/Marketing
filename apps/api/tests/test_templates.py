"""Brand templates part 1 (backlog 4.2.3): layout validation, inputs, the sandboxed
render, word wrap refusals and measured text contrast."""

import io

import pytest
from PIL import Image
from pydantic import ValidationError

from mos.creative.render import contrast, luminance, ratio, wrap
from mos.creative.templates import (
    Layout,
    RenderError,
    check_inputs,
    render,
)


def _png(colour: tuple[int, int, int], size: tuple[int, int] = (300, 200)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def _layout(text_colour: str = "#111111", background: str = "#ffffff") -> Layout:
    return Layout.model_validate(
        {
            "width": 400,
            "height": 500,
            "background": background,
            "slots": [
                {"kind": "image", "name": "photo", "x": 0, "y": 0, "w": 400, "h": 300},
                {"kind": "colour", "colour": "#ffffff", "x": 0, "y": 300, "w": 400, "h": 200},
                {
                    "kind": "text",
                    "name": "headline",
                    "x": 20,
                    "y": 310,
                    "w": 360,
                    "h": 120,
                    "size": 28,
                    "colour": text_colour,
                    "max_lines": 3,
                },
                {"kind": "logo", "x": 320, "y": 440, "w": 60, "h": 40},
            ],
        }
    )


def _images() -> dict[str, bytes]:
    return {"photo": _png((30, 90, 160)), "logo": _png((200, 20, 20), (120, 40))}


def _pixel(png: bytes, x: int, y: int) -> tuple[int, ...]:
    with Image.open(io.BytesIO(png)) as picture:
        return tuple(picture.convert("RGB").getpixel((x, y)))  # type: ignore[arg-type]


def test_layout_refuses_slots_outside_the_canvas_and_repeated_names() -> None:
    base = _layout().model_dump(mode="json")
    outside = {**base, "slots": [{**base["slots"][0], "w": 401}]}
    with pytest.raises(ValidationError, match="outside the canvas"):
        Layout.model_validate(outside)
    twice = {**base, "slots": [base["slots"][0], base["slots"][0]]}
    with pytest.raises(ValidationError, match="used twice"):
        Layout.model_validate(twice)
    with pytest.raises(ValidationError):
        Layout.model_validate({**base, "background": "white"})


def test_inputs_name_slots_of_their_kind_and_fill_required_ones() -> None:
    layout = _layout()
    with pytest.raises(RenderError) as refused:
        check_inputs(layout, {"subhead": "x", "headline": " "}, {"photo": b"", "banner": b""})
    assert refused.value.code == "inputs_invalid"
    assert {(d["slot"], d["rule"]) for d in refused.value.detail} == {
        ("subhead", "No text slot of that name"),
        ("banner", "No image or logo slot of that name"),
        ("headline", "Required text missing"),
        ("logo", "Required logo missing"),
    }


async def test_render_is_deterministic_and_draws_each_slot() -> None:
    layout = _layout()
    first = await render(layout, {"headline": "Monsoon fares to Goa"}, _images())
    again = await render(layout, {"headline": "Monsoon fares to Goa"}, _images())
    other = await render(layout, {"headline": "Winter fares to Goa"}, _images())
    assert first.content == again.content
    assert first.content != other.content
    assert first.findings == ()
    assert first.mime == "image/png"
    jpeg = await render(
        layout, {"headline": "Monsoon fares to Goa"}, _images(), output_format="jpeg"
    )
    assert (jpeg.mime, jpeg.content[:3]) == ("image/jpeg", b"\xff\xd8\xff")
    assert (
        jpeg.content
        == (
            await render(
                layout, {"headline": "Monsoon fares to Goa"}, _images(), output_format="jpeg"
            )
        ).content
    )
    with Image.open(io.BytesIO(first.content)) as picture:
        assert picture.format == "PNG"
        assert picture.size == (400, 500)
    assert _pixel(first.content, 200, 150) == (30, 90, 160)  # photo covers its box
    assert _pixel(first.content, 5, 495) == (255, 255, 255)  # colour slot
    assert _pixel(first.content, 350, 460) == (200, 20, 20)  # logo fits inside its box
    assert _pixel(first.content, 322, 442) == (255, 255, 255)  # ...keeping its ratio


async def test_text_that_does_not_fit_refuses_naming_the_slot() -> None:
    layout = _layout()
    long = " ".join(["Monsoon"] * 40)
    with pytest.raises(RenderError) as refused:
        await render(layout, {"headline": long}, _images())
    assert refused.value.code == "text_overflow"
    assert refused.value.detail[0]["slot"] == "headline"
    assert "the box takes 3" in refused.value.detail[0]["rule"]
    with pytest.raises(RenderError) as wide:
        await render(layout, {"headline": "M" * 60}, _images())
    assert wide.value.detail == [{"slot": "headline", "rule": "A word is wider than the box"}]


async def test_low_contrast_text_is_a_finding_not_a_refusal() -> None:
    pale = await render(_layout(text_colour="#eeeeee"), {"headline": "Goa"}, _images())
    assert len(pale.findings) == 1
    assert pale.findings[0].slot == "headline"
    assert pale.findings[0].rule.startswith("Text contrast 1.1:1 is below 3.0:1")
    assert pale.content


async def test_unreadable_images_are_refused() -> None:
    images = {**_images(), "photo": b"not an image"}
    with pytest.raises(RenderError) as refused:
        await render(_layout(), {"headline": "Goa"}, images)
    assert refused.value.code == "unreadable_image"
    assert refused.value.detail == [{"slot": "photo", "rule": "The image cannot be read"}]


def test_contrast_takes_the_darkest_part_behind_the_text() -> None:
    assert round(ratio(luminance((0, 0, 0)), luminance((255, 255, 255))), 1) == 21.0
    half = Image.new("RGB", (100, 100), (255, 255, 255))
    half.paste((0, 0, 0), (0, 0, 50, 100))
    # Black text over a half-black box: the dark half decides, not the average.
    assert contrast(half, "#000000") == pytest.approx(1.0)
    assert contrast(Image.new("RGB", (10, 10), (255, 255, 255)), "#000000") > 20


def test_wrap_keeps_line_breaks_and_never_cuts_words() -> None:
    from PIL import ImageFont

    font = ImageFont.load_default(20)
    assert wrap("one\ntwo", font, 500) == ["one", "two"]
    lines = wrap("alpha beta gamma delta", font, 120)
    assert lines is not None
    assert " ".join(lines) == "alpha beta gamma delta"
    assert len(lines) > 1
    assert wrap("supercalifragilistic", font, 40) is None
