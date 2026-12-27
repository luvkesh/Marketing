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

from mos.connectors.whatsapp_cloud import parse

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


# --- the WhatsApp sales assistant's own rules (mos.community.sales_assistant) -----------------
#
# Two more word lists, matched the same way, that decide in code (never the model's own
# labels) when the sales assistant leaves a chat to a person. Like the list above they err
# towards a person.

# On the customer's message: they ask for a person, are angry or abusive, or want to cancel
# or stop. The assistant does not answer; the message goes to a person.
CUSTOMER_RULE: Final = "sales_handoff_words@1"
STOP_TOPIC: Final = "a request to cancel or stop"
CUSTOMER_TERMS: Final[dict[str, tuple[str, ...]]] = {
    "a request for a person": (
        "human",
        # Not a bare "a person": "how much for a person?" is a price question.
        "to a person",
        "want a person",
        "need a person",
        "real person",
        "live person",
        "someone real",
        "not a bot",
        "no bot",
        "are you a bot",
        "you are a bot",
        "talk to someone",
        "speak to someone",
        "talk to a",
        "speak to a",
        "speak with",
        "talk with",
        "manager",
        "supervisor",
        "executive",
        "customer care",
        "customer service",
        "call me",
        "phone me",
        "call back",
        "callback",
        "insaan",
        "insan",
        "aadmi",
        "admi",
        "baat karao",
        "baat karwao",
        "baat karni",
        "baat karna",
        "call karo",
        "phone karo",
        "इंसान",
        "आदमी",
        "बात कराओ",
        "बात करवाओ",
        "बात करनी",
        "बात करना",
        "कॉल करो",
        "फोन करो",
        "मैनेजर",
    ),
    "abuse or anger": (
        "idiot",
        "idiots",
        "stupid",
        "useless",
        "nonsense",
        "rubbish",
        "pathetic",
        "worst",
        "shut up",
        "fool",
        "fools",
        "bloody",
        "damn",
        "hell",
        "fuck",
        "fucking",
        "shit",
        "bastard",
        "bakwas",
        "bekar",
        "bewakoof",
        "bevkoof",
        "pagal",
        "ullu",
        "chutiya",
        "harami",
        "kamina",
        "kamine",
        "saala",
        "saale",
        "बकवास",
        "बेकार",
        "बेवकूफ",
        "पागल",
        "कमीने",
        "हरामी",
    ),
    # "Cancel" is read in its sentence (``_CANCEL_ASK``): "cancel my booking" goes to a
    # person, "what is your cancellation policy?" is a question the assistant may answer.
    STOP_TOPIC: (
        "please stop",
        "stop it",
        "stop this",
        "stop messaging",
        "stop sending",
        "unsubscribe",
        "band karo",
        "बंद करो",
    ),
}

# On the assistant's answer: words that commit the brand to something no product states, a
# price cut, a booking, a free thing, a guarantee, a delivery or a date. Only a person makes
# such a promise.
ANSWER_RULE: Final = "sales_commitment_words@1"
ANSWER_TERMS: Final[dict[str, tuple[str, ...]]] = {
    "a discount or an offer": (
        "discount",
        "discounts",
        "discounted",
        "percent off",
        "per cent off",
        "off for you",
        "flat off",
        "half price",
        "half off",
        "special price",
        "special offer",
        "an offer",
        "this offer",
        "offer price",
        "limited offer",
        "deal",
        "deals",
        "coupon",
        "coupons",
        "promo",
        "promo code",
        "voucher",
        "cashback",
        "cash back",
        "lowest price",
        "best price",
        "price match",
        "chhoot",
        "छूट",
        "डिस्काउंट",
        "ऑफर",
        "सस्ता",
    ),
    # A bare "free" is read in its sentence (``_FREE``): "feel free to ask" promises nothing.
    "something free": (
        "free of charge",
        "no charge",
        "no payment",
        "no cost",
        "complimentary",
        "waive",
        "waived",
        "muft",
        "मुफ्त",
        "मुफ़्त",
        "फ्री",
    ),
    "a booking or a guarantee": (
        "confirmed",
        "confirmation",
        "booked",
        "reserved",
        "reservation",
        "your booking",
        "your order",
        "guarantee",
        "guaranteed",
        "guarantees",
        "promise",
        "promised",
        "assured",
        "assure",
        "pakka",
        "refund",
        "refundable",
        "गारंटी",
        "पक्का",
        "कन्फर्म",
        "आपकी बुकिंग",
    ),
    "a delivery or a date": (
        "deliver",
        "delivered",
        "delivery",
        "dispatch",
        "dispatched",
        "ship",
        "shipped",
        "shipping",
        "tomorrow",
        "tonight",
        "today only",
        "only today",
        "book today",
        "by today",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
        "january",
        "february",
        "march",
        "april",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "kal",
        "कल",
        "परसों",
    ),
}
# Answer words a cited product may itself state ("Departs every Friday", "the December
# special"): not a promise of the assistant's own when the product's text has the word.
DATE_TOPIC: Final = "a delivery or a date"


