"""Rules for a reply the brand leaves in someone else's community (backlog 6.8.3), shared by
the QA checks (``mos.community.reply_qa``) and the drafting agent's output validation.

A reply discloses the brand when one sentence says the writer is with the brand, with the
affiliation bound to the brand's name ("I work at Skyline Travel", "Disclosure: I'm from
Skyline Travel", "we at Skyline Travel", "I am the founder of Skyline Travel", "Skyline
Travel is my company"). A sentence that only names the brand next to some affiliation
("I work at TCS and booked with Skyline Travel", "an employee of Skyline Travel told me")
reads as a customer and does not count. A link is anything that reads as an address: a
scheme, ``www.``, or a host name with a common top-level domain.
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
    bound = _affiliated(brand)
    return any(bound.search(_plain(sentence)) for sentence in _SENTENCE.split(text))


def links(text: str) -> list[str]:
    return [m.group(0).rstrip(".,;:!?)\"'") for m in LINK.finditer(text)]
