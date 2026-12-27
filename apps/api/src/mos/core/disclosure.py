"""Rules for a reply the brand leaves in someone else's community (backlog 6.8.3), shared by
the QA checks (``mos.community.reply_qa``) and the drafting agent's output validation.

A reply discloses the brand when one sentence names the brand and says the writer is with
it ("I work at Skyline Travel", "Disclosure: I'm from Skyline Travel", "we at Skyline
Travel"). A link is anything that reads as an address: a scheme, ``www.``, an e-mail address,
or a host name: labels joined by dots that end in a two-letter (country) top-level domain or
a common generic one, or any host with a path after it. Text is NFKC-normalized first (so
full-width letters and dots read as plain ones) and written-out dots ("pay[.]com", "pay (dot) com",
"pay dot com") count as dots, so a hidden address is still an address.
"""

import re
import unicodedata
from typing import Final

AFFILIATION: Final = re.compile(
    r"\b(disclosure|i work (at|for|with)|i'?m (from|with)|i am (from|with)|we at|"
    r"here at|on behalf of|i represent|affiliated with|employee|our team|the team at|"
    r"(i|we) (run|built|make))\b",
    re.IGNORECASE,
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
    for sentence in _SENTENCE.split(text):
        plain = _plain(sentence)
        if brand in plain and AFFILIATION.search(plain):
            return True
    return False


def link_text(text: str) -> str:
    """``text`` as the link check reads it: NFKC, no zero-width characters, written-out dots
    as dots."""
    plain = unicodedata.normalize("NFKC", text).translate(_HIDDEN)
    return _WRITTEN_DOT.sub(".", plain)


def links(text: str) -> list[str]:
    """Every address in ``text`` (as normalized by :func:`link_text`), in order."""
    return [m.group(0).rstrip(".,;:!?)\"'") for m in LINK.finditer(link_text(text))]
