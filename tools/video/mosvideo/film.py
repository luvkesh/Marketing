"""Draws the film for one language from the recording, the overlays and the plan, and pipes
the frames to ffmpeg. The app pictures are the recorder's photographs; the camera, pointer,
click ripples, rings, captions and title cards are drawn here.
"""

from __future__ import annotations

import math
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from mosvideo.plan import POINTER, POINTER_MOVE, Plan, ScenePlan, card_reveals, typing_time

W, H, FPS = 1920, 1080, 30
VW, VH = 1600, 900  # the recorder's window in CSS pixels (16:9, like the film)
FULL = (0.0, 0.0, float(VW), float(VH))
CROSS = 0.4  # scene to scene
SWAP = 0.22  # picture to picture inside a scene
GREEN = (55, 90, 11)  # BGR of #0b5a37
GOLD = (60, 170, 227)  # BGR of #e3aa3c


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


def _pointer_sprite() -> np.ndarray:
    s = 4  # draw large, then shrink, for smooth edges
    size = 44
    img = np.zeros((size * s, size * s, 4), np.uint8)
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


POINTER_IMG = _pointer_sprite()


def _camera_matrix(rect: tuple[float, float, float, float], dsf: float) -> np.ndarray:
    rx, ry, rw, _ = rect
    k = W / rw
    return np.array([[k / dsf, 0, -rx * k], [0, k / dsf, -ry * k]], np.float32)


def _view(path: str, rect: tuple[float, float, float, float], dsf: float) -> np.ndarray:
    img = _read(path)
    if rect == FULL:
        return _full(path)
    return cv2.warpAffine(
        img, _camera_matrix(rect, dsf), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )


@lru_cache(maxsize=8)
def _full(path: str) -> np.ndarray:
    return cv2.resize(_read(path), (W, H), interpolation=cv2.INTER_AREA)


def _to_screen(p: tuple[float, float], rect: tuple[float, float, float, float]) -> tuple[int, int]:
    rx, ry, rw, _ = rect
    k = W / rw
    return int((p[0] - rx) * k), int((p[1] - ry) * k)


def _zoom_rect(box: list[float], scale: float) -> tuple[float, float, float, float]:
    # Never zoom so far that the target itself is cut: its whole box, with a margin, stays on
    # screen (owner, 2026-12-21, of a zoomed form: "The screen is not displaying the content").
    margin = 48
    scale = max(1.0, min(scale, VW / (box[2] + 2 * margin), VH / (box[3] + 2 * margin)))
    w, h = VW / scale, VH / scale
    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
    x = min(max(0.0, cx - w / 2), VW - w)
    y = min(max(0.0, cy - h / 2), VH - h)
    return (x, y, w, h)


def _union(a: list[float], b: list[float]) -> list[float]:
    x1, y1 = min(a[0], b[0]), min(a[1], b[1])
    x2, y2 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return [x1, y1, x2 - x1, y2 - y1]


def _inside(box: list[float], rect: tuple[float, float, float, float], slack: float = -24) -> bool:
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


