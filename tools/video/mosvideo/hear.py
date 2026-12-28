"""Listens to each English take and checks it says what the script says (owner 2026-12-21:
"Each video should be bug-free"; a voice that swallows, slurs or misreads a word is a bug).

Whisper base.en (int8, through sherpa-onnx) transcribes the take; the words are compared with
the line's, allowing near spellings (names such as AutoGrow X come back as "Autogrox"). A
take that matches less than MIN_MATCH is refused, naming the line, so it can be reworded or
spelled out. The model comes from sherpa-onnx's GitHub releases (get-models.sh); without it
the check is skipped and says so. Results are cached beside the take.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any

import numpy as np

from mosvideo.words import MARKED

ASR = Path(
    os.environ.get("MOSVIDEO_ASR", Path(__file__).resolve().parents[1] / ".cache/models/whisper-base.en")
)
# Whisper large-v3 turbo knows Hindi. It is only fetched where Hindi is spoken in the course's own
# voices (`get-models.sh hindi`, mosvideo/spoken.py), and takes five to ten seconds a line.
ASR_HI = ASR.with_name("whisper-turbo")
MIN_MATCH = 0.85
_recs: dict[str, Any] = {}
_one = threading.Lock()
_warned = False

ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"


def _say_int(n: int) -> str:
    """42 -> forty two: Whisper writes numbers in digits, scripts often spell them out."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return f"{_say_int(n // size)} {name}" + (f" {_say_int(rest)}" if rest else "")
    return str(n)


def _say_day(n: int) -> str:
    """15 -> fifteenth, 21 -> twenty first."""
    odd = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth"}
    odd |= {"nine": "ninth", "twelve": "twelfth", "twenty": "twentieth", "thirty": "thirtieth"}
    head, _, last = _say_int(n).rpartition(" ")
    return f"{head} {odd.get(last, last + 'th')}".strip()


DAYS = "|".join(sorted((_say_day(n).replace(" ", "[ -]") for n in range(1, 32)), key=len, reverse=True))


def _say_dates(text: str) -> str:
    """One way to write a date: "the fifteenth of April", "April 15th" and "15 April" are the
    same words said aloud, and Whisper picks one of them for each take. A bare number after a
    month is a date only where the phrase ends: "In May 30 families" is none."""
    text = re.sub(
        rf"\b({MONTHS}) (3[01]|[12]?\d)(?=[,;:!?]|\.(?!\d)|$)",
        lambda m: f"{_say_day(int(m[2]))} {m[1]}",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"\b(3[01]|[12]?\d)(?:(?:st|nd|rd|th)\b|(?= (?:{MONTHS})\b))",
        lambda m: _say_day(int(m[1])),
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(rf"\b(?:the )?({DAYS}) (?:of )?({MONTHS})\b", r"\1 \2", text, flags=re.IGNORECASE)
    return re.sub(rf"\b({MONTHS}) ({DAYS})\b", r"\2 \1", text, flags=re.IGNORECASE)


def _say_number(m: re.Match[str]) -> str:
    whole, _, frac = m.group(0).partition(".")
    out = _say_int(int(whole))
    return out + (" point " + " ".join(ONES[int(d)] for d in frac) if frac else "")


def _spell(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    text = re.sub(
        r"\$(\d+(?:\.\d+)?)(\s*(?:million|billion|thousand))?",
        lambda m: f"{m.group(1)}{m.group(2) or ''} dollars",
        text,
    )
    text = re.sub(
        r"₹(\d+(?:\.\d+)?)(\s*(?:lakh|crore|thousand))?",
        lambda m: f"{m.group(1)}{m.group(2) or ''} rupees",
        text,
    )
    text = re.sub(r"(\d)\s*%", r"\1 percent", text)
    return re.sub(r"\d+(?:\.\d+)?", _say_number, text)


def ready(lang: str = "en") -> bool:
    return (
        ASR_HI / "turbo-encoder.uint8.onnx" if lang == "hi" else ASR / "base.en-encoder.int8.onnx"
    ).exists()


def _words(text: str) -> list[str]:
    text = _spell(_say_dates(MARKED.sub(lambda m: m.group(1), text))).lower().replace("-", " ")
    # "and" comes and goes in spoken numbers (one hundred and fifty), so it is not counted.
    out = [w.strip("'") for w in re.findall(r"[a-z0-9']+", text)]
    return [w for w in out if w and w != "and"]


def match(said: str, heard: str) -> float:
    """Share of the line's words heard, allowing near spellings, in order."""
    a, b = _words(said), _words(heard)
    if not a:
        return 1.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    hit = sum(blk.size for blk in sm.get_matching_blocks())
    # Words heard a little differently (autogrox for autogrow x) count when close in spelling.
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace":
            x, y = "".join(a[i1:i2]), "".join(b[j1:j2])
            if difflib.SequenceMatcher(None, x, y).ratio() >= 0.75:
                hit += i2 - i1
    return hit / len(a)


def _recognizer(lang: str) -> Any:
    with _one:
        if lang not in _recs:
            import sherpa_onnx

            model, kind = (ASR_HI / "turbo", "uint8") if lang == "hi" else (ASR / "base.en", "int8")
            _recs[lang] = sherpa_onnx.OfflineRecognizer.from_whisper(
                encoder=f"{model}-encoder.{kind}.onnx",
                decoder=f"{model}-decoder.{kind}.onnx",
                tokens=f"{model}-tokens.txt",
                language=lang,
                num_threads=4,
            )
        return _recs[lang]


def transcribe(x: np.ndarray, rate: int, lang: str = "en") -> str:
    rec = _recognizer(lang)
    # Whisper hears 16 kHz; resampled here so the library does not log a resampler per take.
    n = int(len(x) * 16_000 / rate)
    y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    s = rec.create_stream()
    if lang == "hi":
        # A Devanagari letter is a token or two: at the six a second meant for English, every
        # line was broken off in its middle, or went round in circles (28 Dec 2026).
        s.set_option("max_tokens_per_second", "30")
    s.accept_waveform(16_000, y)
    rec.decode_stream(s)
    return str(s.result.text).strip()


def check(text: str, x: np.ndarray, rate: int, cache: Path) -> str | None:
    """A problem sentence when the take does not say the line, else None."""
    global _warned
    if not ready():
        if not _warned:
            print(f"hear: no Whisper model in {ASR}, so takes are not listened to", file=sys.stderr)
            _warned = True
        return None
    note = cache.with_suffix(".heard.json")
    if note.exists():
        heard = json.loads(note.read_text())["heard"]
    else:
        heard = transcribe(x, rate)
        note.write_text(json.dumps({"heard": heard}))
    score = match(text, heard)
    if score < MIN_MATCH:
        return f'the voice was heard saying "{heard}" for "{MARKED.sub(lambda m: m.group(1), text)}" ({score:.0%})'
    return None
