"""Words a voice can say two ways (backlog Q.1.2), for text that will be read aloud.

An English heteronym is spelt the same but said differently by meaning: "I read it
yesterday" (red) and "read this" (reed); "we live here" (liv) and "we go live" (lyve). A
voice that guesses wrong makes a mistake no spell check sees. Code only finds the words;
whether a sentence leaves the reading open is for the content critic to judge, and it
rewrites the sentence so only one reading is possible.
"""

import re
from collections.abc import Iterable
from typing import Final

# Each word with its two readings, in plain words for the critic and for people.
TWO_READINGS: Final[dict[str, str]] = {
    "read": 'present "reed" (read this) or past "red" (I read it)',
    "live": '"liv" (to live here) or "lyve" (go live, live music)',
    "lives": '"livs" (she lives here) or "lyves" (nine lives)',
    "lead": '"leed" (to lead) or "led" (the metal)',
    "close": '"cloze" (close the door) or "cloce" (close by)',
    "record": '"REC-ord" (a record) or "re-CORD" (to record)',
    "present": '"PREZ-ent" (a gift, now) or "pre-ZENT" (to present)',
    "content": '"CON-tent" (what is made) or "con-TENT" (happy)',
    "minute": '"MIN-it" (60 seconds) or "my-NEWT" (tiny)',
    "wind": '"wind" (the breeze) or "wynd" (to wind up)',
    "wound": '"woond" (an injury) or "wownd" (wound up)',
    "tear": '"teer" (from the eye) or "tair" (to rip)',
    "row": '"roe" (a line) or "rhymes with cow" (a quarrel)',
    "bow": '"boe" (a ribbon) or "rhymes with cow" (to bend)',
    "use": '"yooss" (a use) or "yooz" (to use)',
    "object": '"OB-ject" (a thing) or "ob-JECT" (to disagree)',
    "project": '"PRO-ject" (a plan) or "pro-JECT" (to show)',
    "produce": '"PRO-duce" (fruit and vegetables) or "pro-DUCE" (to make)',
    "refuse": '"REF-yooss" (rubbish) or "re-FYOOZ" (to say no)',
    "permit": '"PER-mit" (a pass) or "per-MIT" (to allow)',
    "invalid": '"IN-va-lid" (a sick person) or "in-VAL-id" (not valid)',
    "desert": '"DEZ-ert" (sand) or "de-ZERT" (to leave)',
    "conduct": '"CON-duct" (behaviour) or "con-DUCT" (to lead)',
    "contract": '"CON-tract" (an agreement) or "con-TRACT" (to shrink)',
    "increase": '"IN-crease" (a rise) or "in-CREASE" (to raise)',
    "separate": '"SEP-rit" (apart) or "SEP-a-rate" (to split)',
    "estimate": '"ES-ti-mit" (a guess) or "ES-ti-mate" (to guess)',
    "moderate": '"MOD-er-it" (not extreme) or "MOD-er-ate" (to run a discussion)',
    "subject": '"SUB-ject" (a topic) or "sub-JECT" (to put through)',
    "polish": '"POL-ish" (to shine) or "POH-lish" (from Poland)',
}
_WORD: Final = re.compile(r"[A-Za-z]+")
MAX_FOUND: Final = 30


def found(texts: Iterable[str]) -> list[str]:
    """Each word of the texts a voice can say two ways, once, with its two readings, in
    the order first met (``read: present "reed" ... or past "red" ...``)."""
    seen: dict[str, str] = {}
    for text in texts:
        for match in _WORD.finditer(text):
            word = match.group(0).casefold()
            if word in TWO_READINGS and word not in seen:
                seen[word] = f"{word}: {TWO_READINGS[word]}"
    return list(seen.values())[:MAX_FOUND]
