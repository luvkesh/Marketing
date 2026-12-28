"""Image generation through the model gateway (backlog 4.2.4): ``MediaGateway.image`` tries
each media route in order, records every attempt in ``model_usage`` (task type
``media.image``, no tokens, the route's price per image) and moves on only when a provider
is unavailable; a provider that rejects the request ends the call.

As for text: the organization's model spend quotas are checked before anything is called
(``QuotaExceededError``), and a call can carry its own spend limit (``max_cost_nanos``): a
route whose price per image is more than what is left is not tried, and the call ends as
``over_budget``. Prices per image come from a versioned table (``media_prices.v*.yaml``);
every usage row stores the version it was priced with.

The provider that makes images for customers is Stability AI on Amazon Bedrock (OD-16,
decided 2026-12-18; ``providers/bedrock_media.py``), turned on with
``MOS_MEDIA_PROVIDER=bedrock``. Without it, staging and production run with no media
provider (``build_media_gateway`` returns None and callers say generation is unavailable);
local and CI use the deterministic fake.

With a Gemini API key (``MOS_MEDIA_GEMINI_API_KEY``) Google's Nano Banana Pro and Nano
Banana 2 are tried first (ADR-033, ``providers/gemini_media.py``), and Stability is the
backup. With a Higgsfield key (``MOS_MEDIA_HIGGSFIELD_API_KEY``) videos try Kling 3.0
first (``providers/higgsfield_media.py``), and Luma Ray2 is the backup.

Image edits (``MediaGateway.edit``, task type ``media.image_edit``) start from a picture the
brand already keeps: ``remove_background`` cuts the subject out, and ``inpaint`` repaints
the part of the picture a mask marks from a prompt. They run on Stability AI Image Services
on Bedrock, each priced per output image, with the same quotas, spend limit, fallback and
ledger rows as a generated image.

Speech (``MediaGateway.speak``, task type ``media.speech``) reads sentences aloud in one
voice for a video's voice-over: Amazon Polly's generative voices (``providers/polly_speech.py``,
ADR-037), priced per character, with the same quotas, spend limit and ledger rows. A
voice-over is part of the video it is made for, so it spends no credits of its own.

Own voices ("Starring You", ADR-045): a person's own voice, cloned once from a recording
they make themselves (``MediaGateway.clone_voice``, ElevenLabs Instant Voice Cloning,
``providers/elevenlabs_voice.py``), reads a voice-over when the request names it
(``SpeechRequest.own_voice``); such a request goes only to the own-voice routes, and a
request without one never does. ``MediaGateway.delete_voice`` removes the clone at the
provider when the person deletes it. A talking clip (``VideoRequest.speech``) makes the
person in the start frame say the voice-over with their lips in time (Higgsfield Speak),
on the talking routes only.
"""

import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Final, Literal, Protocol
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.model_gateway import quota
from mos.model_gateway.media_choices import CHOICES, ChoiceUnavailableError, MediaChoice
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.pricing import NANOS_PER_MAJOR
from mos.model_gateway.types import (
    NO_ATTRIBUTION,
    Attribution,
    ProviderRejectedError,
    ProviderUnavailableError,
)
from mos.plans import credits
from mos.plans.price_list import Action

TASK_TYPE: Final = "media.image"
SPEECH_TASK_TYPE: Final = "media.speech"
VOICE_CLONE_TASK_TYPE: Final = "media.voice_clone"
MEDIA_PRICES_FILE: Final = Path(__file__).parent / "media_prices.v7.yaml"
# Ratios the common image models offer (width:height).
ASPECT_RATIOS: Final = ("1:1", "4:5", "5:4", "2:3", "3:2", "9:16", "16:9", "21:9", "9:21")
MAX_PROMPT: Final = 2_000
MAX_SEED: Final = 4_294_967_294
ImageFormat = Literal["png", "jpeg"]


ReferenceRole = Literal["character", "object"]
REFERENCE_TYPES: Final = ("image/jpeg", "image/png", "image/webp")
# Nano Banana Pro takes up to 5 character and 6 object pictures (Gemini image generation
# docs, read 2026-12-21); Nano Banana 2 up to 4 characters.
MAX_CHARACTER_REFERENCES: Final = 5
MAX_OBJECT_REFERENCES: Final = 6
MAX_REFERENCE_BYTES: Final = 7 * 1024 * 1024


@dataclass(frozen=True)
class Reference:
    """A picture the image must follow: a person to keep (``character``) or a thing to put
    in it as it is, such as a product or the brand's logo (``object``)."""

    content: bytes
    mime: str
    role: ReferenceRole

    def __post_init__(self) -> None:
        if self.mime not in REFERENCE_TYPES:
            raise ValueError("a reference picture is a JPEG, PNG or WebP image")
        if not self.content or len(self.content) > MAX_REFERENCE_BYTES:
            raise ValueError("a reference picture is at most 7 MB")

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


@dataclass(frozen=True)
class ImageRequest:
    """What to draw. The same request with the same seed asks for the same image. With
    ``references`` only providers that take reference pictures are tried."""

    prompt: str
    aspect_ratio: str = "1:1"
    negative_prompt: str | None = None
    seed: int = 0
    output_format: ImageFormat = "png"
    references: tuple[Reference, ...] = ()

    def __post_init__(self) -> None:
        characters = sum(1 for r in self.references if r.role == "character")
        if characters > MAX_CHARACTER_REFERENCES:
            raise ValueError(f"at most {MAX_CHARACTER_REFERENCES} pictures of people")
        if len(self.references) - characters > MAX_OBJECT_REFERENCES:
            raise ValueError(f"at most {MAX_OBJECT_REFERENCES} pictures of things")
        if not self.prompt.strip() or len(self.prompt) > MAX_PROMPT:
            raise ValueError(f"the prompt needs 1 to {MAX_PROMPT} characters")
        if self.negative_prompt is not None and len(self.negative_prompt) > MAX_PROMPT:
            raise ValueError(f"the negative prompt takes at most {MAX_PROMPT} characters")
        if self.aspect_ratio not in ASPECT_RATIOS:
            raise ValueError(f"aspect ratio is one of {', '.join(ASPECT_RATIOS)}")
        if not 0 <= self.seed <= MAX_SEED:
            raise ValueError(f"the seed is 0 to {MAX_SEED}")


@dataclass(frozen=True)
class MediaRoute:
    provider: str
    model: str


