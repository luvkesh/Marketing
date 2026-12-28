"""The films' two voices, a woman and a man, taking turns by chapter (owner, 2026-12-27).

They are Google's Gemini voices, which take direction: every line has a file of its own that
says how it is meant (feel/<id>.yaml), and a film is spoken a passage at a time, a passage
being the scenes of about a minute, so the voice carries its feeling from line to line. The
passage is then cut into its lines at the rests the voice makes, and each line is
listened to: English by Whisper (mosvideo/hear.py), Hindi by a Gemini model that writes down
what it hears, or by a larger Whisper when that model does not answer.

`mosvideo speak` asks for the passages that are not there yet, because each is paid for, and
keeps them by what was said and how: <key>.flac is the take as it came, <key>.json where its
lines are and what was heard. A take that is wrong although its words are right is asked for
again by a number in the film's file (`again: {hook: 1}`).
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import http.client
import io
import json
import re
import subprocess
import threading
import time
import unicodedata
import urllib.error
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import yaml

from mosvideo import gemini, hear
from mosvideo.pace import rests, sentences, weight
from mosvideo.script import Script
from mosvideo.series import COURSE, PREFIX

Audio = np.ndarray[Any, Any]

# Raise it when takes are cut or finished differently: what is kept is then cut and heard again
# (`mosvideo speak`), and the films are drawn again.
VERSION = 4
HERE = Path(__file__).resolve().parents[1]
FEEL = HERE / "feel"
KEPT = HERE / ".cache/spoken"
RATE = 24_000
MODEL = gemini.MODELS[0]
LISTENER = "gemini-3.8-flash"
WOMAN, MAN = "Sulafat", "Puck"
# The films that have changed to these voices, and in which languages: every passage of theirs in
# that language is in the bucket. The others keep the voice they have.
READY: dict[str, tuple[str, ...]] = {"academy-director-mindset": ("en", "hi")}
PASSAGE = 1000  # letters, about 75 seconds: a longer take can drift from its voice
MEN = {"michael", "fenrir"}
WORKERS = 4  # passages asked for at once
TRIES = 3  # a passage that cannot be cut or says other words is asked for again
HEARD = 0.6  # of a Hindi line's letters: below this other words were said
# "Long pause", as it was once heard in the voice instead of a pause.
MARK = re.compile(r"\b(?:short|long)[ -]pause|(?:शॉ|शो)र्ट\s*पॉ?ज|(?:लॉ|लौ|लां)(?:न्ग|ंग)\s*पॉ?ज", re.IGNORECASE)
MARKED = re.compile(r"\[([^\]]+)\]\(/[^)]*/\)")

# A sentence nobody wrote a direction for is said by the mark it ends with.
BY_MARK = {
    "?": "curious, leaning in, really wanting to know",
    "!": "excited, with a big smile",
}
PLAIN = "warm and lively, telling a friend a good story"
OPENS = "low and intriguing, pulling the listener into a story"


@dataclass(frozen=True)
class Said:
    """A line of a film: where it stands, its words, and how each of its sentences is meant."""

    scene: str
    line: int
    text: str
    feel: tuple[str, ...]


@dataclass(frozen=True)
class Passage:
    """The lines asked for in one go."""

    film: str
    lang: str
    voice: str
    lines: tuple[Said, ...]
    again: int = 0

    @property
    def key(self) -> str:
        what = [MODEL, self.voice, self.lang, self.again, [(s.text, s.feel) for s in self.lines]]
        return hashlib.sha256(json.dumps(what, ensure_ascii=False).encode()).hexdigest()[:20]

    @property
    def file(self) -> Path:
        return KEPT / self.lang / f"{self.key}.flac"

    @property
    def note(self) -> Path:
        return self.file.with_suffix(".json")

    def parts(self) -> list[gemini.Part]:
        """The passage as it is asked: each sentence a part of its own, with its direction."""
        out: list[gemini.Part] = []
        for said in self.lines:
            all_of_it = sentences(said.text)
            for i, one in enumerate(all_of_it):
                feel = said.feel[i * len(said.feel) // len(all_of_it)]
                out.append(gemini.Part(one, feel))
        return out


@lru_cache(maxsize=2)
def _women(course: Path) -> dict[str, bool]:
    """Which lessons the woman tells: every other chapter of a course, from its first."""
    out: dict[str, bool] = {}
    turn: dict[str, int] = {}
    for chapter in yaml.safe_load(course.read_text(encoding="utf-8"))["modules"]:
        n = turn.setdefault(chapter["course"], 0)
        turn[chapter["course"]] += 1
        out |= {lesson["id"]: n % 2 == 0 for lesson in chapter["lessons"]}
    return out


def voice_of(script: Script) -> str:
    """Who tells this film. A film outside the courses keeps a voice like the one it had."""
    lesson = _women(COURSE).get(script.id.removeprefix(PREFIX))
    return WOMAN if (lesson if lesson is not None else script.narrator not in MEN) else MAN


def directed(script_id: str) -> bool:
    """Whether a film is told in these voices: one that has directions. The others wait, since
    their words may still be rewritten and every passage is paid for."""
    return (FEEL / f"{script_id}.yaml").exists()


def told(script_id: str, lang: str) -> bool:
    """Whether a film is drawn with these voices already in a language (READY)."""
    return lang in READY.get(script_id, ()) and directed(script_id)


def feelings(script_id: str) -> dict[str, Any]:
    path = FEEL / f"{script_id}.yaml"
    return dict(yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def words(script: Script, line: Any, lang: str) -> str:
    """What the voice is given: in English the words as they are written, for these voices know
    how a name is read; elsewhere `speak`, where a figure stands in words."""
    text = line.texts()[lang] if lang == "en" else line.speak.get(lang) or line.texts()[lang]
    return MARKED.sub(r"\1", text)


def _feel(given: Any, text: str, opens: bool) -> tuple[str, ...]:
    if isinstance(given, str):
        return (given,)
    if isinstance(given, list) and given:
        return tuple(str(g) for g in given)
    marks = [s.rstrip('"”’) ')[-1:] for s in sentences(text)]
    return tuple(BY_MARK.get(m, OPENS if opens and i == 0 else PLAIN) for i, m in enumerate(marks))


def passages(script: Script, lang: str) -> list[Passage]:
    """The film's lines, its title first, in passages of whole scenes."""
    feel = feelings(script.id)
    again = feel.get("again") or {}
    title = script.title[lang]
    title += "" if title[-1:] in ".!?।" else "।" if lang == "hi" else "."
    groups: list[tuple[list[Said], int]] = [
        ([Said("title", 0, title, _feel(feel.get("title"), title, False))], int(again.get("title", 0)))
    ]
    for n, scene in enumerate(script.scenes()):
        given = feel.get(scene.id) or []
        lines = [
            Said(scene.id, i, t, _feel(given[i] if i < len(given) else None, t, n == 0 and i == 0))
            for i, line in enumerate(scene.say)
            for t in [words(script, line, lang)]
        ]
        groups.append((lines, int(again.get(scene.id, 0))))
    out: list[Passage] = []
    now: list[Said] = []
    more = 0
    for lines, times in groups:
        if now and len(now) > 1 and sum(len(s.text) for s in [*now, *lines]) > PASSAGE:
            out.append(Passage(script.id, lang, voice_of(script), tuple(now), more))
            now, more = [], 0
        now, more = [*now, *lines], more + times
    return [*out, Passage(script.id, lang, voice_of(script), tuple(now), more)]