class AppScene:
    """Everything that changes over time in a recorded scene, worked out once."""

    def __init__(self, sp: ScenePlan, rec_dir: Path, dsf: float):
        self.sp, self.dir, self.dsf = sp, rec_dir, dsf
        rec = sp.rec or {}
        self.pictures: list[tuple[float, str]] = [(sp.start - 1, rec.get("start", ""))]
        # When the camera starts to move, where to, and how long it takes (0 is a cut).
        self.cameras: list[tuple[float, tuple[float, float, float, float], float]] = [
            (sp.start - 1, FULL, 0.0)
        ]
        self.moves: list[tuple[float, float, tuple[float, float]]] = []  # t0, t1, to
        self.ripples: list[tuple[float, tuple[float, float]]] = []
        self.rings: list[tuple[float, list[float]]] = []
        self.pointer_start = (VW * 0.62, VH * 0.78)
        # When a step opens another page, the caption (about the page before) goes with it.
        self.leave: float | None = None
        # Pictures shown whole, without a cross-fade: typing shots, whose letters would blend
        # into ghosts in letter-spaced fields such as code boxes.
        self.cuts: set[str] = set()
        for cue in sp.events:
            ev, t = cue.ev, cue.t
            if ev.get("before"):
                self.pictures.append((t - POINTER_MOVE - 0.35, ev["before"]))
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
                    self.pictures.append((t + 0.1 + dur * (i + 1) / (len(shots) + 1), shot["file"]))
                    self.cuts.add(shot["file"])
                if ev.get("after"):
                    self.pictures.append((t + dur, ev["after"]))
                    self.cuts.add(ev["after"])
            elif ev.get("after"):
                self.pictures.append((t + 0.12, ev["after"]))
            if ev.get("after"):
                # The scene's last change of picture opens another page: the caption leaves.
                self.leave = self.pictures[-1][0] if ev.get("navigated") else None
            elif ev.get("navigated"):
                # The page changed during a step with no picture of its own (a wait after a
                # click): the caption leaves with the last picture taken.
                self.leave = max(tp for tp, _ in self.pictures)
            if ev["do"] == "ring" and box:
                self.rings.append((t, box))
        self.pictures.sort(key=lambda p: p[0])
        self.has_pointer = bool(self.moves)
        self._follow()

    def _move_camera(self, t: float, rect: tuple[float, float, float, float], cut: bool = False) -> None:
        last_t, last, took = self.cameras[-1]
        if rect == last:
            return
        self.cameras.append((max(t, last_t + took), rect, 0.0 if cut else CAMERA_MOVE))

    def _follow(self) -> None:
        """The camera: a zoom frames its target with its label and heading, and while zoomed
        in, the camera keeps every later step's target (and its label) in view. A scroll or
        another page brings the whole window back first, since the zoom was framed on the page
        as it was. The owner, 2026-12-21: zooms cut the main labels, and "the user cannot
        fully see what's being spoken about"."""
        zoomed: tuple[list[float], float] | None = None  # the frame zoomed on, and the scale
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
                    self._move_camera(t, _zoom_rect(frame, scale))
                    zoomed = (frame, scale)
            elif zoomed and frame and not _inside(frame, self.cameras[-1][1]):
                both = _union(zoomed[0], frame)
                self._move_camera(t - POINTER_MOVE - CAMERA_MOVE, _zoom_rect(both, zoomed[1]))
                zoomed = (both, zoomed[1])
            if ev.get("navigated") and zoomed:
                # Another page: it shows whole from its first picture.
                shown = cue.t + (typing_time(ev.get("text", "")) if ev["do"] == "type" else 0.12)
                self._move_camera(shown, FULL, cut=True)
                zoomed = None

    def framing_problems(self) -> list[str]:
        """Steps whose target (with its label) is not wholly on screen when it happens."""
        problems = []
        for cue in self.sp.events:
            ev = cue.ev
            frame = ev.get("frame") or ev.get("box")
            if not frame or (ev["do"] not in POINTER and ev["do"] not in ("ring", "zoom")):
                continue
            at = cue.t + (CAMERA_MOVE if ev["do"] == "zoom" else 0.0)
            if not _inside(frame, self.camera(at), slack=2):
                problems.append(
                    f"{self.sp.scene.id}: step {ev.get('step')} ({ev['do']}) is cut off by the camera"
                )
        return problems

    def caption_room(self, t: float) -> float:
        """1, or less while a step works near the bottom of the screen, where the caption sits."""
        rect = self.camera(t)
        room = 1.0
        if self.leave is not None and t > self.leave - 0.3:
            room = 1 - ease((t - self.leave + 0.3) / 0.3)
        for cue in self.sp.events:
            box = cue.ev.get("frame") or cue.ev.get("box")
            if not box:
                continue
            _, bottom = _to_screen((box[0], box[1] + box[3]), rect)
            if bottom > H - 170 and cue.t - 1.4 < t < cue.t + 1.8:
                room = min(room, 1 - ease(min(t - (cue.t - 1.4), (cue.t + 1.8) - t) / 0.35))
        return room

    def camera(self, t: float) -> tuple[float, float, float, float]:
        cur = self.cameras[0][1]
        for i, (tc, rect, took) in enumerate(self.cameras[1:], start=1):
            if t < tc:
                break
            prev = cur if i == 1 else self.cameras[i - 1][1]
            k = ease((t - tc) / took) if took else 1.0
            cur = lerp(prev, rect, k) if k < 1 else rect
        return cur

    def picture(self, t: float, rect: tuple[float, float, float, float]) -> np.ndarray:
        idx = 0
        for i, (tp, _) in enumerate(self.pictures):
            if t >= tp:
                idx = i
        path = str(self.dir / self.pictures[idx][1])
        img = _view(path, rect, self.dsf)
        tp = self.pictures[idx][0]
        if idx > 0 and t - tp < SWAP and self.pictures[idx][1] not in self.cuts:
            prev = _view(str(self.dir / self.pictures[idx - 1][1]), rect, self.dsf)
            k = ease((t - tp) / SWAP)
            img = cv2.addWeighted(prev, 1 - k, img, k, 0)
        return img

    def pointer(self, t: float) -> tuple[float, float]:
        pos = self.pointer_start
        for t0, t1, to in self.moves:
            if t < t0:
                break
            k = ease((t - t0) / max(0.01, t1 - t0))
            pos = lerp(pos, to, k) if k < 1 else to
        return pos

    def draw(self, t: float) -> np.ndarray:
        rect = self.camera(t)
        frame = self.picture(t, rect).copy()
        k = W / rect[2]
        for tr, box in self.rings:
            if tr <= t < tr + 2.4:
                a = ease((t - tr) / 0.3) * (1 - ease((t - tr - 1.9) / 0.5))
                x, y = _to_screen((box[0] - 10, box[1] - 10), rect)
                x2, y2 = _to_screen((box[0] + box[2] + 10, box[1] + box[3] + 10), rect)
                overlay = frame.copy()
                r = int(min(28, (y2 - y) / 2))
                _rounded(overlay, (x, y, x2, y2), r, GOLD, max(4, int(2.4 * k)))
                cv2.addWeighted(overlay, a, frame, 1 - a, 0, frame)
        for tr, p in self.ripples:
            if tr <= t < tr + 0.55:
                q = (t - tr) / 0.55
                c = _to_screen(p, rect)
                overlay = frame.copy()
                cv2.circle(overlay, c, int(10 + 40 * ease(q)), GREEN, 4, cv2.LINE_AA)
                cv2.circle(overlay, c, int(6 + 16 * ease(q)), (255, 255, 255), -1, cv2.LINE_AA)
                a = 0.75 * (1 - q)
                cv2.addWeighted(overlay, a, frame, 1 - a, 0, frame)
        if self.has_pointer:
            x, y = _to_screen(self.pointer(t), rect)
            press = any(tr - 0.05 <= t < tr + 0.12 for tr, _ in self.ripples)
            sprite = POINTER_IMG if not press else cv2.resize(POINTER_IMG, (40, 40))
            _over(frame, sprite, x - 4, y - 2)
        return frame