@dataclass(frozen=True)
class GeneratedImage:
    content: bytes
    mime: str
    width: int
    height: int
    provider_request_id: str | None = None


EDIT_TASK_TYPE: Final = "media.image_edit"
EditOperation = Literal["remove_background", "inpaint"]
EDIT_OPERATIONS: Final[tuple[EditOperation, ...]] = ("remove_background", "inpaint")
# What Stability AI Image Services take as the picture to edit (AWS docs, Stability AI
# Image Services, read 2026-12-19): JPEG, PNG or WebP, every side at least 64 pixels, at
# most 9,437,184 pixels, and an aspect ratio between 1:2.5 and 2.5:1.
EDIT_SOURCE_TYPES: Final = ("image/jpeg", "image/png", "image/webp")
EDIT_MIN_SIDE: Final = 64
EDIT_MAX_PIXELS: Final = 9_437_184
EDIT_MAX_ASPECT: Final = 2.5


@dataclass(frozen=True)
class SourceImage:
    """The picture an edit starts from."""

    content: bytes
    mime: str
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.mime not in EDIT_SOURCE_TYPES:
            raise ValueError("the picture to edit is a JPEG, PNG or WebP image")
        if min(self.width, self.height) < EDIT_MIN_SIDE:
            raise ValueError(f"the picture to edit needs {EDIT_MIN_SIDE} pixels a side or more")
        if self.width * self.height > EDIT_MAX_PIXELS:
            raise ValueError(f"the picture to edit has at most {EDIT_MAX_PIXELS} pixels")
        if max(self.width, self.height) > EDIT_MAX_ASPECT * min(self.width, self.height):
            raise ValueError("the picture to edit is no longer than 2.5 times its short side")


@dataclass(frozen=True)
class EditRequest:
    """An edit of a picture. ``remove_background`` takes the picture alone and gives a PNG
    whose background is transparent. ``inpaint`` takes a prompt and a mask (a PNG of the
    picture's size: white is repainted, black is kept) and gives the picture with the
    white part drawn from the prompt. The same request with the same seed asks for the
    same picture."""

    operation: EditOperation
    image: SourceImage
    prompt: str | None = None
    mask: bytes | None = None
    negative_prompt: str | None = None
    seed: int = 0
    output_format: ImageFormat = "png"

    def __post_init__(self) -> None:
        if self.operation not in EDIT_OPERATIONS:
            raise ValueError(f"an edit is one of {', '.join(EDIT_OPERATIONS)}")
        if not 0 <= self.seed <= MAX_SEED:
            raise ValueError(f"the seed is 0 to {MAX_SEED}")
        if self.negative_prompt is not None and len(self.negative_prompt) > MAX_PROMPT:
            raise ValueError(f"the negative prompt takes at most {MAX_PROMPT} characters")
        if self.operation == "remove_background":
            if self.prompt is not None or self.mask is not None or self.negative_prompt:
                raise ValueError("removing the background takes the picture alone")
            if self.output_format != "png":
                raise ValueError("a picture without its background is a PNG")
            return
        if self.prompt is None or not self.prompt.strip() or len(self.prompt) > MAX_PROMPT:
            raise ValueError(f"the prompt needs 1 to {MAX_PROMPT} characters")
        if not self.mask:
            raise ValueError("inpainting needs a mask of the part to repaint")


VIDEO_TASK_TYPE: Final = "media.video"
# What Luma Ray2 takes (AWS docs, Luma AI models, read 2026-12-18).
VIDEO_ASPECT_RATIOS: Final = ("1:1", "16:9", "9:16", "4:3", "3:4", "21:9", "9:21")
VIDEO_SECONDS: Final = (5, 9)
# A talking clip (Higgsfield Speak v2) is 5, 10 or 15 seconds long.
TALKING_SECONDS: Final = (5, 10, 15)
SPEECH_TRACK_TYPES: Final = ("audio/wav",)
MAX_SPEECH_TRACK_BYTES: Final = 20 * 1024 * 1024
VIDEO_RESOLUTIONS: Final = ("540p", "720p")
VideoResolution = Literal["540p", "720p"]
# A start frame: JPEG or PNG, 512 to 4096 pixels a side.
KEYFRAME_TYPES: Final = ("image/jpeg", "image/png")
KEYFRAME_MIN_SIDE: Final = 512
KEYFRAME_MAX_SIDE: Final = 4096


@dataclass(frozen=True)
class Keyframe:
    content: bytes
    mime: str
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.mime not in KEYFRAME_TYPES:
            raise ValueError("the start frame is a JPEG or PNG image")
        sides = (self.width, self.height)
        if min(sides) < KEYFRAME_MIN_SIDE or max(sides) > KEYFRAME_MAX_SIDE:
            raise ValueError(
                f"the start frame needs {KEYFRAME_MIN_SIDE} to {KEYFRAME_MAX_SIDE} pixels a side"
            )


@dataclass(frozen=True)
class SpeechTrack:
    """What the person in a talking clip says: a WAV voice-over."""

    content: bytes
    mime: str = "audio/wav"

    def __post_init__(self) -> None:
        if self.mime not in SPEECH_TRACK_TYPES:
            raise ValueError("a talking clip's voice is a WAV file")
        if not self.content or len(self.content) > MAX_SPEECH_TRACK_BYTES:
            raise ValueError("the voice is empty or too large")

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


@dataclass(frozen=True)
class VideoRequest:
    """A short clip to make, from a prompt and optionally a start frame. With ``speech``
    it is a talking clip: the person in the start frame says it."""

    prompt: str
    aspect_ratio: str = "16:9"
    seconds: int = 5
    resolution: VideoResolution = "720p"
    loop: bool = False
    start_frame: Keyframe | None = None
    speech: SpeechTrack | None = None

    def __post_init__(self) -> None:
        if not self.prompt.strip() or len(self.prompt) > MAX_PROMPT:
            raise ValueError(f"the prompt needs 1 to {MAX_PROMPT} characters")
        if self.aspect_ratio not in VIDEO_ASPECT_RATIOS:
            raise ValueError(f"aspect ratio is one of {', '.join(VIDEO_ASPECT_RATIOS)}")
        if self.speech is not None:
            if self.seconds not in TALKING_SECONDS:
                raise ValueError("a talking clip is 5, 10 or 15 seconds")
            if self.loop:
                raise ValueError("a talking clip does not loop")
        elif self.seconds not in VIDEO_SECONDS:
            raise ValueError("a video is 5 or 9 seconds")
        if self.resolution not in VIDEO_RESOLUTIONS:
            raise ValueError("resolution is 540p or 720p")


