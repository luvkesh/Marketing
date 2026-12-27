"""Draws the film for one language from the recording, the overlays and the plan, and pipes
the frames to ffmpeg. The app pictures are the recorder's photographs; the camera, pointer,
click ripples, rings, captions and title cards are drawn here.

A film has a shape and a pixel density. The wide shape (16:9) is the film the app plays, at
one device pixel per layout pixel (1920 x 1080), and the 4K UHD master at two (3840 x 2160).
The tall (9:16) and square (1:1) shapes are for social media: the motion scenes are laid out
afresh for them (motion/motion.css), and an app scene shows a column of the window on a dark
backdrop, with the camera following each step's target, and the caption in its own band.
"""

from __future__ import annotations

import json
import math
import subprocess
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from mosvideo.plan import POINTER, POINTER_MOVE, Plan, ScenePlan, card_reveals, typing_time

FPS = 30
VW, VH = 1600, 900  # the recorder's window in CSS pixels (16:9)
FULL = (0.0, 0.0, float(VW), float(VH))
CROSS = 0.4  # scene to scene
SWAP = 0.22  # picture to picture inside a scene
GREEN = (55, 90, 11)  # BGR of #0b5a37
GOLD = (60, 170, 227)  # BGR of #e3aa3c
PAGE = (242, 246, 244)  # BGR of the app's page colour, behind a picture that does not fill its frame

Rect = tuple[float, float, float, float]
# The films are HD and larger, which players read as BT.709: the frames are converted with
# that matrix and the file says so (left to itself, ffmpeg converts with BT.601 and says
# nothing, and the app's greens come out a shade off).
COLOUR = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
# The encoder's own choice gives dark, soft places so few bits that they show as squares.
DARK = "aq-mode=3"


@dataclass(frozen=True)
class Shape:
    """A film's layout, in layout pixels (the film's own pixels at density 1)."""

    name: str
    w: int
    h: int
    # Where an app scene's picture sits (x, y, w, h); the whole frame in the wide film.
    view: tuple[int, int, int, int]
    # The band a caption or chapter pill is centred in (top, height). The wide film's pill
    # sits over the picture, 48 px above the bottom edge, and has no band.
    band: tuple[int, int] | None
    radius: int  # the picture's rounded corners, 0 for none
    # How near the camera stands in an app scene, against the view that shows the window's
    # whole height: 1 in the wide film, which is watched on a large screen. A narrow film is
    # watched on a phone, where the app's 14 px words would be 6 pt at that distance.
    close: float = 1.0
    # The camera keeps a step's target together with its label and card when that still
    # shows at this nearness or more; a wider card would be unreadably far, and the camera
    # then keeps the target alone.
    least: float = 0.0
    # A target too wide even alone is read as a line of text is: the camera stands this
    # near at its start and travels to its end.
    pan: float = 0.0


# The tall film keeps its words between 220 px from the top and 330 px from the bottom: social
# apps draw their own buttons and captions over the rest (the same bands as motion.css).
SHAPES = {
    "wide": Shape("wide", 1920, 1080, (0, 0, 1920, 1080), None, 0),
    "tall": Shape("tall", 1080, 1920, (40, 500, 1000, 1060), (236, 240), 36, 1.5, 1.15, 1.3),
    "square": Shape("square", 1080, 1080, (30, 30, 1020, 800), (846, 204), 30, 1.8, 1.4, 1.6),
}
W, H = SHAPES["wide"].w, SHAPES["wide"].h  # the wide film's size, for the poster


def ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def lerp(a: Any, b: Any, k: float) -> Any:
    if isinstance(a, tuple):
        return tuple(lerp(x, y, k) for x, y in zip(a, b, strict=True))
    return a + (b - a) * k


@lru_cache(maxsize=12)
def _read(path: str, alpha: bool = False) -> np.ndarray:
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED if alpha else cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(path)
    return img


def _over(dst: np.ndarray, rgba: np.ndarray, x: int, y: int, alpha: float = 1.0) -> None:
    """Alpha-composites rgba onto dst at (x, y), clipped to the frame."""
    h, w = rgba.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(dst.shape[1], x + w), min(dst.shape[0], y + h)
    if x0 >= x1 or y0 >= y1 or alpha <= 0:
        return
    src = rgba[y0 - y : y1 - y, x0 - x : x1 - x]
    a = (src[:, :, 3:4].astype(np.float32) / 255.0) * alpha
    roi = dst[y0:y1, x0:x1].astype(np.float32)
    dst[y0:y1, x0:x1] = (roi * (1 - a) + src[:, :, :3].astype(np.float32) * a).astype(np.uint8)


@lru_cache(maxsize=4)
def _pointer_sprite(size: int = 44) -> np.ndarray:
    s = 4  # draw large, then shrink, for smooth edges
    img = np.zeros((44 * s, 44 * s, 4), np.uint8)
    pts = np.array([[4, 2], [4, 32], [12, 25], [18, 38], [24, 35], [18, 23], [29, 23]], np.int32) * s
    shadow: np.ndarray = img.copy()
    cv2.fillPoly(shadow, [pts + 3 * s], (0, 0, 0, 90), cv2.LINE_AA)
    shadow = cv2.GaussianBlur(shadow, (0, 0), 3 * s)
    cv2.fillPoly(img, [pts], (255, 255, 255, 255), cv2.LINE_AA)
    cv2.polylines(img, [pts], True, (30, 30, 30, 255), int(1.6 * s), cv2.LINE_AA)
    a = img[:, :, 3:4].astype(np.float32) / 255
    out: np.ndarray = (shadow.astype(np.float32) * (1 - a) + img.astype(np.float32) * a).astype(np.uint8)
    out[:, :, 3] = np.maximum(shadow[:, :, 3], img[:, :, 3])
    return cv2.resize(out, (size, size), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=6)
def _view(path: str, rect: Rect, dsf: float, size: tuple[int, int]) -> np.ndarray:
    """The part of a recorded picture the camera sees, at the size it is shown. A camera that
    stands still asks for the same view frame after frame, so the last few are kept."""
    img = _read(path)
    w, h = size
    if rect == FULL and abs(w / h - VW / VH) < 0.01:
        return cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    rx, ry, rw, _ = rect
    k = w / rw
    # A warp reads four pixels of the recording for each of the film's. When the recording is much
    # finer than the film (three pixels per CSS pixel), it would skip the rest, and thin strokes
    # would come and go as the camera moves: the letters shake. So the view is drawn at twice
    # the size and made smaller by the mean of its pixels.
    fine = 2 if k / dsf < 0.75 else 1
    k *= fine
    m = np.array([[k / dsf, 0, -rx * k], [0, k / dsf, -ry * k]], np.float32)
    m[:, 2] += k / dsf / 2 - 0.5  # a pixel's middle goes to a pixel's middle
    # A rectangle taller than the window (a wide target in a narrow film) leaves bands above
    # and below, in the page's own colour. One past the window's side (`middle`) goes on with the
    # page's own background.
    past = ry >= 0 and ry * k + h * fine <= VH * k + 1
    view = cv2.warpAffine(
        img,
        m,
        (w * fine, h * fine),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE if past else cv2.BORDER_CONSTANT,
        borderValue=PAGE,
    )
    return cv2.resize(view, size, interpolation=cv2.INTER_AREA) if fine > 1 else view


