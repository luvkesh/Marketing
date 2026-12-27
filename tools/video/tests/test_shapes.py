"""The 4K master and the vertical and square films: what a script may ask for, the close
camera of a narrow film's app scenes, and motion clips that hold only the frames they need."""

import argparse
import json
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from mosvideo import film
from mosvideo.build import (
    DSF,
    DSF_MASTER,
    FORMATS,
    _dsf,
    _has,
    _kept,
    _overlay_spec,
    _stands,
    batches,
    next_crf,
    stills_dir,
    wanted_formats,
)
from mosvideo.film import (
    CAPTION_LEAST,
    FPS,
    FULL,
    LATE,
    RING,
    SHAPES,
    VH,
    VW,
    AppScene,
    MotionScene,
    _inside,
    _on,
)
from mosvideo.plan import plan
from mosvideo.script import check, load

HERE = Path(__file__).resolve().parents[1]
SMOKE = (HERE / "examples/smoke.yaml").read_text(encoding="utf-8")
# The same script without its card scene: the narrow shapes have none.
NO_CARDS = re.sub(r"(?s)      - id: goals-card.*?(?=      - id: calendar)", "", SMOKE)


def _with_formats(src: str, formats: str, tmp_path: Path) -> Path:
    path = tmp_path / "smoke.yaml"
    path.write_text(src.replace("languages:", f"formats: {formats}\nlanguages:", 1), encoding="utf-8")
    return path


def _app(events: list[dict[str, object]], shape: str, tmp_path: Path, seconds: float = 6.0) -> AppScene:
    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [seconds] * len(s.say) for s in script.scenes()}
    rec = {"scenes": [{"id": "home", "type": "app", "start": "s1.png", "events": events}]}
    sp = next(s for s in plan(script, "en", durations, 1.5, rec).scenes if s.scene.id == "home")
    return AppScene(sp, tmp_path, 2, SHAPES[shape])


def test_a_script_asks_for_its_extra_formats(tmp_path: Path) -> None:
    path = _with_formats(NO_CARDS, "[uhd, vertical, square]", tmp_path)
    assert check(path) == []
    script = load(path)
    assert script.shapes() == ["wide", "tall", "square"]
    assert wanted_formats(script, "") == ["uhd", "vertical", "square"]
    assert wanted_formats(script, "none") == []
    assert wanted_formats(script, "uhd") == ["uhd"]
    with pytest.raises(ValueError, match="no format"):
        wanted_formats(script, "portrait")
    # A shape the script does not ask for was never looked at in that shape: not made. Nor is
    # a master of a script that does not ask for one (it was not recorded finely enough).
    assert wanted_formats(load(_with_formats(NO_CARDS, "[uhd]", tmp_path)), "uhd,vertical") == ["uhd"]
    assert wanted_formats(load(_with_formats(NO_CARDS, "[vertical]", tmp_path)), "uhd,vertical") == [
        "vertical"
    ]
    assert wanted_formats(load(HERE / "examples/smoke.yaml"), "uhd,vertical,square") == []
    assert load(HERE / "examples/smoke.yaml").shapes() == ["wide"]
    assert any("twice" in p for p in check(_with_formats(NO_CARDS, "[square, square]", tmp_path)))


def test_a_script_with_a_master_is_recorded_at_three_pixels_by_its_rehearsal_too(tmp_path: Path) -> None:
    # One helper names the sharpness for `build` and `rehearse`: a rehearsal's recording at
    # two pixels would be too coarse for the master its build draws from it.
    assert _dsf(load(_with_formats(NO_CARDS, "[uhd, vertical]", tmp_path))) == str(DSF_MASTER) == "3"
    assert _dsf(load(_with_formats(NO_CARDS, "[vertical, square]", tmp_path))) == str(DSF) == "2"
    assert _dsf(load(HERE / "examples/smoke.yaml")) == "2"
    source = (HERE / "mosvideo/build.py").read_text(encoding="utf-8")
    assert source.count('"--dsf", _dsf(script)') == 2