def problems(script: Script) -> list[str]:
    """What is wrong with a film's directions: a scene or a line that is not in its script."""
    have = {s.id: len(s.say) for s in script.scenes()}
    out = []
    for name, given in feelings(script.id).items():
        if name == "again":
            out += [
                f"feel/{script.id}.yaml: again: no scene {k!r}" for k in given if k not in {*have, "title"}
            ]
        elif name != "title" and name not in have:
            out.append(f"feel/{script.id}.yaml: no scene {name!r} in the script")
        elif name != "title" and len(given) != have[name]:
            out.append(f"feel/{script.id}.yaml: {name} has {len(given)} directions for {have[name]} lines")
    return out


# --- a take, cut into its lines ----------------------------------------------------------------


def cut(texts: list[str], x: Audio, rate: int) -> list[tuple[float, float]] | None:
    """When each line starts and ends in a take of them all; None when it rests too seldom.

    Every sentence is laid on the speech between two rests, not only every line: "It sounds so
    sure. And it is wrong." rests as long in its middle as at its end, and a line laid whole was
    cut there. The choice is the one that has every sentence said at about the same pace and
    ends at long rests rather than short ones; two sentences of a line may be said in one go."""
    total = len(x) / rate
    gaps = rests(x, rate)
    said = [(n, weight(s)) for n, text in enumerate(texts) for s in sentences(text)]
    ends = [(0.0, 0.0), *gaps, (total, total)]
    # Speech before each rest: the rests themselves say nothing of the pace.
    quiet = [0.0]
    for a, b in ends[1:]:
        quiet.append(quiet[-1] + b - a)
    speech = [ends[j][0] - (quiet[j - 1] if j else 0.0) for j in range(len(ends))]
    pace = speech[-1] / max(1.0, sum(size for _, size in said))
    last = len(ends) - 1
    # After so many sentences, ending at rest j: what that costs, and the rests lines ended at.
    best: list[dict[int, tuple[float, list[int]]]] = [{0: (0.0, [0])}]
    for i in range(1, len(said) + 1):
        line = said[i - 1][0]
        closes = i == len(said) or said[i][0] != line
        now: dict[int, tuple[float, list[int]]] = {}
        for first in range(i - 1, -1, -1):
            if said[first][0] != line:
                break
            size = sum(s for _, s in said[first:i])
            for j in [last] if i == len(said) else range(1, last):
                for k, (cost, path) in best[first].items():
                    if k >= j:
                        continue
                    off = speech[j] - speech[k] - pace * size
                    here = cost + off * off / (pace * size + 0.3) + 0.3 * (i - 1 - first)
                    here -= 2.0 * min(1.2, ends[j][1] - ends[j][0])
                    if j not in now or here < now[j][0]:
                        now[j] = (here, [*path, j] if closes else path)
        best.append(now)
    if not best[-1]:
        return None
    path = min(best[-1].values())[1]
    return [(ends[j][1], ends[k][0]) for j, k in pairwise(path)]


