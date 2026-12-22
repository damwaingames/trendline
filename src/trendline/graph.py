"""Small graphs made of text. Every graph is rows of (text, style) pieces."""

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from itertools import combinations, pairwise
from math import ceil, inf
from statistics import fmean

from trendline.describe import ABOVE, ASIDE, BELOW

Cell = tuple[str, str]
Points = Sequence[float | None]

DATA, MARK = "$primary", "$text-muted"
# The app works out these two oranges, so that each is clear on what's behind it.
TARGET, TARGET_ON_BAR = "$target", "$target-on-bar on $primary"
MOST_LETTERS = 14
# Small graphs keep targets apart when one is at least this many times another.
FAR = 1.05
# The bit for each dot in a braille character, by row and then column.
BRAILLE = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))


def bar_columns(width: int, count: int, number: int) -> range:
    """Where one day's bar goes. It's an odd width, so that it has a middle column."""
    each = max(1, width // count)
    wide = max(1, each - 1 - each % 2)
    left = (width - each * (count - 1) - wide) // 2 + number * each
    return range(left, left + wide)


def centre(width: int, count: int, number: int) -> int:
    bar = bar_columns(width, count, number)
    return bar[len(bar) // 2]


def line_dots(width: int, count: int) -> list[int]:
    """The braille dot across for each point. Two fit in a column."""
    if width // count > 1:
        return [2 * centre(width, count, n) for n in range(count)]
    return [int((n + 0.5) * 2 * width / count) for n in range(count)]


def line_scale(values: Points, least: float, height: int) -> Callable[[float], int]:
    """How many braille dots below the top a value goes.

    It covers at least `least` from top to bottom, so small changes look small.
    """
    known = [value for value in values if value is not None]
    middle = (min(known) + max(known)) / 2
    covers = max(max(known) - min(known), least)
    return lambda value: round((0.5 - (value - middle) / covers) * (height * 4 - 1))


def lines(
    points: Points,
    dots: Points,
    down: Callable[[float], int],
    width: int,
    height: int,
    aside: Points = (),
) -> list[list[Cell]]:
    """A line through the points, with the dots marked apart from it.

    Values set aside are marked too, and kept inside the graph.
    """

    bits: dict[tuple[int, int], int] = {}

    def mark(x: int, y: int) -> None:
        cell = y // 4, x // 2
        bits[cell] = bits.get(cell, 0) | BRAILLE[y % 4][x % 2]

    across = line_dots(width, len(points))
    placed = [
        (x, down(value))
        for x, value in zip(across, points, strict=True)
        if value is not None
    ]
    for x, y in placed:
        mark(x, y)
    for (x, y), (next_x, next_y) in pairwise(placed):
        steps = max(next_x - x, abs(next_y - y))
        for n in range(steps):
            along = n / steps
            mark(round(x + (next_x - x) * along), round(y + (next_y - y) * along))

    cells = {cell: (chr(0x2800 + found), DATA) for cell, found in bits.items()}
    crowded = sum(value is not None for value in dots) > 2 * width
    for x, value in zip(across, dots, strict=bool(dots)):
        cell = None if value is None else (down(value) // 4, x // 2)
        # With several dots to a column, they would hide the line.
        if cell and (cell not in cells or not crowded):
            cells[cell] = "•", MARK
    lowest = height * 4 - 1
    for x, value in zip(across, aside, strict=bool(aside)):
        if value is not None:
            y = down(value)
            sign = ABOVE if y < 0 else BELOW if y > lowest else ASIDE
            cells[min(max(y, 0), lowest) // 4, x // 2] = sign, MARK
    return [
        [cells.get((row, column), (" ", "")) for column in range(width)]
        for row in range(height)
    ]


def days_per_bar(count: int, width: int) -> int:
    return max(1, ceil(count / max(1, width)))


def share_bars(
    values: Points, targets: Sequence[tuple[float, ...]], width: int
) -> list[tuple[float | None, tuple[float, ...]]]:
    """Each bar's value and target. Without a column for each day, some share one.

    A shared bar is the average of its logged days, and so is its target. If only some
    of them had a target, the rest are left out, or it could look over when it wasn't.
    """
    each = days_per_bar(len(values), width)
    every = [*zip(values, targets, strict=True)]
    shared = []
    for start in range(0, len(every), each):
        days = every[start : start + each]
        logged = [day for day in days if day[0] is not None]
        logged = [day for day in logged if day[1]] or logged
        eaten = [value for value, _ in logged if value is not None]
        marks = [target for _, target in logged or days if target]
        average = tuple(map(fmean, zip(*marks, strict=True)))
        shared.append((fmean(eaten) if eaten else None, average))
    return shared


def bar_scale(
    values: Points, targets: Sequence[tuple[float, ...]], height: int
) -> float:
    """How many eighths of a row each unit takes."""
    most = max(value or 0 for value in values)
    highest = max((end for target in targets for end in target), default=0)
    per = height * 8 / (max(most, highest) or 1)
    if highest:
        # Put the highest target exactly on a line, leaving room above it.
        below = max(1, min(height - 1, int(height * highest / max(most, highest))))
        if any(len(set(target)) > 1 for target in targets):
            # Two lines need two rows, even if that cuts off the top of a tall bar.
            below = max(2, below)
        per = min(per, below * 8 / highest)
    return per


def spread(
    targets: Sequence[tuple[float, ...]], per: float, height: int
) -> dict[float, int]:
    """How many half rows up each target goes, with clearly different ones kept apart.

    If there aren't enough rows, the closest ones share a line.
    """
    ends = sorted({target[0] for target in targets if len(set(target)) == 1})
    nearest = [max(2, round(end * per / 4)) for end in ends]
    ratios = {
        (low, high): round(ends[high] / ends[low], 6) if ends[low] else inf
        for low, high in combinations(range(len(ends)), 2)
    }
    for least in sorted({ratio for ratio in ratios.values() if ratio >= FAR}):
        up = [*nearest]
        for (low, high), ratio in reversed(ratios.items()):
            up[low] = min(up[low], up[high] - (ratio >= least))
        up = [max(2, place) for place in up]
        for (low, high), ratio in ratios.items():
            up[high] = max(up[high], up[low] + (ratio >= least))
        if up[-1] < 2 * height:
            return dict(zip(ends, up, strict=True))
    return dict(zip(ends, nearest, strict=True))


def bars(
    values: Points,
    targets: Sequence[tuple[float, ...]],
    per: float,
    width: int,
    height: int,
    lines_up: Mapping[float, int] | None = None,
) -> list[list[Cell]]:
    """A bar for each day, up from zero. A missed day leaves a gap.

    A target is drawn over the bars, to the nearest half row above the bottom one. Bars
    near one are nudged to the side of it they belong on. A day with a range has a line
    for each end. `lines_up` gives other places for single targets, in half rows.
    """
    cells: dict[tuple[int, int], Cell] = {}
    for n, value in enumerate(values):
        level = round((value or 0) * per)
        if value:
            level = max(1, level)
        ends = sorted(set(targets[n]))
        marks = [4 * max(2, round(end * per / 4)) for end in ends]
        if lines_up and len(ends) == 1:
            marks = [4 * lines_up[ends[0]]]
        if len({up // 8 for up in marks}) < len(marks):
            # Both ends are in one row, which only has space for one line.
            high = max(16, marks[-1] // 8 * 8)
            marks = [high - 4, high]
        for end, up in zip(ends, marks, strict=True):
            over = (value or 0) > end
            level = max(level, up + 2) if over else min(level, up)
        bar = bar_columns(width, len(values), n)
        for up in range(height):
            full = min(8, level - 8 * up)
            if full > 0:
                for column in bar:
                    cells[up, column] = chr(0x2580 + full), DATA
        for up in marks:
            line = "━" if up % 8 else "▁"
            for column in range(bar.start, bar.start + max(1, width // len(values))):
                on_bar = column in bar and level > up
                cells[up // 8, column] = line, TARGET_ON_BAR if on_bar else TARGET
    return [
        [cells.get((up, column), (" ", "")) for column in range(width)]
        for up in reversed(range(height))
    ]


def labels(
    days: Sequence[dt.date], columns: Sequence[int], width: int, dated: bool = False
) -> list[Cell]:
    """A letter under each day, or the first and last date if there are too many."""
    row = [" "] * width
    if not dated and len(days) == len(columns) <= MOST_LETTERS:
        for day, column in zip(days, columns, strict=True):
            row[column] = f"{day:%a}"[0]
        return [("".join(row), MARK)]
    first, last = (f"{day.day} {day:%b}" for day in (days[0], days[-1]))
    if len(days) == 1:
        return [(last.center(width), MARK)]
    start, end = columns[0], columns[-1] + 1
    if end - start <= len(first) + len(last):
        start, end = 0, width
    text = " " * start + first + last.rjust(end - start - len(first))
    return [(text.ljust(width), MARK)]