def test_a_script_with_card_scenes_cannot_ask_for_the_narrow_shapes(tmp_path: Path) -> None:
    assert check(_with_formats(SMOKE, "[uhd]", tmp_path)) == []  # the master is the same film, cards and all
    assert any("card scenes" in p for p in check(_with_formats(SMOKE, "[vertical]", tmp_path)))


def test_every_format_has_a_shape_and_its_own_file_name() -> None:
    assert {shape for shape, *_ in FORMATS.values()} <= set(SHAPES)
    assert len({suffix for _, _, suffix, *_ in FORMATS.values()}) == len(FORMATS)
    assert FORMATS["uhd"][:2] == ("wide", 2)  # 3840 x 2160
    assert (SHAPES["tall"].w, SHAPES["tall"].h) == (1080, 1920)
    assert (SHAPES["square"].w, SHAPES["square"].h) == (1080, 1080)
    for shape in SHAPES.values():
        x, y, w, h = shape.view
        assert x >= 0 and y >= 0 and x + w <= shape.w and y + h <= shape.h
        if shape.band:  # the caption's band and the picture do not meet
            top, tall = shape.band
            assert top + tall <= y or top >= y + h
    # The tall film keeps its picture and caption clear of what social apps draw over it.
    top, _ = SHAPES["tall"].band or (0, 0)
    assert top >= 220 and SHAPES["tall"].view[1] + SHAPES["tall"].view[3] <= 1920 - 330


def test_the_layout_and_its_check_stand_in_the_same_part_of_the_frame() -> None:
    """What `balance` centres a scene in (motion.js) is what the filmer measures it in (motion.mjs)."""
    frames = [
        re.search(r"const FRAME = (\{.*?\});", (HERE / f).read_text(encoding="utf-8"))
        for f in ("motion/motion.js", "motion.mjs")
    ]
    assert frames[0] and frames[1] and frames[0][1] == frames[1][1]
    for name, shape in SHAPES.items():
        lo, hi = json.loads(re.search(rf"{name}: (\[\d+, \d+\])", frames[0][1])[1])  # type: ignore[index]
        assert 0 <= lo < hi <= shape.h


def test_a_narrow_film_has_a_backdrop_and_keeps_the_wide_films_folders(tmp_path: Path) -> None:
    script = load(HERE / "examples/smoke.yaml")
    wide = _overlay_spec(script, "en")
    assert wide["shape"] == "wide" and all(i["kind"] != "backdrop" for i in wide["items"])
    tall = _overlay_spec(script, "en", "tall")
    assert tall["view"] == list(SHAPES["tall"].view) and tall["radius"] == SHAPES["tall"].radius
    assert any(i["kind"] == "backdrop" for i in tall["items"])
    assert _overlay_spec(script, "en", "wide", 2)["px"] == 2
    assert stills_dir(tmp_path, "en", "wide") == tmp_path / "en" / "stills"
    assert stills_dir(tmp_path, "hi", "tall") == tmp_path / "hi" / "stills-tall"


@pytest.mark.parametrize("shape", ["tall", "square"])
def test_a_narrow_film_stands_close_and_goes_from_step_to_step(shape: str, tmp_path: Path) -> None:
    field, button, link = [320, 420, 300, 40], [330, 700, 120, 40], [1300, 200, 140, 24]
    app = _app(
        [
            {"step": 0, "do": "ring", "line": 0, "box": field, "frame": [320, 380, 300, 80]},
            {"step": 1, "do": "click", "line": 1, "box": button},
            {"step": 2, "do": "ring", "line": 1, "box": link},
        ],
        shape,
        tmp_path,
    )
    ring, click, far = app.sp.events
    assert app.narrow and app.framing_problems() == []
    # Close enough to read on a phone, with the field's label in view.
    near = app.camera(ring.t)
    assert _inside([320, 380, 300, 80], near, slack=0) and near[2] < app.home_w / 1.2
    # It is at a click before the click, and reaches a ring while the ring still shows.
    assert _inside(button, app.camera(click.t), slack=0)
    assert _inside(link, app.camera(far.t + LATE), slack=0)
    # It never looks past the window's edges.
    for _, (x, y, w, h), _ in app.cameras:
        assert x >= 0 and y >= 0 and x + w <= VW + 0.01 and y + h <= VH + 0.01


