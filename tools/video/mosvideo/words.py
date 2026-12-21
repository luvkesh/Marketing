"""Words the English voice could read two ways (heteronyms), and how a script says which.

The voice guesses a heteronym's reading from the grammar of the sentence, and it guesses
wrong often enough to matter: "I read it yesterday" read as "reed", "the post goes live" read
as "to live" (owner, 2026-12-21). So no line may leave it to the guess: a line with one of
these words names the reading with `say_as`, for example `say_as: { read: past, live: on-air }`.
A line that uses the same word both ways spells each one out in `speak` instead, with the
voice's phonemes: `[read](/ɹˈɛd/)`.

The phonemes are the English voice's own (misaki, American), taken from its dictionary.
"""

from __future__ import annotations

import re

# word -> reading -> (phonemes, what it means). Readings are named so a reviewer can tell
# them apart without phonetics.
HETERONYMS: dict[str, dict[str, tuple[str, str]]] = {
    "read": {"present": ("ɹˈid", "reed: to read now"), "past": ("ɹˈɛd", "red: was read")},
    "live": {
        "to-live": ("lˈɪv", "liv: to live somewhere"),
        "on-air": ("lˈIv", "lyve: go live, a live event"),
    },
    "lives": {"to-live": ("lˈɪvz", "livz: she lives here"), "life": ("lˈIvz", "lyvz: saves lives")},
    "lead": {"to-lead": ("lˈid", "leed: to lead, a sales lead"), "metal": ("lˈɛd", "led: the metal")},
    "leads": {"to-lead": ("lˈidz", "leedz: she leads, sales leads"), "metal": ("lˈɛdz", "ledz")},
    "use": {"noun": ("jˈus", "yoos: the use of it"), "verb": ("jˈuz", "yooz: to use it")},
    "uses": {"noun": ("jˈusᵻz", "yoosiz: many uses"), "verb": ("jˈuzᵻz", "yooziz: she uses it")},
    "used": {"verb": ("jˈuzd", "yoozd: I used it"), "used-to": ("jˈust", "yoost: used to, used to it")},
    "close": {"to-close": ("klˈOz", "kloze: close the door"), "near": ("klˈOs", "klose: close by")},
    "closes": {"to-close": ("klˈOzᵻz", "klozez: the shop closes"), "near": ("klˈOsᵻz", "kloses")},
    "content": {
        "noun": ("kˈɑntɛnt", "CON-tent: posts and pictures"),
        "happy": ("kəntˈɛnt", "con-TENT: happy"),
    },
    "subject": {
        "noun": ("sˈʌbʤɛkt", "SUB-ject: a subject line"),
        "verb": ("səbʤˈɛkt", "sub-JECT: to subject"),
    },
    "row": {"line": ("ɹˈO", "roh: in a row"), "argument": ("ɹˈW", "rau: a quarrel")},
    "address": {
        "noun": ("ˈædɹɛs", "AD-dress: an email address"),
        "verb": ("ədɹˈɛs", "ad-DRESS: to address it"),
    },
    "minute": {"time": ("mˈɪnət", "MIN-it: a minute"), "tiny": ("mInˈut", "my-NOOT: tiny")},
    "import": {"noun": ("ˈɪmpˌɔɹt", "IM-port: an import"), "verb": ("ɪmpˈɔɹt", "im-PORT: to import")},
    "record": {"noun": ("ɹˈɛkəɹd", "REK-ord: a record"), "verb": ("ɹəkˈɔɹd", "ri-KORD: to record")},
    "records": {"noun": ("ɹˈɛkəɹdz", "REK-ordz: records"), "verb": ("ɹəkˈɔɹdz", "ri-KORDZ: it records")},
    "perfect": {
        "adjective": ("pˈɜɹfəkt", "PER-fect: a perfect day"),
        "verb": ("pəɹfˈɛkt", "per-FECT: to perfect"),
    },
    "present": {
        "noun": ("pɹˈɛzᵊnt", "PREZ-ent: a present, at present"),
        "verb": ("pɹizˈɛnt", "pre-ZENT: to present"),
    },
    "presents": {
        "noun": ("pɹˈɛzᵊnts", "PREZ-ents: presents"),
        "verb": ("pɹizˈɛnts", "pre-ZENTS: it presents"),
    },
    "object": {"noun": ("ˈɑbʤəkt", "OB-ject: a thing"), "verb": ("əbʤˈɛkt", "ob-JECT: to object")},
    "project": {"noun": ("pɹˈɑʤˌɛkt", "PROJ-ect: a project"), "verb": ("pɹəʤˈɛkt", "pro-JECT: to project")},
    "projects": {"noun": ("pɹˈɑʤˌɛkts", "PROJ-ects"), "verb": ("pɹəʤˈɛkts", "pro-JECTS")},
    "produce": {"noun": ("pɹˈOdˌus", "PRO-duce: fresh food"), "verb": ("pɹədˈus", "pro-DUCE: to make")},
    "permit": {"noun": ("pˈɜɹmɪt", "PER-mit: a permit"), "verb": ("pəɹmˈɪt", "per-MIT: to allow")},
    "refuse": {"rubbish": ("ɹˈɛfjˌus", "REF-yoos: rubbish"), "verb": ("ɹəfjˈuz", "re-FYOOZ: to say no")},
    "wind": {"air": ("wˈɪnd", "wind: the wind"), "turn": ("wˈInd", "wynd: to wind up")},
    "tear": {"crying": ("tˈɪɹ", "teer: a tear"), "rip": ("tˈɛɹ", "tair: to tear")},
    "desert": {"sand": ("dˈɛzəɹt", "DEZ-ert: sand"), "leave": ("dəzˈɜɹt", "de-ZERT: to abandon")},
    "contract": {
        "noun": ("kˈɑntɹˌækt", "CON-tract: an agreement"),
        "verb": ("kəntɹˈækt", "con-TRACT: to shrink"),
    },
    "increase": {
        "noun": ("ˈɪnkɹˌis", "IN-crease: an increase"),
        "verb": ("ɪnkɹˈis", "in-CREASE: to increase"),
    },
    "decrease": {
        "noun": ("dˈikɹˌis", "DE-crease: a decrease"),
        "verb": ("dəkɹˈis", "de-CREASE: to decrease"),
    },
    "export": {"noun": ("ˈɛkspˌɔɹt", "EX-port: an export"), "verb": ("ɛkspˈɔɹt", "ex-PORT: to export")},
    "progress": {
        "noun": ("pɹˈɑɡɹəs", "PROG-ress: progress made"),
        "verb": ("pɹəɡɹˈɛs", "pro-GRESS: to move on"),
    },
    "estimate": {
        "noun": ("ˈɛstəmət", "EST-i-mit: an estimate"),
        "verb": ("ˈɛstəmˌAt", "EST-i-mate: to estimate"),
    },
    "estimates": {"noun": ("ˈɛstəməts", "EST-i-mits"), "verb": ("ˈɛstəmˌAts", "EST-i-mates")},
    "separate": {"adjective": ("sˈɛpəɹət", "SEP-rit: apart"), "verb": ("sˈɛpəɹˌAt", "SEP-a-rate: to split")},
    "conduct": {"noun": ("kˈɑndˌʌkt", "CON-duct: behaviour"), "verb": ("kəndˈʌkt", "con-DUCT: to run")},
    "polish": {"shine": ("pˈɑlɪʃ", "POL-ish: to polish"), "poland": ("pˈOlɪʃ", "POLE-ish: from Poland")},
    "invalid": {"not-valid": ("ɪnvˈælɪd", "in-VAL-id: not valid"), "patient": ("ˈɪnvəlɪd", "IN-va-lid: ill")},
    "bass": {"music": ("bˈAs", "base: low notes"), "fish": ("bˈæs", "bass: the fish")},
    "bow": {"bend": ("bˈW", "bau: to bow"), "knot": ("bˈO", "boh: a ribbon")},
    "wound": {"injury": ("wˈund", "woond: a wound"), "turned": ("wˈWnd", "wownd: wound up")},
    "attribute": {
        "noun": ("ˈætɹəbjˌut", "AT-tri-bute: a quality"),
        "verb": ("ətɹˈɪbjut", "a-TRIB-ute: to credit"),
    },
}