MAX_SPEECH_CHARACTERS: Final = 3_000
MAX_SENTENCES: Final = 60
# Polly's generative voices take a rate of 20% to 200% (prosody docs, read 2026-12-21); a
# voice-over stays near the voice's own pace.
SPEECH_RATE_RANGE: Final = (80, 125)
MAX_PAUSE_MS: Final = 2_000


@dataclass(frozen=True)
class SpeechRequest:
    """Sentences said in order in one voice, with a pause after each. ``rate_percent`` is
    the speaking rate (100 is the voice's own)."""

    sentences: tuple[str, ...]
    voice: str
    language: str
    rate_percent: int = 100
    pause_ms: int = 300
    # The provider's id of a person's own cloned voice; it is read only on own-voice routes.
    own_voice: str | None = None

    def __post_init__(self) -> None:
        if not self.sentences or len(self.sentences) > MAX_SENTENCES:
            raise ValueError(f"give 1 to {MAX_SENTENCES} sentences")
        if any(not s.strip() for s in self.sentences):
            raise ValueError("a sentence has no words")
        if self.characters > MAX_SPEECH_CHARACTERS:
            raise ValueError(f"at most {MAX_SPEECH_CHARACTERS} characters")
        low, high = SPEECH_RATE_RANGE
        if not low <= self.rate_percent <= high:
            raise ValueError(f"the rate is {low}% to {high}%")
        if not 0 <= self.pause_ms <= MAX_PAUSE_MS:
            raise ValueError(f"a pause is 0 to {MAX_PAUSE_MS} ms")
        if not self.voice or not self.language:
            raise ValueError("name the voice and the language")
        if self.own_voice is not None and not _ref_ok(self.own_voice):
            raise ValueError("not a provider voice id")

    @property
    def characters(self) -> int:
        """What is billed: the words, not the markup around them."""
        return sum(len(s) for s in self.sentences)

    @property
    def sha256(self) -> str:
        key = "\n".join(
            (self.voice, self.language, str(self.rate_percent), str(self.pause_ms),
             *((f"own:{self.own_voice}",) if self.own_voice else ()), *self.sentences)
        )  # fmt: skip
        return hashlib.sha256(key.encode()).hexdigest()


def _ref_ok(ref: str) -> bool:
    """A provider's id for a cloned voice: one short path segment."""
    return 0 < len(ref) <= 100 and all(c.isalnum() or c in "-_" for c in ref)


@dataclass(frozen=True)
class VoiceSample:
    """A recording of the person, to clone their voice from."""

    content: bytes
    mime: str
    filename: str


@dataclass(frozen=True)
class ClonedVoice:
    ref: str
    # The provider wants the person to verify the voice before it is used.
    needs_verification: bool = False


class VoiceCloner(Protocol):
    """A provider that clones a person's voice from their recordings, and deletes it."""

    name: str
    terms: str

    async def clone_voice(
        self, route: "MediaRoute", name: str, samples: list[VoiceSample]
    ) -> ClonedVoice: ...

    async def delete_voice(self, route: "MediaRoute", ref: str) -> None: ...


@dataclass(frozen=True)
class GeneratedSpeech:
    content: bytes
    mime: str
    provider_request_id: str | None = None


class SpeechProvider(Protocol):
    """A provider that reads text aloud."""

    name: str
    terms: str

    async def speak(self, route: "MediaRoute", request: SpeechRequest) -> GeneratedSpeech: ...


@dataclass(frozen=True)
class SpeechMade:
    """A voice-over as made: ``status`` is succeeded (``speech`` and ``route`` set),
    rejected, unavailable or over_budget."""

    generation_id: UUID
    speech: GeneratedSpeech | None
    route: "MediaRoute | None"
    status: str
    cost_nanos: int
    error: str | None = None


@dataclass(frozen=True)
class VideoJobState:
    """Where a provider's job is: running, succeeded, or failed with the reason."""

    state: Literal["running", "succeeded", "failed"]
    error_kind: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class GeneratedVideo:
    content: bytes
    mime: str
    provider_request_id: str | None = None


class VideoProvider(Protocol):
    """Asynchronous video: a job is started under the caller's token (the same token
    starts it once), checked until it ends, then its file is fetched and discarded at the
    provider."""

    name: str
    terms: str

    async def start_video(self, route: MediaRoute, request: VideoRequest, token: str) -> str: ...

    async def video_state(self, route: MediaRoute, job: str) -> VideoJobState: ...

    async def fetch_video(self, route: MediaRoute, job: str, max_bytes: int) -> GeneratedVideo: ...

    async def discard_video(self, route: MediaRoute, job: str) -> None: ...


class MediaProvider(Protocol):
    name: str
    # The terms its images are used under, for the asset's licence.
    terms: str

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage: ...


class EditProvider(Protocol):
    """A provider that edits pictures; the answer is an image as for a generated one."""

    name: str
    terms: str

    async def edit(self, route: MediaRoute, request: EditRequest) -> GeneratedImage: ...


class _PriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    model: str
    # An image model is priced per image; a video model per second of video at a
    # resolution; a voice per character read.
    per_image: Decimal | None = Field(default=None, ge=0)
    per_second: Decimal | None = Field(default=None, ge=0)
    per_character: Decimal | None = Field(default=None, ge=0)
    resolution: str | None = None
    source: str | None = None

    @model_validator(mode="after")
    def _one_unit(self) -> "_PriceIn":
        units = [self.per_image, self.per_second, self.per_character]
        if sum(u is not None for u in units) != 1:
            raise ValueError(
                f"{self.provider}/{self.model}: give one of per_image, per_second, per_character"
            )
        if (self.per_second is None) != (self.resolution is None):
            raise ValueError(f"{self.provider}/{self.model}: per_second needs a resolution")
        return self


class _PricesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    read_on: str
    models: list[_PriceIn]


@dataclass(frozen=True)
class MediaPrices:
    version: int
    currency: str
    per_image: dict[tuple[str, str], int]
    # (provider, model, resolution) -> nanos per second of video.
    per_second: dict[tuple[str, str, str], int] = field(default_factory=dict)
    # (provider, model) -> nanos per character read aloud.
    per_character: dict[tuple[str, str], int] = field(default_factory=dict)

    def speech_price(self, route: "MediaRoute") -> int | None:
        """Nanos per character read aloud."""
        return self.per_character.get((route.provider, route.model))

    def price(self, route: MediaRoute) -> int | None:
        """Nanos per image."""
        return self.per_image.get((route.provider, route.model))

    def video_price(self, route: MediaRoute, resolution: str) -> int | None:
        """Nanos per second of video at the resolution."""
        return self.per_second.get((route.provider, route.model, resolution))


