"""Acted scenes (motion/story.js): moments tied to spoken words, sounds that come with the
picture and stay soft, and a film that opens in the middle of its story."""

import json
import re
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from mosvideo import build, motion, sfx
from mosvideo.audio import RATE, VOICE_RMS_DB, _db, vtt
from mosvideo.pace import rests, said_at
from mosvideo.plan import INTRO_MIN, plan
from mosvideo.script import load

HERE = Path(__file__).resolve().parents[1]
LESSON = HERE / "scripts/academy-director-mindset.yaml"
SAID = [
    motion.Said(0.2, 4.0, "He asked the chatbot. It said yes."),
    motion.Said(4.6, 3.0, "It was wrong."),
]


def test_a_moment_comes_with_its_word() -> None:
    assert motion.moment({"line": 1}, SAID, "en") == 4.6
    assert motion.moment({"line": 1, "after": -0.4}, SAID, "en") == 4.2
    early = motion.moment({"line": 0, "word": {"en": "chatbot"}}, SAID, "en")
    late = motion.moment({"line": 0, "word": {"en": "IT SAID"}}, SAID, "en")
    assert 0.2 < early < late < 4.2
    # The voice rests at the full stop, so what follows it comes later than its letters say.
    letters = SAID[0][2].index("It said") / len(SAID[0][2]) * 4.0 + 0.2
    assert late > letters
    with pytest.raises(ValueError, match="not said in line 1"):
        motion.moment({"line": 1, "word": {"en": "right"}}, SAID, "en")


def _take(*parts: float) -> np.ndarray[Any, Any]:
    """A take: seconds of voice, seconds of rest, and so on in turn."""
    rng = np.random.default_rng(3)
    made = [
        (rng.standard_normal(int(p * RATE)) * 0.1 if i % 2 == 0 else np.zeros(int(p * RATE)))
        for i, p in enumerate(parts)
    ]
    return np.concatenate(made).astype(np.float32)


def test_a_word_is_heard_where_the_take_says_it() -> None:
    text = "One. The goal, and nothing else. You decide."
    take = _take(0.4, 0.8, 0.7, 0.2, 1.1, 0.5, 0.9)
    assert [(round(a, 1), round(b, 1)) for a, b in rests(take, RATE)] == [(0.4, 1.2), (1.9, 2.1), (3.2, 3.7)]
    said = dict(said_at(text, take, RATE))
    assert said[0] == 0.0
    assert said[text.index("The goal")] == pytest.approx(1.2, abs=0.03)
    assert said[text.index("You")] == pytest.approx(3.7, abs=0.03)
    # The rest at the comma is not speech: the words after it start once it is over.
    assert 1.9 < said[text.index("nothing")] < 3.2
    assert list(said.values()) == sorted(said.values())
    # A moment takes the word's own second, not the one its letters would give.
    line = motion.Said(10.0, len(take) / RATE, text, tuple(said.items()))
    you = motion.moment({"word": {"en": "You decide"}, "after": 0.1}, [line], "en")
    assert you == pytest.approx(13.8, abs=0.03)


def test_a_take_with_no_rests_goes_by_its_letters() -> None:
    said = said_at("Same team. Same tools. New words.", _take(3.0), RATE)
    times = [t for _, t in said]
    assert times[0] == 0.0 and times == sorted(times) and 2.0 < times[-1] < 3.0


def test_every_moment_of_a_scene_becomes_seconds() -> None:
    data = {
        "cast": [{"art": "gavel", "line": 0, "acts": [{"do": "swing", "line": 1}]}],
        "words": [{"text": {"en": "Yes"}, "line": 0, "until": {"line": 1, "after": 0.5}}],
    }
    out = motion.timed(data, SAID, "en")
    assert out["cast"][0]["t"] == 0.2 and out["cast"][0]["acts"][0]["t"] == 4.6
    assert out["words"][0] == {"text": {"en": "Yes"}, "t": 0.2, "out": 5.1}


def _story(**parts: Any) -> dict[str, Any]:
    return {"set": "stage", "cast": [{"art": "gavel", "x": 50, "y": 90, "h": 40}], **parts}


