"""Cuts one Clip Mine clip from the long video (owner 2026-12-28): the part from ``start``
to ``end`` seconds, made vertical (1080x1920, 9:16 for Reels, Shorts and TikTok), its
opening line on screen for the first seconds and its captions, the word being said picked
out in the accent colour.

Vertical, two ways (``frame``):

- ``fill``: the 9:16 window of a wide video, its centre at ``focus`` (0 the left edge,
  1 the right edge, 0.5 the middle), for one speaker;
- ``fit``: the whole picture across the width, on a blurred, darkened copy of itself, for
  slides, screens or two people side by side.

A source that is already vertical is only scaled. The sound is the source's own, from the
same seconds, with short fades at both ends so no clip starts or ends on a click.

As ``mos.creative.video_cut``: the work runs in a child process (``python -I -m
mos.creative.clip_cut``) with an empty environment and capped memory, CPU time and file
size, reading its job as JSON on stdin; the source is a file in a temporary folder the
parent owns (never read whole into memory: the child seeks to ``start``). Output: H.264
High, yuv420p, 30 frames a second, AAC 48 kHz stereo, the index at the front.
"""

import asyncio
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from mos.creative.clip_moments import Caption
from mos.creative.video_cut import FONT_DIR
from mos.creative.video_plan import DEVANAGARI_FONT

Frame = Literal["fill", "fit"]
WIDTH: Final = 1080
HEIGHT: Final = 1920
FPS: Final = 30
SAMPLE_RATE: Final = 48_000
WALL_SECONDS: Final = 15 * 60
MEMORY_LIMIT: Final = 3 * 1024**3
CPU_SECONDS: Final = 20 * 60
MAX_OUTPUT: Final = 512 * 1024**2
FADE: Final = 0.08
# The opening line stays on screen this long (the first seconds decide if people stay).
HOOK_SECONDS: Final = 3.5
CAPTION_FONT: Final = "Poppins-Medium.ttf"
HOOK_FONT: Final = "Anton-Regular.ttf"
# Where words may go: below Reels' and Shorts' top bar and above their caption and buttons.
SAFE_TOP: Final = 0.14
SAFE_BOTTOM: Final = 0.30
SAFE_SIDE: Final = 0.07
# Captions sit just above the bottom safe edge, the opening line just below the top one.
CAPTION_SCALE: Final = 0.078
HOOK_SCALE: Final = 0.085
WHITE: Final = (255, 255, 255)
DEFAULT_ACCENT: Final = "#FFD23F"


class ClipCutError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ClipCut:
    content: bytes
    width: int
    height: int
    duration_ms: int


def job_for(
    source: Path,
    out: Path,
    *,
    start: float,
    end: float,
    frame: Frame,
    focus: float,
    hook: str | None,
    captions: list[Caption] | None,
    accent: str | None = None,
) -> dict[str, Any]:
    return {
        "source": str(source),
        "out": str(out),
        "start": start,
        "end": end,
        "frame": frame,
        "focus": min(1.0, max(0.0, focus)),
        "hook": hook or None,
        "captions": [
            {
                "start": c.start,
                "end": c.end,
                "words": [[w.text, w.start, w.end] for w in c.words],
            }
            for c in captions or []
        ],
        "accent": accent or DEFAULT_ACCENT,
        "fonts": {
            "caption": str(FONT_DIR / CAPTION_FONT),
            "hook": str(FONT_DIR / HOOK_FONT),
            "devanagari": str(FONT_DIR / DEVANAGARI_FONT),
        },
    }


async def cut(source: Path, **kwargs: Any) -> ClipCut:
    """Runs the child on ``source`` (a file on disk) and returns the clip's MP4."""
    with tempfile.TemporaryDirectory(prefix="mos-clip-") as folder:
        out = Path(folder) / "clip.mp4"
        answer = await _run_child(job_for(source, out, **kwargs))
        if not answer.get("ok"):
            raise ClipCutError(
                str(answer.get("error") or "cut_failed"), str(answer.get("detail") or "")
            )
        return ClipCut(
            out.read_bytes(), int(answer["width"]), int(answer["height"]),
            int(answer["duration_ms"]),
        )  # fmt: skip


async def _run_child(job: dict[str, Any]) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.creative.clip_cut",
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
        raise ClipCutError("cut_timeout") from None
    if proc.returncode != 0:
        raise ClipCutError("cut_crashed", f"exit {proc.returncode}")
    try:
        answer = json.loads(stdout)
    except ValueError:
        raise ClipCutError("cut_crashed", "no answer") from None
    if not isinstance(answer, dict):
        raise ClipCutError("cut_crashed", "no answer")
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


def _font(fonts: dict[str, str], kind: str, size: int, text: str) -> Any:
    from PIL import ImageFont

    path = fonts["devanagari"] if _devanagari(text) else fonts[kind]
    return ImageFont.truetype(path, size)