def _nanos(m: _PriceIn, value: Decimal) -> int:
    nanos = value * NANOS_PER_MAJOR
    if nanos != nanos.to_integral_value():
        raise ValueError(f"{m.provider}/{m.model}: price is not whole nanos")
    return int(nanos)


def parse_prices(data: object) -> MediaPrices:
    table = _PricesIn.model_validate(data)
    per_image: dict[tuple[str, str], int] = {}
    per_second: dict[tuple[str, str, str], int] = {}
    per_character: dict[tuple[str, str], int] = {}
    for m in table.models:
        if m.per_image is not None:
            per_image[(m.provider, m.model)] = _nanos(m, m.per_image)
        elif m.per_second is not None and m.resolution is not None:
            per_second[(m.provider, m.model, m.resolution)] = _nanos(m, m.per_second)
        elif m.per_character is not None:
            per_character[(m.provider, m.model)] = _nanos(m, m.per_character)
    return MediaPrices(table.version, table.currency, per_image, per_second, per_character)


def standard_media_prices() -> MediaPrices:
    return parse_prices(yaml.safe_load(MEDIA_PRICES_FILE.read_text()))


@dataclass(frozen=True)
class MediaAttempt:
    route: MediaRoute
    status: str  # succeeded | failed | rejected
    usage_id: UUID
    cost_nanos: int
    error_kind: str | None = None


@dataclass(frozen=True)
class ImageGeneration:
    generation_id: UUID
    image: GeneratedImage | None
    route: MediaRoute | None
    attempts: tuple[MediaAttempt, ...] = field(default_factory=tuple)
    stopped_by_limit: bool = False

    @property
    def status(self) -> str:
        """succeeded, rejected, over_budget (the spend limit left no room for a route), or
        unavailable (every route tried was unavailable)."""
        if self.image is not None:
            return "succeeded"
        if self.attempts and self.attempts[-1].status == "rejected":
            return "rejected"
        return "over_budget" if self.stopped_by_limit else "unavailable"

    @property
    def cost_nanos(self) -> int:
        return sum(a.cost_nanos for a in self.attempts)

    @property
    def error(self) -> str | None:
        last = self.attempts[-1] if self.attempts else None
        return None if last is None else last.error_kind


@dataclass(frozen=True)
class VideoStart:
    """A video job as started: ``status`` is started (``route`` and ``job`` set),
    rejected, unavailable (no route answered) or over_budget (the request's limit is below
    the video's cost). ``attempts`` counts the ledger rows of failed starts; ``cost_nanos``
    is what the video costs once made."""

    generation_id: UUID
    route: MediaRoute | None
    job: str | None
    attempts: int
    cost_nanos: int
    status: str
    error: str | None = None


