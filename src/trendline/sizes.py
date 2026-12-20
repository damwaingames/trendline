"""Clothing sizes, worked out from measurements."""

from collections.abc import Callable
from functools import partial
from math import floor

from trendline.describe import date_of
from trendline.entries import Measurements
from trendline.profile import Profile

# The least chest, waist and hip for each UK dress size, in inches.
UK_DRESSES = {
    "6": (0, 0, 0),
    "8": (31.5, 24.5, 34.5),
    "10": (33.5, 26.5, 36.5),
    "12": (35.5, 28.5, 38.5),
    "14": (37.5, 30.5, 40.5),
    "16": (39.5, 32.5, 42.5),
    "18": (41.75, 34.75, 44.75),
    "20": (44.25, 37.25, 47.25),
    "22": (46.75, 39.75, 49.75),
    "24": (49.25, 42.25, 52.25),
    "26": (51.75, 44.75, 54.75),
    "28": (54.25, 47.25, 57.25),
    "30": (56.75, 49.75, 59.75),
    "32": (59.25, 52.25, 62.25),
}


# One for each inch between the underbust and the chest, from 0.
UK_CUPS = ("AA", "A", "B", "C", "D", "DD", "E", "F", "FF", "G", "GG", "H", "HH", "J")


def inches(*lengths: float | None) -> list[float] | None:
    """Rounded, so that a size's own limit converted to cm still counts as that size."""
    known = [round(cm / 2.54, 3) for cm in lengths if cm is not None]
    return known if len(known) == len(lengths) else None


type Sizes = Callable[[Measurements], str | None]


def dress_size(
    chart: dict[str, tuple[float, float, float]], taken: Measurements
) -> str | None:
    """The size that fits the largest of the three, from the least of each for a size."""
    found = inches(taken.chest_cm, taken.waist_cm, taken.hip_cm)
    if not found:
        return None
    return [
        size
        for size, least in chart.items()
        if any(length >= limit for length, limit in zip(found, least, strict=True))
    ][-1]


def uk_bra_size(taken: Measurements) -> str | None:
    """A band to the nearest 2 inches, and a cup for each inch over."""
    found = inches(taken.underbust_cm, taken.chest_cm)
    if not found:
        return None
    under, chest = found
    cup = min(max(0, floor(round(chest - under, 3) + 0.5)), len(UK_CUPS) - 1)
    return f"{2 * floor(under / 2 + 0.5)}{UK_CUPS[cup]}"


# Each size system's own chart. These decide which systems there are to choose from.
DRESS_SIZES: dict[str, Sizes] = {"UK": partial(dress_size, UK_DRESSES)}
BRA_SIZES: dict[str, Sizes] = {"UK": uk_bra_size}


def size_cells(
    size: Sizes, taken: list[Measurements], needs: str
) -> tuple[str, str, str, str]:
    """The latest size, the ones it was before, and its date."""
    found = [(entry.date, worn) for entry in taken if (worn := size(entry))]
    if not found:
        return "", "", "", needs
    day, now = found[-1]
    if len(found) == 1:
        return now, "", "", date_of(day)
    return now, f"from {found[-2][1]}", f"from {found[0][1]}", date_of(day)


type Row = tuple[str, str, str, str, str, str]


def size_rows(profile: Profile, taken: list[Measurements]) -> list[Row]:
    """A row for each garment that has a size system chosen, keyed by its setting."""
    rows: list[Row] = []
    for name, title, system, systems, needs in (
        (
            "dress_size",
            "Dress size",
            profile.dress_size,
            DRESS_SIZES,
            "Needs chest, waist, hip.",
        ),
        (
            "bra_size",
            "Bra size",
            profile.bra_size,
            BRA_SIZES,
            "Needs chest, underbust.",
        ),
    ):
        if system != "off":
            cells = size_cells(systems[system], taken, needs)
            rows.append((name, f"{title} ({system})", *cells))
    return rows
