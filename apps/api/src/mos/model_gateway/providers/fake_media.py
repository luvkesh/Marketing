"""A deterministic image provider for local development and CI. Refused in staging and
production (see ``build_media_gateway``). The same request always gives the same bytes: a
pattern of blocks whose colours and places come from a digest of the model, the prompts
and the seed, at the size the common image models give for the aspect ratio. A prompt that
contains ``[unavailable]`` or ``[rejected]`` makes it fail that way, for tests. Edits of a
picture (``edit``) are as deterministic."""

import base64
import hashlib
import io
import json
import random
import re
import struct
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from mos.model_gateway.media import (
    ClonedVoice,
    EditRequest,
    GeneratedImage,
    GeneratedSpeech,
    GeneratedVideo,
    ImageRequest,
    MediaRoute,
    SpeechRequest,
    VideoJobState,
    VideoRequest,
    VoiceSample,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

# Width and height per aspect ratio, about one megapixel.
SIZES = {
    "1:1": (1024, 1024),
    "4:5": (896, 1120),
    "5:4": (1120, 896),
    "2:3": (832, 1248),
    "3:2": (1248, 832),
    "9:16": (768, 1344),
    "16:9": (1344, 768),
    "21:9": (1536, 640),
    "9:21": (640, 1536),
}
BLOCKS = 24


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def sample_for(folder: str | None, prompt: str) -> Path | None:
    """The sample picture whose file name (as a slug) appears in the prompt's slug; the
    longest name wins. Only the explainer-video recorder sets a folder."""
    if not folder or not Path(folder).is_dir():
        return None
    said = f"-{slug(prompt)}-"
    found = [
        p
        for p in Path(folder).iterdir()
        if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} and f"-{slug(p.stem)}-" in said
    ]
    return max(found, key=lambda p: len(p.stem), default=None)


def _fit(path: Path, width: int, height: int) -> Image.Image:
    """The sample cropped to the middle and scaled to the size asked for."""
    with Image.open(path) as source:
        picture = source.convert("RGB")
    scale = max(width / picture.width, height / picture.height)
    picture = picture.resize((round(picture.width * scale), round(picture.height * scale)))
    left, top = (picture.width - width) // 2, (picture.height - height) // 2
    return picture.crop((left, top, left + width, top + height))