def _speaks(x: Audio) -> float:
    """How loud the voice is where it speaks (RMS)."""
    level = np.sqrt(np.convolve(x**2, np.ones(480) / 480, "same"))
    return float(np.sqrt(np.mean(x[level > 0.05 * max(1e-6, float(level.max()))] ** 2)))


LEAST, MOST = 0.55, 1.3  # seconds a rest inside a line lasts, when it is one (0.35 s or more)
LEVEL = 0.12  # how loud every passage speaks: asked for one by one, they came 4 dB apart
SOFTEST_DB = -4.0  # a whispered line against the whole: a film is heard on a phone too


def finished(x: Audio, whole: float) -> Audio:
    """A line out of a take: its rests real ones, and never too soft to follow."""
    out, at = [], 0
    for a, b in rests(x, RATE):
        if b - a >= 0.35 and not LEAST <= b - a <= MOST:
            want = LEAST if b - a < LEAST else MOST
            keep = min(b - a, want) / 2
            out += [
                x[at : int((a + keep) * RATE)],
                np.zeros(max(0, int((want - (b - a)) * RATE)), np.float32),
            ]
            at = int((b - keep) * RATE)
    y = np.concatenate([*out, x[at:]])
    soft = 20 * np.log10(max(1e-6, _speaks(y)) / max(1e-6, whole))
    y = y * 10 ** (max(0.0, SOFTEST_DB - soft) / 20)
    n = min(len(y) // 2, int(0.004 * RATE))
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    y[:n] *= ramp
    y[len(y) - n :] *= ramp[::-1]
    return np.asarray(y, np.float32)


def pieces(x: Audio, cuts: list[tuple[float, float]]) -> list[Audio]:
    """Each line as it stands in the take, with a breath of quiet around it."""
    return [x[max(0, int((a - 0.03) * RATE)) : int((b + 0.1) * RATE)] for a, b in cuts]


@dataclass(frozen=True)
class Takes:
    """A film's title and lines in its voice, ready for the film, and what was misheard."""

    title: Audio
    lines: dict[str, list[Audio]]
    wrong: list[str]


def takes(script: Script, lang: str) -> Takes | None:
    """The film as it was spoken; None when a passage of it has not been yet."""
    found: dict[str, list[Audio]] = {}
    bad: list[str] = []
    for p in passages(script, lang):
        if not (p.file.exists() and p.note.exists()):
            return None
        x, _ = sf.read(p.file, dtype="float32")
        x = np.asarray(x * (LEVEL / max(1e-6, _speaks(x))), np.float32)
        note = json.loads(p.note.read_text(encoding="utf-8"))
        bad += wrong(p, note["heard"])
        for said, piece in zip(p.lines, pieces(x, note["cuts"]), strict=True):
            found.setdefault(said.scene, []).append(finished(piece, LEVEL))
    return Takes(found.pop("title")[0], found, bad)


# --- asking and listening ----------------------------------------------------------------------


class Spent(RuntimeError):
    """The key's allowance for today is used up."""


def patient(
    ask: Callable[[], dict[str, Any]], naps: Callable[[float], None] = time.sleep, turns: int = 10
) -> dict[str, Any]:
    """An answer, waiting as long as a refusal says to; Spent when that is until tomorrow."""
    for turn in range(turns):
        try:
            return ask()
        except urllib.error.HTTPError as e:
            why = e.read().decode(errors="replace")
            if e.code == 429 and "PerDay" in why:
                limit = re.search(r'"quotaValue":\s*"(\d+)"', why)
                raise Spent(
                    f"today's {limit.group(1) if limit else 'allowed'} requests are used up"
                ) from None
            if e.code != 429 and e.code < 500:
                raise RuntimeError(f"{e.code} {why[:400]}") from None
            told = re.search(r'"retryDelay":\s*"(\d+)', why)
            nap = min(120, int(told.group(1)) + 1 if told else 5 * 2**turn)
            limit = re.search(r'"quotaId":\s*"([^"]+)"', why)
            print(f"refused ({e.code}{', ' + limit.group(1) if limit else ''}), waiting {nap} s", flush=True)
            naps(nap)
        except (OSError, http.client.HTTPException) as e:  # no line, a line cut off, too slow
            print(f"no answer ({e}), waiting", flush=True)
            naps(5 * 2 ** min(turn, 4))
    raise RuntimeError(f"no answer after {turns} tries")


def _bare(text: str) -> str:
    """A Hindi line's letters, without the marks two people write differently."""
    text = unicodedata.normalize("NFD", text.lower()).replace("\u093c", "").replace("\u0901", "\u0902")
    return re.sub(r"[^\w\u0900-\u097f]|[।_]", "", text)


# What is left of a word that one person writes in Devanagari and another in Latin letters
# ("ट्रैवल एजेंसी", "Travel Agency"): its consonants, those that sound alike as one letter.
_SOUNDS = {
    ord(letter): sound
    for sound, letters in {
        "k": "कखkqcx",
        "g": "गघg",
        "s": "चछशषसs",
        "j": "जझjz",
        "t": "टठतथt",
        "d": "डढदधd",
        "n": "ङञणन\u0902n",
        "p": "पफpf",
        "b": "बभb",
        "m": "मm",
        "r": "रr",
        "l": "लl",
        "v": "वvw",
    }.items()
    for letter in letters
}


def _by_ear(text: str) -> str:
    text = _bare(text).replace("ph", "f")
    text = re.sub(r"[cs]h|c(?=[eiy])", "s", text).translate(_SOUNDS)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]|[aeiouhy]", "", text))


