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
from pathlib import Path
from typing import Any

import numpy as np

from mosvideo.words import MARKED

ASR = Path(
    os.environ.get("MOSVIDEO_ASR", Path(__file__).resolve().parents[1] / ".cache/models/whisper-base.en")
)
MIN_MATCH = 0.85
_rec: Any = None
_warned = False

NUMBERS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
    "7": "seven", "8": "eight", "9": "nine", "10": "ten", "12": "twelve", "20": "twenty",
    "24": "twenty four", "30": "thirty", "100": "hundred",
}  # fmt: skip


def ready() -> bool:
    return (ASR / "base.en-encoder.int8.onnx").exists()


def _words(text: str) -> list[str]:
    text = MARKED.sub(lambda m: m.group(1), text).lower().replace("-", " ")
    out: list[str] = []
    for w in re.findall(r"[a-z0-9']+", text):
        out += NUMBERS.get(w, w).split()
    return [w.strip("'") for w in out if w.strip("'")]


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


def transcribe(x: np.ndarray, rate: int) -> str:
    global _rec
    if _rec is None:
        import sherpa_onnx

        _rec = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(ASR / "base.en-encoder.int8.onnx"),
            decoder=str(ASR / "base.en-decoder.int8.onnx"),
            tokens=str(ASR / "base.en-tokens.txt"),
            num_threads=4,
        )
    # Whisper hears 16 kHz; resampled here so the library does not log a resampler per take.
    n = int(len(x) * 16_000 / rate)
    y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    s = _rec.create_stream()
    s.accept_waveform(16_000, y)
    _rec.decode_stream(s)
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
