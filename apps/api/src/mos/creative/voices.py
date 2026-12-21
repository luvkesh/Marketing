"""Voices for video voice-overs (ADR-037): Amazon Polly's generative voices, the languages a
video can be voiced in, and which voice a video gets.

The voices and their languages are Polly's own list (docs.aws.amazon.com/polly/latest/dg/
generative-voices.html, read 2026-12-21). Kajal, Arjun and Kiara are bilingual English
(India) and Hindi voices, so Hindi uses them with ``hi-IN``. Only the gender is said about a
voice: nothing here claims how a voice sounds, because nobody here has listened to them.

The owner asked for "different voices and not the same ones over and over" (2026-12-21):
a video that names no voice gets the voice for its language that the brand used least
recently, so consecutive videos take turns. Pitch is the voice's own (generative voices take
no pitch setting); the pace sets the speaking rate and the pauses between sentences.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

Gender = Literal["female", "male"]
Pace = Literal["slow", "comfortable", "fast"]


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    gender: Gender
    languages: tuple[str, ...]


VOICES: Final[tuple[Voice, ...]] = (
    Voice("Kajal", "Kajal", "female", ("en-IN", "hi-IN")),
    Voice("Arjun", "Arjun", "male", ("en-IN", "hi-IN")),
    Voice("Kiara", "Kiara", "female", ("en-IN", "hi-IN")),
    Voice("Danielle", "Danielle", "female", ("en-US",)),
    Voice("Joanna", "Joanna", "female", ("en-US",)),
    Voice("Ruth", "Ruth", "female", ("en-US",)),
    Voice("Matthew", "Matthew", "male", ("en-US",)),
    Voice("Stephen", "Stephen", "male", ("en-US",)),
    Voice("Kenneth", "Kenneth", "male", ("en-US",)),
    Voice("Amy", "Amy", "female", ("en-GB",)),
    Voice("Brian", "Brian", "male", ("en-GB",)),
    Voice("Olivia", "Olivia", "female", ("en-AU",)),
    Voice("Russell", "Russell", "male", ("en-AU",)),
    Voice("Jasmine", "Jasmine", "female", ("en-SG",)),
    Voice("Lea", "Léa", "female", ("fr-FR",)),
    Voice("Remi", "Rémi", "male", ("fr-FR",)),
    Voice("Vicki", "Vicki", "female", ("de-DE",)),
    Voice("Daniel", "Daniel", "male", ("de-DE",)),
    Voice("Lucia", "Lucia", "female", ("es-ES",)),
    Voice("Sergio", "Sergio", "male", ("es-ES",)),
    Voice("Mia", "Mía", "female", ("es-MX",)),
    Voice("Andres", "Andrés", "male", ("es-MX",)),
    Voice("Bianca", "Bianca", "female", ("it-IT",)),
    Voice("Lorenzo", "Lorenzo", "male", ("it-IT",)),
    Voice("Camila", "Camila", "female", ("pt-BR",)),
    Voice("Leo", "Leo", "male", ("pt-BR",)),
    Voice("Seoyeon", "Seoyeon", "female", ("ko-KR",)),
    Voice("Hyunduk", "Hyunduk", "male", ("ko-KR",)),
)
BY_ID: Final = {v.id: v for v in VOICES}

LANGUAGES: Final[dict[str, str]] = {
    "en-IN": "English (India)",
    "hi-IN": "Hindi",
    "en-US": "English (US)",
    "en-GB": "English (UK)",
    "en-AU": "English (Australia)",
    "en-SG": "English (Singapore)",
    "fr-FR": "French",
    "de-DE": "German",
    "es-ES": "Spanish (Spain)",
    "es-MX": "Spanish (Mexico)",
    "it-IT": "Italian",
    "pt-BR": "Portuguese (Brazil)",
    "ko-KR": "Korean",
}

# Speaking rate (percent of the voice's own) and the pause after each sentence, per pace.
RATE: Final[dict[Pace, int]] = {"slow": 92, "comfortable": 100, "fast": 110}
PAUSE_MS: Final[dict[Pace, int]] = {"slow": 450, "comfortable": 300, "fast": 180}


def for_language(language: str, gender: Gender | None = None) -> list[Voice]:
    return [v for v in VOICES if language in v.languages and (gender is None or v.gender == gender)]


def offered(voice: str, language: str) -> bool:
    found = BY_ID.get(voice)
    return found is not None and language in found.languages


def pick(language: str, recent: Sequence[str], gender: Gender | None = None) -> Voice:
    """The voice for a new video: one the brand has not used lately in this language, else
    the one it used longest ago. ``recent`` is the brand's voices, newest first."""
    choices = for_language(language, gender) or for_language(language)
    if not choices:
        raise ValueError(f"no voice speaks {language}")
    order = {voice: i for i, voice in reversed(list(enumerate(recent)))}
    fresh = [v for v in choices if v.id not in order]
    if fresh:
        return fresh[0]
    return max(choices, key=lambda v: order[v.id])


_SENTENCE_END: Final = re.compile(r"(?<=[.!?।])\s+")


def sentences(line: str) -> tuple[str, ...]:
    """A voice line split where its sentences end (full stop, ! ? and the Hindi danda), so
    each gets its own pause."""
    return tuple(s.strip() for s in _SENTENCE_END.split(" ".join(line.split())) if s.strip())