def _rounded(
    img: np.ndarray, box: tuple[int, int, int, int], r: int, color: tuple[int, int, int], th: int
) -> None:
    x1, y1, x2, y2 = box
    r = max(2, min(r, (x2 - x1) // 2, (y2 - y1) // 2))
    cv2.line(img, (x1 + r, y1), (x2 - r, y1), color, th, cv2.LINE_AA)
    cv2.line(img, (x1 + r, y2), (x2 - r, y2), color, th, cv2.LINE_AA)
    cv2.line(img, (x1, y1 + r), (x1, y2 - r), color, th, cv2.LINE_AA)
    cv2.line(img, (x2, y1 + r), (x2, y2 - r), color, th, cv2.LINE_AA)
    for cx, cy, a0 in (
        (x1 + r, y1 + r, 180),
        (x2 - r, y1 + r, 270),
        (x2 - r, y2 - r, 0),
        (x1 + r, y2 - r, 90),
    ):
        cv2.ellipse(img, (cx, cy), (r, r), a0, 0, 90, color, th, cv2.LINE_AA)


class MotionScene:
    """A motion graphics scene: its clip (motion.mjs), filmed at the plan's own times."""

    def __init__(self, sp: ScenePlan, clip: Path):
        self.sp, self.clip = sp, clip
        self.cap: Any = None
        self.at = -1
        self.frame: np.ndarray | None = None

    def draw(self, t: float) -> np.ndarray:
        want = max(0, round((t - self.sp.start) * FPS))
        if self.cap is None or want < self.at:
            if self.cap is not None:
                self.cap.release()
            self.cap = cv2.VideoCapture(str(self.clip))
            if want:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, want)
            self.at = want - 1
        while self.at < want:
            ok, img = self.cap.read()
            if not ok:
                break  # past the clip's end: hold its last frame
            self.at += 1
            self.frame = (
                img if img.shape[:2] == (H, W) else cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)
            )
        if self.frame is None:
            raise RuntimeError(f"no frames in {self.clip}")
        return self.frame


