"""Places an ad can reach, in the product's own words (ads part of the local reach work).

A place is one string, so stored audiences stay plain lists:

- a country: its ISO 3166-1 alpha-2 code, ``"IN"``;
- a state or other first-level region: its ISO 3166-2 code, ``"IN-MH"``;
- a city: its region's code, a slash and its name as people write it, ``"IN-MH/Pune"``.

Indian states and union territories are listed here (``INDIA_REGIONS``, ISO 3166-2:IN as
of its 2023-11-23 change: Telangana ``IN-TS``, Uttarakhand ``IN-UK``); other countries'
regions are taken by their ISO 3166-2 form. The platforms' own ids (Meta's location keys,
Google's geo target constants) are found by each connector at the time it sends, from the
place's name, so nothing here invents a platform id.

Two places where one holds the other (``IN`` and ``IN-MH``, or ``IN-MH`` and
``IN-MH/Pune``) are refused together: the platforms treat overlapping places as an error
(Meta) or count them twice, and which one was meant is the person's call.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Final

# ISO 3166-2:IN, read 2026-12-20 (https://en.wikipedia.org/wiki/ISO_3166-2:IN, which
# follows the ISO Online Browsing Platform): 28 states and 8 union territories.
INDIA_REGIONS: Final[dict[str, str]] = {
    "IN-AN": "Andaman and Nicobar Islands",
    "IN-AP": "Andhra Pradesh",
    "IN-AR": "Arunachal Pradesh",
    "IN-AS": "Assam",
    "IN-BR": "Bihar",
    "IN-CH": "Chandigarh",
    "IN-CG": "Chhattisgarh",
    "IN-DH": "Dadra and Nagar Haveli and Daman and Diu",
    "IN-DL": "Delhi",
    "IN-GA": "Goa",
    "IN-GJ": "Gujarat",
    "IN-HR": "Haryana",
    "IN-HP": "Himachal Pradesh",
    "IN-JK": "Jammu and Kashmir",
    "IN-JH": "Jharkhand",
    "IN-KA": "Karnataka",
    "IN-KL": "Kerala",
    "IN-LA": "Ladakh",
    "IN-LD": "Lakshadweep",
    "IN-MP": "Madhya Pradesh",
    "IN-MH": "Maharashtra",
    "IN-MN": "Manipur",
    "IN-ML": "Meghalaya",
    "IN-MZ": "Mizoram",
    "IN-NL": "Nagaland",
    "IN-OD": "Odisha",
    "IN-PY": "Puducherry",
    "IN-PB": "Punjab",
    "IN-RJ": "Rajasthan",
    "IN-SK": "Sikkim",
    "IN-TN": "Tamil Nadu",
    "IN-TS": "Telangana",
    "IN-TR": "Tripura",
    "IN-UP": "Uttar Pradesh",
    "IN-UK": "Uttarakhand",
    "IN-WB": "West Bengal",
}

_COUNTRY = re.compile(r"^[A-Z]{2}$")
_REGION = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,3}$")
_JOINERS: Final = frozenset(" .'-\u2019")
MAX_CITY: Final = 80


def _city_name(text: str) -> bool:
    """Letters of any script first, then letters, marks, digits, spaces and a few joiners
    (no slash, so the form stays one string)."""
    if not text or not unicodedata.category(text[0]).startswith("L"):
        return False
    return all(unicodedata.category(c)[0] in "LMN" or c in _JOINERS for c in text)


@dataclass(frozen=True, slots=True)
class Place:
    country: str
    region: str | None = None
    city: str | None = None

    @property
    def kind(self) -> str:
        return "city" if self.city else "region" if self.region else "country"

    @property
    def code(self) -> str:
        if self.city:
            return f"{self.region}/{self.city}"
        return self.region or self.country

    def holds(self, other: "Place") -> bool:
        """Whether ``other`` is inside this place (and not the same place)."""
        if self == other or self.city:
            return False
        if self.region:
            return other.region == self.region and other.city is not None
        return other.country == self.country and other.kind != "country"


def parse(raw: str) -> Place:
    """A place from its string form; raises ``ValueError`` saying what is wrong."""
    text = " ".join(str(raw).split())
    if "/" in text:
        region, _, city = text.partition("/")
        region, city = region.strip().upper(), city.strip()
        if not _REGION.match(region):
            raise ValueError(f"{raw!r}: a city is its state's code, a slash and its name")
        if region.startswith("IN-") and region not in INDIA_REGIONS:
            raise ValueError(f"{raw!r}: {region} is not an Indian state or union territory")
        if len(city) > MAX_CITY or not _city_name(city):
            raise ValueError(f"{raw!r}: a city's name is letters, up to {MAX_CITY}")
        return Place(region[:2], region, city)
    code = text.upper()
    if _COUNTRY.match(code):
        return Place(code)
    if _REGION.match(code):
        if code.startswith("IN-") and code not in INDIA_REGIONS:
            raise ValueError(f"{raw!r}: not an Indian state or union territory")
        return Place(code[:2], code)
    raise ValueError(f"{raw!r}: a place is a country code, a state code or state/city")


def name(place: Place) -> str:
    """The place in words, for people (a country's name comes from the browser's own
    list on the web side; here it stays the code)."""
    if place.city:
        return f"{place.city}, {INDIA_REGIONS.get(place.region or '', place.region)}"
    if place.region:
        return INDIA_REGIONS.get(place.region, place.region)
    return place.country


def normalize(raw: list[str]) -> list[str]:
    """Places parsed, deduplicated (cities case-blind) and sorted; raises ``ValueError``
    for a malformed place or for two that overlap."""
    found: dict[str, Place] = {}
    for item in raw:
        place = parse(item)
        found.setdefault(place.code.casefold(), place)
    places = list(found.values())
    for outer in places:
        for inner in places:
            if outer.holds(inner):
                raise ValueError(f"{inner.code} is inside {outer.code}: keep one of them")
    return sorted(p.code for p in places)


def countries_of(codes: list[str] | tuple[str, ...]) -> list[str]:
    """The countries the places are in, sorted."""
    return sorted({parse(c).country for c in codes})


# ISO 3166-1 alpha-2, the 249 officially assigned codes (ISO Online Browsing Platform, read
# 2026-12-22). "ZZ" and other user-assigned codes are not countries.
COUNTRIES: Final = frozenset(
    """
    AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ
    BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM
    DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS
    GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN
    KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ
    MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM
    PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV
    SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI
    VN VU WF WS YE YT ZA ZM ZW
    """.split()  # noqa: SIM905 - 249 codes read better as a block
)


def known_country(code: str) -> str:
    """``code`` when it is an ISO 3166-1 alpha-2 country; ValueError otherwise."""
    if code not in COUNTRIES:
        raise ValueError(
            f"{code!r} is not a country code (ISO 3166-1 alpha-2), for example IN or GB"
        )
    return code
