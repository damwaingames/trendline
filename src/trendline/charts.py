"""The Charts screen: one stat at a time, over a choice of times."""

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import ceil, floor, log10
from statistics import fmean
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.content import Content
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Label

from trendline.graph import (
    DATA,
    MARK,
    TARGET,
    Cell,
    Points,
    bar_columns,
    days_per_bar,
    line_dots,
    line_scale,
    lines,
    share_bars,
)
from trendline.page import MUTED, Page, months_away
from trendline.stats import TITLES, Bars, Lines, Stat, read_stats
from trendline.store import Store
from trendline.targets import Break
from trendline.week import this_week

Targets = Sequence[tuple[float, ...]]
# The background between the ends of a range.
BAND = "on $primary 25%"
BREAK = "$foreground 30%"
# Marks a day from before there was a target, on a chart that has some.
NO_TARGET = "○"
# Columns kept for the values up the side.
AXIS = 6

# How many months each choice goes back. None is everything.
TIMES = {
    "last month": 1,
    "last 3 months": 3,
    "last 6 months": 6,
    "last year": 12,
    "everything": None,
}


# Each character by which quarters it fills: top left 1, top right 2, then below 4, 8.
QUARTERS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"


@dataclass(frozen=True)
class Scale:
    """Turns a value into rows up from the bottom of a chart."""

    low: float
    per: float

    def row(self, value: float) -> int:
        return round((value - self.low) * self.per)


def target_scale(values: Points, targets: Targets, height: int) -> Scale:
    """Leaves a row at each end. A small miss looks small, as it covers at least 40%."""
    ends = [end for target in targets for end in target]
    shown = [value for value in values if value is not None] + ends
    if not ends:
        return Scale(0, (height - 1) / (max(shown) or 1))
    covers = max(max(shown) - min(shown), 0.4 * max(ends)) or 1
    low = max(0, (max(shown) + min(shown) - covers) / 2)
    per = (height - 3) / covers
    return Scale(low - 1 / per, per)


