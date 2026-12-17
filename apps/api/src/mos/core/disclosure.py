"""Rules for a reply the brand leaves in someone else's community (backlog 6.8.3), shared by
the QA checks (``mos.community.reply_qa``) and the drafting agent's output validation.

A reply discloses the brand when one sentence names the brand and says the writer is with
it ("I work at Skyline Travel", "Disclosure: I'm from Skyline Travel", "we at Skyline
Travel"). A link is anything that reads as an address: a scheme, ``www.``, or a host name
with a common top-level domain.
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
LINK: Final = re.compile(
    r"https?://\S+|\bwww\.\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|net|org|io|co|app|"
    r"dev|ai|info|biz|me|ly|gl|to|travel)\b(?:/\S*)?",
    re.IGNORECASE,
)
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


def links(text: str) -> list[str]:
    return [m.group(0).rstrip(".,;:!?)\"'") for m in LINK.finditer(text)]
