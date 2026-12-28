"""Cuts a planned video to one size (backlog 4.2.7): the made clips, trimmed to their shots,
filled to the frame, with the words of each shot placed inside the size's safe area, each
shot's voice-over from its start, and the music under it, lowered while a voice speaks.

The same clips make every size: 9:16 for Shorts and Reels, 4:5 and 1:1 for feed posts.
Clips are made tall (``video_plan.MASTER_ASPECT``) with their subject in the middle, so a
shorter size takes the middle of the frame; the words are laid out again for each size,
never cropped. The hook's words are on screen from the first frame; other words fade in at
the pace's speed.

Captions (``cues.captions``): each spoken line is split into short phrases shown in time with
its voice-over, each phrase on screen for its share of the line's letters (the providers
give no word times for these voices). They sit low in the safe area, or in the middle when
the shot's own words are low, and the same timings come back as caption cues (SRT/VTT for
YouTube and LinkedIn uploads). The cover is the hook's frame once its words are in, at the
size's own width and height (LinkedIn wants a thumbnail of the video's size).

Decoding and encoding run as in ``mos.creative.render``: ``python -I -m
mos.creative.video_cut`` with an empty environment and capped memory, CPU time and file
size, reading its job as JSON on stdin (file paths in a temporary folder the parent owns)
and writing the MP4 there. PyAV's wheels carry FFmpeg with libx264 and AAC: H.264 High
profile, yuv420p, 30 frames a second, AAC 48 kHz stereo, the index at the front of the
file (what Instagram and YouTube recommend).
"""

import asyncio
import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from mos.creative.video_plan import (
    DEVANAGARI_FONT,
    FONTS,
    FORMATS,
    LOGO_WIDTH,
    LOOKS,
    PACES,
    Storyboard,
    shots,
)

FONT_DIR: Final = Path(__file__).parent / "video_fonts"
FPS: Final = 30
WALL_SECONDS: Final = 20 * 60
MEMORY_LIMIT: Final = 4 * 1024**3
CPU_SECONDS: Final = 30 * 60
MAX_OUTPUT: Final = 1024**3
# Behind an ending with no picture of its own, the last frame is dimmed.
HELD_DIM: Final = 0.55
MUSIC_GAIN: Final = 0.6
MUSIC_FADE_IN: Final = 0.5
MUSIC_FADE_OUT: Final = 1.5
SAMPLE_RATE: Final = 48_000
# A shot's voice starts just after its first frame; the music dips under it (ADR-037).
VOICE_LEAD: Final = 0.2
VOICE_GAIN: Final = 1.0
MUSIC_UNDER_VOICE: Final = 0.35
DUCK_RAMP: Final = 0.25


class CutError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Cut:
    content: bytes
    width: int
    height: int
    duration_ms: int
    # Caption cues: {"start": s, "end": s, "text": ...} in seconds, in order.
    captions: list[dict[str, Any]] = field(default_factory=list)
    cover: bytes | None = None


MOTION: Final = {"minimal": "drift", "clean": "rise", "bold": "pop"}
# A caption shows at most this many words or letters; it ends early after a full stop.
CAPTION_WORDS: Final = 5
CAPTION_CHARS: Final = 32
CAPTION_SCALE: Final = 0.05  # the caption's letters, as a share of the frame's width
CAPTION_STOPS: Final = tuple(".,!?;:\u0964")  # \u0964: the Devanagari full stop
COVER_QUALITY: Final = 90


