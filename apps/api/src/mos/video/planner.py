"""A video ad planned in code from a post (backlog H.8.2, method ``video_plan@1``).

- 1080 x 1920 (9:16), 6 to 30 seconds. Over 90 seconds is refused as too long for Reels and
  Shorts at all; over 30 as too long for an ad here.
- Scenes: at least 2 seconds each, the post's images in order (repeated when there are more
  captions than images), each cropped to 9:16 around its centre.
- Captions: the approved copy's sentences without links, hashtags or mentions, at most
  ``CAPTION_CHARS`` characters each, in a box between 45% and 65% of the height, so the
  bottom 35% (where the platforms draw their own buttons and text) stays clear.
- The brand's logo top left when it has one; no music (none is licensed for this yet).
"""

import re
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

METHOD: Final = "video_plan@1"
WIDTH: Final = 1080
HEIGHT: Final = 1920
MIN_SECONDS: Final = 6
MAX_AD_SECONDS: Final = 30
MAX_SECONDS: Final = 90
MIN_SCENE_MS: Final = 2_000
CAPTION_CHARS: Final = 60
SAFE_BOTTOM: Final = 0.35
CAPTION_BOX: Final = {"top": 0.45, "bottom": round(1 - SAFE_BOTTOM, 2)}
LOGO_BOX: Final = {"top": 0.04, "left": 0.04, "width": 0.18}
# Copy fields read for captions, in this order; others follow alphabetically.
FIELD_ORDER: Final[tuple[str, ...]] = (
    "headline",
    "title",
    "text",
    "body",
    "caption",
    "description",
    "cta",
)
_SKIP_FIELDS: Final = frozenset({"tags", "hashtags", "buttons", "link", "url", "alt_text"})
_NOISE: Final = re.compile(r"https?://\S+|www\.\S+|[#@]\w+")
_SENTENCE: Final = re.compile(r"(?<=[.!?।])\s+")


class PlanError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Image:
    asset_version_id: UUID
    width: int | None
    height: int | None


def _fields(copy: dict[str, Any]) -> list[str]:
    keys = [k for k in FIELD_ORDER if k in copy]
    keys += sorted(k for k in copy if k not in FIELD_ORDER and k not in _SKIP_FIELDS)
    texts: list[str] = []
    for k in keys:
        value = copy[k]
        texts += [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)]
    return texts


def _chunks(sentence: str) -> list[str]:
    out: list[str] = []
    line = ""
    for word in sentence.split():
        word = word[:CAPTION_CHARS]
        if line and len(line) + 1 + len(word) > CAPTION_CHARS:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return [*out, line] if line else out


def captions(copy: dict[str, Any]) -> list[str]:
    """The copy's sentences as captions, each repeated once at most."""
    found: list[str] = []
    for text in _fields(copy):
        clean = " ".join(_NOISE.sub(" ", text).split())
        for sentence in _SENTENCE.split(clean):
            for chunk in _chunks(sentence):
                if any(c.isalnum() for c in chunk) and chunk not in found:
                    found.append(chunk)
    return found


def crop(width: int, height: int) -> dict[str, int]:
    """The largest 9:16 box around the centre, in the image's pixels."""
    if width * 16 > height * 9:
        w, h = height * 9 // 16, height
    else:
        w, h = width, width * 16 // 9
    return {"x": (width - w) // 2, "y": (height - h) // 2, "width": w, "height": h}


def plan(
    copy: dict[str, Any], images: list[Image], logo: UUID | None, seconds: int
) -> dict[str, Any]:
    if seconds > MAX_SECONDS:
        raise PlanError("too_long", f"Reels and Shorts take at most {MAX_SECONDS} seconds")
    if seconds > MAX_AD_SECONDS or seconds < MIN_SECONDS:
        raise PlanError("ad_length", f"a video ad is {MIN_SECONDS} to {MAX_AD_SECONDS} seconds")
    if not images:
        raise PlanError("no_images", "the post has no images to make scenes from")
    unsized = [str(i.asset_version_id) for i in images if not i.width or not i.height]
    if unsized:
        raise PlanError("image_size_unknown", f"no size stored for {', '.join(unsized)}")
    lines = captions(copy)
    count = max(1, min(max(len(images), len(lines)), seconds * 1000 // MIN_SCENE_MS))
    each, extra = divmod(seconds * 1000, count)
    scenes: list[dict[str, Any]] = []
    start = 0
    for i in range(count):
        image = images[i % len(images)]
        width, height = image.width or 0, image.height or 0
        length = each + (extra if i == count - 1 else 0)
        scenes.append(
            {
                "asset_version_id": str(image.asset_version_id),
                "crop": crop(width, height),
                "start_ms": start,
                "duration_ms": length,
                "caption": lines[i] if i < len(lines) else None,
            }
        )
        start += length
    return {
        "method": METHOD,
        "canvas": {"width": WIDTH, "height": HEIGHT, "ratio": "9:16", "fps": 30},
        "seconds": seconds,
        "scenes": scenes,
        "caption_box": dict(CAPTION_BOX),
        "safe_bottom": SAFE_BOTTOM,
        "logo": None if logo is None else {"asset_version_id": str(logo), "box": dict(LOGO_BOX)},
        "audio": None,
        "notes": [
            "No music: none is licensed for videos yet.",
            *([] if logo else ["No logo: the brand has no stored, licensed logo."]),
            *(
                [f"{len(lines) - count} caption(s) left out: not enough time."]
                if len(lines) > count
                else []
            ),
        ],
    }