def test_a_scene_that_could_not_be_acted_is_refused() -> None:
    lines = [{"en": "Your goal comes first.", "hi": "पहले आपका लक्ष्य।"}]

    def wrong(data: dict[str, Any]) -> str:
        return " / ".join(motion.problems("story", data, 1, lines))

    assert wrong(_story()) == ""
    assert "a story needs set" in wrong({"cast": []})
    assert "no picture 'dragon'" in wrong(_story(cast=[{"art": "dragon", "x": 1, "y": 1, "h": 1}]))
    assert "acts by 'dance'" in wrong(
        _story(cast=[{"art": "gavel", "x": 1, "y": 1, "h": 1, "acts": [{"do": "dance"}]}])
    )
    assert "is 'smoke'" in wrong(_story(fx=[{"fx": "smoke"}]))
    assert "words[0] needs text" in wrong(_story(words=[{"kind": "line"}]))
    assert "count needs to" in wrong(_story(words=[{"kind": "count"}]))
    goal = {"fx": "dust", "line": 0, "word": {"en": "goal", "hi": "लक्ष्य"}}
    assert wrong(_story(fx=[goal])) == ""
    # A word the voice does not say would leave the picture waiting for ever.
    goal["word"] = {"en": "goal", "hi": "मक़सद"}
    assert "'मक़सद' is not said in line 0 (hi)" in wrong(_story(fx=[goal]))
    # `out` is what `until` becomes: written by hand with a moment in it, nothing reads it, and
    # a beam meant to go stayed for the whole scene.
    beam = {"fx": "beam", "at": [50, 50], "line": 0, "tall": {"out": {"line": 0, "after": 1}}}
    assert wrong(_story(fx=[beam])) == "fx[0].tall: write until, not out, for the moment it goes"


def test_the_small_things_may_be_the_apps_own_objects() -> None:
    assert motion.art_path("icon-receipt").exists()
    assert motion.art_path("icon-receipt").parent.name == "icons"
    data = {"set": "shop", "cast": [{"art": "icon-no-such-thing", "x": 1, "y": 1, "h": 1}]}
    assert motion.story_problems(data, []) == ["no picture 'icon-no-such-thing' in icons"]


def test_each_thing_that_happens_has_its_own_sound_at_its_own_moment() -> None:
    data = {
        "cast": [
            {"art": "gavel", "t": 1.0, "enter": "drop", "acts": [{"do": "swing", "t": 3.0, "dur": 0.5}]},
            {"art": "chatbot-happy", "acts": [{"do": "swap", "art": "chatbot-worried", "t": 5.0}]},
        ],
        "words": [{"kind": "stamp", "t": 7.0}, {"kind": "bubble", "t": 8.0}, {"kind": "line", "t": 9.0}],
        "fx": [{"fx": "arrow", "t": 10.0}, {"fx": "confetti", "t": 12.0}, {"fx": "steam", "t": 13.0}],
    }
    found = [(c.name, round(c.t, 2)) for c in sfx.cues(data)]
    assert found == [
        ("thud", 1.41),
        ("knock", 3.5),
        ("oh", 5.0),
        ("stamp", 7.17),
        ("pop", 8.0),
        ("pluck", 10.32),
        ("cheer", 12.0),
    ]


def test_a_stamp_may_land_in_other_ways_each_with_its_own_sound() -> None:
    def heard(**word: object) -> list[tuple[str, float]]:
        return [(c.name, round(c.t, 2)) for c in sfx.cues({"words": [{"kind": "stamp", "t": 1.0, **word}]})]

    # A departures board is heard while its letters turn, and never more than seven times.
    assert heard(style="board", text="No") == [("flap", 1.2), ("flap", 1.3)]
    assert len(heard(style="board", text="No proof at all")) == 7
    assert heard(style="luggage", text="Paid") == [("clasp", 1.24)]
    assert heard(style="ribbon", text="Paid") == [("strum", 1.1)]
    assert heard(text="Paid") == [("stamp", 1.17)]
    wall = {"fx": [{"fx": "paint", "style": "wall", "t": 2.0}, {"fx": "paint", "t": 5.0}]}
    assert [(c.name, round(c.t, 2)) for c in sfx.cues(wall)] == [("thud", 2.12)]


def test_two_sounds_at_once_leave_the_one_that_matters() -> None:
    data = {"words": [{"kind": "stamp", "t": 1.0}, {"kind": "card", "t": 1.1}, {"kind": "card", "t": 2.0}]}
    assert [c.name for c in sfx.cues(data)] == ["stamp", "tick"]


