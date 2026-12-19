"""ASCI disclosure labels (growth backlog G.4.2, G.4.3).

India's Advertising Standards Council's guidelines for influencer advertising (read
2026-12-17) list the labels a paid or material-connection post carries, placed upfront
where a viewer sees them before the content: Advertisement, Ad, Sponsored, Collaboration,
Partnership, Employee, Free gift, Affiliate. ``#ad`` alone is not on the list. The check
is in code (``asci-label@1``): a post's text must start with one of the labels, as a word.
"""

import re
from typing import Final

RULE: Final = "asci-label@1"
LABELS: Final = (
    "Advertisement",
    "Ad",
    "Sponsored",
    "Collaboration",
    "Partnership",
    "Employee",
    "Free gift",
    "Affiliate",
)
# Upfront: within the first words a reader sees.
UPFRONT_CHARS: Final = 80
_LABEL = re.compile(
    r"(?<![\w#])("
    + "|".join(re.escape(label) for label in sorted(LABELS, key=len, reverse=True))
    + r")(?!\w)",
    re.IGNORECASE,
)


def label_in(text: str) -> str | None:
    """The ASCI label at the start of a post's text, or None."""
    found = _LABEL.search(text[:UPFRONT_CHARS])
    if found is None:
        return None
    return next(label for label in LABELS if label.lower() == found.group(1).lower())
