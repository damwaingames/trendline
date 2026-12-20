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


def step(length: float, edges: tuple[float, ...], on_top: bool) -> int:
    """The size's place: -1 below the first edge, len(edges) - 1 above the last.

    A length on an edge belongs to the size above it, or below it when on_top.
    """
    find = bisect_left if on_top else bisect_right
    return find(edges, length) - 1


def size_at(*places: tuple[tuple[str, ...], int]) -> str | Off:
    """The sizes at these places, joined, or off the chart if any is past an end."""
    if not all(0 <= place < len(sizes) for sizes, place in places):
        return OFF_CHART
    return "".join(sizes[place] for sizes, place in places)


type Length = Callable[[Measurements], float | None]


def chest(taken: Measurements) -> float | None:
    return taken.chest_cm


def waist(taken: Measurements) -> float | None:
    return taken.waist_cm


def hip(taken: Measurements) -> float | None:
    return taken.hip_cm


def neck(taken: Measurements) -> float | None:
    return taken.neck_cm


def in_unit(cm_per_unit: float, *lengths: float | None) -> list[float] | None:
    """Rounded, so that a size's own limit converted to cm still counts as that size."""
    known = [round(cm / cm_per_unit, 3) for cm in lengths if cm is not None]
    return known if len(known) == len(lengths) else None


class Chart(NamedTuple):
    """Sizes by one or more measurements, each with its own edges between the sizes."""

    cm_per_unit: float
    sizes: tuple[str, ...]
    on_top: bool
    lengths: tuple[tuple[Length, tuple[float, ...]], ...]


def chart_size(chart: Chart, taken: Measurements) -> str | Off | None:
    """The size for the largest of the measurements.

    Off the chart if any is past the top, or all of them are below the bottom.
    """
    found = in_unit(chart.cm_per_unit, *(length(taken) for length, _ in chart.lengths))
    if not found:
        return None
    edges = (edges for _, edges in chart.lengths)
    place = max(
        step(value, each, chart.on_top)
        for value, each in zip(found, edges, strict=True)
    )
    return size_at((chart.sizes, place))


def least(printed: tuple[float, ...]) -> tuple[float, ...]:
    """Each printed value is the least for its size, with no top end."""
    return (*printed, inf)


def rounded_down(printed: tuple[float, ...]) -> tuple[float, ...]:
    """Each printed value is the least for its size, the last reaching one step on."""
    return (*printed, 2 * printed[-1] - printed[-2])


def rounded_up(printed: tuple[float, ...]) -> tuple[float, ...]:
    """Each printed value is the most for its size, the first reaching one step back."""
    return (2 * printed[0] - printed[1], *printed)


def halfway(printed: tuple[float, ...]) -> tuple[float, ...]:
    """Edges halfway between printed values, and half a step past the first and last."""
    ends = (2 * printed[0] - printed[1], *printed, 2 * printed[-1] - printed[-2])
    return tuple((low + high) / 2 for low, high in pairwise(ends))


class Rule(NamedTuple):
    """How a chart's printed values become the edges between its sizes."""

    edges: Callable[[tuple[float, ...]], tuple[float, ...]]
    # Whether a length on an edge belongs to the size below it.
    on_top: bool = False


LEAST = Rule(least)
ROUNDED_DOWN = Rule(rounded_down)
ROUNDED_UP = Rule(rounded_up, on_top=True)
HALFWAY = Rule(halfway)


def dress_chart(cm_per_unit: float, rule: Rule, rows: Rows) -> Chart:
    """From each size's printed bust, waist and hip."""
    sizes = tuple(size for size, _ in rows)
    columns = zip(*(lengths for _, lengths in rows), strict=True)
    edges = (rule.edges(column) for column in columns)
    lengths = tuple(zip((chest, waist, hip), edges, strict=True))
    return Chart(cm_per_unit, sizes, rule.on_top, lengths)


def length_chart(
    length: Length,
    cm_per_unit: float,
    rule: Rule,
    printed: tuple[float, ...],
    sizes: tuple[str, ...] | None = None,
) -> Chart:
    """By one measurement, named by the printed values unless named otherwise."""
    names = sizes or tuple(f"{value:g}" for value in printed)
    return Chart(cm_per_unit, names, rule.on_top, ((length, rule.edges(printed)),))