@pytest.mark.parametrize("name", sorted(sfx.SOUNDS))
def test_every_sound_is_short_soft_and_starts_and_ends_in_silence(name: str) -> None:
    """Owner, 2026-12-20: "Pls ensure subtle sounds. Not such loud and long sounds"."""
    voice = _db(VOICE_RMS_DB)
    for step in range(len(sfx.NOTES)):
        x = sfx.make(sfx.Cue(0, name, step), RATE, voice)
        assert len(x) <= 0.85 * RATE
        assert abs(float(x[0])) < 1e-3 and abs(float(x[-1])) < 1e-3
        win = int(0.05 * RATE)
        loudest = np.sqrt(np.convolve(x**2, np.ones(win) / win).max())
        assert loudest <= voice * _db(-7.9)  # always well under the voice
        assert float(np.abs(x).max()) <= voice * _db(5)


def test_no_two_sounds_are_the_same() -> None:
    made = {n: sfx.make(sfx.Cue(0, n), RATE, 0.1) for n in sfx.SOUNDS}
    names = sorted(made)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            n = max(len(made[a]), len(made[b]))
            x, y = np.abs(np.fft.rfft(made[a], n)), np.abs(np.fft.rfft(made[b], n))
            alike = float((x @ y) / (np.linalg.norm(x) * np.linalg.norm(y)))
            assert alike < 0.9, f"{a} sounds like {b}"


def test_a_film_may_open_with_its_story_and_show_its_title_after() -> None:
    script = load(LESSON)
    durations = {s.id: [3.0] * len(s.say) for s in script.scenes()}
    p = plan(script, "en", durations, 1.5, None)
    ids = [s.scene.id for s in p.scenes]
    last = p.scenes[ids.index(script.title_after or "")]
    after = p.scenes[ids.index(script.title_after or "") + 1]
    assert p.scenes[0].start == 0.0
    assert p.intro_start == last.end and p.intro_end == after.start
    # A viewer who is already in the story does not wait for a long title.
    assert p.intro_end - p.intro_start < INTRO_MIN
    assert p.intro_start < p.title_line.start < p.intro_end
    starts = [
        line for line in vtt(p, [c.title["en"] for c in script.chapters])[0].splitlines() if "-->" in line
    ]
    assert starts == sorted(starts)


def test_a_title_comes_after_a_motion_scene_of_the_first_chapter(tmp_path: Path) -> None:
    path = tmp_path / LESSON.name
    src = LESSON.read_text(encoding="utf-8")
    path.write_text(src.replace("title_after: verdict", "title_after: home-page"), encoding="utf-8")
    with pytest.raises(ValueError, match="motion scene of the first chapter"):
        load(path)


def test_what_lies_on_what_is_listed_worst_first(tmp_path: Path) -> None:
    def at(words: str, who: str, part: int, *times: float) -> list[dict[str, Any]]:
        return [{"words": words, "who": who, "part": part, "t": t} for t in times]

    found = [
        *at("Local", "family", 20, 13.0, 13.5),
        *at("", "hero-data", 30, 2.0, 2.5, 3.0),
        *at("", "judge", 100, 2.0, 2.5),  # the camera is elsewhere
        *at("Sent", "judge", 60, 4.0),  # half a second: passing by
    ]
    (tmp_path / "counter.mp4.json").write_text(json.dumps({"problems": [], "laid": found}))
    assert build.laid(tmp_path) == [
        "counter at 3.0 s: hero-data outside the frame, 30%, 1.5 s",
        'counter at 13.5 s: "Local" on family, 20%, 1.0 s',
    ]


def test_a_shadow_never_lies_on_a_gold_word() -> None:
    """A gold word is see-through text over a gradient, so a shadow it takes from the words
    around it is painted on top of the gold: "lost" under "£927 million" was hard to read."""
    css = re.sub(r"/\*.*?\*/", "", (HERE / "motion/motion.css").read_text(encoding="utf-8"), flags=re.DOTALL)
    rules = [(s.strip(), body) for s, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]
    shadowed = {m for s, body in rules if "text-shadow: 0" in body for m in re.findall(r"^\.hud\.\w+", s)}
    clear = {s for s, body in rules if "text-shadow: none" in body or "background: none" in body}
    assert shadowed >= {".hud.big", ".hud.count"}
    assert {f"{part} em" for part in shadowed} <= clear