def alike(said: str, heard: str) -> float:
    """How much of a Hindi line was heard, by its letters or, across two alphabets, its sounds."""
    pairs = [(_bare(said), _bare(heard)), (_by_ear(said), _by_ear(heard))]
    return max(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a else 1.0 for a, b in pairs)


_away = threading.Event()  # Google's listener did not answer: this run does not ask it again


def write_down(recorded: list[Audio]) -> list[str]:
    """What a Gemini model hears in each of some Hindi takes, or Whisper when it is away."""
    if _away.is_set():
        return [hear.transcribe(x, RATE, "hi") for x in recorded]
    ask: list[dict[str, Any]] = [
        {
            "text": f"Here are {len(recorded)} short recordings in Hindi. Write down exactly what is said in each, "
            "word for word, in Devanagari: English words and names too, numbers in words. Leave nothing out and "
            f"add nothing. Answer with a list of {len(recorded)} texts, in order."
        }
    ]
    for x in recorded:
        f = io.BytesIO()
        sf.write(f, x, RATE, format="FLAC")
        ask.append(
            {"inlineData": {"mimeType": "audio/flac", "data": base64.b64encode(f.getvalue()).decode()}}
        )
    body = {
        "contents": [{"role": "user", "parts": ask}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
    }
    try:
        answer = patient(lambda: gemini.post(LISTENER, body), turns=4 if hear.ready("hi") else 10)
    except RuntimeError as e:
        if not hear.ready("hi"):
            raise
        print(f"{LISTENER} does not listen ({e}): Whisper does", flush=True)
        _away.set()
        return write_down(recorded)
    text = "".join(p.get("text", "") for p in answer["candidates"][0]["content"]["parts"])
    out = [str(t) for t in json.loads(text)]
    return [*out, *[""] * len(recorded)][: len(recorded)]


def wrong(p: Passage, heard: list[str]) -> list[str]:
    """The lines that were heard saying something else, or their pause marks out loud."""
    out = []
    for said, h in zip(p.lines, heard, strict=True):
        if MARK.search(h) and not MARK.search(said.text):
            out.append(f'{said.scene} line {said.line}: a pause mark is read aloud, heard "{h}"')
            continue
        score = hear.match(said.text, h) if p.lang == "en" else alike(said.text, h)
        if score < (hear.MIN_MATCH if p.lang == "en" else HEARD):
            out.append(f'{said.scene} line {said.line}: heard "{h}" for "{said.text}" ({score:.0%})')
    return out


def _heard(lang: str, recorded: list[Audio]) -> list[str]:
    return [hear.transcribe(t, RATE) for t in recorded] if lang == "en" else write_down(recorded)


def _sounds(text: str, lang: str) -> str:
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", text)  # Whisper's "[buzzer]" over a silence
    return "".join(hear._words(text)) if lang == "en" else _by_ear(text)


def _near(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


EDGE = 6  # sounds at a line's start and end that tell whether it is whole


def mended(
    p: Passage, x: Audio, cuts: list[tuple[float, float]], heard: list[str]
) -> tuple[list[tuple[float, float]], list[str]]:
    """The cuts, with those moved that stand a sentence too early or too late.

    "In every direction!" was cut after the next line's "How many?" (28 Dec 2026): a sentence of
    one word is as easily said with the line before. Where the words heard at a line's end, or
    at the start of the next one, are not the ones written there, the cut is tried at the rests
    around it, and stays where both lines are heard best."""
    gaps = rests(x, RATE)
    cuts, heard = list(cuts), list(heard)
    tried: set[Any] = set()
    for i in [*range(len(cuts) - 1)] * 3:  # a cut put right shows what is wrong with the one before
        want = [_sounds(s.text, p.lang) for s in p.lines[i : i + 2]]
        got = [_sounds(h, p.lang) for h in heard[i : i + 2]]
        fits = _near(want[0][-EDGE:], got[0][-EDGE:]) > 0.6 and _near(want[1][:EDGE], got[1][:EDGE]) > 0.6
        if fits or tuple(cuts[i : i + 2]) in tried:
            continue
        (start, now), (_, stop) = cuts[i : i + 2]
        around = sorted((g for g in gaps if start + 0.3 < g[0] < stop - 0.3), key=lambda g: abs(g[0] - now))
        best = (sum(map(_near, want, got)), cuts[i : i + 2], heard[i : i + 2])
        for end, begin in around[1:7]:  # the first is where the cut stands
            pair = [(start, end), (begin, stop)]
            said = _heard(p.lang, pieces(x, pair))
            score = sum(map(_near, want, [_sounds(h, p.lang) for h in said]))
            if score > best[0] + 0.02:
                best = (score, pair, said)
        cuts[i : i + 2], heard[i : i + 2] = best[1], best[2]
        tried.add(tuple(best[1]))
    return cuts, heard


def listened(p: Passage, x: Audio) -> dict[str, Any] | None:
    """A take cut into its lines, and what is heard in each; None when it cannot be cut."""
    cuts = cut([s.text for s in p.lines], x, RATE)
    if cuts is None:
        return None
    cuts, heard = mended(p, x, cuts, _heard(p.lang, pieces(x, cuts)))
    return {
        "film": p.film,
        "seconds": round(len(x) / RATE, 2),
        "cut": VERSION,
        "cuts": [[round(a, 3), round(b, 3)] for a, b in cuts],
        "rests": [[round(a, 2), round(b, 2)] for a, b in rests(x, RATE)],
        "heard": heard,
        "wrong": wrong(p, heard),
    }


def ask(p: Passage) -> dict[str, Any]:
    """Has a passage spoken, cut and listened to, up to TRIES times, and keeps the best take.

    A take is kept before it is listened to: a listener that does not answer (28 Dec 2026) must
    not lose what was spoken. The next run finds it without its note and listens to it first."""
    best: tuple[Audio, dict[str, Any]] | None = None
    tokens = 0
    p.file.parent.mkdir(parents=True, exist_ok=True)
    for turn in range(TRIES):
        if turn == 0 and p.file.exists():
            x = np.asarray(sf.read(p.file, dtype="float32")[0], np.float32)
        else:
            answer = patient(lambda: gemini.post(MODEL, gemini.request(MODEL, p.voice, p.parts())))
            tokens += int(answer.get("usageMetadata", {}).get("candidatesTokenCount", 0))
            x, rate = gemini.heard(answer)
            if rate != RATE:
                raise RuntimeError(f"a take at {rate} Hz, not {RATE}")
            sf.write(p.file, x, RATE)
        note = listened(p, x)
        if note is None:
            continue
        note["takes"] = turn + 1
        if note["wrong"]:
            print(f"{p.film}/{p.lang} take {turn + 1}: {'; '.join(note['wrong'])}", flush=True)
        if best is None or len(note["wrong"]) < len(best[1]["wrong"]):
            best = (x, note)
        if not note["wrong"]:
            break
    if best is None:
        raise RuntimeError("the voice did not rest between the lines")
    sf.write(p.file, best[0], RATE)
    note = {**best[1], "tokens": tokens}
    p.note.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    return note


def cut_again(p: Passage) -> dict[str, Any] | None:
    """A kept take whose lines were found the way they were before VERSION: found and heard again,
    without asking the voice for anything. None when there is nothing to do."""
    if not (p.file.exists() and p.note.exists()):
        return None
    before = json.loads(p.note.read_text(encoding="utf-8"))
    if before.get("cut", 1) == VERSION:
        return None
    x, _ = sf.read(p.file, dtype="float32")
    now = listened(p, np.asarray(x, np.float32))
    if now is None:
        return None
    note = {**before, **now}
    p.note.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    return note


def missing(scripts: list[Script], langs: list[str]) -> Iterator[Passage]:
    for script in scripts:
        for lang in langs:
            if lang in script.languages:
                yield from (p for p in passages(script, lang) if not (p.file.exists() and p.note.exists()))


def _show(p: Passage) -> None:
    """The take as text, for a reader who can open a run's log but not its files."""
    mp3 = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(p.file), "-b:a", "48k", "-f", "mp3", "-"],
        capture_output=True,
        check=True,
    ).stdout
    text = base64.b64encode(mp3).decode()
    print(f"BEGIN {p.lang}-{p.key}.mp3")
    print("\n".join(text[i : i + 1000] for i in range(0, len(text), 1000)))
    print(f"END {p.lang}-{p.key}.mp3", flush=True)