class MediaGateway:
    def __init__(
        self,
        providers: dict[str, MediaProvider],
        routes: list[MediaRoute],
        prices: MediaPrices,
        *,
        routing_version: int = 1,
        quotas: quota.QuotaDefaults | None = None,
        ledger: async_sessionmaker[AsyncSession] | None = None,
        video_routes: list[MediaRoute] | None = None,
        edit_routes: dict[EditOperation, list[MediaRoute]] | None = None,
        speech_routes: list[MediaRoute] | None = None,
        own_voice_routes: list[MediaRoute] | None = None,
        talking_routes: list[MediaRoute] | None = None,
    ) -> None:
        if not routes:
            raise ValueError("a media gateway needs at least one route")
        video_routes = video_routes or []
        edit_routes = {op: list(found) for op, found in (edit_routes or {}).items() if found}
        editing = [r for found in edit_routes.values() for r in found]
        speech_routes = speech_routes or []
        own_voice_routes = own_voice_routes or []
        talking_routes = talking_routes or []
        every = [
            *routes, *video_routes, *editing, *speech_routes, *own_voice_routes, *talking_routes
        ]  # fmt: skip
        missing = sorted({r.provider for r in every} - set(providers))
        if missing:
            raise ValueError(f"routes use unconfigured providers: {', '.join(missing)}")
        unpriced = [
            f"{r.provider}/{r.model}" for r in [*routes, *editing] if prices.price(r) is None
        ]
        unpriced += [
            f"{r.provider}/{r.model}@{res}"
            for r in [*video_routes, *talking_routes]
            for res in VIDEO_RESOLUTIONS
            if prices.video_price(r, res) is None
        ]
        unpriced += [
            f"{r.provider}/{r.model}"
            for r in [*speech_routes, *own_voice_routes]
            if prices.speech_price(r) is None
        ]
        if unpriced:
            raise ValueError(f"routes without a price: {', '.join(unpriced)}")
        self._speech_routes = speech_routes
        self._own_voice_routes = own_voice_routes
        self._talking_routes = talking_routes
        self._video_routes = video_routes
        self._edit_routes = edit_routes
        self._providers = providers
        self._routes = routes
        self._prices = prices
        self._routing_version = routing_version
        self._quotas = quotas or quota.QuotaDefaults()
        self._ledger = ledger
        if self._quotas.currency != prices.currency:
            raise ValueError("quotas and prices must use the same currency")

    @property
    def currency(self) -> str:
        return self._prices.currency

    @property
    def routes(self) -> tuple[MediaRoute, ...]:
        return tuple(self._routes)

    @property
    def price_version(self) -> int:
        return self._prices.version

    @property
    def video_routes(self) -> tuple[MediaRoute, ...]:
        return tuple(self._video_routes)

    def chosen(self, routes: list[MediaRoute], choice: MediaChoice | None) -> list[MediaRoute]:
        """The routes a choice uses, in its order; all of them without a choice."""
        if choice is None:
            return routes
        found = sorted(
            (r for r in routes if r.model in choice.models),
            key=lambda r: choice.models.index(r.model),
        )
        if not found:
            raise ChoiceUnavailableError(choice.key)
        return found

    def choices(self) -> tuple[MediaChoice, ...]:
        """The choices this gateway can make: those with at least one of its routes."""
        models = {
            "picture": {r.model for r in self._routes},
            "video": {r.model for r in self._video_routes},
        }
        return tuple(c for c in CHOICES if models[c.kind] & set(c.models))

    @property
    def speech_routes(self) -> tuple[MediaRoute, ...]:
        return tuple(self._speech_routes)

    @property
    def own_voice_routes(self) -> tuple[MediaRoute, ...]:
        """The routes that clone a person's voice and read with it (first clones)."""
        return tuple(self._own_voice_routes)

    @property
    def talking_routes(self) -> tuple[MediaRoute, ...]:
        """The routes that make a person in a picture say a voice-over."""
        return tuple(self._talking_routes)

    def speech_routes_for(self, request: SpeechRequest) -> tuple[MediaRoute, ...]:
        """An own voice is read only where it was cloned; any other voice never there."""
        return self.own_voice_routes if request.own_voice else self.speech_routes

    def video_routes_for(self, request: VideoRequest) -> tuple[MediaRoute, ...]:
        return self.talking_routes if request.speech is not None else self.video_routes

    def speech_cost(self, route: MediaRoute, characters: int) -> int:
        """Nanos for reading this many characters aloud on the route."""
        found = self._prices.speech_price(route)
        assert found is not None  # noqa: S101 (checked for every route at construction)
        return found * characters

    def edit_routes(self, operation: EditOperation) -> tuple[MediaRoute, ...]:
        """The routes that make this edit, in order; none where it is not offered."""
        return tuple(self._edit_routes.get(operation, ()))

    def video_cost(self, route: MediaRoute, request: VideoRequest) -> int:
        """Nanos the video costs once made: its seconds at the route's price."""
        found = self._prices.video_price(route, request.resolution)
        assert found is not None  # noqa: S101 (checked for every route at construction)
        return found * request.seconds

    def _video(self, route: MediaRoute) -> "VideoProvider":
        provider = self._providers[route.provider]
        if not hasattr(provider, "start_video"):
            raise ValueError(f"{route.provider} makes no video")
        return provider  # type: ignore[return-value]

    def terms(self, route: MediaRoute) -> str:
        return self._providers[route.provider].terms

    def price(self, route: MediaRoute) -> int:
        found = self._prices.price(route)
        assert found is not None  # noqa: S101 (checked for every route at construction)
        return found

    @staticmethod
    def _credit_key(generation_id: UUID) -> str:
        return f"media:{generation_id}"

    @staticmethod
    def video_credits(
        request: VideoRequest, choice: MediaChoice | None = None
    ) -> tuple[Action, int]:
        """The price list's action for a video and how many of it: a started 5 seconds each.
        A chosen model costs its own action; without a choice, the resolution's."""
        units = -(-request.seconds // 5)
        if request.speech is not None:
            # A talking clip (Speak v2, $0.138 a second) costs what 5 seconds of Kling cost
            # until the price list has its own action (an owner decision).
            return "video_5s_kling", units
        action: Action = "video_5s_720p" if request.resolution == "720p" else "video_5s_540p"
        return (choice.action if choice else action), units

    async def image(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: ImageRequest,
        *,
        brand_id: UUID | None = None,
        max_cost_nanos: int | None = None,
        attribution: Attribution = NO_ATTRIBUTION,
        choice: MediaChoice | None = None,
    ) -> ImageGeneration:
        """``choice``: the model a person picked (only its routes are tried, and it costs its
        own credits); ``ChoiceUnavailableError`` when none of its models is set up here."""
        routes = self.chosen(self._routes, choice)

        async def call(route: MediaRoute) -> GeneratedImage:
            return await self._providers[route.provider].image(route, request)

        return await self._make(
            session, ctx, routes, call, TASK_TYPE, brand_id, max_cost_nanos, attribution,
            action=choice.action if choice else "image",
        )  # fmt: skip

    async def edit(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: EditRequest,
        *,
        brand_id: UUID | None = None,
        max_cost_nanos: int | None = None,
        attribution: Attribution = NO_ATTRIBUTION,
    ) -> ImageGeneration:
        """Edits the picture on the first route for the operation that answers, as
        ``image`` does: quotas first, the spend limit per route, every attempt in the
        ledger (task type ``media.image_edit``), and only a made picture billed."""
        routes = self._edit_routes.get(request.operation)
        if not routes:
            raise ValueError(f"this media gateway does not {request.operation}")

        async def call(route: MediaRoute) -> GeneratedImage:
            provider = self._providers[route.provider]
            if not hasattr(provider, "edit"):
                raise ValueError(f"{route.provider} edits no pictures")
            editor: EditProvider = provider  # type: ignore[assignment]
            return await editor.edit(route, request)

        return await self._make(
            session, ctx, routes, call, EDIT_TASK_TYPE, brand_id, max_cost_nanos, attribution,
            operation=request.operation,
        )  # fmt: skip

    async def speak(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: SpeechRequest,
        *,
        brand_id: UUID | None = None,
        max_cost_nanos: int | None = None,
        attribution: Attribution = NO_ATTRIBUTION,
    ) -> SpeechMade:
        """Reads the sentences aloud on the first speech route that answers: quotas first,
        the spend limit per route, every attempt in the ledger (``media.speech``), only
        made speech billed. A refused text ends the call. No credits are spent: the
        voice-over is part of the video it is made for."""
        routes = self.speech_routes_for(request)
        if not routes:
            raise ValueError("this media gateway reads nothing aloud in that voice")
        if max_cost_nanos is not None and max_cost_nanos <= 0:
            raise ValueError("max_cost_nanos must be positive")
        await quota.check(session, ctx, self._quotas)
        generation_id = uuid7()
        attempts: list[MediaAttempt] = []
        made: GeneratedSpeech | None = None
        served: MediaRoute | None = None
        status = "unavailable"
        for route in routes:
            cost = self.speech_cost(route, request.characters)
            if max_cost_nanos is not None and cost > max_cost_nanos:
                status = "over_budget"
                break
            provider = self._providers[route.provider]
            if not hasattr(provider, "speak"):
                raise ValueError(f"{route.provider} reads nothing aloud")
            speaker: SpeechProvider = provider  # type: ignore[assignment]
            started = time.monotonic()
            try:
                made = await speaker.speak(route, request)
            except ProviderUnavailableError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "failed", attribution, error=(exc.kind, exc.detail),
                        task_type=SPEECH_TASK_TYPE, cost=0,
                    )
                )  # fmt: skip
                continue
            except ProviderRejectedError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "rejected", attribution, error=(exc.kind, exc.detail),
                        task_type=SPEECH_TASK_TYPE, cost=0,
                    )
                )  # fmt: skip
                status = "rejected"
                break
            attempts.append(
                await self._record(
                    session, ctx, brand_id, generation_id, attempts, route, started,
                    "succeeded", attribution, provider_request_id=made.provider_request_id,
                    task_type=SPEECH_TASK_TYPE, cost=cost,
                )
            )  # fmt: skip
            served, status = route, "succeeded"
            break
        spent = sum(a.cost_nanos for a in attempts)
        error = attempts[-1].error_kind if attempts and status != "succeeded" else None
        await audit.record(
            session,
            ctx,
            "media.generation",
            "model_generation",
            generation_id,
            {
                "task_type": SPEECH_TASK_TYPE,
                "status": status,
                "provider": served.provider if served else None,
                "model": served.model if served else None,
                "voice": "own" if request.own_voice else request.voice,
                "language": request.language,
                "characters": request.characters,
                "attempts": len(attempts),
                "cost_nanos": spent,
                "max_cost_nanos": max_cost_nanos,
                "currency": self._prices.currency,
            },
        )
        return SpeechMade(generation_id, made if served else None, served, status, spent, error)

    def _cloner(self, route: MediaRoute) -> VoiceCloner:
        provider = self._providers[route.provider]
        if not hasattr(provider, "clone_voice"):
            raise ValueError(f"{route.provider} clones no voice")
        return provider  # type: ignore[return-value]

    async def clone_voice(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        name: str,
        samples: list[VoiceSample],
        *,
        brand_id: UUID | None = None,
    ) -> tuple[MediaRoute, ClonedVoice]:
        """Clones a person's voice on the first own-voice route (the one that reads it
        later). Cloning itself is not billed per use (it comes with the provider's plan);
        the attempt is in the ledger at no cost. ``ProviderUnavailableError`` and
        ``ProviderRejectedError`` reach the caller."""
        if not self._own_voice_routes:
            raise ValueError("this media gateway clones no voice")
        if not samples:
            raise ValueError("give at least one recording")
        route = self._own_voice_routes[0]
        generation_id = uuid7()
        started = time.monotonic()
        try:
            cloned = await self._cloner(route).clone_voice(route, name, samples)
        except (ProviderUnavailableError, ProviderRejectedError) as exc:
            kind = "rejected" if isinstance(exc, ProviderRejectedError) else "failed"
            await self._record(
                session, ctx, brand_id, generation_id, [], route, started, kind,
                NO_ATTRIBUTION, error=(exc.kind, exc.detail), task_type=VOICE_CLONE_TASK_TYPE,
                cost=0,
            )  # fmt: skip
            raise
        await self._record(
            session, ctx, brand_id, generation_id, [], route, started, "succeeded",
            NO_ATTRIBUTION, provider_request_id=cloned.ref, task_type=VOICE_CLONE_TASK_TYPE,
            cost=0,
        )  # fmt: skip
        await audit.record(
            session,
            ctx,
            "media.voice_cloned",
            "model_generation",
            generation_id,
            {
                "task_type": VOICE_CLONE_TASK_TYPE,
                "provider": route.provider,
                "model": route.model,
                "recordings": len(samples),
                "needs_verification": cloned.needs_verification,
            },
        )
        return route, cloned

    async def delete_voice(self, provider: str, ref: str) -> None:
        """Deletes a cloned voice at the provider that holds it. A voice the provider no
        longer has counts as deleted; ``ProviderUnavailableError`` when it cannot say."""
        if not _ref_ok(ref):
            raise ValueError("not a provider voice id")
        route = next((r for r in self._own_voice_routes if r.provider == provider), None)
        if route is None:
            raise ProviderUnavailableError("not_configured", f"{provider} is not turned on")
        await self._cloner(route).delete_voice(route, ref)

    async def _make(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        routes: list[MediaRoute],
        call: Callable[[MediaRoute], Awaitable[GeneratedImage]],
        task_type: str,
        brand_id: UUID | None,
        max_cost_nanos: int | None,
        attribution: Attribution,
        *,
        operation: str | None = None,
        action: Action = "image",
    ) -> ImageGeneration:
        if max_cost_nanos is not None and max_cost_nanos <= 0:
            raise ValueError("max_cost_nanos must be positive")
        # Raises QuotaExceededError before anything is called or written.
        await quota.check(session, ctx, self._quotas)
        generation_id = uuid7()
        # An organization on a priced plan needs the credits for a picture before any
        # provider is called (409 credits_exhausted), and pays once the picture is made.
        metered = await credits.require(session, ctx, action)
        attempts: list[MediaAttempt] = []
        image: GeneratedImage | None = None
        served: MediaRoute | None = None
        stopped = False
        for route in routes:
            spent = sum(a.cost_nanos for a in attempts)
            if max_cost_nanos is not None and self.price(route) > max_cost_nanos - spent:
                stopped = True
                break
            started = time.monotonic()
            try:
                made = await call(route)
            except ProviderUnavailableError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "failed", attribution, error=(exc.kind, exc.detail), task_type=task_type,
                    )
                )  # fmt: skip
                continue
            except ProviderRejectedError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "rejected", attribution, error=(exc.kind, exc.detail),
                        task_type=task_type,
                    )
                )  # fmt: skip
                break
            attempts.append(
                await self._record(
                    session, ctx, brand_id, generation_id, attempts, route, started,
                    "succeeded", attribution, provider_request_id=made.provider_request_id,
                    task_type=task_type,
                )
            )  # fmt: skip
            image, served = made, route
            break
        result = ImageGeneration(generation_id, image, served, tuple(attempts), stopped)
        if metered and image is not None:
            await credits.spend(
                session, ctx, action, key=self._credit_key(generation_id), by="media gateway"
            )
        data: dict[str, object] = {
            "task_type": task_type,
            "status": result.status,
            "provider": served.provider if served else None,
            "model": served.model if served else None,
            "attempts": len(attempts),
            "cost_nanos": result.cost_nanos,
            "max_cost_nanos": max_cost_nanos,
            "currency": self._prices.currency,
            "credits_action": action,
        }
        if operation is not None:
            data["operation"] = operation
        await audit.record(
            session, ctx, "media.generation", "model_generation", generation_id, data
        )
        return result

    async def start_video(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: VideoRequest,
        *,
        token: str,
        brand_id: UUID | None = None,
        max_cost_nanos: int | None = None,
        pending_nanos: int = 0,
        attribution: Attribution = NO_ATTRIBUTION,
        choice: MediaChoice | None = None,
    ) -> "VideoStart":
        """Starts the video on the first video route that answers, under ``token`` (a
        retry with the same token starts nothing new). A video costs much more than an
        image, so it starts only when it fits in what is left of every quota after what
        is spent and what videos still being made (``pending_nanos``) will cost
        (``QuotaExceededError`` otherwise). Starts that fail are in the ledger; the video
        itself is billed by ``finish_video`` once it is made."""
        if not self.video_routes_for(request):
            raise ValueError("this media gateway makes no such video")
        if max_cost_nanos is not None and max_cost_nanos <= 0:
            raise ValueError("max_cost_nanos must be positive")
        # A talking clip has its own routes; a model choice picks among ordinary clips.
        routes = (
            list(self._talking_routes)
            if request.speech is not None
            else self.chosen(self._video_routes, choice)
        )
        generation_id = uuid7()
        attempts: list[MediaAttempt] = []
        cheapest = min(self.video_cost(r, request) for r in routes)
        for status in await quota.statuses(session, ctx, self._quotas):
            if status.used_nanos + pending_nanos + cheapest > status.limit_nanos:
                raise quota.QuotaExceededError(status)
        action, units = self.video_credits(request, choice)
        # A priced plan pays for the video before the provider is asked (starting is quick,
        # and a started job cannot be left unpaid); it is given back if no video comes of it.
        paid = await credits.spend(
            session, ctx, action, key=self._credit_key(generation_id), by="media gateway",
            units=units,
        )  # fmt: skip
        outcome: VideoStart | None = None
        for route in routes:
            cost = self.video_cost(route, request)
            if max_cost_nanos is not None and cost > max_cost_nanos:
                outcome = VideoStart(generation_id, None, None, len(attempts), 0, "over_budget")
                break
            started = time.monotonic()
            try:
                job = await self._video(route).start_video(route, request, token)
            except ProviderUnavailableError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "failed", attribution, error=(exc.kind, exc.detail),
                        task_type=VIDEO_TASK_TYPE,
                    )
                )  # fmt: skip
                continue
            except ProviderRejectedError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "rejected", attribution, error=(exc.kind, exc.detail),
                        task_type=VIDEO_TASK_TYPE,
                    )
                )  # fmt: skip
                outcome = VideoStart(
                    generation_id, route, None, len(attempts), 0, "rejected", exc.kind
                )
                break
            outcome = VideoStart(generation_id, route, job, len(attempts), cost, "started")
            break
        if outcome is None:
            last = attempts[-1].error_kind if attempts else None
            outcome = VideoStart(generation_id, None, None, len(attempts), 0, "unavailable", last)
        if paid and outcome.status != "started":
            await credits.refund(
                session, ctx, key=self._credit_key(generation_id), by="media gateway",
                reason=f"the video did not start ({outcome.status})",
            )  # fmt: skip
        await audit.record(
            session,
            ctx,
            "media.video_started" if outcome.status == "started" else "media.generation",
            "model_generation",
            generation_id,
            {
                "task_type": VIDEO_TASK_TYPE,
                "status": outcome.status,
                "provider": outcome.route.provider if outcome.route else None,
                "model": outcome.route.model if outcome.route else None,
                "attempts": len(attempts),
                "seconds": request.seconds,
                "resolution": request.resolution,
                "talking": request.speech is not None,
                "cost_nanos": outcome.cost_nanos,
                "max_cost_nanos": max_cost_nanos,
                "currency": self._prices.currency,
            },
        )
        return outcome

    async def video_state(self, route: MediaRoute, job: str) -> VideoJobState:
        """Where the job is. ``ProviderUnavailableError`` while the provider cannot say."""
        return await self._video(route).video_state(route, job)

    async def fetch_video(self, route: MediaRoute, job: str, max_bytes: int) -> GeneratedVideo:
        return await self._video(route).fetch_video(route, job, max_bytes)

    async def discard_video(self, route: MediaRoute, job: str) -> None:
        await self._video(route).discard_video(route, job)

    async def finish_video(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        started: "VideoStart",
        request: VideoRequest,
        *,
        succeeded: bool,
        brand_id: UUID | None = None,
        error: tuple[str, str] | None = None,
        provider_request_id: str | None = None,
        attribution: Attribution = NO_ATTRIBUTION,
    ) -> MediaAttempt:
        """The ledger row of a started video: billed at its seconds when it was made,
        nothing when the provider failed it."""
        if started.route is None:
            raise ValueError("the video never started")
        before = [MediaAttempt(started.route, "failed", uuid7(), 0)] * started.attempts
        row = await self._record(
            session, ctx, brand_id, started.generation_id, before, started.route,
            time.monotonic(), "succeeded" if succeeded else "failed", attribution,
            error=None if succeeded else (error or ("video_failed", "")),
            provider_request_id=provider_request_id, task_type=VIDEO_TASK_TYPE,
            cost=self.video_cost(started.route, request) if succeeded else 0,
        )  # fmt: skip
        if not succeeded:
            await credits.refund(
                session, ctx, key=self._credit_key(started.generation_id), by="media gateway",
                reason="the video was not made",
            )  # fmt: skip
        await audit.record(
            session,
            ctx,
            "media.generation",
            "model_generation",
            started.generation_id,
            {
                "task_type": VIDEO_TASK_TYPE,
                "status": "succeeded" if succeeded else "failed",
                "provider": started.route.provider,
                "model": started.route.model,
                "attempts": started.attempts + 1,
                "cost_nanos": row.cost_nanos,
                "currency": self._prices.currency,
            },
        )
        return row

    async def _record(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        brand_id: UUID | None,
        generation_id: UUID,
        before: list[MediaAttempt],
        route: MediaRoute,
        started: float,
        status: str,
        attribution: Attribution,
        *,
        error: tuple[str, str] | None = None,
        provider_request_id: str | None = None,
        task_type: str = TASK_TYPE,
        cost: int | None = None,
    ) -> MediaAttempt:
        # Only a made image (or video) is billed.
        if cost is None:
            cost = self.price(route) if status == "succeeded" else 0
        row = ModelUsage(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            generation_id=generation_id,
            attempt=len(before) + 1,
            task_type=task_type,
            provider=route.provider,
            model=route.model,
            effort="none",
            routing_version=self._routing_version,
            status=status,
            error_kind=error[0][:40] if error else None,
            error_detail=(error[1][:300] or None) if error else None,
            stop_reason=None,
            refusal_category=None,
            cost_nanos=cost,
            currency=self._prices.currency,
            price_version=self._prices.version,
            provider_request_id=provider_request_id,
            latency_ms=int((time.monotonic() - started) * 1000),
            requested_by_type=ctx.actor_type if ctx.actor_type in ("user", "agent") else "system",
            requested_by_ref=str(ctx.actor_id) if ctx.actor_id else None,
            department=attribution.department,
            agent_ref=attribution.agent_ref,
            task_id=attribution.task_id,
            workflow_instance_id=attribution.workflow_instance_id,
            workflow_key=attribution.workflow_key,
        )
        if self._ledger is not None:
            async with tenant_session(ctx, self._ledger) as own:
                own.add(row)
        else:
            session.add(row)
            await session.flush()
        return MediaAttempt(route, status, row.id, cost, error[0] if error else None)


