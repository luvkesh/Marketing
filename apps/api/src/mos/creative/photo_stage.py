"""Picture work for studio pictures (``mos.creative.photoshoots``), done in a
resource-limited child process as every decode of an image is (see
``mos.creative.inspect``): the parent starts ``python -I -m mos.creative.photo_stage`` with
an empty environment, sends one JSON request on stdin and reads one JSON answer.

- ``prepare``: a stored photo, turned the way its EXIF says, without its metadata, sized
  down to what the edit models take, as a JPEG.
- ``plain``: the cut-out subject placed on a plain backdrop (a soft gradient between two
  colours) with a soft shadow under it.
- ``scene``: the cut-out placed on a neutral canvas, and the mask of everything but the
  subject (white is to be painted), for the inpainting model.
- ``finish``: the painted scene with the cut-out placed over it again, so the subject's
  own pixels are the photo's and never the model's.

The subject is the part of the cut-out that is not transparent. It is placed the same way
in every step: centred, standing a little below the middle, filling at most ``FILL`` of
the canvas, never enlarged more than ``MAX_ENLARGE`` times.
"""

import asyncio
import base64
import json
import sys
from dataclasses import dataclass
from typing import Any, Final

from mos.creative.inspect import MAX_PIXELS, MAX_SIDE, WALL_SECONDS, _limit_resources

# The edit models take at most 9,437,184 pixels; four megapixels keeps requests small.
PREPARED_MAX_PIXELS: Final = 4_000_000
PREPARED_MAX_SIDE: Final = 2_048
PREPARED_MIN_SIDE: Final = 64
PREPARED_MAX_ASPECT: Final = 2.5
JPEG_QUALITY: Final = 92
FILL: Final = 0.72
MAX_ENLARGE: Final = 2.0
# Where the subject stands: its lower edge, as a share of the canvas height.
FLOOR: Final = 0.86
# A pixel this opaque or more belongs to the subject.
SUBJECT_ALPHA: Final = 128
# A subject smaller than this share of the cut-out is no subject.
MIN_SUBJECT_SHARE: Final = 0.005
NEUTRAL: Final = (217, 217, 217)
FORMATS: Final = ["PNG", "JPEG", "WEBP"]


