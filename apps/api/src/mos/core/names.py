"""Names people give things (a competitor, a goal, a campaign): trimmed, and refused when
nothing in them would show (only spaces, or invisible characters such as a zero-width
space), so a list never gets an empty-looking row (bug t6-9)."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator

# Format characters (zero-width space, joiners, direction marks, BOM) and the Unicode
# spaces that str.strip does not treat as space.
_INVISIBLE = {"Cf", "Zs", "Zl", "Zp", "Cc"}


def _shows(ch: str) -> bool:
    return unicodedata.category(ch) not in _INVISIBLE and not ch.isspace()


def visible_name(value: str) -> str:
    """``value`` without invisible characters at either end; ValueError when nothing in it
    shows."""
    start, end = 0, len(value)
    while start < end and not _shows(value[start]):
        start += 1
    while end > start and not _shows(value[end - 1]):
        end -= 1
    if start == end:
        raise ValueError("a name needs at least one letter, digit or sign that shows")
    return value[start:end]


# A name field: ``name: VisibleName = Field(min_length=1, max_length=200)``.
VisibleName = Annotated[str, AfterValidator(visible_name)]
