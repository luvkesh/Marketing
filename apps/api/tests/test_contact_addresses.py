"""Addresses in one form and their keyed hashes (backlog 6.5.1)."""

from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from pydantic import SecretStr

from mos.contacts import addresses
from mos.contacts.imports import _when
from mos.core.config import Settings
from mos.core.errors import ProblemError


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (" Asha.Rao@Example.COM ", "asha.rao@example.com"),
        ("a+news@mail.example.in", "a+news@mail.example.in"),
        ("ravi@bücher.de", "ravi@xn--bcher-kva.de"),
        ("ops@example.com.", "ops@example.com"),
    ],
)
def test_an_email_address_is_kept_in_one_form(given: str, kept: str) -> None:
    assert addresses.email(given) == kept


@pytest.mark.parametrize(
    "given",
    [
        "",
        "Asha <asha@example.com>",
        "asha@example",
        "asha..rao@example.com",
        "@example.com",
        "asha@-example.com",
        "asha@example.c0m",
        "as ha@example.com",
        f"{'a' * 65}@example.com",
        f"a@{'b' * 250}.com",
    ],
)
def test_an_address_that_is_not_plain_is_refused(given: str) -> None:
    with pytest.raises(addresses.AddressError):
        addresses.email(given)


@pytest.mark.parametrize(
    ("given", "code", "kept"),
    [
        ("+91 98765 43210", "91", "+919876543210"),
        ("098765-43210", "91", "+919876543210"),
        ("9876543210", "91", "+919876543210"),
        ("919876543210", "91", "+919876543210"),
        ("0044 20 7946 0958", "91", "+442079460958"),
        ("(415) 555-2671", "1", "+14155552671"),
        # The trunk 0 after the country code is dropped where the national plan uses one.
        ("+44 020 7946 0958", "91", "+442079460958"),
        ("+44 (0)20 7946 0958", "91", "+442079460958"),
        ("+44 20 7946 0958", "91", "+442079460958"),
        ("0044 (0)20 7946 0958", "91", "+442079460958"),
        ("+49 (0)30 123456", "91", "+4930123456"),
        ("+91 098765 43210", "91", "+919876543210"),
        ("+61 (0)2 9374 4000", "91", "+61293744000"),
        # Italy, San Marino and Côte d'Ivoire keep the 0: it is part of the number there.
        ("+39 06 6982 1234", "91", "+390669821234"),
        ("+378 0549 882 555", "91", "+3780549882555"),
        ("+225 07 1234 5678", "91", "+2250712345678"),
        # A country without a trunk 0 keeps what was written.
        ("+1 415 555 2671", "91", "+14155552671"),
    ],
)
def test_a_phone_number_is_kept_in_e164(given: str, code: str, kept: str) -> None:
    assert addresses.phone(given, code) == kept


@pytest.mark.parametrize("given", ["12345", "+0123456789", "phone me", "+91 98", "12345678"])
def test_a_phone_number_without_a_country_code_or_digits_is_refused(given: str) -> None:
    with pytest.raises(addresses.AddressError):
        addresses.phone(given)


def test_a_request_gets_a_problem_naming_the_kind() -> None:
    with pytest.raises(ProblemError) as caught:
        addresses.parse("email", "not an address")
    assert (caught.value.status, caught.value.code) == (422, "invalid_email")
    with pytest.raises(ProblemError) as caught:
        addresses.parse("phone", "123")
    assert caught.value.code == "invalid_phone"


def test_hashes_are_keyed_by_organization_and_kind() -> None:
    org, other = uuid4(), uuid4()
    one = addresses.address_hash(org, "email", "asha@example.com")
    assert one == addresses.address_hash(org, "email", "asha@example.com")
    assert len(one) == 64
    assert one != addresses.address_hash(other, "email", "asha@example.com")
    assert one != addresses.address_hash(org, "phone", "asha@example.com")
    assert "asha" not in one


def test_import_dates_without_a_zone_are_read_in_the_given_zone() -> None:
    assert _when("2026-03-01") == datetime(2026, 3, 1, tzinfo=UTC)
    assert _when("2026-03-01T10:30:00") == datetime(2026, 3, 1, 10, 30, tzinfo=UTC)
    assert _when("2026-03-01T10:30:00+05:30") == datetime(2026, 3, 1, 5, 0, tzinfo=UTC)
    # The brand's day: 1 March in New York starts at 05:00 UTC, in Kolkata at 18:30 the day before.
    new_york, kolkata = ZoneInfo("America/New_York"), ZoneInfo("Asia/Kolkata")
    assert _when("2026-03-01", new_york) == datetime(2026, 3, 1, 5, 0, tzinfo=UTC)
    assert _when("2026-03-01", kolkata) == datetime(2026, 2, 28, 18, 30, tzinfo=UTC)
    assert _when("2026-03-01T10:30:00", kolkata) == datetime(2026, 3, 1, 5, 0, tzinfo=UTC)
    # A time with its own zone keeps it, whatever the brand's.
    assert _when("2026-03-01T10:30:00Z", kolkata) == datetime(2026, 3, 1, 10, 30, tzinfo=UTC)
    with pytest.raises(addresses.AddressError):
        _when("1st March")


def test_hosted_environments_need_their_own_hash_key() -> None:
    hosted = {
        "environment": "staging",
        "av_scanner": "clamd",
        "embedding_provider": "bedrock_cohere",
        "execution_token_secret": SecretStr("x" * 40),
    }
    with pytest.raises(ValueError, match="MOS_CONTACT_HASH_KEY is required"):
        _ = Settings(**hosted).contact_hash_secret  # type: ignore[arg-type]
    short = Settings(**hosted, contact_hash_key=SecretStr("short"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="32"):
        _ = short.contact_hash_secret
    ok = Settings(**hosted, contact_hash_key=SecretStr("k" * 40))  # type: ignore[arg-type]
    assert ok.contact_hash_secret == b"k" * 40
    assert Settings(environment="ci").contact_hash_secret  # a development key, local and CI


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ("12", "too short: it has 2 digits"),
        ("98450 12345 678", "has 13 digits: a number without a country code has 10"),
        ("+91 98450 12345 678 999", "has 18 digits with its country code"),
        ("phone me", "only digits"),
        ("+0123456789", "does not start with 0"),
        # With +91 or 0091 an Indian number still has 10 digits (w1-6).
        ("0091 98450", "too short: it has 5 digits after \\+91, and an Indian number has 10"),
        ("+91 98450", "too short: it has 5 digits after \\+91"),
        ("+91 98450 123456", "too long: it has 11 digits after \\+91"),
        ("+1 415 555 267", "too short: it has 9 digits after \\+1"),
    ],
)
def test_a_refused_phone_number_says_what_is_wrong_with_it(given: str, says: str) -> None:
    """A number too short or too long is not asked for a country code it may already have."""
    with pytest.raises(addresses.AddressError, match=says):
        addresses.phone(given)


def test_an_email_stop_is_by_a_person_only_when_one_recorded_it() -> None:
    from mos.contacts.service import stopped_by_person

    assert stopped_by_person("unsubscribe", "opt-out recorded (manual)")
    assert not stopped_by_person("unsubscribe", "opt-out recorded (unsubscribe)")
    assert not stopped_by_person("unsubscribe", "unsubscribe link")
    assert not stopped_by_person("whatsapp_opt_out", "opt-out recorded (manual)")
