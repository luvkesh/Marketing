"""Places an ad can reach (mos.core.places)."""

import pytest

from mos.core import places


def test_a_place_is_a_country_a_state_or_a_city() -> None:
    assert places.parse("in") == places.Place("IN")
    assert places.parse("in-tn") == places.Place("IN", "IN-TN")
    assert places.parse(" IN-MH /  Navi  Mumbai ") == places.Place("IN", "IN-MH", "Navi Mumbai")
    assert places.parse("IN-KL/തിരുവനന്തപുരം").kind == "city"
    assert places.parse("AE-DU").code == "AE-DU"
    assert places.name(places.parse("IN-MH/Pune")) == "Pune, Maharashtra"
    for bad in ("India", "IN-XX", "IN-XX/Pune", "IN-MH/", "IN-MH/12", "IN-MH/a/b", "X" * 3):
        with pytest.raises(ValueError, match=r"place|state|city"):
            places.parse(bad)


def test_india_has_36_states_and_union_territories_with_the_2023_codes() -> None:
    assert len(places.INDIA_REGIONS) == 36
    assert places.INDIA_REGIONS["IN-TS"] == "Telangana"
    assert places.INDIA_REGIONS["IN-UK"] == "Uttarakhand"
    assert "IN-TG" not in places.INDIA_REGIONS


def test_places_are_deduplicated_sorted_and_never_overlap() -> None:
    assert places.normalize(["in-tn", "AE", "IN-MH/Pune", "in-mh/PUNE"]) == [
        "AE",
        "IN-MH/Pune",
        "IN-TN",
    ]
    with pytest.raises(ValueError, match="IN-TN is inside IN"):
        places.normalize(["IN", "IN-TN"])
    with pytest.raises(ValueError, match="IN-MH/Pune is inside IN-MH"):
        places.normalize(["IN-MH", "IN-MH/Pune"])
    assert places.normalize(["IN-MH/Pune", "IN-KA"]) == ["IN-KA", "IN-MH/Pune"]
    assert places.countries_of(["IN-MH/Pune", "AE", "IN-KA"]) == ["AE", "IN"]