def speak(scripts: list[Script], langs: list[str], limit: int = 0, show: bool = False) -> int:
    """Asks for every passage that is not there yet; stops, keeping what it has, when the day's
    allowance is used up."""
    for p in (p for s in scripts for lang in langs if lang in s.languages for p in passages(s, lang)):
        if note := cut_again(p):
            print(f"CUT AGAIN {p.lang} {p.key} {json.dumps(note, ensure_ascii=False)}", flush=True)
    todo = list(missing(scripts, langs))
    letters = sum(len(s.text) for p in todo for s in p.lines)
    print(f"{len(todo)} passages to speak, {letters} letters", flush=True)
    todo = todo[:limit] if limit else todo
    done = tokens = failed = 0
    seconds = 0.0
    spent = ""

    def one(p: Passage) -> tuple[Passage, dict[str, Any] | None, str]:
        if spent:
            return p, None, ""
        try:
            return p, ask(p), ""
        except (RuntimeError, ValueError, KeyError, OSError) as e:
            return p, None, f"{type(e).__name__}: {e}"

    with ThreadPoolExecutor(WORKERS) as pool:
        for p, note, why in pool.map(one, todo):
            if note is None:
                spent = spent or (why if why.startswith("Spent") else "")
                failed += bool(why)
                if why:
                    print(f"{p.film}/{p.lang} {p.lines[0].scene}: {why}", flush=True)
                continue
            done, tokens, seconds = done + 1, tokens + note["tokens"], seconds + note["seconds"]
            print(f"SPOKEN {p.lang} {p.key} {json.dumps(note, ensure_ascii=False)}", flush=True)
            if show:
                _show(p)
    print(
        f"{done} of {len(todo)} passages spoken, {seconds / 60:.1f} minutes, {tokens} audio tokens. {spent}"
    )
    return 1 if failed else 0