# The least chest, waist and hip for each UK dress size, in inches.
UK_DRESSES = dress_chart(
    INCH,
    LEAST,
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
US_DRESSES = dress_chart(
    INCH,
    HALFWAY,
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
DE_DRESSES = dress_chart(
    CM,
    HALFWAY,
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


def uk_bra_size(taken: Measurements) -> str | None:
    """A band to the nearest 2 inches, and a cup for each inch over."""
    found = in_unit(INCH, taken.underbust_cm, taken.chest_cm)
    if not found:
        return None
    under, bust = found
    cup = min(max(0, floor(round(bust - under, 3) + 0.5)), len(UK_CUPS) - 1)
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
    under, bust = found
    bands, cups = chart.bands, chart.cups
    band = step(under, bands.edges, bands.on_top)
    cup = step(round(bust - under, 3), cups.edges, cups.on_top)
    return size_at((bands.sizes, band), (cups.sizes, cup))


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


# Lands' End men's trousers, https://landsend.co.uk/Sizing_Guide_Mens_Trousers/co/3_pd-size-chart.html
# Waists 28 to 42 inches in 2 inch steps, each printed with its waist in cm, from
# 71-75 to 106-110. Between two sizes it says to pick the smaller.
INCH_TROUSERS = length_chart(
    waist,
    CM,
    ROUNDED_DOWN,
    (71, 76, 81, 86, 91, 96, 101, 106),
    tuple(str(inches) for inches in range(28, 44, 2)),
)
# OTTO's men's trousers in regular sizes (Normalgrößen), https://www.otto.de/shoppages/groessentabellen_herren
# EU 40 to 74 for a waist of 66-69 cm to 145-149 cm, in 4 cm ranges up to 50 and 5 cm
# ranges from 52. The short and long fittings depend on leg length, so they're left out.
EU_TROUSERS = length_chart(
    waist,
    CM,
    ROUNDED_DOWN,
    (66, 70, 74, 78, 82, 86, *range(90, 150, 5)),
    tuple(str(size) for size in range(40, 76, 2)),
)


# Charles Tyrwhitt's shirt sizes, https://charlestyrwhitt.com/uk/sizing-guides
# Collars 14.5 to 18 inches in half inches, then 19 and 20, each for a neck of that
# size. Jacamo says to round up to the next half inch between sizes:
# https://www.jacamo.co.uk/pages/how-to-measure-neck-for-shirt
INCH_SHIRTS = length_chart(
    neck, INCH, ROUNDED_UP, (14.5, 15, 15.5, 16, 16.5, 17, 17.5, 18, 19, 20)
)

# OLYMP's collar sizes in cm, as listed by RennerXXL from olymp.com:
# https://www.outdoor-renner.de/blog/olymp-groessentabelle-fuer-herren-hemden.html
# Every whole cm from 36 to 50, then 52 and 54, rounding up between sizes: it says
# to take 52 for 51.
CM_SHIRTS = length_chart(neck, CM, ROUNDED_UP, (*range(36, 51), 52, 54))

# Charles Tyrwhitt's suit jackets, https://www.charlestyrwhitt.com/eu/en_IE/size-guides/AW26-suit-jackets.html
# Sizes 36 to 50 in 2 inch steps, each for a chest of up to that size.
INCH_JACKETS = length_chart(chest, INCH, ROUNDED_UP, tuple(range(36, 52, 2)))

# OTTO's men's jacket sizes, https://www.otto.de/shoppages/groessentabellen_herren
# EU 40 to 78 for a chest of 78-81 cm to 154-157 cm, in 4 cm ranges: each size is
# half the chest, from 1 cm under to just under 1 cm over.
EU_JACKETS = length_chart(chest, 2 * CM, HALFWAY, tuple(range(40, 80, 2)))


DressSystem = Literal["UK", "US", "DE/NL"]
BraSystem = Literal["UK", "EU", "US", "AU/NZ"]
TrouserSystem = Literal["in", "EU"]
ShirtSystem = Literal["in", "cm"]
JacketSystem = Literal["UK/US", "EU"]
# Each size system's own chart.
DRESS_SIZES: dict[DressSystem, Sizes] = {
    "UK": partial(chart_size, UK_DRESSES),
    "US": partial(chart_size, US_DRESSES),
    "DE/NL": partial(chart_size, DE_DRESSES),
}
BRA_SIZES: dict[BraSystem, Sizes] = {
    "UK": uk_bra_size,
    "EU": partial(bra_size, EU_BRAS),
    "US": partial(bra_size, US_BRAS),
    "AU/NZ": partial(bra_size, AU_BRAS),
}

TROUSER_SIZES: dict[TrouserSystem, Sizes] = {
    "in": partial(chart_size, INCH_TROUSERS),
    "EU": partial(chart_size, EU_TROUSERS),
}
SHIRT_SIZES: dict[ShirtSystem, Sizes] = {
    "in": partial(chart_size, INCH_SHIRTS),
    "cm": partial(chart_size, CM_SHIRTS),
}
JACKET_SIZES: dict[JacketSystem, Sizes] = {
    "UK/US": partial(chart_size, INCH_JACKETS),
    "EU": partial(chart_size, EU_JACKETS),
}


class Garment[System: str](NamedTuple):
    # The profile setting that says which system to use, or "off".
    setting: str
    title: str
    charts: Mapping[System, Sizes]
    # The measurements its sizes are worked out from.
    measured: tuple[str, ...]

    @property
    def needs(self) -> str:
        return f"Needs {', '.join(self.measured)}."

    @property
    def worked_out_from(self) -> str:
        *rest, last = self.measured
        return f"{', '.join(rest)} and {last}" if rest else last


GARMENTS = (
    Garment("dress_size", "Dress size", DRESS_SIZES, ("chest", "waist", "hip")),
    Garment("bra_size", "Bra size", BRA_SIZES, ("underbust", "chest")),
    Garment("trouser_size", "Trouser size", TROUSER_SIZES, ("waist",)),
    Garment("shirt_size", "Shirt size", SHIRT_SIZES, ("neck",)),
    Garment("jacket_size", "Jacket size", JACKET_SIZES, ("chest",)),
)