class Film:
    def __init__(
        self,
        plan: Plan,
        rec_dir: Path | None,
        ov_dir: Path,
        layout: dict[str, Any],
        dsf: float = 2,
        motion_dir: Path | None = None,
    ):
        self.plan, self.ov, self.layout = plan, ov_dir, layout
        self.motions = {
            sp.scene.id: MotionScene(sp, motion_dir / f"{sp.scene.id}.mp4")
            for sp in plan.scenes
            if sp.scene.type == "motion" and motion_dir is not None
        }
        self.apps = {
            sp.scene.id: AppScene(sp, rec_dir, dsf)
            for sp in plan.scenes
            if sp.scene.type == "app" and sp.rec is not None and rec_dir is not None
        }
        self.last: np.ndarray | None = None
        self._from: np.ndarray | None = None

    def _card(self, key: str, t0: float, t: float, reveal: list[float]) -> np.ndarray:
        frame = _read(str(self.ov / f"{key}.png")).copy()
        pts_path = self.ov / f"{key}-points.png"
        if reveal and pts_path.exists():
            pts = _read(str(pts_path), alpha=True)
            for (x, y, w, h), tr in zip(self.layout.get(key, {}).get("points", []), reveal, strict=False):
                if t < tr:
                    continue
                k = ease((t - tr) / 0.5)
                crop = pts[max(0, y) : y + h, max(0, x) : x + w]
                _over(frame, crop, x, int(y + 34 * (1 - k)), k)
        return frame

    def _pill(self, frame: np.ndarray, key: str, x: int, y: int, a: float) -> None:
        p = self.ov / f"{key}.png"
        if a > 0 and p.exists():
            # (x, y) is the pill's own corner; its picture also holds the shadow around it.
            pad = int(self.layout.get(key, {}).get("pad", 0))
            _over(frame, _read(str(p), alpha=True), x - pad, y - pad, a)

    def frame(self, t: float) -> np.ndarray:
        plan = self.plan
        if t < plan.intro_end:
            return self._card("title", 0.0, t, [])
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
            frame = self.apps[sp.scene.id].draw(t)
            a = ease((t - sp.start - 0.5) / 0.4) * (1 - ease((t - sp.end + 0.6) / 0.4))
            a *= self.apps[sp.scene.id].caption_room(t)
            if sp.first_in_chapter:
                # The chapter pill speaks first; the caption follows once it has gone, so two
                # labels never stand one above the other (owner, 2026-12-20: "Some labels are
                # appearing twice").
                a *= ease((t - sp.start - CHAPTER_SHOWN - 0.1) / 0.4)
            lay = self.layout.get(f"cap-{sp.scene.id}")
            if lay:
                self._pill(frame, f"cap-{sp.scene.id}", (W - lay["w"]) // 2, H - 48 - lay["h"], a)
        else:
            frame = np.full((H, W, 3), 245, np.uint8)
        # A card's own heading names its chapter, and a chapter pill on it ran into that
        # heading (and, cross-fading, into the title card's): the pill is for app scenes.
        if sp.first_in_chapter and sp.scene.type == "app":
            a = ease((t - sp.start - 0.3) / 0.4) * (1 - ease((t - sp.start - CHAPTER_SHOWN + 0.5) / 0.5))
            lay = self.layout.get(f"chapter-{sp.chapter}", {"w": 0, "h": 0})
            # Where the caption will sit: the caption waits until the chapter pill has gone.
            self._pill(frame, f"chapter-{sp.chapter}", (W - lay["w"]) // 2, H - 48 - lay["h"], a)
        # Cross-fade from wherever the film was when this scene began.
        start_frame = self._from
        if t - sp.start < CROSS and start_frame is not None:
            k = ease((t - sp.start) / CROSS)
            frame = cv2.addWeighted(start_frame, 1 - k, frame, k, 0)
        return frame

    def render(self, out: Path, audio: Path, crf: int) -> None:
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
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-i",
            str(audio),
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            str(crf),
            "-g",
            str(FPS * 10),
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        bounds = [s.start for s in self.plan.scenes] + [self.plan.end_start]
        self._from = None
        for i in range(n):
            t = i / FPS
            if any(abs(t - b) < 0.5 / FPS for b in bounds):
                self._from = self.last
            frame = self.frame(t)
            proc.stdin.write(frame.tobytes())
            self.last = frame
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed for {out}")

    def still(self, t: float) -> np.ndarray:
        return self.frame(t)