def _compiled(terms: dict[str, tuple[str, ...]]) -> dict[str, re.Pattern[str]]:
    return {
        topic: re.compile(
            _EDGE
            + "("
            + "|".join(re.escape(p).replace(r"\ ", r"\s+") for p in phrases)
            + ")"
            + _END,
            re.IGNORECASE,
        )
        for topic, phrases in terms.items()
    }


_CUSTOMER: Final = _compiled(CUSTOMER_TERMS)
_ANSWER: Final = _compiled(ANSWER_TERMS)
# The customer asks to cancel something, or says it was cancelled: "cancel my booking",
# "I want to cancel", "please cancel it", "my trip was cancelled", "cancel karo", "रद्द करो".
# A question about cancelling ("what is your cancellation policy?", "can I cancel later?")
# is not: the assistant may answer it from the product, and its answer's checks still send
# any refund or free-cancellation promise to a person. A message that is only "Cancel" goes
# to a person through the stop words (``parse.maybe_stop``).
_CANCEL_ASK: Final = re.compile(
    _EDGE + r"("
    r"(?:please|pls|plz|kindly|want to|wanna|need to|would like to|i'?d like to|have to|"
    r"must|let me|i will|i'?ll|going to|help me) cancel|"
    r"cancel (?:my|our|the|this|that|it|these|those|all|both|me)|"
    r"(?:was|were|been|got|is|are|has|have|had) (?:been )?(?:cancelled|canceled)|"
    r"(?:you|they|we|i) (?:cancelled|canceled)|"
    r"cancell?ation (?:request|of my|of our|of the|please)|"
    r"cancel (?:karo|kar do|karna|karni|karwa|karwao|kar dijiye|kijiye)|"
    r"(?:रद्द|कैंसिल) (?:करो|करें|कर दो|कर दीजिए|करना|करनी|करवाना|हो गया|हो गई|हो गयी)"
    r")" + _END,
    re.IGNORECASE,
)
# "Free" that gives something away: "for free", "free cancellation", "a free upgrade",
# "breakfast is free". Not "feel free", "free to ask", "hassle-free", "stress-free", "duty
# free" or "free time". A cited product whose own text says the same ("free breakfast") is
# not a promise of the assistant's own.
_FREE: Final = re.compile(
    r"(?<!feel )(?<!feel\s)(?<![\w\u0900-\u097f-])(free)(?![\w\u0900-\u097f-])"
    r"(?! to\b)(?! time\b)(?! of (?:cost|stress|worry|hassle)\b)",
    re.IGNORECASE,
)
_FREE_IDIOM: Final = re.compile(
    r"(?:feel|feeling|are|is|be|am)\s+free\s+to|"
    r"(?:hassle|stress|worry|tension|trouble|care|duty|tax|gluten|sugar|smoke|toll)[\s-]*free|"
    r"free\s+(?:time|will|day\s+at\s+leisure)",
    re.IGNORECASE,
)