def caption_phrases(text: str) -> list[str]:
    """A spoken line in short phrases a viewer reads at a glance. A phrase ends at a full
    stop or comma; one word more is let in when it ends the sentence, so no word is left
    alone on screen."""
    phrases: list[str] = []
    current: list[str] = []
    for word in text.split():
        joined = " ".join([*current, word])
        full = len(current) >= CAPTION_WORDS or len(joined) > CAPTION_CHARS
        closing = (
            word.endswith(CAPTION_STOPS)
            and len(current) <= CAPTION_WORDS
            and len(joined) <= CAPTION_CHARS + 8
        )
        if current and full and not closing:
            phrases.append(" ".join(current))
            current = []
        current.append(word)
        if word.endswith(CAPTION_STOPS):
            phrases.append(" ".join(current))
            current = []
    if current:
        phrases.append(" ".join(current))
    return phrases


# A spoken line to caption: its shot, where it starts and how long it lasts (seconds), the line.
Span = tuple[int, float, float, str]


def caption_cues(spans: list[Span]) -> list[dict[str, Any]]:
    """Each spoken span (shot, start, seconds, line) as timed phrases, each lasting its share
    of the line's letters."""
    cues: list[dict[str, Any]] = []
    for shot, begin, length, line in spans:
        phrases = caption_phrases(line)
        weights = [max(1, len(p)) for p in phrases]
        total, at = sum(weights), begin
        for phrase, weight in zip(phrases, weights, strict=True):
            end = at + length * weight / total
            cues.append({"shot": shot, "start": round(at, 3), "end": round(end, 3), "text": phrase})
            at = end
    return cues


def _clock(seconds: float, comma: bool) -> str:
    ms = max(0, round(seconds * 1000))
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    sec, ms = divmod(rest, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d}{',' if comma else '.'}{ms:03d}"


def captions_file(cues: list[dict[str, Any]], kind: str) -> str:
    """The cues as an SRT (YouTube, LinkedIn) or WebVTT file."""
    if kind == "srt":
        return "".join(
            f"{i}\n{_clock(c['start'], True)} --> {_clock(c['end'], True)}\n{c['text']}\n\n"
            for i, c in enumerate(cues, start=1)
        )
    return "WEBVTT\n\n" + "".join(
        f"{_clock(c['start'], False)} --> {_clock(c['end'], False)}\n{c['text']}\n\n" for c in cues
    )