class FakeMediaProvider:
    name = "fake"
    terms = "Practice file made on a test setup; not for posting."

    def __init__(self, samples: str | None = None) -> None:
        self.samples = samples

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        if "[unavailable]" in request.prompt:
            raise ProviderUnavailableError("overloaded", "the fake provider is busy")
        if "[rejected]" in request.prompt:
            raise ProviderRejectedError("content_filtered", "the fake provider refused it")
        sample = sample_for(self.samples, request.prompt)
        if sample is not None:
            width, height = SIZES[request.aspect_ratio]
            out = io.BytesIO()
            jpeg = request.output_format == "jpeg"
            _fit(sample, width, height).save(out, "JPEG" if jpeg else "PNG", quality=90)
            tag = hashlib.sha256(f"{sample.name}\n{request.seed}".encode()).hexdigest()
            mime = "image/jpeg" if jpeg else "image/png"
            return GeneratedImage(out.getvalue(), mime, width, height, f"fake-{tag[:12]}")
        key = "\n".join(
            (route.model, request.prompt, request.negative_prompt or "", str(request.seed),
             *(f"{r.role}:{r.sha256}" for r in request.references))
        )  # fmt: skip
        digest = hashlib.sha256(key.encode()).digest()
        rng = random.Random(digest)  # noqa: S311 (a picture, not a secret)
        width, height = SIZES[request.aspect_ratio]
        picture = Image.new("RGB", (width, height), tuple(digest[:3]))
        draw = ImageDraw.Draw(picture)
        for _ in range(BLOCKS):
            x, y = rng.randrange(width), rng.randrange(height)
            w, h = rng.randrange(width // 8, width // 2), rng.randrange(height // 8, height // 2)
            colour = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
            draw.rectangle((x, y, min(width - 1, x + w), min(height - 1, y + h)), fill=colour)
        out = io.BytesIO()
        if request.output_format == "jpeg":
            picture.save(out, "JPEG", quality=90)
            mime = "image/jpeg"
        else:
            picture.save(out, "PNG", optimize=False)
            mime = "image/png"
        return GeneratedImage(out.getvalue(), mime, width, height, f"fake-{digest.hex()[:12]}")

    async def edit(self, route: MediaRoute, request: EditRequest) -> GeneratedImage:
        return edit(route, request)

    # Speech: a tone as long as the words would take to say, as WAV. ``[unavailable]`` or
    # ``[rejected]`` in a sentence fails the call that way.
    async def speak(self, route: MediaRoute, request: SpeechRequest) -> GeneratedSpeech:
        text = " ".join(request.sentences)
        if "[unavailable]" in text:
            raise ProviderUnavailableError("overloaded", "the fake voice is busy")
        if "[rejected]" in text:
            raise ProviderRejectedError("invalid_request", "the fake voice refused it")
        return GeneratedSpeech(speech_wav(request), "audio/wav", f"fake-{request.sha256[:12]}")

    # Own voices: the clone's id is a digest of the recordings. A name with ``[rejected]``
    # or ``[unavailable]`` fails the clone that way.
    async def clone_voice(
        self, route: MediaRoute, name: str, samples: list[VoiceSample]
    ) -> ClonedVoice:
        if "[unavailable]" in name:
            raise ProviderUnavailableError("overloaded", "the fake voice lab is busy")
        if "[rejected]" in name:
            raise ProviderRejectedError("invalid_request", "the fake voice lab refused it")
        digest = hashlib.sha256(b"".join(s.content for s in samples)).hexdigest()
        return ClonedVoice(f"fakevoice{digest[:20]}")

    async def delete_voice(self, route: MediaRoute, ref: str) -> None:
        return None

    # Video: each job ends at its first check. A prompt with ``[unavailable]`` or
    # ``[rejected]`` fails the start that way; ``[fails]`` makes the job fail.
    async def start_video(self, route: MediaRoute, request: VideoRequest, token: str) -> str:
        if (route.model == "fake-talk-1") != (request.speech is not None):
            raise ProviderRejectedError("unsupported_model", "talking clips go to fake-talk-1")
        if "[unavailable]" in request.prompt:
            raise ProviderUnavailableError("overloaded", "the fake provider is busy")
        if "[rejected]" in request.prompt:
            raise ProviderRejectedError("content_filtered", "the fake provider refused it")
        return _job(route, request, token)

    async def video_state(self, route: MediaRoute, job: str) -> VideoJobState:
        if _facts(job)["f"]:
            return VideoJobState("failed", "video_failed", "the fake video failed")
        return VideoJobState("succeeded")

    async def fetch_video(self, route: MediaRoute, job: str, max_bytes: int) -> GeneratedVideo:
        f = _facts(job)
        width, height = VIDEO_SIZES[(f["a"], "720p")]
        if f["r"] == "540p":
            width, height = width * 3 // 4, height * 3 // 4
        key = "\n".join((f["m"], f["p"], str(f["s"]), str(f["l"])))
        content = tiny_mp4(width, height, int(f["s"]), key.encode())
        return GeneratedVideo(
            content, "video/mp4", f"fake-{hashlib.sha256(key.encode()).hexdigest()[:12]}"
        )

    async def discard_video(self, route: MediaRoute, job: str) -> None:
        return None


# --- video -------------------------------------------------------------------------------

VIDEO_SIZES = {
    ("1:1", "720p"): (720, 720),
    ("16:9", "720p"): (1280, 720),
    ("9:16", "720p"): (720, 1280),
    ("4:3", "720p"): (960, 720),
    ("3:4", "720p"): (720, 960),
    ("21:9", "720p"): (1680, 720),
    ("9:21", "720p"): (720, 1680),
}


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def tiny_mp4(width: int, height: int, seconds: int, seed: bytes = b"") -> bytes:
    """An MP4 with the boxes that say its size and length (ftyp, moov with mvhd and one
    video track's tkhd and hdlr) and a free box carrying ``seed``; no frames. Enough for
    the asset checks, not for playing."""
    timescale = 1000
    mvhd = _box(
        b"mvhd",
        b"\x00\x00\x00\x00" + struct.pack(">IIII", 0, 0, timescale, seconds * timescale)
        + b"\x00" * 80,
    )  # fmt: skip
    tkhd = _box(
        b"tkhd",
        b"\x00\x00\x00\x07" + struct.pack(">IIIII", 0, 0, 1, 0, seconds * timescale)
        + b"\x00" * 52 + struct.pack(">II", width << 16, height << 16),
    )  # fmt: skip
    hdlr = _box(b"hdlr", b"\x00" * 8 + b"vide" + b"\x00" * 12 + b"fake\x00")
    trak = _box(b"trak", tkhd + _box(b"mdia", hdlr))
    ftyp = _box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2mp41")
    return ftyp + _box(b"moov", mvhd + trak) + _box(b"free", hashlib.sha256(seed).digest())


def _job(route: MediaRoute, request: VideoRequest, token: str) -> str:
    """The fake keeps no state (the API and the workers are separate processes): its job
    id carries what the video needs. The prompt goes in as a digest so the id stays short
    (a real provider's job id is short too), with ``[fails]`` kept as a flag."""
    facts = {
        "t": token,
        "m": route.model,
        "p": hashlib.sha256(request.prompt.encode()).hexdigest()[:16],
        "f": "[fails]" in request.prompt,
        "a": request.aspect_ratio,
        "s": request.seconds,
        "r": request.resolution,
        "l": request.loop,
    }
    return "fake-video-" + base64.urlsafe_b64encode(json.dumps(facts).encode()).decode()


def _facts(job: str) -> dict[str, Any]:
    facts: dict[str, Any] = json.loads(base64.urlsafe_b64decode(job.removeprefix("fake-video-")))
    return facts


# --- edits ---------------------------------------------------------------------------------


def edit(route: MediaRoute, request: EditRequest) -> GeneratedImage:
    """``remove_background`` keeps an ellipse in the middle of the picture and makes the
    rest transparent; ``inpaint`` paints blocks, from a digest of the request, where the
    mask is white and keeps the picture elsewhere."""
    prompt = request.prompt or ""
    if "[unavailable]" in prompt:
        raise ProviderUnavailableError("overloaded", "the fake provider is busy")
    if "[rejected]" in prompt:
        raise ProviderRejectedError("content_filtered", "the fake provider refused it")
    try:
        with Image.open(io.BytesIO(request.image.content)) as opened:
            picture = opened.convert("RGBA")
    except Exception:
        raise ProviderRejectedError("invalid_request", "the picture could not be read") from None
    width, height = picture.size
    digest = hashlib.sha256(
        b"\n".join(
            (
                route.model.encode(),
                request.operation.encode(),
                hashlib.sha256(request.image.content).digest(),
                hashlib.sha256(request.mask or b"").digest(),
                prompt.encode(),
                (request.negative_prompt or "").encode(),
                str(request.seed).encode(),
            )
        )
    ).digest()
    if request.operation == "remove_background":
        keep = Image.new("L", (width, height), 0)
        ImageDraw.Draw(keep).ellipse(
            (width // 5, height // 5, width - width // 5, height - height // 5), fill=255
        )
        picture.putalpha(keep)
        made = picture
    else:
        try:
            with Image.open(io.BytesIO(request.mask or b"")) as opened:
                mask = opened.convert("L")
        except Exception:
            raise ProviderRejectedError("invalid_request", "the mask could not be read") from None
        if mask.size != (width, height):
            raise ProviderRejectedError("invalid_request", "the mask is not the picture's size")
        rng = random.Random(digest)  # noqa: S311 (a picture, not a secret)
        painted = Image.new("RGBA", (width, height), (*digest[:3], 255))
        draw = ImageDraw.Draw(painted)
        for _ in range(BLOCKS):
            x, y = rng.randrange(width), rng.randrange(height)
            w, h = rng.randrange(width // 8, width // 2), rng.randrange(height // 8, height // 2)
            colour = (rng.randrange(256), rng.randrange(256), rng.randrange(256), 255)
            draw.rectangle((x, y, min(width - 1, x + w), min(height - 1, y + h)), fill=colour)
        made = Image.composite(painted, picture, mask)
    out = io.BytesIO()
    if request.output_format == "jpeg":
        made.convert("RGB").save(out, "JPEG", quality=90)
        mime = "image/jpeg"
    else:
        made.save(out, "PNG", optimize=False)
        mime = "image/png"
    return GeneratedImage(out.getvalue(), mime, width, height, f"fake-{digest.hex()[:12]}")


# --- speech ------------------------------------------------------------------------------

SPEECH_RATE = 24_000
WORDS_PER_SECOND = 2.7


def speech_wav(request: SpeechRequest) -> bytes:
    """A 16-bit mono WAV: one short tone per word at the request's rate, a pitch from its
    digest, silence for the pauses. Deterministic."""
    import wave

    import numpy as np

    pitch = 140 + int(request.sha256[:4], 16) % 120
    word = 1 / (WORDS_PER_SECOND * request.rate_percent / 100)
    pieces: list[Any] = []
    for i, sentence in enumerate(request.sentences):
        for _ in sentence.split():
            t = np.arange(int(SPEECH_RATE * word)) / SPEECH_RATE
            fade = np.minimum(1, np.minimum(t, t[-1] - t) * 40)
            pieces.append(0.3 * np.sin(2 * np.pi * pitch * t) * fade)
        if i < len(request.sentences) - 1:
            pieces.append(np.zeros(int(SPEECH_RATE * request.pause_ms / 1000)))
    samples = (np.concatenate(pieces) * 32767).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SPEECH_RATE)
        w.writeframes(samples.tobytes())
    return out.getvalue()