def _union(a: list[float], b: list[float]) -> list[float]:
    x1, y1 = min(a[0], b[0]), min(a[1], b[1])
    x2, y2 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return [x1, y1, x2 - x1, y2 - y1]


def _on(at: tuple[float, float] | None, box: list[float]) -> bool:
    """Whether a click landed on the thing in box."""
    return at is not None and box[0] <= at[0] <= box[0] + box[2] and box[1] <= at[1] <= box[1] + box[3]


def _ringed(img: np.ndarray, box: list[float], dsf: float) -> np.ndarray:
    """The part of a recorded picture that a ring around box goes around."""
    x, y = max(0, int((box[0] - RING_GAP) * dsf)), max(0, int((box[1] - RING_GAP) * dsf))
    return img[
        y : int((box[1] + box[3] + RING_GAP) * dsf) + 1, x : int((box[0] + box[2] + RING_GAP) * dsf) + 1
    ]


def _crossed(gray: np.ndarray, side: int, at: float, ends: tuple[float, float], dsf: float) -> int:
    """How many pixels of one side of a ring (0 top, 1 right, 2 bottom, 3 left) run over
    letters: its line at `at`, between `ends`, in a picture's own pixels."""
    across, along = 0 if side % 2 == 0 else 1, 1 if side % 2 == 0 else 0
    lo, hi = max(0, round(at - RING_HALF * dsf)), min(gray.shape[across], round(at + RING_HALF * dsf) + 1)
    a, b = max(0, round(ends[0])), min(gray.shape[along], round(ends[1]) + 1)
    if hi - lo < 1 or b - a < 2:
        return 0
    line = gray[lo:hi, a:b] if across == 0 else gray[a:b, lo:hi].T
    return int((np.abs(np.diff(line.astype(np.int16), axis=1)) > RING_INK).any(axis=0).sum())