def test_a_narrow_scene_opens_on_the_whole_page_when_its_first_step_comes_later(tmp_path: Path) -> None:
    button = [330, 700, 120, 40]
    app = _app([{"step": 0, "do": "click", "line": 1, "box": button}], "tall", tmp_path)
    (click,) = app.sp.events
    opening = app.camera(app.sp.start)
    assert opening[3] == pytest.approx(VH) and _inside(button, opening, slack=0)
    assert app.camera(click.t)[3] < VH / 1.2 and app.framing_problems() == []


def test_a_narrow_film_travels_along_a_target_too_wide_to_read_whole(tmp_path: Path) -> None:
    line = [300, 400, 1000, 24]
    app = _app([{"step": 0, "do": "ring", "line": 0, "box": line}], "tall", tmp_path, seconds=8.0)
    (ring,) = app.sp.events
    assert app.framing_problems() == []
    first, last = app.camera(ring.t + LATE), app.cameras[-1][1]
    # Its start is on screen when the ring appears, its end when the camera has travelled.
    assert first[0] <= line[0] and first[2] == pytest.approx(app.home_w / SHAPES["tall"].pan)
    assert last[0] > first[0] and last[0] + last[2] >= line[0] + line[2]
    assert app.cameras[-1][2] > 1.0  # a slow move, not a jump


def test_a_narrow_film_stays_with_the_words_of_a_target_as_wide_as_the_page(tmp_path: Path) -> None:
    heading, words = [300, 400, 1000, 32], [300, 404, 220, 24]
    ring = {"step": 0, "do": "ring", "line": 0, "box": heading, "words": words}
    app = _app([ring], "tall", tmp_path, seconds=8.0)
    assert app.framing_problems() == []
    # The heading runs on empty to the edge of the page: the camera does not follow it there.
    seen = [app.camera(app.sp.events[0].t + LATE + s / 2) for s in range(12)]
    assert all(_inside(words, view, slack=0) for view in seen)
    # A target that is near enough to read whole is framed whole, words or not.
    small = {"step": 0, "do": "ring", "line": 0, "box": [320, 420, 200, 40], "words": [330, 430, 40, 20]}
    assert _app([small], "tall", tmp_path)._subject(small) == [320, 420, 200, 40]


def test_the_wide_film_still_shows_the_whole_window(tmp_path: Path) -> None:
    app = _app([{"step": 0, "do": "ring", "line": 0, "box": [1300, 200, 140, 24]}], "wide", tmp_path)
    assert not app.narrow and app.cameras == [(app.sp.start - 1, FULL, 0.0)]


def test_a_caption_stays_away_while_the_narrator_talks_about_what_it_would_cover(tmp_path: Path) -> None:
    low, high = [320, 820, 300, 40], [320, 200, 300, 40]
    app = _app(
        [
            {"step": 0, "do": "ring", "line": 0, "box": low},
            {"step": 1, "do": "ring", "line": 1, "box": high},
        ],
        "wide",
        tmp_path,
    )
    first, second = app.sp.lines[0], app.sp.lines[1]
    ring = app.sp.events[0]
    assert app.caption_room(ring.t + 1) == 0
    # Long after the ring itself has gone, and still on the same line.
    assert first.start + first.dur - 1 > ring.t + 2.4
    assert app.caption_room(first.start + first.dur - 1) == 0
    assert app.caption_room(second.start + second.dur - 0.5) == 1


