"""``buying-signal@1``: which comments and messages say the writer may buy, decided by
code, never by a model, so every lead can show the words that found it.

Two lists, matched as whole words in any case, English, Hinglish and Hindi script:

- buying words ask about buying itself: the price, booking, ordering, dates or seats free,
  paying. One of them makes the writer a lead to check;
- interest words only say they are curious ("interested", "details", "DM me"). They make a
  lead who is still just watching.

A message that says no ("not interested", "no thanks", "stop") is not a signal, whatever
else it says, and neither is a message the brand itself wrote. The rule errs towards a
person's look: a false match costs one look at a lead, a missed one costs a sale.
"""

import re
from dataclasses import dataclass
from typing import Final, Literal

RULE: Final = "buying-signal@1"

BUYING: Final[tuple[str, ...]] = (
    # Price
    "price",
    "prices",
    "pricing",
    "how much",
    "cost",
    "costs",
    "rate",
    "rates",
    "charges",
    "fees",
    "quote",
    "quotation",
    "fare",
    "fares",
    "ticket",
    "tickets",
    "tariff",
    "package",
    "packages",
    "discount",
    "offer price",
    "kitna",
    "kitne",
    "kitne ka",
    "kitne ki",
    "kya rate",
    "daam",
    "kimat",
    "keemat",
    "कितना",
    "कितने",
    "कीमत",
    "दाम",
    "रेट",
    # Booking and buying
    "book",
    "booking",
    "reserve",
    "reservation",
    "buy",
    "purchase",
    "order",
    "how to order",
    "how do i order",
    "want to buy",
    "want to book",
    "need this",
    "is it available",
    "do you have",
    "available",
    "availability",
    "in stock",
    "seats",
    "slots",
    "appointment",
    "enquiry",
    "inquiry",
    "pay",
    "payment",
    "upi",
    "emi",
    "cod",
    "delivery",
    "deliver",
    "chahiye",
    "lena hai",
    "book karna",
    "booking karni",
    "milega",
    "milegi",
    "बुक",
    "बुकिंग",
    "चाहिए",
    "खरीद",
    "ऑर्डर",
    "उपलब्ध",
)

INTEREST: Final[tuple[str, ...]] = (
    "interested",
    "details",
    "detail",
    "more info",
    "info",
    "information",
    "dm",
    "dm me",
    "dm'd",
    "inbox",
    "check dm",
    "link",
    "where can i get",
    "where to get",
    "how to join",
    "contact number",
    "call me",
    "whatsapp number",
    "batao",
    "bataiye",
    "jankari",
    "जानकारी",
    "बताइए",
    "बताओ",
)

# Saying no outweighs every other word in the same message.
NO: Final[tuple[str, ...]] = (
    "not interested",
    "no thanks",
    "no thank you",
    "don't want",
    "do not want",
    "dont want",
    "stop",
    "unsubscribe",
    "nahi chahiye",
    "mat bhejo",
    "नहीं चाहिए",
)

# \b does not work around Devanagari marks, so words are bounded by anything that is not a
# letter, a digit or a combining mark (as ``escalation_terms@1`` does).
_EDGE: Final = r"(?<![\wऀ-ॿ])"
_END: Final = r"(?![\wऀ-ॿ])"


def _pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    # Longer phrases first, so "how to order" is reported rather than "order".
    ordered = sorted(phrases, key=len, reverse=True)
    body = "|".join(re.escape(p).replace(r"\ ", r"\s+") for p in ordered)
    return re.compile(_EDGE + "(" + body + ")" + _END, re.IGNORECASE)


_BUYING: Final = _pattern(BUYING)
_INTEREST: Final = _pattern(INTEREST)
_NO: Final = _pattern(NO)
# Common phrases that hold a buying word without being about buying.
_NOT_BUYING: Final = re.compile(
    _EDGE + r"(in\s+order\s+to|in\s+order\s+for|rate\s+this)" + _END, re.I
)
MAX_MATCHED: Final = 5

Strength = Literal["buying", "interest"]


@dataclass(frozen=True)
class Signal:
    strength: Strength
    matched: tuple[str, ...]


def _found(pattern: re.Pattern[str], text: str) -> tuple[str, ...]:
    out: list[str] = []
    for m in pattern.finditer(text):
        word = " ".join(m.group(1).split()).lower()
        if word not in out:
            out.append(word)
    return tuple(out[:MAX_MATCHED])


def read(text: str) -> Signal | None:
    """What the text says about buying, or None when it says nothing (or says no)."""
    if not text.strip() or _NO.search(text):
        return None
    text = _NOT_BUYING.sub(" ", text)
    buying = _found(_BUYING, text)
    if buying:
        return Signal("buying", buying)
    interest = _found(_INTEREST, text)
    if interest:
        return Signal("interest", interest)
    return None


def excerpt(text: str, limit: int = 300) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1].rstrip() + "…"