def place(frame: str, focus: float, src_w: int, src_h: int) -> dict[str, Any]:
    """How a source frame becomes the 9:16 frame: the crop box of the source (``fill``, or
    a vertical source) or the scaled size and its top (``fit``)."""
    if src_w <= 0 or src_h <= 0:
        raise ValueError("no picture")
    if src_w / src_h <= WIDTH / HEIGHT + 1e-3:
        # Already as tall as 9:16 or taller: the middle of it, scaled.
        crop_h = round(src_w * HEIGHT / WIDTH)
        top = max(0, (src_h - crop_h) // 2)
        return {"mode": "crop", "box": (0, top, src_w, top + min(src_h, crop_h))}
    if frame == "fit":
        scaled_h = round(src_h * WIDTH / src_w)
        return {"mode": "fit", "size": (WIDTH, scaled_h), "top": (HEIGHT - scaled_h) // 2}
    crop_w = round(src_h * WIDTH / HEIGHT)
    centre = focus * src_w
    left = round(min(max(centre - crop_w / 2, 0), src_w - crop_w))
    return {"mode": "crop", "box": (left, 0, left + crop_w, src_h)}


def _vertical(image: Any, how: dict[str, Any]) -> Any:
    import numpy as np
    from PIL import Image, ImageEnhance, ImageFilter

    if how["mode"] == "crop":
        part = image.crop(how["box"]).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
        return np.asarray(part, dtype=np.uint8)
    # fit: blurred, darkened backdrop drawn at quarter size, then the picture over it.
    small = image.resize((WIDTH // 4, HEIGHT // 4), Image.Resampling.BILINEAR)
    back = ImageEnhance.Brightness(small.filter(ImageFilter.GaussianBlur(10))).enhance(0.45)
    canvas = back.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
    canvas.paste(image.resize(how["size"], Image.Resampling.BILINEAR), (0, how["top"]))
    return np.asarray(canvas, dtype=np.uint8)


def _wrap(text: str, font: Any, width: float) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if font.getlength(candidate) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def hook_layer(job: dict[str, Any]) -> tuple[Any, tuple[int, int, int, int]] | None:
    """The opening line, upper case on a dark band, in at most three lines, shrunk to fit."""
    from PIL import Image, ImageDraw

    text = (job.get("hook") or "").strip()
    if not text:
        return None
    text = text if _devanagari(text) else text.upper()
    left, right = SAFE_SIDE * WIDTH, WIDTH - SAFE_SIDE * WIDTH
    size = round(HOOK_SCALE * WIDTH)
    while True:
        font = _font(job["fonts"], "hook", size, text)
        lines = _wrap(text, font, right - left - 0.06 * WIDTH)
        if (len(lines) <= 3 and all(font.getlength(ln) <= right - left for ln in lines)) or (
            size <= 30
        ):
            break
        size = int(size * 0.9)
    line_h = round(size * 1.18)
    pad = round(size * 0.35)
    top = round(SAFE_TOP * HEIGHT)
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    widest = max(font.getlength(ln) for ln in lines)
    box = (
        round(WIDTH / 2 - widest / 2 - pad),
        top,
        round(WIDTH / 2 + widest / 2 + pad),
        top + line_h * len(lines) + pad * 2,
    )
    draw.rounded_rectangle(box, radius=round(size * 0.25), fill=(12, 12, 14, 215))
    for i, ln in enumerate(lines):
        x = WIDTH / 2 - font.getlength(ln) / 2
        draw.text((x, top + pad + i * line_h), ln, font=font, fill=(*WHITE, 255))
    return layer, box


def caption_layer(
    job: dict[str, Any], caption: dict[str, Any], said: int
) -> tuple[Any, tuple[int, int, int, int]]:
    """A caption group with word ``said`` in the accent colour, a dark outline around every
    letter so it reads over any picture."""
    from PIL import Image, ImageDraw

    words = [str(w[0]) for w in caption["words"]]
    text = " ".join(words)
    size = round(CAPTION_SCALE * WIDTH)
    width = WIDTH - 2 * SAFE_SIDE * WIDTH
    font = _font(job["fonts"], "caption", size, text)
    while font.getlength(text) > width and size > 28:
        size = int(size * 0.9)
        font = _font(job["fonts"], "caption", size, text)
    space = font.getlength(" ")
    total = sum(font.getlength(w) for w in words) + space * (len(words) - 1)
    x = WIDTH / 2 - total / 2
    y = HEIGHT - SAFE_BOTTOM * HEIGHT - size * 1.4
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    accent = (*_rgb(str(job.get("accent") or DEFAULT_ACCENT)), 255)
    stroke = max(3, size // 12)
    for k, word in enumerate(words):
        fill = accent if k == said else (*WHITE, 255)
        draw.text(
            (x, y), word, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0, 230)
        )
        x += font.getlength(word) + space
    return layer, layer.getbbox() or (0, 0, 1, 1)


def _said(caption: dict[str, Any], t: float) -> int:
    words = caption["words"]
    for k, word in enumerate(words):
        if t < float(word[2]):
            return k
    return len(words) - 1


def _audio(path: str, start: float, end: float) -> Any:
    """Stereo samples at ``SAMPLE_RATE`` from ``start`` to ``end`` (silence where the file
    has no sound), faded in and out."""
    import av
    import numpy as np

    need = max(1, round((end - start) * SAMPLE_RATE))
    track = np.zeros((2, need), np.float32)
    with av.open(path) as container:
        if not container.streams.audio:
            return track
        stream = container.streams.audio[0]
        container.seek(int(max(0.0, start - 1.0) * 1_000_000), any_frame=False, backward=True)
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=SAMPLE_RATE)
        for frame in container.decode(stream):
            if frame.time is None:
                continue
            begin = frame.time
            for out in resampler.resample(frame):
                data = out.to_ndarray().astype(np.float32)
                at = round((begin - start) * SAMPLE_RATE)
                lo, hi = max(0, at), min(need, at + data.shape[1])
                if hi > lo:
                    track[:, lo:hi] = data[:, lo - at : hi - at]
                begin += data.shape[1] / SAMPLE_RATE
            if frame.time > end:
                break
    ramp = min(need // 2, int(FADE * SAMPLE_RATE))
    if ramp:
        track[:, :ramp] *= np.linspace(0, 1, ramp, dtype=np.float32)
        track[:, need - ramp :] *= np.linspace(1, 0, ramp, dtype=np.float32)
    return np.clip(track, -1.0, 1.0)


def _frames(path: str, start: float, end: float, how_of: Any) -> Any:
    """The output frames from ``start`` to ``end`` at ``FPS``, each the source frame shown
    at that moment (held when the source has fewer frames)."""
    import av

    wanted = max(1, round((end - start) * FPS))
    with av.open(path) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        container.seek(int(max(0.0, start - 0.5) * 1_000_000), any_frame=False, backward=True)
        decoded = container.decode(stream)
        current: Any = None
        picture: Any = None
        how: dict[str, Any] | None = None
        nxt = next(decoded, None)
        for k in range(wanted):
            t = start + k / FPS
            moved = False
            while nxt is not None and (nxt.time or 0.0) <= t + 1e-6:
                current, moved = nxt, True
                nxt = next(decoded, None)
            if current is None:
                if nxt is None:
                    raise ValueError("no frames")
                current, moved = nxt, True
            if moved or picture is None:
                image = current.to_image()
                if how is None:
                    how = how_of(image.width, image.height)
                picture = _vertical(image, how)
            yield picture


def run(job: dict[str, Any]) -> dict[str, Any]:
    import av
    import numpy as np

    from mos.creative.video_cut import Overlay, _blend

    start, end = float(job["start"]), float(job["end"])
    if not 0 <= start < end:
        return {"ok": False, "error": "bad_times"}
    try:
        samples = _audio(job["source"], start, end)
    except (av.error.FFmpegError, ValueError):
        return {"ok": False, "error": "sound_unreadable"}
    hook = hook_layer(job)
    hook_overlay = Overlay.of(hook[0], hook[1]) if hook else None
    captions = job.get("captions") or []
    made: dict[tuple[int, int], Overlay] = {}
    out = av.open(job["out"], "w", format="mp4", options={"movflags": "+faststart"})
    video = out.add_stream("libx264", rate=FPS)
    cctx = video.codec_context
    cctx.width, cctx.height, cctx.pix_fmt = WIDTH, HEIGHT, "yuv420p"
    cctx.options = {"crf": "21", "preset": "veryfast", "profile": "high"}
    audio = out.add_stream("aac", rate=SAMPLE_RATE, layout="stereo")
    count = 0
    at = 0
    try:
        for frame in _frames(
            job["source"],
            start,
            end,
            lambda w, h: place(str(job["frame"]), float(job["focus"]), w, h),
        ):
            t = count / FPS
            if hook_overlay is not None and t < HOOK_SECONDS:
                alpha = min(1.0, (HOOK_SECONDS - t) / 0.3)
                frame = _blend(frame, hook_overlay, alpha)
            while at < len(captions) and float(captions[at]["end"]) <= t:
                at += 1
            if at < len(captions) and float(captions[at]["start"]) <= t:
                k = _said(captions[at], t)
                key = (at, k)
                if key not in made:
                    made.clear()
                    picture, bbox = caption_layer(job, captions[at], k)
                    made[key] = Overlay.of(picture, bbox)
                frame = _blend(frame, made[key], 1.0)
            vf = av.VideoFrame.from_ndarray(np.ascontiguousarray(frame), format="rgb24")
            vf.pts = count
            count += 1
            for packet in video.encode(vf):
                out.mux(packet)
    except (av.error.FFmpegError, ValueError, IndexError) as exc:
        out.close()
        return {"ok": False, "error": "video_unreadable", "detail": type(exc).__name__}
    for packet in video.encode():
        out.mux(packet)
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
    return {"ok": True, "width": WIDTH, "height": HEIGHT, "duration_ms": round(count * 1000 / FPS)}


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
