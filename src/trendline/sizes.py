"""Clothing sizes, worked out from measurements."""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping
from enum import Enum, auto
from functools import partial
from itertools import pairwise
from math import floor, inf
from typing import Literal, NamedTuple

from trendline.entries import Measurements

INCH = 2.54
CM = 1.0


class Off(Enum):
    CHART = auto()


# Past either end of a chart.
OFF_CHART = Off.CHART

type Sizes = Callable[[Measurements], str | Off | None]
type Rows = tuple[tuple[str, tuple[float, float, float]], ...]


class Steps(NamedTuple):
    """Sizes in order, with one more edge than sizes: a size runs between two edges.

    A length on an edge belongs to the size above it, or below it when on_top.
    """

    edges: tuple[float, ...]
    sizes: tuple[str, ...]
    on_top: bool = False


def step(length: float, steps: Steps) -> int:
    """The size's place in steps.sizes: -1 below the first, len(sizes) above the last."""
    find = bisect_left if steps.on_top else bisect_right
    return find(steps.edges, length) - 1


class DressChart(NamedTuple):
    cm_per_unit: float
    # Bust, waist and hip, sharing the same sizes.
    lengths: tuple[Steps, Steps, Steps]


def least_sizes(cm_per_unit: float, rows: Rows) -> DressChart:
    """From the least bust, waist and hip for each size, with no top end."""
    sizes = tuple(size for size, _ in rows)
    columns = zip(*(lengths for _, lengths in rows), strict=True)
    bust, waist, hip = (Steps((*column, inf), sizes) for column in columns)
    return DressChart(cm_per_unit, (bust, waist, hip))


def halfway(printed: tuple[float, ...]) -> tuple[float, ...]:
    """Edges halfway between printed values, and half a step past the first and last."""
    ends = (2 * printed[0] - printed[1], *printed, 2 * printed[-1] - printed[-2])
    return tuple((low + high) / 2 for low, high in pairwise(ends))


def nearest_sizes(cm_per_unit: float, rows: Rows) -> DressChart:
    """From each size's printed bust, waist and hip, choosing the nearest."""
    sizes = tuple(size for size, _ in rows)
    columns = zip(*(lengths for _, lengths in rows), strict=True)
    bust, waist, hip = (Steps(halfway(column), sizes) for column in columns)
    return DressChart(cm_per_unit, (bust, waist, hip))


# The least chest, waist and hip for each UK dress size, in inches.
UK_DRESSES = least_sizes(
    INCH,
    (
        ("6", (0, 0, 0)),
        ("8", (31.5, 24.5, 34.5)),
        ("10", (33.5, 26.5, 36.5)),
        ("12", (35.5, 28.5, 38.5)),
        ("14", (37.5, 30.5, 40.5)),
        ("16", (39.5, 32.5, 42.5)),
        ("18", (41.75, 34.75, 44.75)),
        ("20", (44.25, 37.25, 47.25)),
        ("22", (46.75, 39.75, 49.75)),
        ("24", (49.25, 42.25, 52.25)),
        ("26", (51.75, 44.75, 54.75)),
        ("28", (54.25, 47.25, 57.25)),
        ("30", (56.75, 49.75, 59.75)),
        ("32", (59.25, 52.25, 62.25)),
    ),
)


# Madewell's dress size chart, https://www.madewell.com/dresses-SizeChart.html.
# Bust, waist and hip in inches, smallest size first, as printed: 00 has two rows.
# 18 is printed twice too, as XXL and 1X with the same measurements, so it's here once.
US_DRESSES = nearest_sizes(
    INCH,
    (
        ("00", (31, 24, 34)),
        ("00", (32, 25, 35)),
        ("0", (33, 26, 36)),
        ("2", (34, 27, 37)),
        ("4", (35, 28, 38)),
        ("6", (36, 29, 39)),
        ("8", (37, 30, 40)),
        ("10", (38, 31, 41)),
        ("12", (39.5, 32.5, 42.5)),
        ("14", (41, 34, 44)),
        ("16", (42.5, 35.5, 45.5)),
        ("18", (44, 37, 47)),
        ("20", (46, 39, 49)),
        ("22", (48, 41, 51)),
        ("24", (50, 43, 53)),
        ("26", (52, 45, 55)),
    ),
)


# The DOB size table for women's clothing (Damenoberbekleidung), from the 1994
# measurement survey, as published by Europa-Lehrmittel: https://www.europa-lehrmittel.de/media/dc/ce/g0/1756301265/DOB%20Groentabelle%201994%20+%20Internationale.pdf
# Bust, waist and hip in cm, smallest size first.
DE_DRESSES = nearest_sizes(
    CM,
    (
        ("32", (76, 62, 86)),
        ("34", (80, 65, 90)),
        ("36", (84, 68, 94)),
        ("38", (88, 72, 97)),
        ("40", (92, 76, 100)),
        ("42", (96, 80, 103)),
        ("44", (100, 84, 106)),
        ("46", (104, 88, 109)),
        ("48", (110, 94.5, 114)),
        ("50", (116, 101, 119)),
        ("52", (122, 107.5, 124)),
        ("54", (128, 114, 129)),
        ("56", (134, 120.5, 134)),
        ("58", (140, 127, 139)),
        ("60", (146, 133.5, 144)),
    ),
)


# One for each inch between the underbust and the chest, from 0.
UK_CUPS = ("AA", "A", "B", "C", "D", "DD", "E", "F", "FF", "G", "GG", "H", "HH", "J")