def job_for(
    board: Storyboard,
    format_id: str,
    clips: dict[str, Path],
    music: Path | None,
    out: Path,
    logo: Path | None = None,
    voices: dict[str, Path] | None = None,
    talking: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """The child's job. ``clips`` and ``voices`` map a shot's ``where`` to its clip file
    and its voice-over file. In a ``talking`` shot the person's lips were made to that
    voice from the clip's first frame, so its voice starts there, with no lead."""
    voices = voices or {}
    fmt = FORMATS[format_id]
    look = LOOKS[board.cues.look]
    font = FONTS[board.cues.font]
    palette = board.cues.palette
    return {
        "width": fmt.width,
        "height": fmt.height,
        "fps": FPS,
        "safe": {
            "top": fmt.safe.top,
            "bottom": fmt.safe.bottom,
            "left": fmt.safe.left,
            "right": fmt.safe.right,
        },
        "shots": [
            {
                "role": s.role,
                "clip": str(clips[s.where]) if s.where in clips else None,
                "seconds": s.seconds,
                "text": s.on_screen,
                "place": s.text_place,
                "logo": s.role == "ending" and board.ending.logo_reveal,
                "voice": str(voices[s.where]) if s.where in voices else None,
                "said": s.voice if board.cues.captions and s.where in voices else None,
                "lead": 0.0 if s.where in talking else VOICE_LEAD,
            }
            for s in shots(board)
        ],
        "look": {
            "font": str(FONT_DIR / font.file),
            "weight": font.weight,
            "tracking": font.tracking,
            "devanagari": str(FONT_DIR / DEVANAGARI_FONT),
            "uppercase": look.uppercase,
            "band": look.band,
            "scale": look.text_scale,
            "colour": palette[0],
            "accent": palette[1] if len(palette) > 1 else None,
            "fade": PACES[board.pace].text_fade,
            "motion": MOTION[board.cues.look],
        },
        "logo": str(logo) if logo else None,
        "logo_place": board.ending.logo_place,
        "logo_width": LOGO_WIDTH[board.ending.logo_size],
        "music": str(music) if music else None,
        "music_gain": MUSIC_GAIN,
        "out": str(out),
        "cover": str(out.parent / "out.cover.jpg"),
    }


async def cut(
    board: Storyboard,
    format_id: str,
    clips: dict[str, bytes],
    music: bytes | None = None,
    logo: bytes | None = None,
    voices: dict[str, bytes] | None = None,
    talking: frozenset[str] = frozenset(),
) -> Cut:
    """Runs the child on the clips and voice-overs (keyed by shot) and returns the MP4."""
    with tempfile.TemporaryDirectory(prefix="mos-cut-") as folder:
        base = Path(folder)
        paths: dict[str, Path] = {}
        for i, (where, data) in enumerate(sorted(clips.items())):
            path = base / f"clip-{i}.mp4"
            path.write_bytes(data)
            paths[where] = path
        music_path = None
        if music is not None:
            music_path = base / "music.bin"
            music_path.write_bytes(music)
        logo_path = None
        if logo is not None:
            logo_path = base / "logo.png"
            logo_path.write_bytes(logo)
        voice_paths: dict[str, Path] = {}
        for i, (where, data) in enumerate(sorted((voices or {}).items())):
            path = base / f"voice-{i}.bin"
            path.write_bytes(data)
            voice_paths[where] = path
        out = base / "out.mp4"
        job = job_for(board, format_id, paths, music_path, out, logo_path, voice_paths, talking)
        answer = await _run_child(job)
        if not answer.get("ok"):
            raise CutError(
                str(answer.get("error") or "cut_failed"), str(answer.get("detail") or "")
            )
        content = out.read_bytes()
        cover_file = base / "out.cover.jpg"
        cover = cover_file.read_bytes() if answer.get("cover") else None
        captions = [
            {"start": c["start"], "end": c["end"], "text": c["text"]}
            for c in answer.get("captions") or []
        ]
        return Cut(
            content,
            int(answer["width"]),
            int(answer["height"]),
            int(answer["duration_ms"]),
            captions,
            cover,
        )


async def _run_child(job: dict[str, Any]) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.creative.video_cut",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(json.dumps(job).encode()), WALL_SECONDS)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise CutError("cut_timeout") from None
    if proc.returncode != 0:
        raise CutError("cut_crashed", f"exit {proc.returncode}")
    try:
        answer = json.loads(stdout)
    except ValueError:
        raise CutError("cut_crashed", "no answer") from None
    if not isinstance(answer, dict):
        raise CutError("cut_crashed", "no answer")
    return answer


# --- the child ------------------------------------------------------------------------------


def _limit() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT, MAX_OUTPUT))


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return int(hex_colour[1:3], 16), int(hex_colour[3:5], 16), int(hex_colour[5:7], 16)


def _devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text)


def _font(look: dict[str, Any], size: int, text: str) -> Any:
    from PIL import ImageFont

    if _devanagari(text):
        return ImageFont.truetype(look["devanagari"], size)
    font = ImageFont.truetype(look["font"], size)
    if look.get("weight"):
        font.set_variation_by_axes([int(look["weight"])])
    return font


def _width(font: Any, text: str, tracking: float) -> float:
    if not tracking:
        return float(font.getlength(text))
    gap = tracking * font.size
    return float(sum(font.getlength(ch) for ch in text) + gap * max(0, len(text) - 1))


def _wrap(text: str, font: Any, width: float, tracking: float) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if _width(font, candidate, tracking) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _draw_line(draw: Any, xy: tuple[float, float], text: str, font: Any, fill: Any,
               tracking: float) -> None:  # fmt: skip
    if not tracking:
        draw.text(xy, text, font=font, fill=fill)
        return
    x, y = xy
    gap = tracking * font.size
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + gap


