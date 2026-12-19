"""The Body screen: measurements, and how the scale's body fat compares."""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from math import floor
from statistics import fmean
from typing import ClassVar, Literal, NamedTuple

from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.color import Color
from textual.containers import Vertical, VerticalScroll
from textual.widgets import DataTable, Label, OptionList

from trendline.charts import open_chart
from trendline.describe import LENGTHS, SOURCES, date_of, ends
from trendline.dialogs import Form, Pick, ending, field
from trendline.entries import BodyFat, Measurements
from trendline.estimate import Estimate
from trendline.page import Page, refill
from trendline.planning import rename_scale, scale_names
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


# A move, or a difference between two, that's smaller than this doesn't count.
ENOUGH = 0.5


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


class Moved(NamedTuple):
    """Body fat % as it's shown, averaged over the first week and the last."""

    start: float
    now: float
    change: float


def moved(days: list[dt.date], percent: Callable[[dt.date], float]) -> Moved:
    first, last = min(days), max(days)
    start, now = (
        round(fmean(percent(day) for day in week), 1)
        for week in (
            [day for day in days if (day - first).days < 7],
            [day for day in days if (last - day).days < 7],
        )
    )
    return Moved(start, now, round(now - start, 1))


@dataclass(frozen=True)
class Compared:
    """One scale next to the app's estimate, from its first reading to its last."""

    device: str
    first: dt.date
    last: dt.date
    scale: Moved
    estimate: Moved
    # How far over each DEXA the nearest reading was, if there was one that week.
    dexas: list[tuple[dt.date, float]]

    @property
    def verdict(self) -> Literal["opposite", "same", "barely", "less", "more"]:
        """How the scale moved, next to the estimate."""
        scale, estimate = self.scale.change, self.estimate.change
        apart = round(abs(scale - estimate), 1)
        small, large = sorted((abs(scale), abs(estimate)))
        if scale * estimate < 0 and small >= ENOUGH:
            return "opposite"
        if apart < ENOUGH or large < ENOUGH:
            return "same"
        if abs(scale) < ENOUGH:
            return "barely"
        return "less" if abs(scale) < abs(estimate) else "more"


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
        days = sorted(read)
        shown, ours = moved(days, read.__getitem__), moved(days, estimate)
        dexas = []
        for day, percent in scans.items():
            near = min(read, key=lambda then: abs(then - day))
            if abs(near - day).days < 7:
                dexas.append((day, read[near] - percent))
        found.append(Compared(device, days[0], days[-1], shown, ours, dexas))
    return sorted(found, key=lambda one: one.last, reverse=True)


def off_by(points: float) -> str:
    rounded = round(points, 1)
    side = "higher" if rounded > 0 else "lower"
    return f"{abs(rounded)} points {side}" if rounded else "the same"


UNNAMED = "Unnamed scale"
VERDICTS = {
    "opposite": "The scale and the estimate moved in opposite directions.",
    "same": "The scale moved about as much as the estimate.",
    "barely": "The scale barely moved, while the estimate did.",
    "less": "The scale moved less than the estimate.",
    "more": "The scale moved more than the estimate.",
}


def scale_lines(one: Compared) -> list[str]:
    name = one.device or UNNAMED
    lines = [f"{name}, {date_of(one.first)} to {date_of(one.last)}"]
    if (one.last - one.first).days < 14:
        lines.append("  It's too soon to compare. That takes two weeks of readings.")
    else:
        lines.append("  Body fat %  Start   Now  Change")
        for title, (start, now, change) in (
            ("Scale", one.scale),
            ("Estimate", one.estimate),
        ):
            sign = f"{change:+.1f}" if change else "0"
            lines.append(f"  {title:<10}  {start:>5.1f} {now:>5.1f}  {sign:>6}")
        verdict = VERDICTS[one.verdict]
        if one.verdict == "same":
            verdict += f" It reads {off_by(one.scale.now - one.estimate.now)} now."
        lines.append(f"  {verdict}")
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
        style = (rise if moved > 0 else fall) if moved else ""
        return Text(measured.signed(moved), style)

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


class WhichScale(Pick[str]):
    """Every scale, to pick the one to rename."""

    def __init__(self, names: list[str]) -> None:
        super().__init__("Rename which scale?", [name or UNNAMED for name in names])
        self.names = names

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.names[event.option_index])


class RenameScale(Form):
    def __init__(self, store: Store, name: str) -> None:
        super().__init__()
        self.store, self.old = store, name

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label(f"Rename {self.old or UNNAMED}.", markup=False)
            yield from field("New name", "name", self.old)
            yield from ending(
                "This changes its past readings too. After a reset, change the name in "
                "settings instead, to start a new section."
            )

    def save(self) -> None:
        rename_scale(self.store, self.old, self.typed("name"))


class Body(Page):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("z", "sizes", "Sizes"),
        ("r", "rename", "Rename scale"),
    ]
    SUB_TITLE = "Enter: chart, Tab: scale report"

    def contents(self) -> ComposeResult:
        yield DataTable(cursor_type="row")
        with VerticalScroll(id="scales"):
            yield Label(markup=False)

    def on_mount(self) -> None:
        self.app.theme_changed_signal.subscribe(self, lambda _: self.reload())

    def on_screen_resume(self) -> None:
        self.reload()

    def reload(self) -> None:
        records = self.store.read()
        history, _ = read_trend(records)
        report = scale_report(records.profile, history, records.body_fat)
        self.query_one("#scales Label", Label).update(report)
        green, red = (
            Style(color=Color.parse(self.app.theme_variables[name]).rich_color)
            for name in ("text-success", "text-error")
        )
        phase = phase_on(records, dt.date.today())[0].phase
        colours = {"cutting": (red, green), "bulking": (green, red)}
        rise, fall = colours.get(phase or "", (Style(), Style()))
        rows = [
            (name, TITLES[name], *cells(measured, rise, fall))
            for name, measured in read_measured(records, history).items()
        ]
        if records.profile.sizes:
            taken = records.measurements
            dress = size_cells(dress_size, taken, "Needs chest, waist, hip.")
            bra = size_cells(bra_size, taken, "Needs chest, underbust.")
            place = [name for name, *_ in rows].index(LENGTHS[0])
            rows[place:place] = [
                ("dress", "Dress size (UK)", *dress),
                ("bra", "Bra size (UK)", *bra),
            ]

        table = self.query_one(DataTable)
        refill(table, ["", "Latest", "Since last", "Since first", "Measured"], rows)

    async def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        name = event.row_key.value
        if name in TITLES:
            await open_chart(self.app, name)

    def action_rename(self) -> None:
        names = scale_names(self.store)
        if not names:
            self.notify("There are no scales to rename yet.")
            return

        def rename(name: str | None) -> None:
            if name is not None:
                self.app.push_screen(RenameScale(self.store, name))

        if len(names) == 1:
            rename(names[0])
        else:
            self.app.push_screen(WhichScale(names), rename)

    def action_sizes(self) -> None:
        profile = self.store.profile()
        changed = profile.model_copy(update={"sizes": not profile.sizes})
        self.store.save_profile(changed)
        self.reload()