def day_slots(width: int, count: int) -> tuple[int, list[range], list[range]]:
    """Where each day's bar and target line go, in whole columns or in halves.

    The first part is how many to a column. Two days share one if there isn't room.
    """
    if count > width:
        left = (2 * width - count) // 2
        each = [range(left + n, left + n + 1) for n in range(count)]
        return 2, each, each
    bars = [bar_columns(width, count, n) for n in range(count)]
    return 1, bars, [range(bar.start, bar.start + width // count) for bar in bars]


def from_target(
    values: Points, targets: Targets, width: int, height: int
) -> tuple[list[list[Cell]], Scale, list[int]]:
    """A bar for each day, from its target to its value.

    So its length is how far over or under that day was. With a range, it starts from
    the nearest end, and a day inside the range is a dot. With no targets at all, bars
    start at zero. Also gives the scale and each bar's middle column, for the labels.
    """
    scale = target_scale(values, targets, height)
    from_zero = not any(targets)
    halves, places, spans = day_slots(width, len(values))
    columns = [place[len(place) // 2] // halves for place in places]
    units = 2 if halves == 2 else 8
    # How much of each slot is filled: from the bottom, or from the top if negative.
    filled: dict[tuple[int, int], int] = {}
    cells: dict[tuple[int, int], Cell] = {}
    lined: dict[tuple[int, int], int] = {}
    dots: dict[tuple[int, int], Cell] = {}
    days = zip(values, targets, places, spans, columns, strict=True)
    for value, target, place, span, middle in days:
        if from_zero:
            target = (0,)
        # Zero is the bottom edge, just under the first row.
        ends = [-1] if from_zero else [scale.row(end) for end in target]
        for row in ends:
            for slot in span:
                key = row, slot // halves
                lined[key] = lined.get(key, 0) | 1 << slot % halves
        if value is None:
            continue
        if not target or target[0] <= value <= target[-1]:
            dots[scale.row(value), middle] = "•" if target else NO_TARGET, DATA
            continue
        over = value > target[-1]
        row = ends[-1] + 1 if over else ends[0] - 1
        far = value - target[-1] if over else target[0] - value
        left = max(1, round(far * scale.per * units))
        while left > 0:
            for slot in place:
                filled[row, slot] = min(left, units) * (1 if over else -1)
            left -= units
            row += 1 if over else -1

    for (row, slot), part in filled.items():
        column = slot // halves
        if halves == 2:
            quarters = 0
            for half in (0, 1):
                found = filled.get((row, 2 * column + half), 0)
                top, bottom = found in (2, -1, -2), found in (1, 2, -2)
                quarters |= (top + 4 * bottom) << half
            cells[row, column] = QUARTERS[quarters], DATA
        elif part in (8, -8):
            cells[row, column] = "█", DATA
        elif part > 0:
            cells[row, column] = chr(0x2580 + part), DATA
        else:
            # No character fills from the top, so fill the rest and swap the colours.
            cells[row, column] = chr(0x2588 + part), f"{DATA} reverse"
    for (row, column), sides in lined.items():
        line = "━" if halves == 1 else " ╸╺━"[sides]
        cells[row, column] = line, TARGET
    # In front of the lines, or a day at the end of its range would look missed.
    cells |= dots
    rows = [
        [cells.get((row, column), (" ", "")) for column in range(width)]
        for row in reversed(range(height))
    ]
    return rows, scale, columns


def ticks(low: float, high: float, most: int) -> list[float]:
    """Round numbers to label, no more than `most` of them."""
    rough = (high - low) / most
    power = 10 ** floor(log10(rough))
    step = next(times * power for times in (1, 2, 2.5, 5, 10) if times * power >= rough)
    first, last = ceil(low / step), floor(high / step)
    return [round(n * step, 6) for n in range(first, last + 1)]


def with_axes(
    rows: list[list[Cell]], labelled: dict[int, str], below: str
) -> list[list[Cell]]:
    """Values up the side, by how many rows down they are, and dates underneath."""
    sides = [labelled.get(n, "").rjust(AXIS - 1) + " " for n in range(len(rows))]
    charted = [[(side, MUTED), *row] for side, row in zip(sides, rows, strict=True)]
    return [*charted, [(" " * AXIS + below, MUTED)]]


def date_labels(days: Sequence[dt.date], columns: Sequence[int], width: int) -> str:
    """As many dates as fit comfortably, each centred under its day."""
    most = max(2, width // 14)
    apart = max(1, (len(days) - 1) / (most - 1))
    row = ""
    for n in range(most):
        place = min(round(n * apart), len(days) - 1)
        day, column = days[place], columns[place]
        long_ago = len(days) > 366
        text = f"{day:%b %Y}" if long_ago else f"{day.day} {day:%b}"
        start = min(max(0, column - len(text) // 2), width - len(text))
        if not row or start > len(row):
            row = row.ljust(start) + text
    return row


def shade(
    rows: list[list[Cell]],
    days: Sequence[dt.date],
    columns: Sequence[int],
    breaks: Sequence[Break],
) -> None:
    """Fill what's empty on the days of each break."""
    for rest in breaks:
        during = [
            column
            for day, column in zip(days, columns, strict=True)
            if rest.first <= day <= rest.last
        ]
        for row in rows:
            for column in range(during[0], during[-1] + 1) if during else ():
                text, style = row[column]
                if text == " ":
                    row[column] = "░", f"{BREAK} {style}".strip()


def fill_ranges(
    rows: list[list[Cell]],
    ranges: Sequence[tuple[float, float] | None],
    columns: Sequence[int],
    down: Callable[[float], int],
) -> None:
    """Colour the background between the ends of each day's range."""
    ends = [*columns[1:], columns[-1] + 1]
    for found, column, end in zip(ranges, columns, ends, strict=True):
        if found:
            low, high = found
            for row in rows[down(high) // 4 : down(low) // 4 + 1]:
                for place in range(column, max(end, column + 1)):
                    text, style = row[place]
                    if BAND not in style:
                        row[place] = text, f"{style} {BAND}".strip()


def line_chart(
    graph: Lines, breaks: Sequence[Break], width: int, height: int
) -> list[list[Cell]]:
    ends = [end for found in graph.ranges if found for end in found]
    drawn = (*graph.points, *graph.dots, *ends)
    values = [value for value in drawn if value is not None]
    down = line_scale(values, graph.least, height)
    rows = lines(graph.points, graph.dots, down, width, height)
    columns = [x // 2 for x in line_dots(width, len(graph.days))]
    if graph.ranges:
        fill_ranges(rows, graph.ranges, columns, down)
    shade(rows, graph.days, columns, breaks)
    middle, half = (max(values) + min(values)) / 2, graph.least / 2
    low, high = min(*values, middle - half), max(*values, middle + half)
    labelled = {
        down(value) // 4: f"{value:g}" for value in ticks(low, high, height // 3)
    }
    return with_axes(rows, labelled, date_labels(graph.days, columns, width))


def food_chart(
    graph: Bars, breaks: Sequence[Break], width: int, height: int
) -> list[list[Cell]]:
    each = days_per_bar(len(graph.days), 2 * width)
    shared = share_bars(graph.values, graph.targets, 2 * width)
    values, targets = zip(*shared, strict=True)
    rows, scale, middles = from_target(values, targets, width, height)
    columns = [middles[n // each] for n in range(len(graph.days))]
    top = scale.low + (height - 1) / scale.per
    labelled = {
        height - 1 - scale.row(value): f"{value:g}"
        for value in ticks(max(0, scale.low), top, height // 3)
    }
    shade(rows, graph.days, columns, breaks)
    return with_axes(rows, labelled, date_labels(graph.days, columns, width))


def apart(value: float, target: tuple[float, ...]) -> float:
    """How far over a target, or under it if negative. Anywhere in a range is neither."""
    return max(0, value - target[-1]) - max(0, target[0] - value)


def food_summary(graph: Bars) -> str:
    """How far over and under the days were on average, and how many of each."""
    each = zip(graph.values, graph.targets, strict=True)
    found = [
        round(apart(value, target))
        for value, target in each
        if value is not None and target
    ]
    parts = []
    for name, sign in (("over", 1), ("under", -1)):
        far = [sign * gap for gap in found if sign * gap > 0]
        if far:
            days = "day" if len(far) == 1 else "days"
            parts.append(f"{fmean(far):.0f} {graph.unit} {name} on {len(far)} {days}")
    return f"Average {', '.join(parts)}" if parts else ""


class Chart(Widget):
    """One stat's chart, as large as there's room for."""

    stat = reactive(Stat(""))
    breaks: reactive[Sequence[Break]] = reactive(())

    def render(self) -> Content:
        width, height = self.size
        note = next(iter(self.stat.notes), "")
        # The title, the key and the dates take a row each.
        space = max(1, width - AXIS), max(4, height - 3)
        match self.stat.graph:
            case Lines() as graph:
                chart = line_chart(graph, self.breaks, *space)
            case Bars() as graph:
                chart = food_chart(graph, self.breaks, *space)
                each = days_per_bar(len(graph.days), 2 * space[0])
                if each > 1:
                    note += f"   {each} days to a bar"
                if any(text == NO_TARGET for row in chart for text, _ in row):
                    note += f"   {NO_TARGET} no target then"
            case None:
                chart = [[(self.stat.needs, "")]]
        title = f"{self.stat.title}  {self.stat.value}"
        rows = [[(title, "bold"), (f"  {note}", MUTED)], self.key(), *chart]
        return Content("\n").join(Content.assemble(*row) for row in rows)

    def key(self) -> list[Cell]:
        """What the marks on the chart mean, or how far off target the days were."""
        parts: list[list[Cell]] = []
        graph = self.stat.graph
        if isinstance(graph, Bars):
            parts.append([(food_summary(graph), "")])
        if isinstance(graph, Lines) and graph.ranges:
            parts.append([("  ", BAND), (" likely range", MUTED)])
        if isinstance(graph, Lines) and any(graph.dots):
            parts.append([("•", MARK), (" logged", MUTED)])
        if graph and any(
            rest.first <= graph.days[-1] and rest.last >= graph.days[0]
            for rest in self.breaks
        ):
            parts.append([("░", BREAK), (" break", MUTED)])
        spaced = [[*part, ("   ", "")] for part in parts if part[0][0]]
        return [cell for part in spaced for cell in part]


class Charts(Page):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("left", "stat(-1)", "Previous"),
        ("right", "stat(1)", "Next"),
        ("w", "time", "Time"),
    ]

    def __init__(self, name: str, store: Store) -> None:
        super().__init__(name, store)
        self.stat = store.profile().widgets[0]
        self.time = "last 3 months"
        self.stats: dict[str, Stat] = {}

    def contents(self) -> ComposeResult:
        yield Chart(id="chart")

    def on_screen_resume(self) -> None:
        self.today = dt.date.today()
        self.found = this_week(self.store, self.today)
        self.query_one(Chart).breaks = self.store.breaks()
        self.read()

    def read(self) -> None:
        """Work out every stat for the chosen time."""
        self.stats = read_stats(
            self.store, self.found, self.today, self.count(), all_daily=True
        )
        self.query_one("#hint", Label).update(self.time)
        self.show(self.stat)

    def count(self) -> int:
        """How many days the chart covers."""
        months = TIMES[self.time]
        if months:
            return (self.today - months_away(self.today, -months)).days
        return (self.today - self.store.first_day(self.today)).days + 1

    def show(self, name: str) -> None:
        self.stat = name
        if name in self.stats:
            self.query_one(Chart).stat = self.stats[name]

    def action_stat(self, by: int) -> None:
        chosen = self.store.profile().widgets
        names = [*chosen, *(name for name in TITLES if name not in chosen)]
        self.show(names[(names.index(self.stat) + by) % len(names)])

    def action_time(self) -> None:
        times = [*TIMES]
        self.time = times[(times.index(self.time) + 1) % len(times)]
        self.read()