def ring_gaps(img: np.ndarray, box: list[float], dsf: float) -> tuple[float, float, float, float]:
    """How far from its target each side of a ring stands (top, right, bottom, left): RING_GAP,
    or the nearest to it where the line runs through no words."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    gaps = [float(RING_GAP)] * 4
    for side in range(4):
        best: tuple[int, float] | None = None
        for gap in RING_GAPS:
            gaps[side] = float(gap)
            top, right, bottom, left = gaps
            x0, x1 = (box[0] - left) * dsf, (box[0] + box[2] + right) * dsf
            y0, y1 = (box[1] - top) * dsf, (box[1] + box[3] + bottom) * dsf
            crossed = _crossed(gray, side, (y0, x1, y1, x0)[side], ((x0, x1), (y0, y1))[side % 2], dsf)
            if best is None or crossed < best[0]:
                best = (crossed, float(gap))
            if not crossed:
                break
        gaps[side] = best[1] if best else float(RING_GAP)
    return gaps[0], gaps[1], gaps[2], gaps[3]


def _inside(box: list[float], rect: Rect, slack: float = -24) -> bool:
    """Whether box is wholly in rect; a negative slack asks for that much room around it."""
    x, y, w, h = rect
    return (
        box[0] >= x - slack
        and box[1] >= y - slack
        and box[0] + box[2] <= x + w + slack
        and box[1] + box[3] <= y + h + slack
    )


CAMERA_MOVE = 0.95  # how long the camera takes to move

# How long the chapter pill shows at the start of a chapter, before the caption comes in.
CHAPTER_SHOWN = 4.1

# Where the camera looks in a narrow film when a scene names no target: the middle of the
# page's own column, right of the menu.
PAGE_MIDDLE = 930.0
# In a narrow film, steps this close in time are framed together when they fit, so the
# camera does not hop between neighbours.
GROUP = 4.0
# A narrow film's app scene opens on the page's whole height for this long, then moves in.
OPENING = 1.3
# How long a ring shows. A narrow film's camera, coming from the step before, may reach it
# LATE seconds after it appears.
RING = 2.4
# How far outside its target a ring is drawn (window pixels): close, because the app's lists
# and labels sit 4 to 8 apart and a wider ring strikes through the next line of words. Where
# words stand this close, the side facing them takes the first of RING_GAPS that runs clear
# (measured on 86 recordings: 49 of 545 rings ran through words, 3 do now).
RING_GAP = 5
RING_GAPS = (5, 4, 6, 3, 7, 2, 8, 1, 9, 0)
# Half of a ring's line (window pixels), and how much lighter or darker the next pixel along
# it is where it crosses a letter: a card's edge or a soft backdrop changes less.
RING_HALF = 1.8
RING_INK = 36
# A target smaller than this either way is not something a viewer can see (words kept for
# screen readers are one pixel square).
RING_LEAST = 8
# How much the pixels under a ring may differ after a click (mean, of 255) for it still to
# mark the same thing: a tile's border turning green is under this, another line of words over.
RING_SAME = 4.0
LATE = 0.9
# How long a caption takes to go or come back, and the least time it is worth showing.
CAPTION_FADE, CAPTION_LEAST = 0.35, 2.0
# How fast a narrow film's camera travels along a target too wide to show whole (window
# pixels a second), and the least and most time it takes.
PAN_SPEED, PAN_LEAST, PAN_MOST = 110.0, 1.2, 3.5


class AppScene:
    """Everything that changes over time in a recorded scene, worked out once."""

    def __init__(self, sp: ScenePlan, rec_dir: Path, dsf: float, shape: Shape = SHAPES["wide"], px: int = 1):
        self.sp, self.dir, self.dsf = sp, rec_dir, dsf
        self.shape, self.px = shape, px
        self.size = (shape.view[2] * px, shape.view[3] * px)  # the picture, in film pixels
        # What the camera shows when it is not zoomed in: the whole window in the wide film, a
        # column of it at full height in a narrow one (`home`).
        aspect = shape.view[2] / shape.view[3]
        self.home_w = min(float(VW), VH * aspect)
        self.home_h = self.home_w / aspect
        self.narrow = self.home_w < VW - 1
        rec = sp.rec or {}
        self.pictures: list[tuple[float, str]] = [(sp.start - 1, rec.get("start", ""))]
        # When the camera starts to move, where to, and how long it takes (0 is a cut).
        self.cameras: list[tuple[float, Rect, float]] = [(sp.start - 1, FULL, 0.0)]
        self.moves: list[tuple[float, float, tuple[float, float]]] = []  # t0, t1, to
        self.ripples: list[tuple[float, tuple[float, float]]] = []
        self.rings: list[tuple[float, list[float]]] = []
        # When the page under the picture moves: it scrolls, or another page opens.
        self.moved: list[float] = []
        # What a click changed on the page that stays open: when, where the click was, and the
        # pictures before and after it.
        self.clicked: list[tuple[float, tuple[float, float] | None, str, str]] = []
        self._seen: dict[tuple[tuple[float, ...], str, str], bool] = {}
        self._gaps: dict[tuple[float, tuple[float, ...]], tuple[float, float, float, float]] = {}
        # When a step opens another page, the caption (about the page before) goes with it.
        self.leave: float | None = None
        self._away: list[tuple[float, float]] | None = None
        # Pictures shown whole, without a cross-fade: typing shots, whose letters would blend
        # into ghosts in letter-spaced fields such as code boxes.
        self.cuts: set[str] = set()
        for cue in sp.events:
            ev, t = cue.ev, cue.t
            if ev.get("before"):
                at = t - POINTER_MOVE - 0.35
                if self.rings and t > self.rings[-1][0]:
                    # Not ahead of a ring of the page as it was: that ring gets at least half
                    # the time between the two steps.
                    at = max(at, (self.rings[-1][0] + t) / 2)
                self._show(at, ev["before"])
                self.moved.append(self.pictures[-1][0])
            box = ev.get("box")
            center = (box[0] + box[2] / 2, box[1] + box[3] / 2) if box else None
            if ev["do"] == "type" and box:
                center = (box[0] + min(box[2] - 14, max(24.0, box[2] * 0.85)), box[1] + box[3] / 2)
            if ev["do"] in POINTER and center:
                self.moves.append((t - POINTER_MOVE, t - 0.05, center))
                if ev["do"] != "hover":
                    self.ripples.append((t, center))
            if ev["do"] == "type":
                shots = ev.get("typing", [])
                dur = typing_time(ev.get("text", ""))
                for i, shot in enumerate(shots):
                    self.cuts.add(shot["file"])
                    self._show(t + 0.1 + dur * (i + 1) / (len(shots) + 1), shot["file"])
                if ev.get("after"):
                    self.cuts.add(ev["after"])
                    self._show(t + dur, ev["after"])
            elif ev.get("after"):
                was = self.pictures[-1][1]
                self._show(t + 0.12, ev["after"])
                if ev["do"] in POINTER and not ev.get("navigated"):
                    self.clicked.append((self.pictures[-1][0], center, was, ev["after"]))
            if ev.get("after") and (ev["do"] == "scroll" or ev.get("navigated")):
                self.moved.append(self.pictures[-1][0])
            if ev.get("after"):
                # The scene's last change of picture opens another page: the caption leaves.
                self.leave = self.pictures[-1][0] if ev.get("navigated") else None
            elif ev.get("navigated"):
                # The page changed during a step with no picture of its own (a wait after a
                # click): the caption leaves with the last picture taken.
                self.leave = max(tp for tp, _ in self.pictures)
            if ev["do"] == "ring" and box:
                self.rings.append((t, box))
                aside = self._aside(t, box)
                if aside:
                    self.moves.append((t, t + 0.4, aside))
        self.has_pointer = bool(self.moves)
        if self.narrow:
            self._follow_narrow()
        else:
            self._follow()
        first = self.cameras[0][1]
        self.pointer_start = (first[0] + first[2] * 0.62, first[1] + first[3] * 0.78)

    def _show(self, t: float, name: str) -> None:
        """The next picture, never before the one taken before it has faded in. A step that
        needs a scroll shows its scrolled page a moment before it happens; right after a
        click, that moment lay before the click's own picture, which then replaced the
        scrolled page for good, with every later ring drawn where things no longer were."""
        last = self.pictures[-1][0]
        self.pictures.append((max(t, last + (0.02 if name in self.cuts else SWAP + 0.05)), name))

    def ring_end(self, tr: float) -> float:
        """A ring shows for RING seconds, or until the page moves away from under it: left
        where it was, it would mark whatever came there. A click elsewhere on the page can do
        the same without a scroll (a form closes, a list grows). A ring that waits for a word
        takes over from the one before it: the voice has gone on to the next thing."""
        ends = [tr + RING, *(tm for tm in self.moved if tm > tr)]
        ends += [c.t for c in self.sp.events if c.ev["do"] == "ring" and c.ev.get("word") and c.t > tr]
        for box in (b for t, b in self.rings if t == tr):
            for tm, at, was, now in self.clicked:
                if tr < tm < tr + RING and not _on(at, box) and self._changed(box, was, now):
                    ends.append(tm)
        return min(ends)

    def _aside(self, t: float, box: list[float]) -> tuple[float, float] | None:
        """Where the pointer goes when a ring comes around the words it rests on: it covered
        them just as they were read. Beside a small target, or along a wide field to the part
        with the least in it; a card is large enough to leave it where it is."""
        if not self.moves or not _on(self.moves[-1][2], box) or box[3] > 64:
            return None
        x, y, w, h = box
        places = [
            (x + w + 16, y + h + 8),
            (x + w + 16, y + h / 2),
            (x + w * 0.9, y + h / 2),
            (x + w * 0.7, y + h / 2),
        ]
        places = [p for p in (places[2:] if w > 460 else places[:2]) if p[0] < VW - 20]
        path = self._shown(t)
        if path is None or not places:
            return places[0] if places else None
        gray = cv2.cvtColor(_read(str(path)), cv2.COLOR_BGR2GRAY)

        def letters(p: tuple[float, float]) -> float:
            left, top = int((p[0] - 2) * self.dsf), int((p[1] - 2) * self.dsf)
            under = gray[max(0, top) : top + int(24 * self.dsf), max(0, left) : left + int(18 * self.dsf)]
            return (
                float((np.abs(np.diff(under.astype(np.int16), axis=1)) > RING_INK).mean())
                if under.size
                else 1.0
            )

        return min(places, key=letters)

    def _shown(self, t: float) -> Path | None:
        """The recorded picture a step at t is about."""
        names = [name for tp, name in self.pictures if tp <= t + SWAP] or [self.pictures[0][1]]
        path = self.dir / names[-1]
        return path if names[-1] and path.exists() else None

    def ring_gap(self, tr: float, box: list[float]) -> tuple[float, float, float, float]:
        """How far each side of the ring that comes at tr stands from its target."""
        key = (tr, tuple(box))
        if key not in self._gaps:
            path = self._shown(tr)
            self._gaps[key] = ring_gaps(_read(str(path)), box, self.dsf) if path else (RING_GAP,) * 4
        return self._gaps[key]

    def _changed(self, box: list[float], was: str, now: str) -> bool:
        """Whether what stands under a ring is another thing in the later picture."""
        key = (tuple(box), was, now)
        if key not in self._seen:
            paths = [self.dir / was, self.dir / now]
            self._seen[key] = False
            if all(p.exists() for p in paths):
                one, two = (_ringed(_read(str(p)), box, self.dsf) for p in paths)
                self._seen[key] = one.shape != two.shape or float(cv2.absdiff(one, two).mean()) > RING_SAME
        return self._seen[key]

    def _fit(self, box: list[float], margin: float) -> float:
        """How near the camera can stand and still show all of box, with a margin around it."""
        return min(self.home_w / (box[2] + 2 * margin), self.home_h / (box[3] + 2 * margin))

    def _subject(self, ev: dict[str, Any]) -> list[float] | None:
        """What the camera keeps in view for a step: its target with its label and card. In a
        narrow film, the target alone when the card would put the camera too far to read, and
        only the part of it with words or pictures in it when that is too wide as well: a
        heading is as wide as the page, and most of it is empty."""
        frame: list[float] | None = ev.get("frame")
        box: list[float] | None = ev.get("box")
        if not self.narrow or box is None or self._reads(frame):
            return frame or box
        return box if self._reads(box) else ev.get("words") or box

    def _reads(self, box: list[float] | None) -> bool:
        """Whether the camera can show all of box and still be near enough to read it."""
        return box is not None and self._fit(box, self.margin) >= self.shape.least

    @property
    def margin(self) -> float:
        return 28.0 if self.narrow else 48.0

    def _zoom_rect(
        self, box: list[float], scale: float, context: list[float] | None = None, middle: bool = False
    ) -> Rect:
        """The camera's view of box at `scale`, or as near as still shows all of it. With a
        `context` (the card box sits in), the view takes in as much of the card as it holds
        without losing box; without one, box is in the middle. A box at the window's side is
        only there with `middle`: a form in the right-hand column, beside a page that is empty
        so far down, else stands at the edge of a blank picture."""
        # Never zoom so far that the target itself is cut: its whole box, with a margin, stays on
        # screen (owner, 2026-12-21, of a zoomed form: "The screen is not displaying the content").
        # A narrow film may step back from its column, as far as the window's whole width, for
        # a target wider than the column.
        m = self.margin
        scale = max(self.home_w / VW, min(scale, self._fit(box, m)))
        w, h = self.home_w / scale, self.home_h / scale

        def place(lo: float, size: float, view: float, limit: float, c_lo: float, c_size: float) -> float:
            at = lo + size / 2 - view / 2
            if context is not None and size + 2 * m <= view:
                if c_size <= view:
                    at = c_lo + c_size / 2 - view / 2
                else:
                    at = min(max(at, c_lo), c_lo + c_size - view)
                at = min(max(at, lo + size + m - view), lo - m)
            return min(max(0.0, at), limit - view) if view <= limit else (limit - view) / 2

        cx, cy, cw, ch = context or box
        x = box[0] + box[2] / 2 - w / 2 if middle else place(box[0], box[2], w, VW, cx, cw)
        return (x, place(box[1], box[3], h, VH, cy, ch), w, h)

    def _shots(self, box: list[float], context: list[float] | None) -> tuple[Rect, Rect | None]:
        """Where a narrow film's camera stands for a subject; and for one too large to read
        whole, where it then travels to, from the subject's start to its end."""
        m = self.margin
        if self._fit(box, m) >= self.shape.least:
            return self._zoom_rect(box, self.shape.close, context), None
        w, h = self.home_w / self.shape.pan, self.home_h / self.shape.pan

        def span(lo: float, size: float, view: float, limit: float) -> tuple[float, float]:
            if size + 2 * m <= view:
                at = min(max(0.0, lo + size / 2 - view / 2), limit - view)
                return at, at
            first = min(max(0.0, lo - m), limit - view)
            return first, min(max(0.0, lo + size + m - view), limit - view)

        (x0, x1), (y0, y1) = span(box[0], box[2], w, VW), span(box[1], box[3], h, VH)
        return (x0, y0, w, h), (x1, y1, w, h)

    def _move_camera(self, t: float, rect: Rect, cut: bool = False, by: float | None = None) -> None:
        """The camera goes to rect, from t or from the end of its last move. With `by`, it is
        there by then: a move with less time than it likes is quicker, and with none, a cut."""
        last_t, last, took = self.cameras[-1]
        if rect == last:
            return
        start = max(t, last_t + took)
        took = 0.0 if cut else CAMERA_MOVE
        if by is not None and start + took > by:
            took = max(0.0, by - start)
            if took < 0.25:
                start, took = min(start, by), 0.0
        self.cameras.append((start, rect, took))

    def _follow(self) -> None:
        """The wide film's camera: a zoom frames its target with its label and heading, and
        while zoomed in, the camera keeps every later step's target (and its label) in view. A
        scroll or another page brings the whole window back first, since the zoom was framed on
        the page as it was. The owner, 2026-12-21: zooms cut the main labels, and "the user
        cannot fully see what's being spoken about"."""
        # The frame zoomed on, the scale, and whether it stands in the middle.
        zoomed: tuple[list[float], float, bool] | None = None
        form: Rect | None = None  # the last view of a form in the middle, on this page
        for cue in self.sp.events:
            ev, t = cue.ev, cue.t
            frame = ev.get("frame") or ev.get("box")
            if ev.get("before") and zoomed:
                # The page scrolled before this step: show the whole window as it scrolls.
                self._move_camera(t - POINTER_MOVE - 0.35 - CAMERA_MOVE, FULL)
                zoomed = None
            if ev["do"] == "zoom":
                scale = ev.get("scale") or 1.6
                if scale <= 1 or not frame:
                    self._move_camera(t, FULL)
                    zoomed = None
                else:
                    middle = bool(ev.get("middle"))
                    rect = self._zoom_rect(frame, scale, middle=middle)
                    if middle:
                        # Down the same form, the camera does not sway from field to button.
                        if form and form[2] == rect[2]:
                            rect = (min(max(form[0], frame[0] + frame[2] - rect[2]), frame[0]), *rect[1:])
                        form = rect
                    self._move_camera(t, rect)
                    zoomed = (frame, scale, middle)
            elif zoomed and frame and not _inside(frame, self.cameras[-1][1]):
                both = _union(zoomed[0], frame)
                rect = self._zoom_rect(both, zoomed[1], middle=zoomed[2])
                self._move_camera(t - POINTER_MOVE - CAMERA_MOVE, rect)
                zoomed = (both, *zoomed[1:])
            if ev.get("navigated") and zoomed:
                # Another page: it shows whole from its first picture.
                shown = cue.t + (typing_time(ev.get("text", "")) if ev["do"] == "type" else 0.12)
                self._move_camera(shown, FULL, cut=True)
                zoomed = None
            if ev.get("navigated"):
                form = None

    def _aim(self, start: int) -> tuple[list[float], list[float] | None, float] | None:
        """What a narrow film's camera frames next: the subject of the first step from `start`
        on that has one, together with the steps that follow it closely on the same page when
        they still fit near enough to read; the card or cards they sit in; and when that first
        step happens."""
        aim: list[float] | None = None
        context: list[float] | None = None
        t0 = 0.0
        for cue in self.sp.events[start:]:
            subject = self._subject(cue.ev)
            if aim is None:
                if subject is not None:
                    aim, t0, context = subject, cue.t, cue.ev.get("frame")
            else:
                if cue.t - t0 > GROUP or cue.ev.get("before"):
                    break
                if subject is not None:
                    both = _union(aim, subject)
                    if self._fit(both, self.margin) < self.shape.least:
                        break
                    aim = both
                    if context and cue.ev.get("frame"):
                        context = _union(context, cue.ev["frame"])
            if cue.ev.get("navigated"):
                break
        return (aim, context, t0) if aim is not None else None

    def _column(self, box: list[float] | None) -> Rect:
        """A narrow film's widest look at the page: the window's whole height, around box."""
        if box is not None:
            return self._zoom_rect(box, 1.0)
        x = min(max(0.0, PAGE_MIDDLE - self.home_w / 2), VW - self.home_w)
        return (x, 0.0, self.home_w, self.home_h)

    def _follow_narrow(self) -> None:
        """A narrow film's camera stands close (the film is watched on a phone) and goes from
        each step's subject to the next. It is in place before a click or a typed word; a
        ring, which stays for a while, it may reach a little late, so that it does not leave
        the step before too soon. A subject too wide to read whole, it travels along. A scene
        opens on the page's whole height, so the viewer sees where they are, and then moves in."""
        start, events = self.sp.start, self.sp.events
        first = self._aim(0)
        if first is None:
            self.cameras = [(start - 1, self._column(None), 0.0)]
        else:
            rect, _ = self._shots(first[0], first[1])
            if first[2] - POINTER_MOVE - CAMERA_MOVE < start + OPENING + CAMERA_MOVE:
                self.cameras = [(start - 1, rect, 0.0)]
            else:
                self.cameras = [(start - 1, self._column(first[0]), 0.0)]
                self._move_camera(start + OPENING, rect)
        held = start  # the camera stays with the step before until then
        for i, cue in enumerate(events):
            ev, t = cue.ev, cue.t
            subject = self._subject(ev)
            if subject is not None:
                if not _inside(subject, self.cameras[-1][1], slack=-8):
                    aim = self._aim(i)
                    assert aim is not None
                    rect, end = self._shots(aim[0], aim[1])
                    if ev["do"] == "zoom":
                        begin, by = t, t + CAMERA_MOVE
                    else:
                        # A step after a scroll: the camera is on its way before the page moves.
                        begin = t - POINTER_MOVE - CAMERA_MOVE - (0.35 if ev.get("before") else 0.0)
                        by = t + LATE if ev["do"] == "ring" else t
                    self._move_camera(max(begin, held), rect, by=by)
                    if end is not None:
                        held = max(held, self._travel(i, end, max(by, t + LATE)))
                stays = typing_time(ev.get("text", "")) + 0.3 if ev["do"] == "type" else 0.35
                held = max(held, t + (CAMERA_MOVE if ev["do"] == "zoom" else stays))
            if ev.get("navigated"):
                # Another page: the camera is at its first subject from its first picture.
                shown = cue.t + (typing_time(ev.get("text", "")) if ev["do"] == "type" else 0.12)
                nxt = self._aim(i + 1)
                where = self._shots(nxt[0], nxt[1])[0] if nxt else self._column(None)
                self._move_camera(shown, where, cut=True)
                held = shown

    def _travel(self, i: int, end: Rect, after: float) -> float:
        """The camera travels along the subject of step i to `end`, once the step has been
        seen, if there is time before the next step needs it; returns when it is done (0 if
        it does not travel)."""
        last_t, last, took = self.cameras[-1]
        begin = max(after, last_t + took) + 0.4
        nxt = next((c.t for c in self.sp.events[i + 1 :] if self._subject(c.ev) is not None), self.sp.end)
        free = nxt - POINTER_MOVE - CAMERA_MOVE - begin
        want = math.hypot(end[0] - last[0], end[1] - last[1]) / PAN_SPEED
        took = min(max(want, PAN_LEAST), PAN_MOST, free)
        if took < PAN_LEAST or end == last:
            return 0.0
        self.cameras.append((begin, end, took))
        return begin + took

    def _must_show(self, ev: dict[str, Any]) -> list[float] | None:
        """The part of a step's subject that has to be on screen when it happens: all of it,
        or, in a narrow film, the start of one that is too wide to read whole."""
        subject = self._subject(ev)
        if subject is None or not self.narrow or self._fit(subject, self.margin) >= self.shape.least:
            return subject
        w = self.home_w / self.shape.pan - 2 * self.margin
        h = self.home_h / self.shape.pan - 2 * self.margin
        return [subject[0], subject[1], min(subject[2], w), min(subject[3], h)]

    def framing_problems(self) -> list[str]:
        """Steps whose target (with its label) is not wholly on screen when it happens, and rings
        around something nobody can see."""
        problems = []
        for cue in self.sp.events:
            ev = cue.ev
            box = ev.get("box")
            if ev["do"] == "ring" and box and min(box[2], box[3]) < RING_LEAST:
                problems.append(
                    f"{self.sp.scene.id}: step {ev.get('step')} (ring) marks something too small to see"
                )
            frame = self._must_show(ev)
            if not frame or (ev["do"] not in POINTER and ev["do"] not in ("ring", "zoom")):
                continue
            at = cue.t + (CAMERA_MOVE if ev["do"] == "zoom" else 0.0)
            seen = _inside(frame, self.camera(at), slack=2)
            if self.narrow and ev["do"] == "ring" and not seen:
                seen = _inside(frame, self.camera(cue.t + LATE), slack=2)
            if not seen:
                problems.append(
                    f"{self.sp.scene.id}: step {ev.get('step')} ({ev['do']}) is cut off by the camera"
                )
        return problems

    def caption_room(self, t: float) -> float:
        """1, or less while a step works near the bottom of the screen, where the caption sits,
        for as long as the narrator is still on that step's line or its ring is shown. A
        caption that would come for a moment only, between two such steps or before the scene
        ends, stays away: it read as a blink (two in five app scenes had one)."""
        if self._away is None:
            self._away = self._caption_away()
        room = 1.0
        for since, until in self._away:
            if since < t < until:
                room = min(room, 1 - ease(min(t - since, until - t) / CAPTION_FADE))
        return room

    def _caption_away(self) -> list[tuple[float, float]]:
        """The stretches of the scene without its caption."""
        sp = self.sp
        first = sp.start + (CHAPTER_SHOWN + 0.1 if sp.first_in_chapter else 0.5)
        last = sp.end - 0.6
        # It is about the page the scene opens on and goes with it. When that page leaves
        # before the caption could be read, it is about the page that comes.
        if self.leave is not None:
            if self.leave - first < CAPTION_LEAST:
                first = max(first, self.leave + SWAP)
            else:
                last = min(last, self.leave)
        n = max(1, math.ceil((sp.end - sp.start) / 0.05))
        times = [sp.start + (sp.end - sp.start) * i / n for i in range(n + 1)]
        shown = [first <= t <= last and not self._foot_busy(t) for t in times]
        away: list[tuple[float, float]] = []
        since = sp.start - 1.0
        i = 0
        while i < len(shown):
            if not shown[i]:
                i += 1
                continue
            k = i
            while k + 1 < len(shown) and shown[k + 1]:
                k += 1
            if times[k] - times[i] >= CAPTION_LEAST:
                away.append((since, times[i] + CAPTION_FADE))
                since = times[k] - CAPTION_FADE
            i = k + 1
        away.append((since, sp.end + 1.0))
        return away

    def _foot_busy(self, t: float) -> bool:
        """Whether a step's target stands where the caption would, while it is spoken of."""
        if self.shape.band is not None:
            return False  # the caption has its own band, clear of the picture
        rect = self.camera(t)
        steps = [c for c in self.sp.events if c.ev.get("frame") or c.ev.get("box")]
        for i, cue in enumerate(steps):
            box = cue.ev.get("frame") or cue.ev["box"]
            since, until = cue.t - 1.4, cue.t + 1.8
            n = cue.ev.get("line")
            if n is not None and n < len(self.sp.lines):
                # The line is about this target until it ends, or the next step takes over.
                spoken = self.sp.lines[n].start + self.sp.lines[n].dur
                then = steps[i + 1].t if i + 1 < len(steps) else spoken
                until = max(until, min(spoken, then))
            if cue.ev["do"] == "ring":
                until = max(until, self.ring_end(cue.t) + CAPTION_FADE)
            _, bottom = self._to_view((box[0], box[1] + box[3]), rect)
            if since < t < until and bottom > (self.shape.h - 170) * self.px:
                return True
        return False

    def camera(self, t: float) -> Rect:
        cur = self.cameras[0][1]
        for i, (tc, rect, took) in enumerate(self.cameras[1:], start=1):
            if t < tc:
                break
            prev = cur if i == 1 else self.cameras[i - 1][1]
            k = ease((t - tc) / took) if took else 1.0
            cur = lerp(prev, rect, k) if k < 1 else rect
        return cur

    def _to_view(self, p: tuple[float, float], rect: Rect) -> tuple[float, float]:
        """A point of the window, in the picture's film pixels. Parts of a pixel count: a ring
        or pointer on whole pixels would tremble against the page while the camera moves."""
        k = self.size[0] / rect[2]
        return (p[0] - rect[0]) * k, (p[1] - rect[1]) * k

    def picture(self, t: float, rect: Rect) -> np.ndarray:
        idx = 0
        for i, (tp, _) in enumerate(self.pictures):
            if t >= tp:
                idx = i
        path = str(self.dir / self.pictures[idx][1])
        img = _view(path, rect, self.dsf, self.size)
        tp = self.pictures[idx][0]
        if idx > 0 and t - tp < SWAP and self.pictures[idx][1] not in self.cuts:
            prev = _view(str(self.dir / self.pictures[idx - 1][1]), rect, self.dsf, self.size)
            k = ease((t - tp) / SWAP)
            return cv2.addWeighted(prev, 1 - k, img, k, 0)
        return img.copy()

    def pointer(self, t: float) -> tuple[float, float]:
        pos = self.pointer_start
        for t0, t1, to in self.moves:
            if t < t0:
                break
            k = ease((t - t0) / max(0.01, t1 - t0))
            pos = lerp(pos, to, k) if k < 1 else to
        return pos

    def draw(self, t: float) -> np.ndarray:
        """The scene's picture at t (the whole frame in the wide film), with the ring, ripple
        and pointer on it."""
        rect = self.camera(t)
        frame = self.picture(t, rect)
        px = self.px
        k = self.size[0] / rect[2]
        for tr, box in self.rings:
            gone = self.ring_end(tr)
            if tr <= t < gone:
                a = ease((t - tr) / 0.3) * (1 - ease((t - gone + 0.5) / 0.5))
                top, right, bottom, left = self.ring_gap(tr, box)
                x, y = self._to_view((box[0] - left, box[1] - top), rect)
                x2, y2 = self._to_view((box[0] + box[2] + right, box[1] + box[3] + bottom), rect)
                th = max(4 * px, int(2.4 * k))
                # Only the ring's own patch of the picture is blended, not the whole frame.
                x0, y0 = max(0, int(x) - th), max(0, int(y) - th)
                x1, y1 = min(frame.shape[1], int(x2) + th + 1), min(frame.shape[0], int(y2) + th + 1)
                if x0 < x1 and y0 < y1:
                    patch = frame[y0:y1, x0:x1]
                    overlay = patch.copy()
                    r = int(min(28 * px, (y2 - y) / 2))
                    _rounded(overlay, (x - x0, y - y0, x2 - x0, y2 - y0), r, GOLD, th)
                    cv2.addWeighted(overlay, a, patch, 1 - a, 0, patch)
        for tr, p in self.ripples:
            if tr <= t < tr + 0.55:
                q = (t - tr) / 0.55
                fx, fy = self._to_view(p, rect)
                cx, cy = round(fx), round(fy)
                big = int((10 + 40 * ease(q)) * px)
                x0, y0 = max(0, cx - big - 6 * px), max(0, cy - big - 6 * px)
                x1 = min(frame.shape[1], cx + big + 6 * px)
                y1 = min(frame.shape[0], cy + big + 6 * px)
                if x0 < x1 and y0 < y1:
                    patch = frame[y0:y1, x0:x1]
                    overlay = patch.copy()
                    c = (cx - x0, cy - y0)
                    cv2.circle(overlay, c, big, GREEN, 4 * px, cv2.LINE_AA)
                    cv2.circle(overlay, c, int((6 + 16 * ease(q)) * px), (255, 255, 255), -1, cv2.LINE_AA)
                    a = 0.75 * (1 - q)
                    cv2.addWeighted(overlay, a, patch, 1 - a, 0, patch)
        if self.has_pointer:
            x, y = self._to_view(self.pointer(t), rect)
            press = any(tr - 0.05 <= t < tr + 0.12 for tr, _ in self.ripples)
            left, top = x - 4 * px, y - 2 * px
            sprite = _moved(_pointer_sprite((40 if press else 44) * px), left % 1, top % 1)
            _over(frame, sprite, math.floor(left), math.floor(top))
        return frame


