"""The scripts, the format checker, the plan and the Academy outline agree."""

import json
import re
from pathlib import Path

import pytest
import yaml

from mosvideo import finished
from mosvideo.plan import plan
from mosvideo.script import check, load

HERE = Path(__file__).resolve().parents[1]
COURSE = HERE.parents[1] / "apps/api/src/mos/academy/course.yaml"
SCRIPTS = sorted((HERE / "scripts").glob("*.yaml"))


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_every_script_is_complete(path: Path) -> None:
    assert check(path, HERE / "fixtures") == []


def test_every_academy_lesson_has_its_video_and_no_video_is_orphaned() -> None:
    course = yaml.safe_load(COURSE.read_text())
    lessons = {f"academy-{lesson['id']}" for m in course["modules"] for lesson in m["lessons"]}
    academy = {p.stem for p in SCRIPTS if load(p).kind == "academy"}
    by_hand = {i for i in finished.ids() if finished.load(i).kind == "academy"}
    assert not academy & by_hand
    assert lessons == academy | by_hand


def test_the_example_scripts_check(tmp_path: Path) -> None:
    for path in (HERE / "examples").glob("*.yaml"):
        assert check(path, HERE / "fixtures") == [], path.name


def test_a_missing_translation_is_refused(tmp_path: Path) -> None:
    text = (HERE / "examples/smoke.yaml").read_text().replace("hi: बाकी सब आपकी AI टीम संभालती है।", "")
    bad = tmp_path / "smoke.yaml"
    bad.write_text(text)
    assert any("line 1: hi" in p for p in check(bad))


def test_steps_follow_their_lines_and_stay_apart() -> None:
    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [2.0] * len(s.say) for s in script.scenes()}
    rec = {
        "scenes": [
            {
                "id": "home",
                "type": "app",
                "start": "s1.png",
                "events": [
                    {"do": "zoom", "line": 0, "box": [0, 0, 100, 40], "scale": 1.6},
                    {"do": "zoom", "line": 1, "scale": 1},
                    {"do": "hover", "line": 1, "box": [10, 70, 200, 400], "after": "s2.png"},
                ],
            },
            {
                "id": "calendar",
                "type": "app",
                "start": "s3.png",
                "events": [{"do": "ring", "line": None, "box": [0, 0, 100, 40]}],
            },
        ]
    }
    for lang in ("en", "hi"):
        p = plan(script, lang, durations, 1.5, rec)
        home = next(s for s in p.scenes if s.scene.id == "home")
        times = [c.t for c in home.events]
        assert times == sorted(times)
        assert times[0] >= home.lines[0].start
        assert times[2] - times[1] >= 0.9  # a hover needs room after the zoom
        assert all(home.start < t < home.end for t in times)
        assert p.total > p.end_start > p.scenes[-1].start


def test_hindi_is_polly_with_a_kokoro_fallback_cached_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    from mosvideo import voice

    hi = voice.VOICES["hi"]
    assert (hi.engine, hi.name, hi.lang) == ("polly", "Kiara", "hi-IN")
    assert hi.fallback is not None
    monkeypatch.setattr(voice, "polly_ready", lambda: False)
    assert voice.voice_for("hi") == hi.fallback
    monkeypatch.setattr(voice, "polly_ready", lambda: True)
    assert voice.voice_for("hi") == hi
    # A take from one engine is never served for the other.
    assert voice.key("नमस्ते", "hi", hi) != voice.key("नमस्ते", "hi", hi.fallback)


def test_an_icon_may_be_a_channels_official_logo(tmp_path: Path) -> None:
    from mosvideo.script import brand_keys

    assert {"whatsapp", "instagram", "facebook", "google"} <= brand_keys()
    src = (HERE / "examples" / "smoke.yaml").read_text(encoding="utf-8")
    good = tmp_path / "smoke.yaml"
    good.write_text(re.sub(r"(?m)^icon: .*$", 'icon: "brand:whatsapp"', src), encoding="utf-8")
    assert check(good) == []
    good.write_text(re.sub(r"(?m)^icon: .*$", 'icon: "brand:nope"', src), encoding="utf-8")
    assert any("no channel logo" in p for p in check(good))