def node(code: str) -> Any:
    """What a piece of the drawing code answers (motion/story.js is run by the film's browser)."""
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def test_the_posts_on_a_wall_stand_evenly() -> None:
    """Owner, 2026-12-27: "here the spacing is inconsistent". Each post leans, none is out of line,
    a last row that is not full stands in the middle, and a big wall picks its own number of posts
    in a row: the script asked for 3 in this wide one, which left holes three posts wide."""
    js = (HERE / "motion/story.js").read_text(encoding="utf-8")
    found = re.search(
        r"const grid = \(f\) => \{.*?\n    \};\n    const onWall = \(f, i\) => \{.*?\n    \};",
        js,
        flags=re.DOTALL,
    )
    assert found
    places = node(
        'const SHAPE = "wide", W = 1920, H = 1080;'
        + found.group(0)
        + "const wall = { n: 23, cols: 3, wall: [4, 46, 46, 34] };"
        "console.log(JSON.stringify([...Array(23).keys()].map((i) => onWall(wall, i))));"
    )
    rows = [[p["x"] for p in places if p["y"] == y] for y in sorted({p["y"] for p in places})]
    assert [len(r) for r in rows] == [8, 8, 7]
    gaps = [b - a for r in rows for a, b in pairwise(r)]
    assert max(gaps) - min(gaps) < 0.01
    middles = [(r[0] + r[-1]) / 2 for r in rows]
    assert max(middles) - min(middles) < 0.01
    wide = places[0]["size"]
    down = sorted({p["y"] for p in places})
    beside, below = gaps[0] - wide, down[1] - down[0] - wide * 1.25
    assert 0.25 * wide < below < 0.65 * wide
    assert 0.25 * wide < beside < 0.65 * wide


def test_cards_in_a_column_stand_evenly_for_themselves() -> None:
    """Three cards came in the place that another, higher card had left. The first of them was
    made as high as the one that was gone, so the space under it was smaller (45 and 55 px)."""
    js = (HERE / "motion/story.js").read_text(encoding="utf-8")
    found = re.search(r"function column\(cards\) \{.*?\n    \}\n", js, flags=re.DOTALL)
    assert found
    cards = node(
        "const H = 1920, U = 10.8;"
        + found.group(0)
        + """
        const card = (y, t, out, h) => [{ x: 50, y, size: 4.4, t, out }, {
          style: {},
          get offsetHeight() { return Math.max(h, parseFloat(this.style.minHeight ?? 0)); },
        }];
        const beside = card(46, 5, 9, 170); // to the right of the third, so as high as it
        beside[0].x = 90;
        const all = [card(22, 0, 4, 210), card(22, 5, 9, 145), card(34, 6, 9, 170),
                     card(46, 7, 9, 145), beside];
        column(all);
        console.log(JSON.stringify(all.map(([, e]) => [parseFloat(e.style.top), e.offsetHeight])));
        """
    )
    first, second, third = cards[1:4]
    assert (first[1], second[1], third[1]) == (145, 170, 170)
    above = (second[0] - second[1] / 2) - (first[0] + first[1] / 2)
    below = (third[0] - third[1] / 2) - (second[0] + second[1] / 2)
    assert abs(above - below) < 0.5


def test_a_tilted_ribbon_stands_where_the_script_says() -> None:
    """A tilted ribbon takes more room than a straight one. That room was counted as its size, so
    it stood higher than the straight ribbon beside it (38 px in a wide film, 198 ribbons)."""
    js = (HERE / "motion/motion.js").read_text(encoding="utf-8")
    found = re.search(r"  function fitStory\(\) \{.*?\n  \}\n", js, flags=re.DOTALL)
    assert found
    straight, tilted = node(
        """
        const ribbon = (more) => ({
          style: { left: "960px", top: "400px" }, dataset: { at: "center" },
          offsetWidth: 700, offsetHeight: 90,
          getBoundingClientRect() {
            return { left: 960, top: 400 - more / 2, width: 700, height: 90 + more };
          },
        });
        const all = [ribbon(0), ribbon(37)];
        const root = { querySelectorAll: () => all };
        """
        + found.group(0)
        + "fitStory(); console.log(JSON.stringify(all.map((e) => [e.style.left, e.style.top])));"
    )
    assert straight == tilted == ["610px", "355px"]


