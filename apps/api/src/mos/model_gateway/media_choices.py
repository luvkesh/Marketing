"""The models a person may pick for a picture or a video (owner, 2026-12-22: "a model selector
with effort level with details on credits consumed and the expected quality delivered").

A choice is an effort level backed by one or more of the gateway's routes, in the order the
gateway tries them, and the price list action it costs (``mos.plans.price_list``, v2). Work
asked for without a choice keeps every route in the gateway's order and costs what it did
before (``image``; a video by its resolution). Which choices a workspace offers depends on
the providers it has set up: a choice with no route here is left out. The fake models stand
in for every choice locally and in CI.

What each says about quality and speed is the providers' own description and our use of
them, in plain words; it is not a measured score.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

from mos.plans.price_list import Action

MediaKind = Literal["picture", "video"]
Effort = Literal["fast", "standard", "best"]

# Provider model ids (tests check they match the providers' own constants).
IMAGE_CORE: Final = "stability.stable-image-core-v1:1"
SD35_LARGE: Final = "stability.sd3-5-large-v1:0"
NANO_BANANA_2: Final = "gemini-3.1-flash-image"
NANO_BANANA_PRO: Final = "gemini-3-pro-image"
RAY2: Final = "luma.ray-v2:0"
KLING_3_STD: Final = "kling-video/v3.0/std"
FAKE_IMAGE: Final = "fake-image-1"
FAKE_VIDEO: Final = "fake-video-1"

MODEL_NAMES: Final[dict[str, str]] = {
    IMAGE_CORE: "Stable Image Core",
    SD35_LARGE: "Stable Diffusion 3.5 Large",
    NANO_BANANA_2: "Nano Banana 2",
    NANO_BANANA_PRO: "Nano Banana Pro",
    RAY2: "Luma Ray2",
    KLING_3_STD: "Kling 3.0",
    FAKE_IMAGE: "Practice pictures",
    FAKE_VIDEO: "Practice video",
}


@dataclass(frozen=True)
class MediaChoice:
    key: str
    kind: MediaKind
    effort: Effort
    label: str
    # The models behind it, in the order they are tried.
    models: tuple[str, ...]
    # What it costs, from the price list: a picture, or each started 5 seconds of video.
    action: Action
    quality: str
    speed: str
    # Whether it can work from pictures the person added (things or people to keep).
    takes_pictures: bool
    # A video choice's resolution.
    resolution: Literal["540p", "720p"] | None = None


CHOICES: Final[tuple[MediaChoice, ...]] = (
    MediaChoice(
        key="picture_fast",
        kind="picture",
        effort="fast",
        label="Fast",
        models=(IMAGE_CORE, FAKE_IMAGE),
        action="image_fast",
        quality="Good for quick ideas and simple scenes. Words on the picture may come out wrong.",
        speed="A few seconds",
        takes_pictures=False,
    ),
    MediaChoice(
        key="picture_standard",
        kind="picture",
        effort="standard",
        label="Standard",
        models=(NANO_BANANA_2, SD35_LARGE, FAKE_IMAGE),
        action="image",
        quality=(
            "Sharp, true to life pictures for everyday posts. "
            "Short words on the picture come out right."
        ),
        speed="About 10 to 20 seconds",
        takes_pictures=True,
    ),
    MediaChoice(
        key="picture_best",
        kind="picture",
        effort="best",
        label="Best",
        models=(NANO_BANANA_PRO, FAKE_IMAGE),
        action="image_best",
        quality=(
            "Our finest: fine detail, your product and people kept as they are, "
            "clean words on the picture."
        ),
        speed="Up to a minute",
        takes_pictures=True,
    ),
    MediaChoice(
        key="video_fast",
        kind="video",
        effort="fast",
        label="Draft",
        models=(RAY2, FAKE_VIDEO),
        action="video_5s_540p",
        quality="Smaller video (540p) to try an idea. Motion can look less natural.",
        speed="A few minutes",
        takes_pictures=True,
        resolution="540p",
    ),
    MediaChoice(
        key="video_standard",
        kind="video",
        effort="standard",
        label="Standard",
        models=(RAY2, FAKE_VIDEO),
        action="video_5s_720p",
        quality="Sharper video (720p) with smooth camera moves.",
        speed="A few minutes",
        takes_pictures=True,
        resolution="720p",
    ),
    MediaChoice(
        key="video_best",
        kind="video",
        effort="best",
        label="Best",
        models=(KLING_3_STD, FAKE_VIDEO),
        action="video_5s_kling",
        quality="Our finest: realistic people and motion, steady from the first frame to the last.",
        speed="A few minutes",
        takes_pictures=True,
        resolution="720p",
    ),
)
BY_KEY: Final[dict[str, MediaChoice]] = {c.key: c for c in CHOICES}
DEFAULT: Final[dict[MediaKind, str]] = {"picture": "picture_standard", "video": "video_best"}


class ChoiceUnavailableError(ValueError):
    """The chosen model is not set up in this workspace."""

    def __init__(self, key: str) -> None:
        super().__init__(f"{key} is not offered here")
        self.key = key


def choice(key: str) -> MediaChoice:
    found = BY_KEY.get(key)
    if found is None:
        raise ChoiceUnavailableError(key)
    return found


_RANK: Final[dict[Effort, int]] = {"fast": 0, "standard": 1, "best": 2}


def worth_offering(
    choices: list[MediaChoice], credits_of: Callable[[MediaChoice], int]
) -> list[MediaChoice]:
    """The choices left once any that is both lower and no cheaper than another of its kind
    is dropped, so the credits always rise with the effort. Kling (Best video, 150 credits
    each 5 seconds) costs less than Luma's Draft and Standard: where it is set up, it is the
    one video choice; where it is not, Luma's two are offered."""
    return [
        c
        for c in choices
        if not any(
            o.kind == c.kind
            and _RANK[o.effort] > _RANK[c.effort]
            and credits_of(o) <= credits_of(c)
            for o in choices
        )
    ]