def test_a_caption_comes_back_after_the_ring_and_not_for_a_moment(tmp_path: Path) -> None:
    low, high = [320, 820, 300, 40], [320, 200, 300, 40]
    first = {"step": 0, "do": "ring", "line": 0, "box": low}
    app = _app([first, {"step": 1, "do": "ring", "line": 1, "box": high}], "wide", tmp_path, seconds=1.8)
    ring, line = app.sp.events[0], app.sp.lines[0]
    assert ring.t + RING > line.start + line.dur  # the ring outlasts the words about it
    assert app.caption_room(ring.t + RING - 0.05) == 0
    # A step at the end of a scene: the caption does not come back only to leave again.
    app = _app([{"step": 0, "do": "ring", "line": 1, "box": low}], "wide", tmp_path, seconds=1.8)
    ring = app.sp.events[0]
    assert app.sp.end - (ring.t + RING) < 2.0
    seen = [app.caption_room(ring.t + s / 10) for s in range(int((app.sp.end - ring.t) * 10))]
    assert max(seen) == 0


def test_a_caption_never_blinks_between_two_steps(tmp_path: Path) -> None:
    """Two fields at the foot of a form, one after the other: the caption came for a fifth of a
    second between them."""
    low = [320, 820, 300, 40]
    steps = [{"step": n, "do": "click", "line": n, "box": low} for n in range(2)]
    app = _app(steps, "wide", tmp_path)
    for since, until in _shown(app):
        assert until - since >= CAPTION_LEAST


def test_a_caption_waits_for_the_page_a_scene_opens(tmp_path: Path) -> None:
    """A scene that opens another page with its first step never showed its caption at all."""
    high = [320, 200, 300, 40]
    opens = {"step": 0, "do": "click", "line": 0, "box": high, "after": "s1.png", "navigated": True}
    app = _app([opens], "wide", tmp_path)
    assert app.leave is not None and app.leave - app.sp.start < CAPTION_LEAST
    (since, _), *_ = _shown(app)
    assert since >= app.leave
    # One that leaves its page later: the caption is about that page, and goes with it.
    app = _app([{**opens, "line": 1}], "wide", tmp_path)
    assert app.leave is not None and app.leave - app.sp.start > CAPTION_LEAST + 1
    assert all(until <= app.leave + 0.1 for _, until in _shown(app))


def _shown(app: AppScene) -> list[tuple[float, float]]:
    """When the scene's caption is on screen, to a twentieth of a second."""
    times = [app.sp.start + n / 20 for n in range(int((app.sp.end - app.sp.start) * 20))]
    spans: list[tuple[float, float]] = []
    for t in times:
        if app.caption_room(t) > 0.5:
            spans = (
                [*spans[:-1], (spans[-1][0], t)] if spans and t - spans[-1][1] < 0.06 else [*spans, (t, t)]
            )
    return spans


def _clip(path: Path, levels: list[int], kept: list[int] | None) -> None:
    out = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), FPS, (64, 36))
    for level in levels:
        out.write(np.full((36, 64, 3), level, np.uint8))
    out.release()
    if kept is not None:
        Path(f"{path}.json").write_text(json.dumps({"frames": kept[-1] + 1, "kept": kept, "problems": []}))


def _scene(tmp_path: Path, levels: list[int], kept: list[int] | None) -> MotionScene:
    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [3.0] * len(s.say) for s in script.scenes()}
    sp = plan(script, "en", durations, 1.5, None).scenes[0]
    _clip(tmp_path / "clip.mp4", levels, kept)
    return MotionScene(sp, tmp_path / "clip.mp4", (64, 36))


