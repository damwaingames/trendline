"""The Charts screen: one stat at a time, over a choice of times."""

import datetime as dt
from collections.abc import Callable, Sequence
from math import ceil, floor, log10
from statistics import fmean
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import BindingType
from textual.content import Content
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Label

from trendline.describe import ABOVE, ASIDE, BELOW
from trendline.graph import (
    MARK,
    Cell,
    bar_scale,
    bars,
    centre,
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

# The background between the ends of a range.
BAND = "on $primary 25%"
BREAK = "$foreground 30%"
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
    rows = lines(graph.points, graph.dots, down, width, height, graph.aside)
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
    each = days_per_bar(len(graph.days), width)
    shared = share_bars(graph.values, graph.targets, width)
    values, targets = zip(*shared, strict=True)
    per = bar_scale(values, targets, height - 1)
    # A break needs somewhere to show above the bars, however tall they are.
    top = [(" ", "")] * width
    rows = [top, *bars(values, targets, per, width, height - 1)]
    columns = [centre(width, len(values), n // each) for n in range(len(graph.days))]
    labelled = {
        height - 1 - round(value * per) // 8: f"{value:g}"
        for value in ticks(0, height * 8 / per, height // 3)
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

    # Otherwise it's drawn again as the mouse moves, to highlight links it doesn't have.
    auto_links = reactive(False)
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
                each = days_per_bar(len(graph.days), space[0])
                if each > 1:
                    note += f"   {each} days to a bar"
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
        if isinstance(graph, Lines) and any(graph.aside):
            parts.append([(f"{ASIDE}{ABOVE}{BELOW}", MARK), (" set aside", MUTED)])
        if graph and any(
            rest.first <= graph.days[-1] and rest.last >= graph.days[0]
            for rest in self.breaks
        ):
            parts.append([("░", BREAK), (" break", MUTED)])
        spaced = [[*part, ("   ", "")] for part in parts if part[0][0]]
        return [cell for part in spaced for cell in part]


async def open_chart(app: App[None], name: str) -> None:
    await app.switch_mode("charts")
    if isinstance(app.screen, Charts):
        app.screen.show(name)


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
        self.found = this_week(self.store.read(), dt.date.today())
        self.query_one(Chart).breaks = self.found.records.breaks
        self.read()

    def read(self) -> None:
        """Work out every stat for the chosen time."""
        self.stats = read_stats(self.found, self.count(), all_daily=True)
        self.query_one("#hint", Label).update(self.time)
        self.show(self.stat)

    def count(self) -> int:
        """How many days the chart covers."""
        today, months = self.found.day, TIMES[self.time]
        if months:
            return (today - months_away(today, -months)).days
        return (today - (self.found.records.first_day or today)).days + 1

    def show(self, name: str) -> None:
        self.stat = name
        if name in self.stats:
            self.query_one(Chart).stat = self.stats[name]

    def action_stat(self, by: int) -> None:
        chosen = self.found.records.profile.widgets
        names = [*chosen, *(name for name in TITLES if name not in chosen)]
        self.show(names[(names.index(self.stat) + by) % len(names)])

    def action_time(self) -> None:
        times = [*TIMES]
        self.time = times[(times.index(self.time) + 1) % len(times)]
        self.read()