def text_layer(job: dict[str, Any], text: str, place: str) -> tuple[Any, tuple[int, int, int, int]]:
    """The words as an RGBA picture of the frame's size and the box they cover."""
    from PIL import Image, ImageDraw, ImageFilter

    w, h = int(job["width"]), int(job["height"])
    look, safe = job["look"], job["safe"]
    if look["uppercase"]:
        text = text.upper()
    left, right = safe["left"] * w, w - safe["right"] * w
    top, bottom = safe["top"] * h, h - safe["bottom"] * h
    box_w = right - left
    size = max(18, round(look["scale"] * w))
    tracking = float(look["tracking"]) if not _devanagari(text) else 0.0
    # Shrinks the type until the words fit in three lines inside the safe area.
    while True:
        font = _font(look, size, text)
        lines = _wrap(text, font, box_w, tracking)
        line_h = size * 1.22
        if (
            len(lines) <= 3 and all(_width(font, ln, tracking) <= box_w for ln in lines)
        ) or size <= 18:
            break
        size = int(size * 0.9)
    block_h = line_h * len(lines)
    if place == "upper":
        y0 = top + 0.02 * h
    elif place == "middle":
        y0 = top + (bottom - top - block_h) / 2
    else:
        y0 = bottom - block_h - 0.02 * h
    y0 = max(top, min(y0, bottom - block_h))
    colour = (*_rgb(look["colour"]), 255)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    centre = (left + right) / 2
    placed = [
        (centre - _width(font, ln, tracking) / 2, y0 + i * line_h, ln) for i, ln in enumerate(lines)
    ]
    if look["band"]:
        band = ImageDraw.Draw(layer)
        pad = size * 0.28
        fill = (*_rgb(look["accent"]), 235) if look.get("accent") else (0, 0, 0, 200)
        for x, y, ln in placed:
            band.rectangle(
                (
                    x - pad,
                    y - pad * 0.35,
                    x + _width(font, ln, tracking) + pad,
                    y + line_h - pad * 0.1,
                ),
                fill=fill,
            )
        if look.get("accent"):
            colour = (0, 0, 0, 255) if sum(_rgb(look["accent"])) > 382 else (255, 255, 255, 255)
    else:
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shade = ImageDraw.Draw(shadow)
        for x, y, ln in placed:
            _draw_line(shade, (x, y + size * 0.04), ln, font, (0, 0, 0, 150), tracking)
        shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, size // 9)))
        layer = Image.alpha_composite(layer, shadow)
    draw = ImageDraw.Draw(layer)
    for x, y, ln in placed:
        _draw_line(draw, (x, y), ln, font, colour, tracking)
    bbox = layer.getbbox() or (0, 0, 1, 1)
    return layer, bbox


def caption_layer(job: dict[str, Any], text: str, place: str) -> "Overlay":
    """A caption: plain white words on a dark band, smaller than the shot's own words."""
    look = {
        **job["look"],
        "uppercase": False,
        "band": True,
        "accent": None,
        "colour": "#FFFFFF",
        "scale": CAPTION_SCALE,
    }
    picture, bbox = text_layer({**job, "look": look}, text, place)
    return Overlay.of(picture, bbox)


def _caption_place(shot: dict[str, Any]) -> str:
    return "middle" if shot.get("text") and shot.get("place") == "lower" else "lower"


def _cover(image: Any, w: int, h: int) -> Any:
    from PIL import Image

    scale = max(w / image.width, h / image.height)
    size = (max(w, round(image.width * scale)), max(h, round(image.height * scale)))
    image = image.resize(size, Image.Resampling.BILINEAR)
    x, y = (image.width - w) // 2, (image.height - h) // 2
    return image.crop((x, y, x + w, y + h))