def test_a_motion_clip_that_kept_some_frames_is_blended_between_them(tmp_path: Path) -> None:
    scene = _scene(tmp_path, [20, 80, 200], [0, 6, 12])
    start = scene.sp.start

    def level(frame: int) -> float:
        return float(scene.draw(start + frame / FPS).mean())

    assert level(0) == pytest.approx(20, abs=4)
    assert level(6) == pytest.approx(80, abs=4)
    assert level(3) == pytest.approx(50, abs=4)  # half way between the two around it
    assert level(9) == pytest.approx(140, abs=5)
    assert level(12) == pytest.approx(200, abs=4)
    assert level(40) == pytest.approx(200, abs=4)  # past the end: the last frame holds
    assert level(3) == pytest.approx(50, abs=4)  # and a film may be drawn from the start again


def test_a_motion_clip_without_the_list_holds_every_frame(tmp_path: Path) -> None:
    scene = _scene(tmp_path, [20, 80, 200], None)
    assert float(scene.draw(scene.sp.start + 1 / FPS).mean()) == pytest.approx(80, abs=4)


def test_a_ring_goes_when_the_page_moves_under_it(tmp_path: Path) -> None:
    near = {"step": 1, "do": "ring", "line": 0, "box": [300, 500, 200, 40]}
    events = [{"step": 0, "do": "ring", "line": 0, "box": [300, 300, 120, 40]}, near]
    still = _app(events, "wide", tmp_path)
    t = still.rings[0][0]
    assert still.ring_end(t) == pytest.approx(t + RING)
    # The second step needs a scroll: its scrolled page shows while the first ring is still up.
    scrolled = _app([events[0], {**near, "before": "s2.png"}], "wide", tmp_path)
    moved, then = scrolled.pictures[-1][0], scrolled.rings[1][0]
    assert (t + then) / 2 - 0.01 <= moved < min(then, t + RING) and scrolled.ring_end(
        scrolled.rings[0][0]
    ) == moved
    # A picture of the same page (a box ticked) leaves the ring alone.
    ticked = {"step": 1, "do": "click", "line": 0, "box": [300, 500, 200, 40], "after": "s2.png"}
    assert _app([events[0], ticked], "wide", tmp_path).ring_end(t) == pytest.approx(t + RING)


def test_a_ring_that_waits_for_a_word_takes_over_from_the_one_before(tmp_path: Path) -> None:
    """Four choices named one after another: one ring at a time, on the one being named."""
    line = next(s for s in load(HERE / "examples/smoke.yaml").scenes() if s.id == "home").say[0]
    word = {"en": line.texts()["en"].split()[2]}
    first = {"step": 0, "do": "ring", "line": 0, "box": [300, 300, 120, 40]}
    named = {"step": 1, "do": "ring", "line": 0, "word": word, "box": [300, 500, 200, 40]}
    app = _app([first, named], "wide", tmp_path, seconds=4.0)
    (one, _), (two, _) = app.rings
    assert one < two < one + RING
    assert app.ring_end(one) == two
    assert app.ring_end(two) == pytest.approx(two + RING)


def test_a_ring_around_words_kept_for_screen_readers_is_refused(tmp_path: Path) -> None:
    hidden = {"step": 0, "do": "ring", "line": 0, "box": [300, 300, 1, 1]}
    assert any("too small to see" in p for p in _app([hidden], "wide", tmp_path).framing_problems())
    seen = {**hidden, "box": [300, 300, 120, 20]}
    assert _app([seen], "wide", tmp_path).framing_problems() == []


