"""Logos sit in the picture, not on a patch (owner, 2026-12-21): a flat box around the mark
is taken away, and a mark that would vanish into the picture is drawn in one colour."""

from PIL import Image

from mos.creative.render import NEAR_BLACK, knock_out, settle


def _boxed_logo(mark: tuple[int, int, int], box: tuple[int, int, int]) -> Image.Image:
    logo = Image.new("RGBA", (40, 20), (*box, 255))
    for x in range(10, 30):
        for y in range(5, 15):
            logo.putpixel((x, y), (*mark, 255))
    return logo


def test_a_white_box_around_the_mark_is_taken_away() -> None:
    clear = knock_out(_boxed_logo((200, 0, 30), (255, 255, 255)))
    assert clear.getpixel((0, 0))[3] == 0
    assert clear.getpixel((39, 19))[3] == 0
    assert clear.getpixel((20, 10)) == (200, 0, 30, 255)


def test_a_logo_with_its_own_transparency_or_a_busy_edge_is_kept() -> None:
    own = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    assert knock_out(own) is own
    busy = _boxed_logo((0, 0, 0), (255, 255, 255))
    busy.putpixel((0, 0), (0, 0, 0, 255))
    assert knock_out(busy) is busy


def test_a_mark_that_would_vanish_is_drawn_white_or_near_black() -> None:
    mark = knock_out(_boxed_logo((200, 0, 30), (255, 255, 255)))
    on_red = Image.new("RGB", mark.size, (190, 10, 40))
    on_light = Image.new("RGB", mark.size, (250, 235, 235))
    assert settle(mark, on_red).getpixel((20, 10)) == (255, 255, 255, 255)
    assert settle(mark, on_red).getpixel((0, 0))[3] == 0
    assert settle(mark, on_light) is mark  # red on pale pink already stands out
    dark_mark = knock_out(_boxed_logo((40, 40, 40), (255, 255, 255)))
    assert settle(dark_mark, Image.new("RGB", mark.size, (30, 30, 30))).getpixel((20, 10)) == (
        255,
        255,
        255,
        255,
    )
    pale = knock_out(_boxed_logo((240, 240, 240), (0, 0, 0)))
    assert settle(pale, Image.new("RGB", mark.size, (250, 250, 250))).getpixel((20, 10)) == (
        *NEAR_BLACK,
        255,
    )
