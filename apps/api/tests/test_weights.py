from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mos.objectives.weights import WeightError, display_percentages, normalize


def _ids(n: int) -> list[UUID]:
    return sorted((uuid4() for _ in range(n)), key=str)


def test_reference_mock_280_percent() -> None:
    ids = _ids(5)
    raw = dict(zip(ids, [5, 5, 100, 100, 70], strict=True))
    weights = normalize(raw)
    assert sum(weights.values()) == Decimal(1)
    shown = display_percentages(weights)
    assert [shown[i] for i in ids] == [Decimal(x) for x in ("1.8", "1.8", "35.7", "35.7", "25.0")]
    assert sum(shown.values()) == Decimal("100.0")


@pytest.mark.parametrize("raw", [{}, {uuid4(): 0, uuid4(): 0}, {uuid4(): 101}, {uuid4(): -1}])
def test_invalid(raw: dict[UUID, int]) -> None:
    with pytest.raises(WeightError):
        normalize(raw)


@given(st.lists(st.integers(min_value=0, max_value=100), min_size=1, max_size=12).filter(any))
def test_properties(values: list[int]) -> None:
    ids = _ids(len(values))
    weights = normalize(dict(zip(ids, values, strict=True)))
    assert sum(weights.values()) == Decimal(1)
    assert all(w >= 0 for w in weights.values())
    shown = display_percentages(weights)
    assert sum(shown.values()) == Decimal("100.0")
    for i, v in zip(ids, values, strict=True):
        if v == 0:
            assert weights[i] == 0
