"""The grid and its numbers, worked out in code (``map_grid@1``).

A grid of ``size`` by ``size`` points, ``spacing_m`` apart, with the business's own place at
the centre. Row 0 is the north edge and column 0 the west edge. The coordinates of a point
are worked out from the centre when a check runs and are never stored.
"""

import math
from dataclasses import dataclass
from typing import Final

METHOD: Final = "map_grid@1"
METRES_PER_DEGREE: Final = 111_320.0
# The three best places in Google's list are the ones shown first in the Maps app's local
# results ("the local pack"), so this is what "in the top 3" counts.
TOP_PLACES: Final = 3


@dataclass(frozen=True)
class Cell:
    row: int
    col: int


def cells(size: int) -> list[Cell]:
    return [Cell(r, c) for r in range(size) for c in range(size)]


def offset_m(cell: Cell, size: int, spacing_m: int) -> tuple[float, float]:
    """(metres north, metres east) of the centre."""
    mid = size // 2
    return ((mid - cell.row) * spacing_m, (cell.col - mid) * spacing_m)


def at(
    latitude: float, longitude: float, cell: Cell, size: int, spacing_m: int
) -> tuple[float, float]:
    north, east = offset_m(cell, size, spacing_m)
    lat = latitude + north / METRES_PER_DEGREE
    lng = longitude + east / (METRES_PER_DEGREE * max(math.cos(math.radians(lat)), 1e-6))
    return (round(lat, 7), round(((lng + 180) % 360) - 180, 7))


def radius_m(spacing_m: int) -> int:
    """The circle each point's search leans towards: half-way to the next point, at least
    250 m so a tight grid still finds nearby places."""
    return max(spacing_m // 2, 250)


@dataclass(frozen=True)
class Reading:
    """One grid point: ``position`` None means not among the ``seen`` places."""

    position: int | None
    seen: int


@dataclass(frozen=True)
class Summary:
    points: int
    ranked: int
    found: int
    top3: int
    # Decimal string to one place, over the points where the business was found.
    average: str | None
    # Decimal string to one place: points in the top 3 out of the points ranked.
    top3_share: str | None


def summary(points: int, readings: list[Reading]) -> Summary:
    found = [r.position for r in readings if r.position is not None]
    top3 = sum(1 for p in found if p <= TOP_PLACES)
    ranked = len(readings)
    return Summary(
        points=points,
        ranked=ranked,
        found=len(found),
        top3=top3,
        average=f"{sum(found) / len(found):.1f}" if found else None,
        top3_share=f"{100 * top3 / ranked:.1f}" if ranked else None,
    )


def fold(text: str) -> str:
    return " ".join(text.lower().split())
