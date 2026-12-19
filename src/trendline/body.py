"""The Body screen: measurements, and how the scale's body fat compares."""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from math import floor
from statistics import fmean
from typing import ClassVar, Literal

from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.color import Color
from textual.containers import VerticalScroll
from textual.widgets import DataTable, Label

from trendline.charts import open_chart
from trendline.describe import LENGTHS, SOURCES, date_of, ends
from trendline.entries import BodyFat, Measurements
from trendline.estimate import Estimate
from trendline.page import Page
from trendline.profile import Profile
from trendline.stats import NO_WEIGHT, TITLES, Measured, read_measured
from trendline.store import Store
from trendline.targets import latest_reading, lean_at, weight_on
from trendline.week import phase_on, read_trend

# The least chest, waist and hip for each UK dress size, in inches.
DRESSES = {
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
CUPS = ("AA", "A", "B", "C", "D", "DD", "E", "F", "FF", "G", "GG", "H", "HH", "J")


# A reading or a gap that changes by less than this many points hasn't really moved.
SAME = 0.5


def inches(*lengths: float | None) -> list[float] | None:
    """Rounded, so that a size's own limit converted to cm still counts as that size."""
    known = [round(cm / 2.54, 3) for cm in lengths if cm is not None]
    return known if len(known) == len(lengths) else None


def dress_size(taken: Measurements) -> str | None:
    """The UK size that fits the largest of the three."""
    found = inches(taken.chest_cm, taken.waist_cm, taken.hip_cm)
    if not found:
        return None
    return [
        size
        for size, least in DRESSES.items()
        if any(length >= limit for length, limit in zip(found, least, strict=True))
    ][-1]


def bra_size(taken: Measurements) -> str | None:
    """The UK size: a band to the nearest 2 inches, and a cup for each inch over."""
    found = inches(taken.underbust_cm, taken.chest_cm)
    if not found:
        return None
    under, chest = found
    cup = min(max(0, floor(round(chest - under, 3) + 0.5)), len(CUPS) - 1)
    return f"{2 * floor(under / 2 + 0.5)}{CUPS[cup]}"


@dataclass(frozen=True)
class Compared:
    """One scale next to the app's estimate, at each end of its readings."""

    device: str
    first: dt.date
    last: dt.date
    # Body fat %, averaged over the first week and the last.
    scale: tuple[float, float]
    estimate: tuple[float, float]
    # How far over each DEXA the nearest reading was, if there was one that week.
    dexas: list[tuple[dt.date, float]]

    @property
    def moves(self) -> tuple[float, float]:
        """How far the scale and the estimate moved, rounded as they're shown."""
        scale, estimate = (
            round(now - then, 1) + 0.0 for then, now in (self.scale, self.estimate)
        )
        return scale, estimate

    @property
    def wrong_way(self) -> bool:
        scale, estimate = self.moves
        return scale * estimate < 0 and min(abs(scale), abs(estimate)) >= SAME

    @property
    def gaps(self) -> tuple[float, float]:
        """How far over the estimate the scale was, or under it if negative."""
        (then, now), (was, estimated) = self.scale, self.estimate
        return then - was, now - estimated

    @property
    def gap(self) -> Literal["growing", "closing", "steady", "switched"]:
        then, now = self.gaps
        grew = abs(now) - abs(then)
        if abs(now - then) < SAME:
            return "steady"
        if abs(grew) < SAME:
            return "switched"
        return "growing" if grew > 0 else "closing"


def compare_scales(
    profile: Profile,
    history: list[Estimate],
    readings: list[BodyFat],
    start: BodyFat,
) -> list[Compared]:
    """Each scale's readings, with the one used last first.

    The estimate follows the weight from `start`, before and after it.
    """

    def estimate(day: dt.date) -> float:
        kg = weight_on(history, day)
        return 100 * (1 - lean_at(profile, history, start, kg).kg / kg)

    scales: dict[str, dict[dt.date, float]] = {}
    for fat in readings:
        if fat.method == "scale" and fat.span:
            scales.setdefault(fat.device, {})[fat.date] = fmean(fat.span)
    scans = {
        fat.date: fmean(fat.span)
        for fat in readings
        if fat.method == "dexa" and fat.span
    }
    found = []
    for device, read in scales.items():
        first, last = min(read), max(read)
        weeks = (
            [day for day in read if (day - first).days < 7],
            [day for day in read if (last - day).days < 7],
        )
        shown = [fmean(read[day] for day in week) for week in weeks]
        ours = [fmean(estimate(day) for day in week) for week in weeks]
        dexas = []
        for day, percent in scans.items():
            near = min(read, key=lambda then: abs(then - day))
            if abs(near - day).days < 7:
                dexas.append((day, read[near] - percent))
        found.append(
            Compared(
                device, first, last, (shown[0], shown[1]), (ours[0], ours[1]), dexas
            )
        )
    return sorted(found, key=lambda one: one.last, reverse=True)


def off_by(points: float) -> str:
    """Rounded first, so that nothing is -0.0 under."""
    rounded = round(points, 1)
    side = "over" if rounded > 0 else "under"
    return f"{abs(rounded)} {side}" if rounded else "level"


VERDICTS = {
    "growing": "The gap is growing",
    "closing": "The gap is closing",
    "steady": "The gap is about the same",
    "switched": "The gap has changed sides",
}


def scale_lines(one: Compared) -> list[str]:
    name = one.device or "Unnamed scale"
    lines = [f"{name}, {date_of(one.first)} to {date_of(one.last)}"]
    if (one.last - one.first).days < 14:
        lines.append("  Needs readings at least two weeks apart.")
    else:
        moves = (
            f"{title} {then:.1f} to {now:.1f} ({moved:+.1f})"
            for title, (then, now), moved in zip(
                ("Scale", "estimate"), (one.scale, one.estimate), one.moves, strict=True
            )
        )
        before, now = map(off_by, one.gaps)
        lines.append(f"  {', '.join(moves)}")
        if one.wrong_way:
            lines.append("  The scale moved the wrong way.")
        lines.append(f"  {VERDICTS[one.gap]}: it was {before}, and is now {now}.")
    if one.dexas:
        checks = ", ".join(f"{off_by(gap)} on {date_of(day)}" for day, gap in one.dexas)
        lines.append(f"  Against DEXA, the strongest check: {checks}")
    return lines


def scale_report(
    profile: Profile, history: list[Estimate], readings: list[BodyFat]
) -> str:
    title = "SCALE BODY FAT"
    start = latest_reading(readings)
    if not history:
        return f"{title}\n{NO_WEIGHT}"
    if not any(fat.method == "scale" for fat in readings):
        return f"{title}\nLog body fat from a scale to see how it compares."
    if not start:
        return f"{title}\nLog a DEXA or an estimate to compare your scale with."
    basis = f"The estimate starts from the {SOURCES[start.method]}"
    share = f"It assumes {ends(*profile.lean_loss)}% of weight lost is lean."
    lines = [title, f"{basis} on {date_of(start.date)}. {share}"]
    for one in compare_scales(profile, history, readings, start):
        lines += ["", *scale_lines(one)]
    return "\n".join(lines)


def cells(measured: Measured, rise: Style, fall: Style) -> tuple[str | Text, ...]:
    """The latest value, how far it has moved, and its date."""

    def change(place: int) -> Text:
        moved = measured.change_from(place)
        if not moved:
            return Text("0")
        return Text(measured.signed(moved), rise if moved > 0 else fall)

    if not measured.values:
        return "", "", "", measured.needs
    day, now = measured.values[-1]
    changes = [change(-2), change(0)] if len(measured.values) > 1 else ["", ""]
    return measured.show(now), *changes, date_of(day)


def size_cells(
    size: Callable[[Measurements], str | None], taken: list[Measurements], needs: str
) -> tuple[str, ...]:
    """The latest size, the ones it was before, and its date."""
    found = [(entry.date, worn) for entry in taken if (worn := size(entry))]
    if not found:
        return "", "", "", needs
    day, now = found[-1]
    before = ["", ""]
    if len(found) > 1:
        before = [f"from {found[-2][1]}", f"from {found[0][1]}"]
    return now, *before, date_of(day)


class Body(Page):
    BINDINGS: ClassVar[list[BindingType]] = [("z", "sizes", "Sizes")]
    SUB_TITLE = "Enter: chart, Tab: scale report"

    def __init__(self, name: str, store: Store) -> None:
        super().__init__(name, store)
        # What each row of the table is, from the top.
        self.names: list[str] = []

    def contents(self) -> ComposeResult:
        yield DataTable(cursor_type="row")
        with VerticalScroll(id="scales"):
            yield Label(markup=False)

    def on_mount(self) -> None:
        self.app.theme_changed_signal.subscribe(self, lambda _: self.reload())

    def on_screen_resume(self) -> None:
        self.reload()

    def reload(self) -> None:
        history, _ = read_trend(self.store)
        report = scale_report(self.store.profile(), history, self.store.all(BodyFat))
        self.query_one("#scales Label", Label).update(report)
        green, red = (
            Style(color=Color.parse(self.app.theme_variables[name]).rich_color)
            for name in ("text-success", "text-error")
        )
        phase = phase_on(self.store, dt.date.today())[0].phase
        colours = {"cutting": (red, green), "bulking": (green, red)}
        rise, fall = colours.get(phase or "", (Style(), Style()))
        rows = [
            (name, TITLES[name], *cells(measured, rise, fall))
            for name, measured in read_measured(self.store, history).items()
        ]
        if self.store.profile().sizes:
            taken = self.store.all(Measurements)
            dress = size_cells(dress_size, taken, "Needs chest, waist, hip.")
            bra = size_cells(bra_size, taken, "Needs chest, underbust.")
            place = [name for name, *_ in rows].index(LENGTHS[0])
            rows[place:place] = [
                ("dress", "Dress size (UK)", *dress),
                ("bra", "Bra size (UK)", *bra),
            ]

        table = self.query_one(DataTable)
        chosen = self.names[table.cursor_row] if self.names else ""
        self.names = [name for name, *_ in rows]
        table.clear(columns=True)
        table.add_columns("", "Latest", "Since last", "Since first", "Measured")
        for name, *shown in rows:
            table.add_row(*shown, key=name)
        if chosen in self.names:
            table.move_cursor(row=self.names.index(chosen))

    async def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        name = event.row_key.value
        if name in TITLES:
            await open_chart(self.app, name)

    def action_sizes(self) -> None:
        profile = self.store.profile()
        changed = profile.model_copy(update={"sizes": not profile.sizes})
        self.store.save_profile(changed)
        self.reload()
