"""Image checks for uploaded asset versions, decoded in a resource-limited child process.

The type is detected from the bytes (PNG, JPEG or WebP), never from the name or the declared
type. Decoding untrusted images is the riskiest step, so Pillow runs only in a child: the
parent starts ``python -I -m mos.creative.inspect <mime>`` with an empty environment (no
database or cloud credentials), sends the bytes on stdin and reads JSON from stdout. The
child caps its memory, CPU time, file writes and process creation before reading a byte,
refuses images over ``MAX_PIXELS``, decodes the whole image and returns its size and a
64-bit difference hash (dHash): near-identical images differ in a few of its bits.
"""

import asyncio
import json
import sys
from dataclasses import dataclass
from typing import Any, Final

PNG: Final = "image/png"
JPEG: Final = "image/jpeg"
WEBP: Final = "image/webp"
IMAGE_TYPES: Final = (PNG, JPEG, WEBP)
MAX_PIXELS: Final = 50_000_000
MAX_SIDE: Final = 20_000
MEMORY_LIMIT: Final = 1536 * 1024 * 1024
CPU_SECONDS: Final = 30
WALL_SECONDS: Final = 60
# Hamming distance at or below which two dHashes count as almost the same image.
SIMILAR_BITS: Final = 6
_PILLOW_FORMAT: Final = {PNG: "PNG", JPEG: "JPEG", WEBP: "WEBP"}


class InspectError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ImageFacts:
    width: int
    height: int
    phash: str


def detect(data: bytes) -> str:
    """The image type of ``data`` from its signature, or ``InspectError``."""
    if not data:
        raise InspectError("empty_file")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    raise InspectError("unsupported_type")


def resolve(declared: str, data: bytes) -> str:
    """The detected type, provided it is the declared one."""
    detected = detect(data)
    if detected != declared:
        raise InspectError("type_mismatch")
    return detected


def distance(a: str, b: str) -> int:
    """How many bits two hashes differ in."""
    return (int(a, 16) ^ int(b, 16)).bit_count()


# --- parent side -------------------------------------------------------------------------


async def inspect(data: bytes, mime: str, timeout_seconds: float = WALL_SECONDS) -> ImageFacts:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.creative.inspect",
        mime,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(data), timeout_seconds)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise InspectError("inspect_timeout") from exc
    if proc.returncode != 0:
        raise InspectError("unreadable_image")
    try:
        result = json.loads(out)
    except json.JSONDecodeError as exc:
        raise InspectError("unreadable_image") from exc
    if not result.get("ok"):
        raise InspectError(str(result.get("error", "unreadable_image"))[:80])
    return ImageFacts(int(result["width"]), int(result["height"]), str(result["phash"]))


# --- child side --------------------------------------------------------------------------


def _limit_resources() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def run(mime: str, data: bytes) -> dict[str, Any]:
    import io
    import warnings

    from PIL import Image

    expected = _PILLOW_FORMAT.get(mime)
    if expected is None:
        return {"ok": False, "error": "unsupported_type"}
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(io.BytesIO(data), formats=[expected]) as probe:
                width, height = probe.size
                if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
                    return {"ok": False, "error": "image_too_large"}
                probe.verify()
            with Image.open(io.BytesIO(data), formats=[expected]) as image:
                image.load()
                small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            return {"ok": False, "error": "image_too_large"}
        except Exception:
            return {"ok": False, "error": "unreadable_image"}
    pixels = list(small.getdata())
    bits = 0
    for row in range(8):
        for col in range(8):
            left, right = pixels[row * 9 + col], pixels[row * 9 + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return {"ok": True, "width": width, "height": height, "phash": f"{bits:016x}"}


def main() -> None:
    _limit_resources()
    mime = sys.argv[1] if len(sys.argv) > 1 else ""
    data = sys.stdin.buffer.read()
    sys.stdout.write(json.dumps(run(mime, data)))


if __name__ == "__main__":
    main()
