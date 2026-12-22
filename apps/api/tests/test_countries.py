from mos.core.countries import COUNTRY_CODES, is_country


def test_only_assigned_codes_are_countries() -> None:
    assert len(COUNTRY_CODES) == 249
    for code in ("IN", "AE", "GB", "US", "FJ", "SS"):
        assert is_country(code)
    for code in ("ZZ", "UK", "EU", "XK", "AA", "in", "IND", ""):
        assert not is_country(code)