def _frames(path: str, seconds: float, fps: int, w: int, h: int) -> Any:
    """The shot's frames at the output rate, filled to the frame (the clip's last frame is
    held if it ends early)."""
    import av
    import numpy as np

    wanted = max(1, round(seconds * fps))
    with av.open(path) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        decoded = container.decode(stream)
        current: Any = None
        picture: Any = None
        nxt = next(decoded, None)
        for k in range(wanted):
            t = k / fps
            moved = False
            while nxt is not None and (nxt.time or 0.0) <= t + 1e-6:
                current, moved = nxt, True
                nxt = next(decoded, None)
            if current is None:
                if nxt is None:
                    raise ValueError("no frames")
                current, moved = nxt, True
            if moved or picture is None:
                picture = np.asarray(_cover(current.to_image(), w, h), dtype=np.uint8)
            yield picture


def _ease(x: float) -> float:
    """Ease out: quick at first, settling gently."""
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


@dataclass
class Overlay:
    """A picture over the frame (words or the logo), cut to the box it covers."""

    rgba: Any  # numpy (h, w, 4) uint8 of the box
    x: int
    y: int

    @classmethod
    def of(cls, picture: Any, bbox: tuple[int, int, int, int]) -> "Overlay":
        import numpy as np

        x0, y0 = bbox[0], bbox[1]
        return cls(np.asarray(picture.crop(bbox), dtype=np.uint8), x0, y0)


def _blend(frame: Any, overlay: Overlay, alpha: float, dy: int = 0, scale: float = 1.0) -> Any:
    """``frame`` with the overlay at ``alpha``, moved down ``dy`` pixels and scaled about
    its centre."""
    import numpy as np
    from PIL import Image

    if alpha <= 0:
        return frame
    rgba, x, y = overlay.rgba, overlay.x, overlay.y + dy
    if abs(scale - 1.0) > 1e-3:
        bh, bw = rgba.shape[:2]
        nw, nh = max(1, round(bw * scale)), max(1, round(bh * scale))
        rgba = np.asarray(
            Image.fromarray(rgba, "RGBA").resize((nw, nh), Image.Resampling.BILINEAR),
            dtype=np.uint8,
        )
        x, y = x + (bw - nw) // 2, y + (bh - nh) // 2
    fh, fw = frame.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(fw, x + rgba.shape[1]), min(fh, y + rgba.shape[0])
    if x1 <= x0 or y1 <= y0:
        return frame
    part = rgba[y0 - y : y1 - y, x0 - x : x1 - x]
    out = frame.copy()
    region = out[y0:y1, x0:x1].astype(np.uint16)
    a = (part[:, :, 3:4].astype(np.uint16) * int(alpha * 256)) >> 8
    out[y0:y1, x0:x1] = ((region * (255 - a) + part[:, :, :3].astype(np.uint16) * a) // 255).astype(
        np.uint8
    )
    return out


def motion(mode: str, role: str, t: float, fade: float, h: int) -> tuple[float, int, float]:
    """The words' alpha, drop (pixels, moving up to 0) and scale at ``t`` seconds into
    their shot. The hook's words are fully on screen from the first frame and only settle;
    other words arrive in the look's way: ``drift`` (minimal: a slow fade and a small
    rise), ``rise`` (clean) or ``pop`` (bold: a quick scale up)."""
    if role == "hook":
        settle = _ease(t / 0.3)
        return 1.0, 0, 1.03 - 0.03 * settle
    if fade <= 0:
        return 1.0, 0, 1.0
    if mode == "drift":
        p = _ease(t / (fade * 1.6))
        return p, round((1 - p) * 0.015 * h), 1.0
    if mode == "pop":
        p = _ease(t / fade)
        return min(1.0, p * 1.5), 0, 0.9 + 0.1 * p
    p = _ease(t / fade)
    return p, round((1 - p) * 0.03 * h), 1.0