def _home(events: list[dict[str, object]]) -> dict[str, object]:
    return {"scenes": [{"id": "home", "type": "app", "start": "s1.png", "events": events}]}


def test_a_line_waits_for_its_step_so_words_never_run_ahead() -> None:
    from mosvideo.plan import SYNC_SLACK, sync_problems

    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [1.0] * len(s.say) for s in script.scenes()}
    # Typing a long text takes longer than line 0 lasts: line 1 must wait for the click after it.
    rec = _home(
        [
            {"step": 0, "do": "type", "line": 0, "box": [0, 0, 300, 40], "text": "x" * 60},
            {"step": 1, "do": "click", "line": 1, "box": [0, 100, 100, 40]},
        ]
    )
    p = plan(script, "en", durations, 1.5, rec)
    home = next(s for s in p.scenes if s.scene.id == "home")
    click = home.events[1]
    assert home.lines[1].start + 0.35 <= click.t + 0.01
    assert click.t <= home.lines[1].start + 0.35 + SYNC_SLACK + 0.06
    assert sync_problems(p) == []


def test_a_step_can_wait_for_a_word_of_its_line() -> None:
    from mosvideo.plan import sync_problems

    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [10.0] * len(s.say) for s in script.scenes()}
    home = next(s for s in script.scenes() if s.id == "home")
    spoken = {lang: text.split() for lang, text in home.say[0].texts().items()}
    late = {lang: words[len(words) // 2] for lang, words in spoken.items()}
    for lang, word in late.items():
        rec = _home(
            [
                {"step": 0, "do": "ring", "line": 0, "box": [0, 0, 300, 40]},
                {"step": 1, "do": "ring", "line": 0, "word": late, "box": [0, 100, 100, 40]},
            ]
        )
        p = plan(script, lang, durations, 1.5, rec)
        scene = next(s for s in p.scenes if s.scene.id == "home")
        first, second = (c.t - scene.lines[0].start for c in scene.events)
        assert first == pytest.approx(0.35, abs=0.02)
        at = home.say[0].texts()[lang].index(word) / len(home.say[0].texts()[lang])
        assert second == pytest.approx(10 * at, abs=1.5)
        assert sync_problems(p) == []


def test_a_word_a_step_waits_for_is_in_its_line(tmp_path: Path) -> None:
    src = (HERE / "examples/smoke.yaml").read_text(encoding="utf-8")
    step = re.search(r"(?m)^( +)- \{ do: .*line: 0 \}$", src)
    assert step
    ring = step[1] + "- { do: ring, target: { text: Home }, line: 0, word: { en: zebra, hi: zebra } }"
    bad = tmp_path / "smoke.yaml"
    bad.write_text(src.replace(step[0], step[0] + "\n" + ring, 1), encoding="utf-8")
    assert any("'zebra' is not said in line 0 (en)" in p for p in check(bad))


def test_a_zoom_frames_the_label_and_follows_later_steps(tmp_path: Path) -> None:
    from mosvideo.film import FULL, AppScene, _inside

    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [3.0] * len(s.say) for s in script.scenes()}
    rec = _home(
        [
            # The field's box, and its frame with its label above it.
            {
                "step": 0,
                "do": "zoom",
                "line": 0,
                "box": [600, 400, 300, 40],
                "frame": [600, 360, 300, 80],
                "scale": 2,
            },
            # A button far from the zoomed field, on the same page.
            {
                "step": 1,
                "do": "click",
                "line": 1,
                "box": [80, 820, 120, 40],
                "after": "s2.png",
                "navigated": True,
            },
            {"step": 2, "do": "ring", "line": 1, "box": [700, 100, 200, 40]},
        ]
    )
    p = plan(script, "en", durations, 1.5, rec)
    sp = next(s for s in p.scenes if s.scene.id == "home")
    app = AppScene(sp, tmp_path, 2)
    zoom, click, ring = sp.events
    view = app.camera(zoom.t + 1.0)
    assert view != FULL and _inside([600, 360, 300, 80], view, slack=0)
    assert _inside([80, 820, 120, 40], app.camera(click.t), slack=0)
    # After another page opens, the whole window shows again.
    assert app.camera(ring.t) == FULL
    assert app.framing_problems() == []


def test_a_form_at_the_windows_side_may_stand_in_the_middle(tmp_path: Path) -> None:
    from mosvideo.film import VW, AppScene

    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [3.0] * len(s.say) for s in script.scenes()}
    field, button = [1200, 600, 340, 100], [1200, 780, 110, 40]

    def view(middle: bool | None) -> list[tuple[float, float, float, float]]:
        steps = [
            {"step": n, "do": "zoom", "line": n, "box": box, "frame": box, "scale": 2, "middle": middle}
            for n, box in enumerate([field, button])
        ]
        p = plan(script, "en", durations, 1.5, _home(steps))
        sp = next(s for s in p.scenes if s.scene.id == "home")
        app = AppScene(sp, tmp_path, 2)
        return [app.camera(e.t + 1.0) for e in sp.events]

    at_field, at_button = view(None)
    assert at_field[0] + at_field[2] == VW  # the camera stops at the window's edge
    at_field, at_button = view(True)
    assert at_field[0] + at_field[2] / 2 == 1200 + 340 / 2
    assert at_button[0] == at_field[0]  # and does not sway on its way down the form


