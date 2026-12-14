"""Which comments a person must answer (backlog 5.6.1), decided by code, never by a model.

The always-human list (docs/AUTONOMY_POLICY.md section 4) names legal threats, regulator or
press inquiries, crisis events, health, safety or financial advice, and refund or
compensation promises. A comment that uses one of these words goes to a person whatever an
agent later thinks of it. The rule errs towards a person: a false match costs a person a
look, a missed one could cost the brand a promise it cannot keep.
"""

import re
from dataclasses import dataclass
from typing import Final

RULE: Final = "escalation_terms@1"

# Topic -> phrases, matched as whole words, any case. English first (India first: the
# comments the platforms return in Hindi script are matched by the Hindi words).
TERMS: Final[dict[str, tuple[str, ...]]] = {
    "legal": (
        "lawyer",
        "advocate",
        "legal action",
        "legal notice",
        "lawsuit",
        "sue",
        "suing",
        "court",
        "consumer forum",
        "police",
        "fir",
        "वकील",
        "अदालत",
        "कोर्ट",
    ),
    "press or regulator": (
        "journalist",
        "reporter",
        "press",
        "news channel",
        "newspaper",
        "regulator",
        "ombudsman",
        "ministry",
        "पत्रकार",
    ),
    "crisis or safety": (
        "accident",
        "injured",
        "injury",
        "emergency",
        "unsafe",
        "died",
        "death",
        "harassment",
        "assault",
        "fraud",
        "scam",
        "cheated",
        "धोखा",
    ),
    "refund or compensation": (
        "refund",
        "refunds",
        "compensation",
        "compensate",
        "chargeback",
        "money back",
        "रिफंड",
        "पैसे वापस",
    ),
    "health or financial advice": (
        "medical",
        "medicine",
        "pregnant",
        "loan",
        "insurance claim",
    ),
}

# \b does not work around Devanagari marks, so words are bounded by anything that is not a
# letter, a digit or a combining mark.
_EDGE: Final = r"(?<![\wऀ-ॿ])"
_END: Final = r"(?![\wऀ-ॿ])"
_PATTERNS: Final = {
    topic: re.compile(
        _EDGE + "(" + "|".join(re.escape(p).replace(r"\ ", r"\s+") for p in phrases) + ")" + _END,
        re.IGNORECASE,
    )
    for topic, phrases in TERMS.items()
}


@dataclass(frozen=True)
class Match:
    topic: str
    phrase: str

    def because(self) -> str:
        return f"{RULE}: {self.topic} ({' '.join(self.phrase.split()).lower()})"


def escalation(text: str) -> Match | None:
    """The first always-human topic the text names, or None."""
    found = [
        (m.start(), topic, m.group(1)) for topic, p in _PATTERNS.items() if (m := p.search(text))
    ]
    if not found:
        return None
    _, topic, phrase = min(found)
    return Match(topic, phrase)