def test_pictures_are_shown_in_the_order_they_were_taken(tmp_path: Path) -> None:
    # A click, then at once a step that needed a scroll: its scrolled page ("before") may not
    # show ahead of the click's own picture, or that picture would replace it for good.
    app = _app(
        [
            {"step": 0, "do": "click", "line": 0, "box": [300, 300, 120, 40], "after": "s2.png"},
            {"step": 1, "do": "ring", "line": 0, "box": [300, 500, 200, 40], "before": "s3.png"},
            {
                "step": 2,
                "do": "type",
                "line": 1,
                "box": [300, 600, 300, 40],
                "text": "Pune",
                "after": "s6.png",
                "typing": [{"file": "s4.png"}, {"file": "s5.png"}],
            },
        ],
        "wide",
        tmp_path,
    )
    assert [name for _, name in app.pictures] == ["s1.png", "s2.png", "s3.png", "s4.png", "s5.png", "s6.png"]
    times = [t for t, _ in app.pictures]
    assert times == sorted(times) and len(set(times)) == len(times)
    click = app.sp.events[0]
    assert times[1] == pytest.approx(click.t + 0.12) and times[2] >= times[1] + 0.22  # the fade has ended


def test_a_film_over_its_size_cap_goes_up_only_as_far_as_it_needs() -> None:
    assert next_crf(22, 1.06, 26) == 23  # six per cent over: one step
    assert next_crf(22, 1.30, 26) == 25  # x264 halves the size about every six steps
    assert next_crf(26, 2.5, 32) == 32  # never past the highest
    assert next_crf(25, 1.001, 26) == 26