def test_a_shown_step_must_name_its_line(tmp_path: Path) -> None:
    src = (HERE / "examples/smoke.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "smoke.yaml"
    hover = "{ do: hover, target: { role: navigation, name: Modules }, line: 1 }"
    assert hover in src
    bad.write_text(src.replace(hover, "{ do: hover, target: { role: navigation, name: Modules } }"))
    assert any("step 2 (hover) needs line: N" in p for p in check(bad))
    bad.write_text(src.replace(hover, "{ do: hover, target: { role: navigation, name: Modules }, line: 5 }"))
    assert any("but it has 2" in p for p in check(bad))


def test_every_script_has_a_fingerprint_without_its_recording() -> None:
    from mosvideo.build import fingerprint

    for path in SCRIPTS:
        assert len(fingerprint(load(path), None)) == 24, path.name


def test_every_english_line_can_be_pronounced() -> None:
    en = pytest.importorskip("misaki.en")
    from mosvideo.voice import LEXICON

    g2p = en.G2P(trf=False, british=False, fallback=None)
    missing: set[str] = set()
    for path in SCRIPTS:
        script = load(path)
        texts = [script.title["en"] + "."] + [line.spoken("en") for s in script.scenes() for line in s.say]
        for text in texts:
            _, tokens = g2p(text)
            missing |= {t.text for t in tokens if t.phonemes is None and t.text.lower() not in LEXICON}
    assert missing == set(), "add these to mosvideo.voice.LEXICON"


CARD_TWO_LINES = """
        say:
          - en: Goals come first.
            hi: लक्ष्य सबसे पहले आते हैं।
          - en: The AI plans around them.
            hi: AI उन्हीं के आसपास योजना बनाता है।
          - en: And checks every week.
            hi: और हर हफ़्ते जाँचता है।
"""


def _card_script(tmp_path: Path, points: str) -> Path:
    src = (HERE / "examples/smoke.yaml").read_text(encoding="utf-8")
    start = src.index("          points:\n")
    end = src.index("      - id: calendar")
    card = src[start:end]
    new = "          points:\n" + points + "          icon: target\n" + CARD_TWO_LINES.lstrip("\n")
    out = tmp_path / "smoke.yaml"
    out.write_text(src.replace(card, new), encoding="utf-8")
    return out


def test_card_points_appear_with_their_lines(tmp_path: Path) -> None:
    from mosvideo.plan import card_reveals

    pts = (
        "            - { en: One goal per result, hi: हर नतीजे के लिए एक लक्ष्य, line: 1 }\n"
        "            - { en: Checked weekly, hi: हर हफ़्ते जाँच, line: 2 }\n"
    )
    path = _card_script(tmp_path, pts)
    assert check(path) == []
    script = load(path)
    durations = {s.id: [2.0] * len(s.say) for s in script.scenes()}
    p = plan(script, "en", durations, 1.5, None)
    sp = next(s for s in p.scenes if s.scene.id == "goals-card")
    assert card_reveals(sp) == [sp.lines[1].start + 0.1, sp.lines[2].start + 0.1]
    # Without line: two points and three lines are refused.
    bare = pts.replace(", line: 1", "").replace(", line: 2", "")
    assert any("give each point line: N" in m for m in check(_card_script(tmp_path, bare)))
    # As many points as lines: point i comes with line i.
    three = bare + "            - { en: Weekly, hi: साप्ताहिक }\n"
    path = _card_script(tmp_path, three)
    assert check(path) == []
    sp = next(s for s in plan(load(path), "en", durations, 1.5, None).scenes if s.scene.id == "goals-card")
    assert card_reveals(sp) == [
        max(sp.lines[0].start + 0.1, sp.start + 0.4),
        sp.lines[1].start + 0.1,
        sp.lines[2].start + 0.1,
    ]


def test_a_two_way_word_must_name_its_reading(tmp_path: Path) -> None:
    from mosvideo.script import Line
    from mosvideo.words import problems

    assert any('"read" can be read two ways' in p for p in problems("Once a week, read three posts.", {}))
    assert problems("Once a week, read three posts.", {"read": "present"}) == []
    assert any("not one of" in p for p in problems("I read it.", {"read": "yesterday"}))
    assert any("does not use it" in p for p in problems("Hello.", {"read": "past"}))
    # A word spelled out in speak needs no say_as.
    assert problems("I [read](/ɹˈɛd/) it.", {}) == []
    line = Line.model_validate(
        {"en": "It went live, and I read it.", "say_as": {"live": "on-air", "read": "past"}}
    )
    assert line.spoken("en") == "It went [live](/lˈIv/), and I [read](/ɹˈɛd/) it."
    # The check finds it in a script.
    src = (HERE / "examples/smoke.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "smoke.yaml"
    bad.write_text(
        src.replace(
            "en: Everything else, your AI team handles.", "en: Read on, your AI team handles the rest."
        )
    )
    assert any('"read" can be read two ways' in p for p in check(bad))


def test_the_recorder_reports_bugs_on_screen_and_blank_pictures(tmp_path: Path) -> None:
    import cv2
    import numpy as np

    from mosvideo.build import screen_problems

    cv2.imwrite(str(tmp_path / "s0001.png"), np.full((90, 160, 3), 255, np.uint8))
    rng = np.random.default_rng(1)
    cv2.imwrite(str(tmp_path / "s0002.png"), rng.integers(0, 255, (90, 160, 3), dtype=np.uint8))
    rec = {"glitches": [{"scene": "home", "shot": "s0002.png", "what": 'the screen says "NaN"'}]}
    assert screen_problems(rec, tmp_path) == [
        'home (s0002.png): the screen says "NaN"',
        "s0001.png: the picture is blank",
    ]


def test_narrators_vary_and_match_their_hindi_partner() -> None:
    from mosvideo import voice
    from mosvideo.script import NARRATOR_NAMES

    assert tuple(sorted(voice.NARRATORS)) == NARRATOR_NAMES
    picked = {voice.narrator_for(load(p).id) for p in SCRIPTS}
    assert len(picked) >= 3  # left to the id, videos still vary
    assert voice.narrator_for("x", "fenrir") == "fenrir"
    with pytest.raises(ValueError):
        voice.narrator_for("x", "nobody")
    for name, v in voice.NARRATORS.items():
        male = name in ("michael", "fenrir")
        assert v["hi"].name == ("Arjun" if male else "Kiara"), name
    calm = voice.voice_for("en", "bella", "calm")
    upbeat = voice.voice_for("en", "bella", "upbeat")
    assert calm.speed < upbeat.speed
    assert voice.key("Hi.", "en", calm) != voice.key("Hi.", "en", upbeat)
    assert voice.key("Hi.", "en", voice.NARRATORS["bella"]["en"]) != voice.key(
        "Hi.", "en", voice.NARRATORS["aoede"]["en"]
    )


def test_a_take_must_say_its_line() -> None:
    from mosvideo.hear import MIN_MATCH, match

    assert (
        match("Meet AutoGrow X, your AI marketing team!", "Meet Autogrox, your AI marketing team.")
        >= MIN_MATCH
    )
    assert match("Give it 24 hours.", "Give it twenty four hours.") == 1.0
    assert match("I [read](/ɹˈɛd/) it.", "I read it") == 1.0
    # Whisper writes numbers in digits; spelled-out lines still match.
    assert (
        match(
            "Ninety-nine point five percent, one hundred and fifty million dollars.", "99.5%, $150 million."
        )
        == 1.0
    )
    assert match("Meta claims forty-two bookings.", "Meta claims 24 bookings.") < 1.0
    # A date is said one way and written many ways.
    for heard in ("by 15 April.", "by the 15th of April.", "by April 15th.", "by April 15."):
        assert match("Win them by the fifteenth of April.", f"Win them {heard}") == 1.0, heard
        assert match("Win them by April fifteenth.", f"Win them {heard}") == 1.0, heard
    assert match("On the twenty-first of May.", "On 21 May.") == 1.0
    assert match("In May, thirty families came.", "In May 30 families came.") == 1.0
    assert match("In March, forty people came.", "In March 40 people came.") == 1.0
    assert match("Win them by the fifteenth of April.", "Win them by the 15th.") < MIN_MATCH
    # Heard in CI on 2026-12-22: one word taken for another, and the date in figures.
    line = "You know your customer groups now. Sunrise Holidays needs thirty family bookings for May trips, "
    heard = "You know your customer groups now, Sunrise Holidays needs 30 family bookings from 8 trips by 15 April."
    assert match(f"{line}by the fifteenth of April.", heard) >= MIN_MATCH
    # A swallowed or wrong word is caught.
    assert match("Every worry you write down is a post.", "Everywhere you write down is a post.") < MIN_MATCH
    assert match("Pause the weakest ad, then try one new idea.", "Pause the ad.") < MIN_MATCH


def _recorded_page(
    tmp_path: Path, name: str, ink: tuple[slice, slice], clocks: list[dict[str, object]]
) -> Path:
    """A recording of one white picture, twice the window's size, with something dark at `ink`."""
    import cv2
    import numpy as np

    rec = tmp_path / name
    rec.mkdir()
    page = np.full((1800, 3200, 3), 255, np.uint8)
    page[ink] = 0
    cv2.imwrite(str(rec / "s0001.png"), page)
    window = {"width": 1600, "height": 900}
    (rec / "rec.json").write_text(
        json.dumps(
            {"viewport": window, "dsf": 2, "scenes": [], "glitches": [], "clocks": {"s0001.png": clocks}}
        )
    )
    return rec


def test_a_clock_on_the_page_is_no_reason_to_draw_a_film_again(tmp_path: Path) -> None:
    from mosvideo.build import fingerprint

    script = load(HERE / "examples/smoke.yaml")
    line = {"box": [400, 300, 500, 20], "words": "Last read #"}

    def at(x: int) -> tuple[slice, slice]:  # two pixels to one of the window's
        return slice(605, 635), slice(x, x + 60)

    before = fingerprint(script, _recorded_page(tmp_path, "4-04-am", at(900), [line]))
    # Another time stands in the same place, a little wider.
    assert fingerprint(script, _recorded_page(tmp_path, "11-57-am", at(960), [line])) == before
    # The words beside it, and anything elsewhere on the page, still count.
    words = {**line, "words": "Read at #"}
    assert fingerprint(script, _recorded_page(tmp_path, "words", at(900), [words])) != before
    elsewhere = (slice(1200, 1260), slice(900, 1200))
    assert fingerprint(script, _recorded_page(tmp_path, "elsewhere", elsewhere, [line])) != before
    # Without a clock there, the same picture is a change.
    unread = fingerprint(script, _recorded_page(tmp_path, "unread-4", at(900), []))
    assert fingerprint(script, _recorded_page(tmp_path, "unread-11", at(960), [])) != unread