# A word the line spells out itself: [word](/phonemes/).
MARKED = re.compile(r"\[([^\]]+)\]\(/[^)]*/\)")


def unmarked_heteronyms(text: str) -> list[str]:
    """The heteronyms in a spoken text, leaving out those it spells out itself."""
    plain = MARKED.sub(" ", text)
    return [w.lower() for w in re.findall(r"[A-Za-z]+", plain) if w.lower() in HETERONYMS]


def problems(text: str, say_as: dict[str, str]) -> list[str]:
    """What a line must still say about its heteronyms; empty when every one is settled."""
    out = []
    for word in dict.fromkeys(unmarked_heteronyms(text)):
        senses = HETERONYMS[word]
        if word not in say_as:
            choices = "; ".join(f"{k} = {v[1]}" for k, v in senses.items())
            out.append(f'"{word}" can be read two ways: add say_as: {{ {word}: ... }} ({choices})')
        elif say_as[word] not in senses:
            out.append(f"say_as {word}: {say_as[word]!r} is not one of {', '.join(senses)}")
    for word in say_as:
        if word not in HETERONYMS:
            out.append(f"say_as {word}: not a word the voice could read two ways")
        elif word not in unmarked_heteronyms(text):
            out.append(f"say_as {word}: the line does not use it")
    return out


def forced(say_as: dict[str, str]) -> dict[str, str]:
    """word -> phonemes for the readings a line names."""
    return {w: HETERONYMS[w][s][0] for w, s in say_as.items() if w in HETERONYMS and s in HETERONYMS[w]}
