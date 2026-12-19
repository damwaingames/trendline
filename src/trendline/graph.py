"""Small graphs made of text. Every function returns rows of (text, style) pieces."""

from collections.abc import Sequence
from itertools import pairwise

Cell = tuple[str, str]
Points = Sequence[float | None]

DATA, MARK = "$primary", "$text-muted"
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


def lines(
    points: Points, dots: Points, least: float, width: int, height: int
) -> list[list[Cell]]:
    """A line through the points, with the dots marked apart from it.

    It covers at least `least` from top to bottom, so small changes look small.
    """
    values = [value for value in (*points, *dots) if value is not None]
    middle = (min(values) + max(values)) / 2
    covers = max(max(values) - min(values), least)

    def down(value: float) -> int:
        """How many braille dots below the top."""
        return round((0.5 - (value - middle) / covers) * (height * 4 - 1))

    bits: dict[tuple[int, int], int] = {}

    def mark(x: int, y: int) -> None:
        cell = y // 4, x // 2
        bits[cell] = bits.get(cell, 0) | BRAILLE[y % 4][x % 2]

    placed = [
        (2 * centre(width, len(points), n), down(value))
        for n, value in enumerate(points)
        if value is not None
    ]
    for x, y in placed:
        mark(x, y)
    for (x, y), (next_x, next_y) in pairwise(placed):
        for step in range(next_x - x):
            mark(x + step, round(y + (next_y - y) * step / (next_x - x)))

    cells = {cell: (chr(0x2800 + found), DATA) for cell, found in bits.items()}
    for n, value in enumerate(dots):
        if value is not None:
            cells[down(value) // 4, centre(width, len(dots), n)] = "•", MARK
    return [
        [cells.get((row, column), (" ", "")) for column in range(width)]
        for row in range(height)
    ]


def bars(
    values: Points, targets: Sequence[tuple[float, ...]], width: int, height: int
) -> list[list[Cell]]:
    """A bar for each day, up from zero. A missed day leaves a gap.

    A target is drawn to the nearest half row, so bars near one are nudged to the side
    of it they belong on. A day with a range has a line for each end.
    """
    most = max(value or 0 for value in values)
    highest = max((end for target in targets for end in target), default=0)
    per = height * 8 / most if most else 0
    if highest:
        # Put the highest target exactly on a line, leaving room above it.
        below = max(1, min(height - 1, int(height * highest / max(most, highest))))
        per = min(per or float("inf"), below * 8 / highest)
    cells: dict[tuple[int, int], Cell] = {}
    for n, value in enumerate(values):
        level = round((value or 0) * per)
        if value:
            level = max(1, level)
        marks = set()
        for end in sorted(targets[n]):
            up = 4 * max(1, round(end * per / 4))
            marks.add(up)
            over = (value or 0) > end
            level = max(level, up + 2) if over else min(level, up)
        bar = bar_columns(width, len(values), n)
        for up in marks:
            for column in range(bar.start, bar.start + max(2, width // len(values))):
                cells[up // 8, column] = "─" if up % 8 else "▁", MARK
        for up in range(height):
            full = min(8, level - 8 * up)
            if full > 0:
                for column in bar:
                    cells[up, column] = chr(0x2580 + full), DATA
    return [
        [cells.get((up, column), (" ", "")) for column in range(width)]
        for up in reversed(range(height))
    ]