class StageError(Exception):
    """The picture could not be worked on; ``code`` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Picture:
    content: bytes
    mime: str
    width: int
    height: int


# --- parent side -------------------------------------------------------------------------


async def _child(request: dict[str, Any], timeout_seconds: float) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.creative.photo_stage",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
    )
    try:
        out, _ = await asyncio.wait_for(
            proc.communicate(json.dumps(request).encode()), timeout_seconds
        )
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise StageError("picture_timeout") from None
    if proc.returncode != 0:
        raise StageError("unreadable_image")
    try:
        result: dict[str, Any] = json.loads(out)
    except ValueError:
        raise StageError("unreadable_image") from None
    if not result.get("ok"):
        raise StageError(str(result.get("error", "unreadable_image"))[:80])
    return result


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _picture(result: dict[str, Any], name: str = "image") -> Picture:
    return Picture(
        base64.b64decode(result[name]),
        str(result.get("mime", "image/png")),
        int(result["width"]),
        int(result["height"]),
    )


async def prepare(photo: bytes, timeout_seconds: float = WALL_SECONDS) -> Picture:
    """The photo as the edit models take it. ``StageError``: ``unreadable_image``,
    ``image_too_large``, ``photo_too_small``, ``photo_too_narrow``."""
    return _picture(await _child({"op": "prepare", "image": _b64(photo)}, timeout_seconds))


async def plain(
    cutout: bytes,
    width: int,
    height: int,
    top: str,
    bottom: str,
    timeout_seconds: float = WALL_SECONDS,
) -> Picture:
    """The subject on a backdrop from ``top`` to ``bottom`` (``#rrggbb``).
    ``StageError`` ``no_subject`` when the cut-out shows nothing."""
    request = {
        "op": "plain",
        "cutout": _b64(cutout),
        "width": width,
        "height": height,
        "top": top,
        "bottom": bottom,
    }
    return _picture(await _child(request, timeout_seconds))


async def scene(
    cutout: bytes, width: int, height: int, timeout_seconds: float = WALL_SECONDS
) -> tuple[Picture, bytes]:
    """The subject on a neutral canvas, and the mask of what to paint around it."""
    request = {"op": "scene", "cutout": _b64(cutout), "width": width, "height": height}
    result = await _child(request, timeout_seconds)
    return _picture(result), base64.b64decode(result["mask"])


async def finish(
    painted: bytes,
    cutout: bytes,
    width: int,
    height: int,
    timeout_seconds: float = WALL_SECONDS,
) -> Picture:
    """The painted scene with the photo's own subject over it."""
    request = {
        "op": "finish",
        "painted": _b64(painted),
        "cutout": _b64(cutout),
        "width": width,
        "height": height,
    }
    return _picture(await _child(request, timeout_seconds))


# --- child side --------------------------------------------------------------------------


class _RefusedError(Exception):
    pass


def _open(data: bytes) -> Any:
    import io
    import warnings

    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            picture = Image.open(io.BytesIO(data), formats=FORMATS)
            width, height = picture.size
            if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
                raise _RefusedError("image_too_large")
            picture.load()
        except _RefusedError:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise _RefusedError("image_too_large") from None
        except Exception:
            raise _RefusedError("unreadable_image") from None
    return picture


def _jpeg(picture: Any) -> str:
    """A finished picture: JPEG, which every platform's posts take (Instagram takes no PNG)."""
    import io

    out = io.BytesIO()
    picture.save(out, "JPEG", quality=JPEG_QUALITY)
    return _b64(out.getvalue())


def _png(picture: Any) -> str:
    import io

    out = io.BytesIO()
    picture.save(out, "PNG", optimize=False)
    return _b64(out.getvalue())


def _canvas(request: dict[str, Any]) -> tuple[int, int]:
    width, height = int(request["width"]), int(request["height"])
    if not (PREPARED_MIN_SIDE <= width <= MAX_SIDE and PREPARED_MIN_SIDE <= height <= MAX_SIDE):
        raise _RefusedError("bad_canvas")
    return width, height


def _rgb(colour: str) -> tuple[int, int, int]:
    if len(colour) != 7 or colour[0] != "#":
        raise _RefusedError("bad_colour")
    try:
        return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)
    except ValueError:
        raise _RefusedError("bad_colour") from None


def place(subject: tuple[int, int], canvas: tuple[int, int]) -> tuple[int, int, int, int]:
    """Where the subject goes on the canvas: left, top, width, height."""
    (sw, sh), (cw, ch) = subject, canvas
    scale = min(FILL * cw / sw, FILL * ch / sh, MAX_ENLARGE)
    width, height = max(1, round(sw * scale)), max(1, round(sh * scale))
    top = max(round(ch * (1 - FLOOR)), round(ch * FLOOR) - height)
    return (cw - width) // 2, top, width, height


def _subject(cutout: bytes, canvas: tuple[int, int]) -> tuple[Any, int, int]:
    """The subject sized for the canvas, and where its top left corner goes."""
    from PIL import Image

    picture = _open(cutout).convert("RGBA")
    solid = picture.getchannel("A").point(lambda a: 255 if a >= SUBJECT_ALPHA else 0)
    box = solid.getbbox()
    if box is None:
        raise _RefusedError("no_subject")
    share = (box[2] - box[0]) * (box[3] - box[1]) / (picture.width * picture.height)
    if share < MIN_SUBJECT_SHARE:
        raise _RefusedError("no_subject")
    cropped = picture.crop(box)
    left, top, width, height = place(cropped.size, canvas)
    return cropped.resize((width, height), Image.Resampling.LANCZOS), left, top