def test_the_scripts_to_draw_are_shared_out_between_jobs_by_how_long_they_take(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def job(name: str, minutes: int) -> dict[str, object]:
        return {"id": name, "fingerprint": "f", "minutes": minutes}

    one = {"shard": "1", "build": [job("a", 100), job("b", 40), job("c", 40), job("d", 40)], "failed": ["x"]}
    two = {"shard": "2", "build": [job("e", 40)], "failed": []}
    none = {"shard": "3", "build": [], "failed": []}
    for name, data in (("1", one), ("2", two), ("3", none)):
        (tmp_path / f"todo-{name}.json").write_text(json.dumps(data))
    assert batches(sorted(tmp_path.glob("todo-*.json")), 110) == 0
    assert json.loads(capsys.readouterr().out) == {
        "include": [
            {"name": "1-1", "shard": "1", "ids": "a"},  # a long one fills a job by itself
            {"name": "1-2", "shard": "1", "ids": "b c"},
            {"name": "1-3", "shard": "1", "ids": "d"},
            {"name": "2-1", "shard": "2", "ids": "e"},  # a job draws from one set of recordings
        ]
    }
    assert batches([], 110) == 0 and json.loads(capsys.readouterr().out) == {"include": []}


def _args(tmp_path: Path, **over: object) -> argparse.Namespace:
    base = {"force": False, "remote": True, "out": tmp_path, "languages": "", "skip_record": True}
    return argparse.Namespace(**{**base, **over})


def test_a_build_adds_the_missing_shapes_to_a_film_that_stands(tmp_path: Path) -> None:
    script = load(_with_formats(NO_CARDS, "[uhd, vertical]", tmp_path))
    here = f"{script.id}/abc"
    last: dict[str, Any] = {"id": script.id, "fingerprint": "abc", "languages": ["en", "hi"], "path": here}
    args = _args(tmp_path)
    # The film the app plays stands; nothing more is asked for.
    assert _kept(script, args, last, "abc", [])
    # The extra files are asked for and are not there: only they are made.
    assert not _kept(script, args, last, "abc", ["uhd", "vertical"])
    assert _stands(script, args, last, "abc", "en")
    assert not _has(script, args, last, "abc", "en", "uhd")
    made = {"file": "en.4k.mp4", "path": here, "bytes": 1, "width": 3840, "height": 2160}
    last["formats"] = {lang: {"uhd": made, "vertical": made} for lang in ("en", "hi")}
    assert _kept(script, args, last, "abc", ["uhd", "vertical"])
    # A master made from an earlier state of the app is still listed, and is made again
    # when it is asked for.
    last["formats"]["hi"]["uhd"] = {**made, "path": f"{script.id}/old"}
    assert not _kept(script, args, last, "abc", ["uhd", "vertical"])
    assert _has(script, args, last, "abc", "en", "uhd") and not _has(script, args, last, "abc", "hi", "uhd")
    # Another state of the pictures or the words, a language that is missing, --force, or a
    # file that is not at hand: the film is drawn.
    assert not _kept(script, args, last, "abd", [])
    assert not _kept(script, args, {**last, "languages": ["en"]}, "abc", [])
    assert not _kept(script, _args(tmp_path, force=True), last, "abc", [])
    assert not _kept(script, _args(tmp_path, remote=False), last, "abc", [])
    assert _kept(script, _args(tmp_path, languages="en"), {**last, "languages": ["en"]}, "abc", [])


def test_a_ring_ends_when_a_click_puts_something_else_under_it(tmp_path: Path) -> None:
    """The pause page: a ring on the tick box, then "Pause brand" a second later. The form
    closed, and the ring went on marking the line of words that had taken its place."""
    tick, button = [300, 400, 20, 20], [300, 500, 120, 40]
    page = np.full((VH * 2, VW * 2, 3), 255, np.uint8)
    cv2.imwrite(str(tmp_path / "s1.png"), page)
    events = [
        {"step": 0, "do": "ring", "line": 0, "box": tick},
        {"step": 1, "do": "click", "line": 0, "box": button, "after": "s2.png"},
    ]
    # Something new under the button only: the ring keeps its time.
    beside = page.copy()
    beside[1000:1080, 600:840] = 0
    cv2.imwrite(str(tmp_path / "s2.png"), beside)
    app = _app(events, "wide", tmp_path)
    ring, click = app.sp.events
    assert click.t < ring.t + RING
    assert app.ring_end(ring.t) == ring.t + RING
    # Something new where the tick box was: it goes with the page it was drawn on.
    under = beside.copy()
    under[800:840, 600:640] = 0
    cv2.imwrite(str(tmp_path / "s2.png"), under)
    film._read.cache_clear()
    app = _app(events, "wide", tmp_path)
    assert app.ring_end(ring.t) == app.pictures[-1][0] < ring.t + RING
    # A click on the ringed thing itself changes how it looks, not what it is.
    app = _app([events[0], {**events[1], "box": tick}], "wide", tmp_path)
    assert app.ring_end(ring.t) == ring.t + RING


def test_a_ring_keeps_off_the_words_beside_its_target() -> None:
    """A ring round "Also pause the ad campaigns" ran through the line of words under it."""
    page = np.full((VH * 2, VW * 2, 3), 255, np.uint8)
    box = [300.0, 400.0, 200.0, 20.0]
    five = float(film.RING_GAP)
    assert film.ring_gaps(page, box, 2.0) == (five, five, five, five)
    # Letters from 4 to 14 below the target: the bottom side alone comes closer.
    for x in range(600, 1000, 16):
        page[848:868, x : x + 6] = 0
    top, right, bottom, left = film.ring_gaps(page, box, 2.0)
    assert (top, right, left) == (five, five, five) and bottom < 4 - film.RING_HALF + 0.5
    # A card's edge under it is a straight line, not words.
    page[:] = 255
    page[848:852, 400:1400] = 120
    assert film.ring_gaps(page, box, 2.0)[2] == five


def test_the_pointer_steps_off_the_words_a_ring_goes_around(tmp_path: Path) -> None:
    """It pointed at "Ask first", the ring came, and the arrow lay across the words."""
    small, card = [600, 400, 110, 20], [500, 300, 400, 300]
    for box, stays in ((small, False), (card, True)):
        steps = [
            {"step": 0, "do": "hover", "line": 0, "box": box},
            {"step": 1, "do": "ring", "line": 0, "box": box},
        ]
        app = _app(steps, "wide", tmp_path)
        ring = app.sp.events[1]
        assert _on(app.pointer(ring.t - 0.01), box)
        assert _on(app.pointer(ring.t + 0.6), box) is stays