def _push_in(frame: Any, progress: float, most: float = 0.05) -> Any:
    """A slow push in on a held frame, so even a still end frame moves."""
    import numpy as np
    from PIL import Image

    scale = 1.0 + most * progress
    fh, fw = frame.shape[:2]
    cw, ch = round(fw / scale), round(fh / scale)
    x, y = (fw - cw) // 2, (fh - ch) // 2
    crop = Image.fromarray(frame[y : y + ch, x : x + cw])
    return np.asarray(crop.resize((fw, fh), Image.Resampling.BILINEAR), dtype=np.uint8)


def logo_layer(job: dict[str, Any], path: str, text_box: tuple[float, float] | None) -> Overlay:
    """The brand's logo as part of the end frame's design, with a soft shadow that sits it in
    the picture: as wide as ``logo_width`` of the safe area (a quarter of its height at
    most for a medium logo), placed with the words (above them) or at the top, middle or
    bottom of the safe area, and never over the words."""
    from PIL import Image, ImageFilter

    w, h = int(job["width"]), int(job["height"])
    safe = job["safe"]
    left, right = safe["left"] * w, w - safe["right"] * w
    top, bottom = safe["top"] * h, h - safe["bottom"] * h
    share = float(job.get("logo_width") or 1 / 3)
    with Image.open(path) as source:
        logo = source.convert("RGBA")
    width = (right - left) * share
    height = width * logo.height / max(1, logo.width)
    most = (bottom - top) * share * 0.75
    if height > most:
        height = most
        width = height * logo.width / max(1, logo.height)
    logo = logo.resize((max(1, round(width)), max(1, round(height))), Image.Resampling.LANCZOS)
    cx = (left + right) / 2
    gap = 0.03 * h
    place = job.get("logo_place") or "with_words"
    above = (text_box[0] - height - gap) if text_box is not None else None
    if place == "upper":
        y = top
    elif place == "lower":
        y = bottom - height
    elif place == "middle":
        y = top + (bottom - top - height) / 2
    else:
        y = above if above is not None else top + (bottom - top - height) / 2
    if text_box is not None and y < text_box[1] + gap and y + height > text_box[0] - gap:
        # It would cover the words: above them, or below them when there is no room above.
        below = text_box[1] + gap
        y = above if above is not None and above >= top else min(below, bottom - height)
    y = max(top, y)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow = Image.new("RGBA", logo.size, (0, 0, 0, 0))
    shadow.putalpha(logo.getchannel("A").point(lambda v: v * 90 // 255))
    pad = max(2, round(width / 40))
    layer.alpha_composite(
        shadow.filter(ImageFilter.GaussianBlur(pad)), (round(cx - width / 2), round(y + pad))
    )
    layer.alpha_composite(logo, (round(cx - width / 2), round(y)))
    return Overlay.of(layer, layer.getbbox() or (0, 0, 1, 1))


def _decode(path: str, need: int) -> Any:
    """Up to ``need`` stereo samples at ``SAMPLE_RATE`` (fewer when the file is shorter)."""
    import av
    import numpy as np

    chunks: list[Any] = []
    have = 0
    with av.open(path) as container:
        if not container.streams.audio:
            raise ValueError("no audio")
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=SAMPLE_RATE)
        for frame in container.decode(container.streams.audio[0]):
            for out in resampler.resample(frame):
                data = out.to_ndarray()
                chunks.append(data)
                have += data.shape[1]
            if have >= need:
                break
    samples = np.concatenate(chunks, axis=1) if chunks else np.zeros((2, 0), np.float32)
    return samples[:, :need].astype(np.float32)


def _music(path: str, total: float, gain: float) -> Any:
    import numpy as np

    need = int(total * SAMPLE_RATE)
    samples = _decode(path, need)
    if samples.shape[1] < need:
        samples = np.pad(samples, ((0, 0), (0, need - samples.shape[1])))
    samples = samples[:, :need].astype(np.float32) * gain
    ramp_in = min(need, int(MUSIC_FADE_IN * SAMPLE_RATE))
    ramp_out = min(need, int(MUSIC_FADE_OUT * SAMPLE_RATE))
    if ramp_in:
        samples[:, :ramp_in] *= np.linspace(0, 1, ramp_in, dtype=np.float32)
    if ramp_out:
        samples[:, need - ramp_out :] *= np.linspace(1, 0, ramp_out, dtype=np.float32)
    return np.clip(samples, -1.0, 1.0)


def _voices(job: dict[str, Any], total: float) -> tuple[Any, Any, list[Span]]:
    """The voice track over the whole video, where a voice speaks (0 to 1, ramped), each
    shot's voice from its start plus ``VOICE_LEAD``, and the spans of the lines to caption
    (shot, start, seconds, line)."""
    import numpy as np

    need = int(total * SAMPLE_RATE)
    track = np.zeros((2, need), np.float32)
    speaking = np.zeros(need, np.float32)
    spans: list[Span] = []
    start = 0.0
    for i, shot in enumerate(job["shots"]):
        if shot.get("voice"):
            begin = int((start + float(shot.get("lead", VOICE_LEAD))) * SAMPLE_RATE)
            if begin < need:
                said = _decode(shot["voice"], need - begin) * VOICE_GAIN
                end = begin + said.shape[1]
                track[:, begin:end] += said
                speaking[begin:end] = 1.0
                if shot.get("said"):
                    seconds = said.shape[1] / SAMPLE_RATE
                    spans.append((i, begin / SAMPLE_RATE, seconds, str(shot["said"])))
        start += float(shot["seconds"])
    ramp = max(1, int(DUCK_RAMP * SAMPLE_RATE))
    # A moving average spreads each edge over the ramp, so the music eases down and up.
    padded = np.pad(speaking, (ramp // 2, ramp - ramp // 2), mode="edge").astype(np.float64)
    sums = np.concatenate(([0.0], np.cumsum(padded)))
    eased = (sums[ramp : ramp + need] - sums[:need]) / ramp
    return track, np.clip(eased, 0.0, 1.0).astype(np.float32), spans


def run(job: dict[str, Any]) -> dict[str, Any]:
    import av
    import numpy as np

    w, h, fps = int(job["width"]), int(job["height"]), int(job["fps"])
    look = job["look"]
    total = sum(float(s["seconds"]) for s in job["shots"])
    try:
        music = _music(job["music"], total, float(job["music_gain"])) if job["music"] else None
    except (av.error.FFmpegError, ValueError):
        return {"ok": False, "error": "music_unreadable"}
    voiced = None
    cues: list[dict[str, Any]] = []
    if any(shot.get("voice") for shot in job["shots"]):
        try:
            voiced = _voices(job, total)
        except (av.error.FFmpegError, ValueError):
            return {"ok": False, "error": "voice_unreadable"}
    out = av.open(job["out"], "w", format="mp4", options={"movflags": "+faststart"})
    video = out.add_stream("libx264", rate=fps)
    cctx = video.codec_context
    cctx.width, cctx.height, cctx.pix_fmt = w, h, "yuv420p"
    cctx.options = {"crf": "20", "preset": "veryfast", "profile": "high"}
    audio = out.add_stream("aac", rate=SAMPLE_RATE, layout="stereo")
    if voiced is not None:
        cues = caption_cues(voiced[2])
    shown: dict[int, Overlay] = {}
    cue_at = 0
    cover_path = job.get("cover")
    count = 0
    started = 0.0
    last: Any = None
    for i, shot in enumerate(job["shots"]):
        seconds = float(shot["seconds"])
        wanted = max(1, round(seconds * fps))
        words: Overlay | None = None
        text_box: tuple[float, float] | None = None
        if shot["text"]:
            picture, bbox = text_layer(job, shot["text"], shot["place"])
            words, text_box = Overlay.of(picture, bbox), (float(bbox[1]), float(bbox[3]))
        logo: Overlay | None = None
        if shot.get("logo") and job.get("logo"):
            try:
                logo = logo_layer(job, job["logo"], text_box)
            except (OSError, ValueError):
                return {"ok": False, "error": "logo_unreadable"}
        fade = float(look["fade"])
        # The cover: the first shot's frame once its words are fully in.
        cover_frame = min(wanted - 1, round(min(seconds * 0.6, fade + 0.4) * fps)) if i == 0 else -1
        held = not shot["clip"]
        if shot["clip"]:
            source = _frames(shot["clip"], seconds, fps, w, h)
        elif last is not None:
            dim = (last.astype(np.float32) * HELD_DIM).astype(np.uint8)
            source = (dim for _ in range(wanted))
        else:
            return {"ok": False, "error": "nothing_to_show", "detail": f"shot {i}"}
        try:
            for k, frame in enumerate(source):
                t = k / fps
                if held:
                    frame = _push_in(frame, k / max(1, wanted - 1))
                else:
                    last = frame
                if logo is not None:
                    p = _ease((t - 0.15) / 0.7)
                    frame = _blend(frame, logo, p, round((1 - p) * 0.02 * h), 0.96 + 0.04 * p)
                if words is not None:
                    alpha, dy, scale = motion(look["motion"], shot["role"], t, fade, h)
                    frame = _blend(frame, words, alpha, dy, scale)
                if k == cover_frame and cover_path:
                    _keep_cover(frame, str(cover_path))
                now = started + t
                while cue_at < len(cues) and cues[cue_at]["end"] <= now:
                    shown.pop(cue_at, None)
                    cue_at += 1
                if cue_at < len(cues) and cues[cue_at]["start"] <= now:
                    if cue_at not in shown:
                        owner = job["shots"][int(cues[cue_at]["shot"])]
                        shown[cue_at] = caption_layer(
                            job, str(cues[cue_at]["text"]), _caption_place(owner)
                        )
                    frame = _blend(frame, shown[cue_at], 1.0)
                vf = av.VideoFrame.from_ndarray(frame, format="rgb24")
                vf.pts = count
                count += 1
                for packet in video.encode(vf):
                    out.mux(packet)
        except (av.error.FFmpegError, ValueError):
            return {"ok": False, "error": "clip_unreadable", "detail": f"shot {i}"}
        started += wanted / fps
    for packet in video.encode():
        out.mux(packet)
    samples = music if music is not None else np.zeros((2, int(total * SAMPLE_RATE)), np.float32)
    if voiced is not None:
        voice, speaking, _ = voiced
        duck = 1.0 - (1.0 - MUSIC_UNDER_VOICE) * speaking[: samples.shape[1]]
        samples = np.clip(samples * duck + voice[:, : samples.shape[1]], -1.0, 1.0)
    step = 1024
    for begin in range(0, samples.shape[1], step):
        chunk = np.ascontiguousarray(samples[:, begin : begin + step])
        af = av.AudioFrame.from_ndarray(chunk, format="fltp", layout="stereo")
        af.sample_rate = SAMPLE_RATE
        af.pts = begin
        for packet in audio.encode(af):
            out.mux(packet)
    for packet in audio.encode():
        out.mux(packet)
    out.close()
    return {
        "ok": True,
        "width": w,
        "height": h,
        "duration_ms": round(count * 1000 / fps),
        "captions": cues,
        "cover": bool(cover_path) and os.path.exists(str(cover_path)),
    }


def _keep_cover(frame: Any, path: str) -> None:
    from PIL import Image

    Image.fromarray(frame, "RGB").save(path, "JPEG", quality=COVER_QUALITY)


def main() -> None:
    _limit()
    try:
        job = json.loads(sys.stdin.buffer.read())
        answer = run(job)
    except MemoryError:
        answer = {"ok": False, "error": "cut_too_large"}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
