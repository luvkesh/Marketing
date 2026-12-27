"""Rules for a reply the brand leaves in someone else's community (backlog 6.8.3), shared by
the QA checks (``mos.community.reply_qa``) and the drafting agent's output validation.

A reply discloses the brand when one sentence says the writer is with the brand, with the
affiliation bound to the brand's name ("I work at Skyline Travel", "Disclosure: I'm from
Skyline Travel", "we at Skyline Travel", "I am the founder of Skyline Travel", "Skyline
Travel is my company"). A sentence that only names the brand next to some affiliation
("I work at TCS and booked with Skyline Travel", "an employee of Skyline Travel told me")
reads as a customer and does not count. A link is anything that reads as an address: a
scheme, ``www.``, an e-mail address, or a host name: labels joined by dots that end in a
two-letter (country) top-level domain or a common generic one, or any host with a path after
it. Text is NFKC-normalized first (so full-width letters and dots read as plain ones) and
written-out dots ("pay[.]com", "pay (dot) com", "pay dot com") count as dots, so a hidden
address is still an address.
"""

import re
import unicodedata
from typing import Final

# A phrase that says the writer is with what follows it; the brand must come right after.
_BEFORE_BRAND: Final = (
    r"(?:i work (?:at|for|with|in)|i'?m (?:from|with|at)|i am (?:from|with|at)|we at|here at|"
    r"on behalf of|i represent|(?:our|my) team (?:at|of)|"
    r"(?:i'?m|i am|we'?re|we are) affiliated with|"
    r"(?:i'?m|i am) (?:part of|on) (?:the )?team (?:at|of)|"
    r"(?:i|we) (?:run|own|built|founded|co-?founded|started|make)|"
    r"(?:i'?m|i am) (?:the|a|an|one of the) (?:[a-z-]+ ){0,2}"
    r"(?:founder|co-?founder|owner|ceo|employee|staff member|member of staff|partner|"
    r"director|manager)s? (?:of|at|for|with))"
)
# Generic top-level domains people meet in messages (any two-letter one is a country's).
_GENERIC_TLDS: Final = (
    "com|net|org|info|biz|edu|gov|mil|int|app|dev|ai|io|co|me|ly|gl|to|travel|shop|store|"
    "site|online|xyz|link|page|live|life|world|today|tech|space|website|web|fun|email|cloud|"
    "pro|digital|agency|media|news|blog|guru|help|support|pay|money|finance|bank|click|one|"
    "vip|win|bid|icu|cyou|buzz|top|club|rest|bar|ink|art|design|studio|tours|holiday|"
    "holidays|flights|booking|deals|sale|offer|gift|gifts|cash|loan|loans|claim|bet|games|"
    "game|run|zone|host|services|solutions|network|systems|center|plus|best|free|wiki|"
    "mobi|name|asia|global|group|team|company|business|ltd|inc|llc|tel|tv|fm|am|gg|"
    "ws|cc|su|wtf|lol|ooo|onion|bit|eth|crypto|nft|wallet|zip|mov|example|test|invalid|local|"
    "localhost"
)
_LABEL: Final = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"

# The brand first, then a phrase that makes it the writer's.
_AFTER_BRAND: Final = r"(?:is|was) (?:my|our) (?:own )?(?:company|employer|business|startup|firm)"
_MY_COMPANY: Final = r"(?:my|our) (?:company|employer|business|startup|firm),? (?:is )?"


def _affiliated(brand: str) -> re.Pattern[str]:
    b = re.escape(brand)
    return re.compile(
        rf"(?<![\w'])(?:{_BEFORE_BRAND} (?:the )?{b}|{_MY_COMPANY}(?:the )?{b}|{b} {_AFTER_BRAND})"
        r"(?!\w)"
    )


LINK: Final = re.compile(
    r"[a-z][a-z0-9+.-]{1,20}://\S+|\bwww\.\S+"
    r"|[\w.+-]+@" + _LABEL + r"(?:\." + _LABEL + r")+"
    r"|\b" + _LABEL + r"(?:\." + _LABEL + r")*\.(?:[a-z]{2}|" + _GENERIC_TLDS + r")\b"
    r"(?![.-]?\w)(?:[/?#]\S*)?"
    r"|\b" + _LABEL + r"(?:\." + _LABEL + r")*\.[a-z]{2,24}/\S*",
    re.IGNORECASE,
)
# A dot written out or wrapped so a filter misses it: "[.]", "(.)", "(dot)", "[dot]", " dot ".
_WRITTEN_DOT: Final = re.compile(
    r"\s*[\[({<]\s*(?:\.|dot)\s*[\])}>]\s*|(?<=\w)\s+dot\s+(?=\w)", re.IGNORECASE
)
_HIDDEN: Final = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))
_SENTENCE: Final = re.compile(r"[.!?]+(?=\s|$)|\n+")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    return " ".join(text.casefold().split())


def has_disclosure(text: str, brand_name: str) -> bool:
    brand = _plain(brand_name)
    if not brand:
        return False
    bound = _affiliated(brand)
    return any(bound.search(_plain(sentence)) for sentence in _SENTENCE.split(text))


def link_text(text: str) -> str:
    """``text`` as the link check reads it: NFKC, no zero-width characters, written-out dots
    as dots."""
    plain = unicodedata.normalize("NFKC", text).translate(_HIDDEN)
    return _WRITTEN_DOT.sub(".", plain)


def links(text: str) -> list[str]:
    """Every address in ``text`` (as normalized by :func:`link_text`), in order."""
    return [m.group(0).rstrip(".,;:!?)\"'") for m in LINK.finditer(link_text(text))]