def _prepare(request: dict[str, Any]) -> dict[str, Any]:
    import io

    from PIL import Image, ImageOps

    picture = ImageOps.exif_transpose(_open(base64.b64decode(request["image"])))
    if picture.mode in ("RGBA", "LA", "P"):
        flat = Image.new("RGB", picture.size, (255, 255, 255))
        rgba = picture.convert("RGBA")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        picture = flat
    else:
        picture = picture.convert("RGB")
    width, height = picture.size
    scale = min(
        1.0,
        (PREPARED_MAX_PIXELS / (width * height)) ** 0.5,
        PREPARED_MAX_SIDE / max(width, height),
    )
    if scale < 1.0:
        size = (max(1, int(width * scale)), max(1, int(height * scale)))
        picture = picture.resize(size, Image.Resampling.LANCZOS)
        width, height = picture.size
    if min(width, height) < PREPARED_MIN_SIDE:
        raise _RefusedError("photo_too_small")
    if max(width, height) > PREPARED_MAX_ASPECT * min(width, height):
        raise _RefusedError("photo_too_narrow")
    out = io.BytesIO()
    # A new file: the photo's metadata (place, device, time) is not passed on.
    picture.save(out, "JPEG", quality=JPEG_QUALITY)
    return {
        "ok": True,
        "image": _b64(out.getvalue()),
        "mime": "image/jpeg",
        "width": width,
        "height": height,
    }


def _plain(request: dict[str, Any]) -> dict[str, Any]:
    from PIL import Image, ImageDraw, ImageFilter

    width, height = _canvas(request)
    subject, left, top = _subject(base64.b64decode(request["cutout"]), (width, height))
    fade = Image.linear_gradient("L").resize((width, height))
    backdrop = Image.composite(
        Image.new("RGB", (width, height), _rgb(request["bottom"])),
        Image.new("RGB", (width, height), _rgb(request["top"])),
        fade,
    ).convert("RGBA")
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    floor = top + subject.height
    reach, depth = subject.width * 0.46, max(4, subject.width * 0.06)
    middle = left + subject.width / 2
    ImageDraw.Draw(shadow).ellipse(
        (middle - reach, floor - depth, middle + reach, floor + depth), fill=(0, 0, 0, 90)
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, width // 48)))
    backdrop = Image.alpha_composite(backdrop, shadow)
    backdrop.alpha_composite(subject, (left, top))
    return {
        "ok": True,
        "image": _jpeg(backdrop.convert("RGB")),
        "mime": "image/jpeg",
        "width": width,
        "height": height,
    }


def _scene(request: dict[str, Any]) -> dict[str, Any]:
    from PIL import Image

    width, height = _canvas(request)
    subject, left, top = _subject(base64.b64decode(request["cutout"]), (width, height))
    base = Image.new("RGBA", (width, height), (*NEUTRAL, 255))
    base.alpha_composite(subject, (left, top))
    mask = Image.new("L", (width, height), 255)
    keep = subject.getchannel("A").point(lambda a: 0 if a >= SUBJECT_ALPHA else 255)
    mask.paste(keep, (left, top))
    return {
        "ok": True,
        "image": _png(base.convert("RGB")),
        "mask": _png(mask),
        "width": width,
        "height": height,
    }


def _finish(request: dict[str, Any]) -> dict[str, Any]:
    from PIL import Image

    width, height = _canvas(request)
    painted = _open(base64.b64decode(request["painted"])).convert("RGBA")
    if painted.size != (width, height):
        painted = painted.resize((width, height), Image.Resampling.LANCZOS)
    subject, left, top = _subject(base64.b64decode(request["cutout"]), (width, height))
    painted.alpha_composite(subject, (left, top))
    return {
        "ok": True,
        "image": _jpeg(painted.convert("RGB")),
        "mime": "image/jpeg",
        "width": width,
        "height": height,
    }


OPS: Final = {"prepare": _prepare, "plain": _plain, "scene": _scene, "finish": _finish}


def run(request: dict[str, Any]) -> dict[str, Any]:
    op = OPS.get(str(request.get("op")))
    if op is None:
        return {"ok": False, "error": "unknown_op"}
    try:
        return op(request)
    except _RefusedError as refused:
        return {"ok": False, "error": str(refused)}
    except Exception:
        return {"ok": False, "error": "unreadable_image"}


def main() -> None:
    _limit_resources()
    sys.stdout.write(json.dumps(run(json.loads(sys.stdin.buffer.read()))))


if __name__ == "__main__":
    main()
