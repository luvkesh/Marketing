"""QR codes for a link, made here (``segno``, ISO/IEC 18004), never by an outside service:
the payment address must not leave us on its way to the poster."""

import io
from typing import Final, Literal

import segno

Format = Literal["svg", "png"]
MEDIA_TYPES: Final[dict[str, str]] = {"svg": "image/svg+xml", "png": "image/png"}
# Error correction M (about 15% of the code may be damaged), a four-module quiet zone as
# the standard asks, and dark on white so every scanner reads it.
ERROR: Final = "m"
BORDER: Final = 4


def image(text: str, fmt: Format) -> bytes:
    code = segno.make(text, error=ERROR, micro=False)
    out = io.BytesIO()
    if fmt == "svg":
        code.save(out, kind="svg", scale=8, border=BORDER, xmldecl=False, light="#ffffff")
    else:
        code.save(out, kind="png", scale=16, border=BORDER, light="#ffffff")
    return out.getvalue()