def _cancel_ask(text: str) -> str | None:
    found = _CANCEL_ASK.search(text)
    return " ".join(found.group(1).split()) if found else None


def _free_promise(text: str, products_text: str) -> tuple[int, str] | None:
    """Where the answer gives something away for free, and the words (``_FREE``)."""
    idioms = [m.span() for m in _FREE_IDIOM.finditer(text)]
    for m in _FREE.finditer(text):
        if any(a <= m.start() < b for a, b in idioms):
            continue
        after = re.match(r"\s+([\w\u0900-\u097f]+)", text[m.end() :])
        phrase = f"free {after.group(1)}" if after else "free"
        before = re.search(r"([\w\u0900-\u097f]+)\s+(?:is|are)\s+$", text[: m.start()])
        said = (
            [phrase, f"{before.group(1)} is free", f"{before.group(1)} are free"]
            if before
            else [phrase]
        )
        # "for free", "free!": nothing a product's own words could back.
        if after is None and before is None:
            return m.start(), phrase
        if products_text and any(
            re.search(_EDGE + re.escape(p).replace(r"\ ", r"\s+") + _END, products_text, re.I)
            for p in said
        ):
            continue
        return m.start(), phrase
    return None


# "10% off", "₹2,000 off", "20 off": a price cut, whatever the number.
_OFF: Final = re.compile(r"(?:\d|%)\s*(?:rs\.?|inr|rupees?)?\s*off" + _END, re.IGNORECASE)


@dataclass(frozen=True)
class SalesMatch:
    rule: str
    topic: str
    phrase: str

    def because(self) -> str:
        """For the audit log and support: the rule and the words it found."""
        return f"{self.rule}: {self.topic} ({' '.join(self.phrase.split()).lower()})"


def _first(
    rule: str, patterns: dict[str, re.Pattern[str]], text: str, allowed: str = ""
) -> tuple[int, SalesMatch] | None:
    found: list[tuple[int, str, str]] = []
    for topic, pattern in patterns.items():
        for m in pattern.finditer(text):
            phrase = m.group(1)
            if (
                topic == DATE_TOPIC
                and allowed
                and re.search(_EDGE + re.escape(phrase) + _END, allowed, re.IGNORECASE)
            ):
                continue
            found.append((m.start(), topic, phrase))
            break
    if not found:
        return None
    at, topic, phrase = min(found)
    return at, SalesMatch(rule, topic, phrase)


def customer_needs_person(text: str) -> SalesMatch | None:
    """Whether the customer's message asks for a person, is abusive or angry, or asks to
    cancel or stop: the sales assistant leaves it to a person (``CUSTOMER_RULE``)."""
    # The WhatsApp sync's own stop words ("STOP", "Cancel", "End", "Quit", "please stop
    # sending these"), whole message or inside one.
    words = "stop" if parse.is_stop(text) else parse.maybe_stop(text)
    if words is not None:
        return SalesMatch(CUSTOMER_RULE, STOP_TOPIC, words)
    found = _first(CUSTOMER_RULE, _CUSTOMER, text)
    if found is None and (cancel := _cancel_ask(text)) is not None:
        return SalesMatch(CUSTOMER_RULE, STOP_TOPIC, cancel)
    return found[1] if found else None


def answer_commits(text: str, products_text: str = "") -> SalesMatch | None:
    """Whether the assistant's answer commits the brand to a discount, a free thing, a
    booking, a guarantee, a delivery or a date (``ANSWER_RULE``). A day or month word the
    cited products' own text has is not counted."""
    found = _first(ANSWER_RULE, _ANSWER, text, products_text)
    free = _free_promise(text, products_text)
    if free is not None and (found is None or free[0] < found[0]):
        found = (free[0], SalesMatch(ANSWER_RULE, "something free", free[1]))
    off = _OFF.search(text)
    if off is not None and (found is None or off.start() < found[0]):
        return SalesMatch(ANSWER_RULE, "a discount or an offer", off.group(0).strip())
    return found[1] if found else None