def in_unit(cm_per_unit: float, *lengths: float | None) -> list[float] | None:
    """Rounded, so that a size's own limit converted to cm still counts as that size."""
    known = [round(cm / cm_per_unit, 3) for cm in lengths if cm is not None]
    return known if len(known) == len(lengths) else None


def dress_size(chart: DressChart, taken: Measurements) -> str | Off | None:
    """The size for the largest of chest, waist and hip.

    Off the chart if any is past the top, or all three are below the bottom.
    """
    found = in_unit(chart.cm_per_unit, taken.chest_cm, taken.waist_cm, taken.hip_cm)
    if not found:
        return None
    sizes = chart.lengths[0].sizes
    place = max(
        step(length, steps) for length, steps in zip(found, chart.lengths, strict=True)
    )
    return sizes[place] if 0 <= place < len(sizes) else OFF_CHART


def uk_bra_size(taken: Measurements) -> str | None:
    """A band to the nearest 2 inches, and a cup for each inch over."""
    found = in_unit(INCH, taken.underbust_cm, taken.chest_cm)
    if not found:
        return None
    under, chest = found
    cup = min(max(0, floor(round(chest - under, 3) + 0.5)), len(UK_CUPS) - 1)
    return f"{2 * floor(under / 2 + 0.5)}{UK_CUPS[cup]}"


class BraChart(NamedTuple):
    cm_per_unit: float
    # By underbust, and then by how much more the chest is.
    bands: Steps
    cups: Steps


def bra_size(chart: BraChart, taken: Measurements) -> str | Off | None:
    found = in_unit(chart.cm_per_unit, taken.underbust_cm, taken.chest_cm)
    if not found:
        return None
    under, chest = found
    band = step(under, chart.bands)
    cup = step(round(chest - under, 3), chart.cups)
    if not (0 <= band < len(chart.bands.sizes) and 0 <= cup < len(chart.cups.sizes)):
        return OFF_CHART
    return f"{chart.bands.sizes[band]}{chart.cups.sizes[cup]}"


# EN 13402, as explained by Mobilefish: https://www.mobilefish.com/popupwindow/en13402_pictogram_help_all.php?help=cup
# The band is the underbust to the nearest 5 cm, from 60 to 125. Each cup covers
# 2 cm of chest over underbust, more than its low end and up to its high end,
# starting at more than 10 cm for AA.
EU_BRAS = BraChart(
    CM,
    Steps(
        tuple(band - 2.5 for band in range(60, 135, 5)),
        tuple(str(band) for band in range(60, 130, 5)),
    ),
    Steps(
        tuple(range(10, 30, 2)), ("AA", "A", "B", "C", "D", "E", "F", "G", "H"), True
    ),
)

# Bare Necessities, https://www.barenecessities.com/blogs/learn/how-to-measure-your-bra-size
# The band is the underbust to the nearest inch, an odd number rounded up to the next
# even one, from 28 to 58. Each inch of chest over underbust, to the nearest inch, is
# one cup, with AA for less than 1 inch.
US_BRAS = BraChart(
    INCH,
    Steps(
        tuple(band - 1.5 for band in range(28, 62, 2)),
        tuple(str(band) for band in range(28, 60, 2)),
    ),
    Steps(
        (-inf, *(inches + 0.5 for inches in range(16))),
        (
            *("AA", "A", "B", "C", "D", "DD/E", "DDD/F", "DDDD/G"),
            *("H", "I", "J", "K", "L", "M", "N", "O"),
        ),
    ),
)

# Triumph Australia, https://au.triumph.com/pages/size-charts
# Bands 8 to 24 for underbusts of 62 to 107 cm in 5 cm steps. The chart prints
# whole centimetres, so each step changes halfway between them: 67.5 cm is a 10.
# Its cups step 2 cm at a time like EN 13402, from more than 10 cm for AA, with
# DD after D and then single letters.
AU_BRAS = BraChart(
    CM,
    Steps(
        (61.5, *(cm + 0.5 for cm in range(67, 108, 5))),
        tuple(str(band) for band in range(8, 26, 2)),
    ),
    Steps(
        tuple(range(10, 32, 2)),
        ("AA", "A", "B", "C", "D", "DD", "E", "F", "G", "H"),
        True,
    ),
)


DressSystem = Literal["UK", "US", "DE/NL"]
BraSystem = Literal["UK", "EU", "US", "AU/NZ"]
# Each size system's own chart.
DRESS_SIZES: dict[DressSystem, Sizes] = {
    "UK": partial(dress_size, UK_DRESSES),
    "US": partial(dress_size, US_DRESSES),
    "DE/NL": partial(dress_size, DE_DRESSES),
}
BRA_SIZES: dict[BraSystem, Sizes] = {
    "UK": uk_bra_size,
    "EU": partial(bra_size, EU_BRAS),
    "US": partial(bra_size, US_BRAS),
    "AU/NZ": partial(bra_size, AU_BRAS),
}


class Garment[System: str](NamedTuple):
    # The profile setting that says which system to use, or "off".
    setting: str
    title: str
    charts: Mapping[System, Sizes]
    needs: str


GARMENTS = (
    Garment("dress_size", "Dress size", DRESS_SIZES, "Needs chest, waist, hip."),
    Garment("bra_size", "Bra size", BRA_SIZES, "Needs chest, underbust."),
)