def test_the_source_line_keeps_off_what_stands_there() -> None:
    """A source printed on somebody's shoes looks like a mistake: it goes to the other end or the
    middle of the same line, or to the widest free place, and stays where it is when it is free
    or when no other place is better."""
    js = (HERE / "motion/story.js").read_text(encoding="utf-8")
    found = re.search(r"function sourceAside\(all\) \{.*?\n    \}\n", js, flags=re.DOTALL)
    assert found
    code = (
        """
        const SHAPE = "wide", W = 1920, H = 1080, U = 10.8, S = { dur: 4 };
        const spot = (b) => b, getComputedStyle = () => ({ fontSize: "22px" });
        const stand = (left, w) => ({ left, top: 700, w, h: 350, on: (x, y) => x > 0 && x < 1 && y > 0 && y < 1 });
        let here = [];
        const M = { pictures: () => here }, line = { style: {} };
        const root = { querySelector: () => line };
        const rect = { left: 1436, width: 400, top: 1014, height: 26 };
        const document = { createRange: () => ({ selectNodeContents() {}, getBoundingClientRect: () => rect }) };
        """
        + found.group(0)
        + """
        const at = (people, words = []) => {
          line.style = { cssText: "" }; here = people.map(([x, w]) => stand(x, w)); sourceAside(words);
          const left = /left: (\\d+)px/.exec(line.style.cssText);
          return left ? Number(left[1]) : null;
        };
        const label = { left: 60, right: 500, top: 980, bottom: 1040 };
        console.log(JSON.stringify([
          at([[100, 300]]), at([[1500, 300]]), at([[100, 300], [1500, 300]]), at([[1500, 300]], [[{}, label]]),
          at([[0, 900], [1500, 420]]), at([[0, 1920]]),
        ]));
        """
    )
    free, other_end, middle, beside_words, gap, nowhere = node(code)
    assert free is None and nowhere is None
    assert other_end == 84
    assert middle == beside_words == 760
    assert abs(gap - 1000) < 12


def test_words_one_above_the_other_keep_the_same_air() -> None:
    """Owner, 2026-12-27: "here the spacing is inconsistent". A label that touches the card under
    it moves apart from it, half each way; what has its room already stays where it is, and so
    does the scene's label at the top."""
    js = (HERE / "motion/story.js").read_text(encoding="utf-8")
    found = re.search(r"function breathe\(all\) \{.*?\n    \}\n", js, flags=re.DOTALL)
    assert found
    tops = node(
        """
        const SHAPE = "wide", W = 1920, H = 1080, U = 10.8, S = { dur: 9 }, M = { heads: () => [] };
        const tag = { offsetLeft: 80, offsetTop: 60, offsetWidth: 300, offsetHeight: 40 };
        const root = { querySelector: () => tag };
        const word = (top, h) => ({ style: { top: `${top}` }, h });
        const spot = (e) => {
          const top = parseFloat(e.style.top);
          return { left: 100, right: 600, top, bottom: top + e.h };
        };
        """
        + found.group(0)
        + """
        const words = [word(103, 80), word(400, 100), word(504, 90), word(800, 60)];
        breathe(words.map((e) => [{}, e]));
        console.log(JSON.stringify(words.map((e) => parseFloat(e.style.top))));
        """
    )
    air = 1.9 * 10.8
    assert abs(tops[0] - (100 + air)) < 1  # clear of the label, which has not moved
    assert abs(tops[2] - (tops[1] + 100) - air) < 1
    assert abs((400 - tops[1]) - (tops[2] - 504)) < 1  # half each way
    assert tops[3] == 800


def test_words_get_their_shade_under_all_words() -> None:
    """The shade behind words on a light picture lies under every word: a number's shade once
    dimmed the words above it."""
    js = (HERE / "motion/story.js").read_text(encoding="utf-8")
    assert "first.parentNode.insertBefore(pool, first)" in js
    assert '.querySelector(".source")' in js  # small print too
    assert "makeRoom(" in js.split("legible(said")[0].rsplit("M.ready", 1)[1]  # once they stand