def _moved(rgba: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """A sprite moved by part of a pixel, with one row and column of room for it."""
    h, w = rgba.shape[:2]
    m = np.array([[1, 0, dx], [0, 1, dy]], np.float32)
    return cv2.warpAffine(rgba, m, (w + 1, h + 1), flags=cv2.INTER_LINEAR)


# OpenCV draws at parts of a pixel when its points are whole numbers of 1/16 of one.
_PART = 4


def _rounded(
    img: np.ndarray, box: tuple[float, float, float, float], r: int, color: tuple[int, int, int], th: int
) -> None:
    r = int(max(2, min(r, (box[2] - box[0]) // 2, (box[3] - box[1]) // 2))) << _PART
    x1, y1, x2, y2 = (round(v * (1 << _PART)) for v in box)
    for a, b in (
        ((x1 + r, y1), (x2 - r, y1)),
        ((x1 + r, y2), (x2 - r, y2)),
        ((x1, y1 + r), (x1, y2 - r)),
        ((x2, y1 + r), (x2, y2 - r)),
    ):
        cv2.line(img, a, b, color, th, cv2.LINE_AA, _PART)
    for cx, cy, a0 in (
        (x1 + r, y1 + r, 180),
        (x2 - r, y1 + r, 270),
        (x2 - r, y2 - r, 0),
        (x1 + r, y2 - r, 90),
    ):
        cv2.ellipse(img, (cx, cy), (r, r), a0, 0, 90, color, th, cv2.LINE_AA, _PART)


@lru_cache(maxsize=4)
def _corner(r: int) -> np.ndarray:
    """How much of the picture shows in its top left corner: 1 inside the rounding, 0 outside."""
    s = 4
    big = np.zeros((r * s, r * s), np.uint8)
    cv2.circle(big, (r * s, r * s), r * s, 255, -1, cv2.LINE_AA)
    small = cv2.resize(big, (r, r), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    return np.asarray(small[:, :, None], np.float32)


def _place(dst: np.ndarray, img: np.ndarray, x: int, y: int, r: int) -> None:
    """Puts img on dst at (x, y) with rounded corners (dst shows through outside them)."""
    h, w = img.shape[:2]
    if r <= 0:
        dst[y : y + h, x : x + w] = img
        return
    a = _corner(r)
    corners = (
        (slice(0, r), slice(0, r), a),
        (slice(0, r), slice(w - r, w), a[:, ::-1]),
        (slice(h - r, h), slice(0, r), a[::-1]),
        (slice(h - r, h), slice(w - r, w), a[::-1, ::-1]),
    )
    under = [dst[y : y + h, x : x + w][ys, xs].astype(np.float32) for ys, xs, _ in corners]
    dst[y : y + h, x : x + w] = img
    for (ys, xs, m), below in zip(corners, under, strict=True):
        patch = dst[y : y + h, x : x + w][ys, xs]
        patch[:] = (patch.astype(np.float32) * m + below * (1 - m)).astype(np.uint8)


class MotionScene:
    """A motion graphics scene: its clip (motion.mjs), filmed at the plan's own times.

    The clip holds every frame of the scene's busy stretches and only some of the calm ones
    (motion.mjs, `kept`); a calm frame that was not filmed is a blend of the two filmed ones
    around it, a fifth of a second apart at most, in which nothing moved but the slow light."""

    def __init__(self, sp: ScenePlan, clip: Path, size: tuple[int, int]):
        self.sp, self.clip, self.size = sp, clip, size
        info_path = Path(f"{clip}.json")
        info = json.loads(info_path.read_text()) if info_path.exists() else {}
        # Which film frame each frame of the clip is; a clip without the list holds them all.
        self.kept: list[int] = info.get("kept") or []
        self.cap: Any = None
        self.at = -1  # the clip frame read last
        self.frames: dict[int, np.ndarray] = {}  # the last two clip frames read

    def _clip_frame(self, j: int) -> np.ndarray:
        if j in self.frames:
            return self.frames[j]
        if self.cap is None or j <= self.at:
            if self.cap is not None:
                self.cap.release()
            self.cap = cv2.VideoCapture(str(self.clip))
            if j:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, j)
            self.at = j - 1
        img: np.ndarray | None = None
        while self.at < j:
            ok, got = self.cap.read()
            if not ok:
                break  # past the clip's end: hold its last frame
            self.at += 1
            img = got
        if img is None:
            if not self.frames:
                raise RuntimeError(f"no frames in {self.clip}")
            return self.frames[max(self.frames)]
        if (img.shape[1], img.shape[0]) != self.size:
            img = cv2.resize(img, self.size, interpolation=cv2.INTER_AREA)
        self.frames = {k: v for k, v in self.frames.items() if k == self.at - 1}
        self.frames[self.at] = img
        return img

    def draw(self, t: float) -> np.ndarray:
        want = max(0, round((t - self.sp.start) * FPS))
        if not self.kept:
            return self._clip_frame(want)
        j = bisect_left(self.kept, want)
        if j >= len(self.kept):
            return self._clip_frame(len(self.kept) - 1)
        if self.kept[j] == want or j == 0:
            return self._clip_frame(j)
        a, b = self.kept[j - 1], self.kept[j]
        k = (want - a) / (b - a)
        before = self._clip_frame(j - 1)
        return cv2.addWeighted(before, 1 - k, self._clip_frame(j), k, 0)


class Film:
    def __init__(
        self,
        plan: Plan,
        rec_dir: Path | None,
        ov_dir: Path,
        layout: dict[str, Any],
        dsf: float = 2,
        motion_dir: Path | None = None,
        shape: str = "wide",
        px: int = 1,
    ):
        self.plan, self.ov, self.layout = plan, ov_dir, layout
        self.shape, self.px = SHAPES[shape], px
        self.size = (self.shape.w * px, self.shape.h * px)  # the film's frame, in its own pixels
        self.motions = {
            sp.scene.id: MotionScene(sp, motion_dir / f"{sp.scene.id}.mp4", self.size)
            for sp in plan.scenes
            if sp.scene.type == "motion" and motion_dir is not None
        }
        self.apps = {
            sp.scene.id: AppScene(sp, rec_dir, dsf, self.shape, px)
            for sp in plan.scenes
            if sp.scene.type == "app" and sp.rec is not None and rec_dir is not None
        }
        self.last: np.ndarray | None = None
        self._from: np.ndarray | None = None

    def _card(self, key: str, t0: float, t: float, reveal: list[float]) -> np.ndarray:
        px = self.px
        frame = _read(str(self.ov / f"{key}.png")).copy()
        pts_path = self.ov / f"{key}-points.png"
        if reveal and pts_path.exists():
            pts = _read(str(pts_path), alpha=True)
            for (x, y, w, h), tr in zip(self.layout.get(key, {}).get("points", []), reveal, strict=False):
                if t < tr:
                    continue
                k = ease((t - tr) / 0.5)
                crop = pts[max(0, y) * px : (y + h) * px, max(0, x) * px : (x + w) * px]
                _over(frame, crop, x * px, int((y + 34 * (1 - k)) * px), k)
        return frame

    def _pill(self, frame: np.ndarray, key: str, a: float) -> None:
        """A caption or chapter pill: centred, over the picture's foot in the wide film and in
        its own band in a narrow one."""
        p = self.ov / f"{key}.png"
        lay = self.layout.get(key)
        if a <= 0 or not lay or not p.exists():
            return
        x = (self.shape.w - lay["w"]) // 2
        band = self.shape.band
        y = self.shape.h - 48 - lay["h"] if band is None else band[0] + (band[1] - lay["h"]) // 2
        # (x, y) is the pill's own corner; its picture also holds the shadow around it.
        pad = int(lay.get("pad", 0))
        _over(frame, _read(str(p), alpha=True), (x - pad) * self.px, (y - pad) * self.px, a)

    def _app(self, sp: ScenePlan, t: float) -> np.ndarray:
        picture = self.apps[sp.scene.id].draw(t)
        if self.shape.band is None:
            return picture
        # A narrow film: the picture in its place on the backdrop, with rounded corners.
        frame = _read(str(self.ov / "backdrop.png")).copy()
        x, y = self.shape.view[0] * self.px, self.shape.view[1] * self.px
        _place(frame, picture, x, y, self.shape.radius * self.px)
        return frame

    def frame(self, t: float) -> np.ndarray:
        plan = self.plan
        if plan.intro_start <= t < plan.intro_end:
            return self._cross(self._card("title", plan.intro_start, t, []), t - plan.intro_start)
        if t >= plan.end_start:
            k = ease((t - plan.end_start) / 0.6)
            end = self._card("end", plan.end_start, t, [])
            if k < 1 and self.last is not None:
                return cv2.addWeighted(self.last, 1 - k, end, k, 0)
            return end
        sp = next(s for s in plan.scenes if s.start <= t < s.end)
        if sp.scene.type == "card":
            frame = self._card(f"card-{sp.scene.id}", sp.start, t, card_reveals(sp))
        elif sp.scene.id in self.motions:
            frame = self.motions[sp.scene.id].draw(t)
        elif sp.scene.id in self.apps:
            frame = self._app(sp, t)
            a = ease((t - sp.start - 0.5) / 0.4) * (1 - ease((t - sp.end + 0.6) / 0.4))
            a *= self.apps[sp.scene.id].caption_room(t)
            if sp.first_in_chapter:
                # The chapter pill speaks first; the caption follows once it has gone, so two
                # labels never stand one above the other (owner, 2026-12-20: "Some labels are
                # appearing twice").
                a *= ease((t - sp.start - CHAPTER_SHOWN - 0.1) / 0.4)
            self._pill(frame, f"cap-{sp.scene.id}", a)
        else:
            frame = np.full((self.size[1], self.size[0], 3), 245, np.uint8)
        # A card's own heading names its chapter, and a chapter pill on it ran into that
        # heading (and, cross-fading, into the title card's): the pill is for app scenes.
        if sp.first_in_chapter and sp.scene.type == "app":
            a = ease((t - sp.start - 0.3) / 0.4) * (1 - ease((t - sp.start - CHAPTER_SHOWN + 0.5) / 0.5))
            # Where the caption will sit: the caption waits until the chapter pill has gone.
            self._pill(frame, f"chapter-{sp.chapter}", a)
        return self._cross(frame, t - sp.start)

    def _cross(self, frame: np.ndarray, since: float) -> np.ndarray:
        """Cross-fades from wherever the film was when this scene, or the title, began."""
        if since < CROSS and self._from is not None:
            k = ease(since / CROSS)
            return cv2.addWeighted(self._from, 1 - k, frame, k, 0)
        return frame

    def render(self, out: Path, audio: Path, crf: int, preset: str = "slow") -> None:
        total = self.plan.total
        n = math.ceil(total * FPS)
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{self.size[0]}x{self.size[1]}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-i",
            str(audio),
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-x264-params",
            DARK,
            "-g",
            str(FPS * 10),
            "-vf",
            "scale=out_color_matrix=bt709:out_range=tv",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            *COLOUR,
            "-c:a",
            "aac",
            "-b:a",
            "128k" if self.px == 1 else "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        bounds = [s.start for s in self.plan.scenes] + [self.plan.end_start, self.plan.intro_start]
        self._from = None
        self.last = None
        for i in range(n):
            t = i / FPS
            if any(abs(t - b) < 0.5 / FPS for b in bounds):
                self._from = self.last
            frame = self.frame(t)
            proc.stdin.write(np.ascontiguousarray(frame).data)
            self.last = frame
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed for {out}")

    def still(self, t: float) -> np.ndarray:
        return self.frame(t)