def build_media_gateway(
    settings: Settings, ledger: async_sessionmaker[AsyncSession] | None = None
) -> MediaGateway | None:
    """The media gateway for this process, or None when no provider is set. Bedrock
    (OD-16) routes Stable Diffusion 3.5 Large first and Stable Image Core when it is
    unavailable, with Google's Nano Banana Pro and Nano Banana 2 in front of both when a
    Gemini API key is set, Kling 3.0 through Higgsfield in front of Luma Ray2 when a
    Higgsfield key is set, Luma Ray2 video when a video output location is set, and Stability AI
    Image Services for edits. The fake provider is for local and CI only."""
    live = settings.environment in {"staging", "production"}
    chosen = settings.media_provider or ("none" if live else "fake")
    if chosen == "none":
        return None
    quotas = quota.QuotaDefaults(
        settings.model_daily_quota_minor, settings.model_monthly_quota_minor
    )
    if chosen == "bedrock":
        import boto3
        from botocore.config import Config

        from mos.model_gateway.providers import bedrock_media

        client = boto3.client(
            "bedrock-runtime",
            region_name=settings.media_bedrock_region,
            config=Config(
                read_timeout=settings.model_timeout_seconds,
                retries={"max_attempts": settings.model_max_retries + 1, "mode": "standard"},
            ),
        )
        video = settings.media_video_output_uri
        s3 = (
            boto3.client("s3", region_name=settings.media_bedrock_region)
            if video is not None
            else None
        )
        provider = bedrock_media.BedrockMediaProvider(client, s3=s3, video_output_uri=video)
        providers: dict[str, MediaProvider] = {"bedrock": provider}
        edit_routes: dict[EditOperation, list[MediaRoute]] = {
            op: [MediaRoute("bedrock", m)] for op, m in bedrock_media.EDIT_MODELS.items()
        }
        image_routes = [MediaRoute("bedrock", m) for m in bedrock_media.IMAGE_MODELS]
        if settings.media_gemini_api_key is not None:
            from mos.model_gateway.providers import gemini_media

            providers["gemini"] = gemini_media.GeminiMediaProvider(
                settings.media_gemini_api_key.get_secret_value()
            )
            image_routes = [
                *(MediaRoute("gemini", m) for m in gemini_media.IMAGE_MODELS),
                *image_routes,
            ]
            edit_routes["inpaint"] = [
                MediaRoute("gemini", gemini_media.EDIT_MODELS["inpaint"]),
                *edit_routes["inpaint"],
            ]
        video_routes = (
            [MediaRoute("bedrock", m) for m in bedrock_media.VIDEO_MODELS] if video else []
        )
        talking_routes: list[MediaRoute] = []
        if settings.media_higgsfield_api_key is not None:
            from mos.model_gateway.providers import higgsfield_media

            providers["higgsfield"] = higgsfield_media.HiggsfieldMediaProvider(
                settings.media_higgsfield_api_key.get_secret_value()
            )
            video_routes = [
                *(MediaRoute("higgsfield", m) for m in higgsfield_media.VIDEO_MODELS),
                *video_routes,
            ]
            talking_routes = [MediaRoute("higgsfield", m) for m in higgsfield_media.TALKING_MODELS]
        speech_routes: list[MediaRoute] = []
        if settings.media_speech_region is not None:
            from mos.model_gateway.providers import polly_speech

            polly = boto3.client(
                "polly",
                region_name=settings.media_speech_region,
                config=Config(
                    read_timeout=settings.model_timeout_seconds,
                    retries={"max_attempts": settings.model_max_retries + 1, "mode": "standard"},
                ),
            )
            # The providers map holds every kind of provider; Polly only reads aloud.
            providers["polly"] = polly_speech.PollySpeechProvider(polly)  # type: ignore[assignment]
            speech_routes = [MediaRoute("polly", m) for m in polly_speech.SPEECH_MODELS]
        own_voice_routes: list[MediaRoute] = []
        if settings.media_elevenlabs_api_key is not None:
            from mos.model_gateway.providers import elevenlabs_voice

            providers["elevenlabs"] = elevenlabs_voice.ElevenLabsVoiceProvider(  # type: ignore[assignment]
                settings.media_elevenlabs_api_key.get_secret_value()
            )
            own_voice_routes = [MediaRoute("elevenlabs", m) for m in elevenlabs_voice.MODELS]
        return MediaGateway(
            providers,
            image_routes,
            standard_media_prices(),
            quotas=quotas,
            ledger=ledger,
            video_routes=video_routes,
            edit_routes=edit_routes,
            speech_routes=speech_routes,
            own_voice_routes=own_voice_routes,
            talking_routes=talking_routes,
        )
    if live:
        raise ValueError("the fake media provider is for local and CI only")
    from mos.model_gateway.providers.fake_media import FakeMediaProvider

    return MediaGateway(
        {"fake": FakeMediaProvider(settings.media_fake_samples)},
        [MediaRoute("fake", "fake-image-1")],
        standard_media_prices(),
        quotas=quotas,
        ledger=ledger,
        video_routes=[MediaRoute("fake", "fake-video-1")],
        speech_routes=[MediaRoute("fake", "fake-voice-1")],
        own_voice_routes=[MediaRoute("fake", "fake-own-voice-1")],
        talking_routes=[MediaRoute("fake", "fake-talk-1")],
        edit_routes={
            "remove_background": [MediaRoute("fake", "fake-cutout-1")],
            "inpaint": [MediaRoute("fake", "fake-inpaint-1")],
        },
    )
