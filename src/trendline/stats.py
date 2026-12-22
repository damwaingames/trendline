"""What each stat shows on home: its latest value, a note and a graph."""

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from operator import attrgetter
from statistics import fmean

from trendline.describe import LENGTHS, NUTRIENTS, date_of, ends, label, wanted
from trendline.entries import BodyFat, Measurements
from trendline.estimate import Estimate, set_aside
from trendline.graph import (
    Cell,
    Points,
    bar_scale,
    bars,
    centre,
    labels,
    line_dots,
    line_scale,
    lines,
    share_bars,
    spread,
)
from trendline.profile import CM_PER, KG_PER, Profile
from trendline.records import Records
from trendline.targets import LeanMass, lean_mass, macros, week_of
from trendline.week import ThisWeek, calories_on, per_kg_by_week

NO_WEIGHT = "Log a weight to see this."
TITLES = {"weight": "Weight", "tdee": "TDEE", "kcal": "Calories"} | {
    name: label(name)
    for name in (*NUTRIENTS, "body_fat", *LENGTHS, "waist_to_hip", "waist_to_height")
}
TITLES["bmi"] = "BMI"


Days = tuple[dt.date, ...]


@dataclass(frozen=True)
class Lines:
    days: Days
    points: Points
    dots: Points
    # The graph covers at least this much from top to bottom.
    least: float
    # Name the first and last date, even when there's a letter for each day.
    dated: bool = False
    # How high and low each day's value could be.
    ranges: Sequence[tuple[float, float] | None] = ()
    # Dots that were set aside, which don't change the scale.
    aside: Points = ()

    def draw(self, width: int, height: int) -> list[list[Cell]]:
        columns = [x // 2 for x in line_dots(width, len(self.days))]
        down = line_scale([*self.points, *self.dots], self.least, height - 1)
        rows = lines(self.points, self.dots, down, width, height - 1, self.aside)
        return [*rows, labels(self.days, columns, width, self.dated)]


@dataclass(frozen=True)
class Bars:
    days: Days
    values: Points
    targets: Sequence[tuple[float, ...]]
    unit: str

    def draw(self, width: int, height: int) -> list[list[Cell]]:
        shared = share_bars(self.values, self.targets, width)
        values, targets = zip(*shared, strict=True)
        columns = [centre(width, len(values), n) for n in range(len(values))]
        per = bar_scale(values, targets, height - 1)
        places = spread(targets, per, height - 1)
        rows = bars(values, targets, per, width, height - 1, places)
        return [*rows, labels(self.days, columns, width)]


@dataclass(frozen=True)
class Stat:
    title: str
    value: str = ""
    # The same note in fewer and fewer words. The first one that fits is shown.
    notes: tuple[str, ...] = ()
    # Without one, `needs` says why.
    graph: Lines | Bars | None = None
    needs: str = ""


def days_to(end: dt.date, count: int) -> Days:
    return tuple(end - dt.timedelta(days=ago) for ago in reversed(range(count)))


def last_weighed(now: Estimate) -> str:
    return f"Last weighed {date_of(now.date)}."


def weight(
    history: list[Estimate], weighed: dict[dt.date, float], unit: str, days: Days
) -> Stat:
    if not history:
        return Stat("Weight", needs=NO_WEIGHT)
    per = KG_PER[unit]
    trend = {day.date: day.weight_kg / per for day in history}
    now, before = history[-1], history[-len(days) - 1 :][0]
    ago = (now.date - before.date).days
    change = round(trend[now.date] - trend[before.date], 2) + 0.0
    moved, value = f"{change:+.2f}", f"{trend[now.date]:.1f} {unit}"
    if now.date < days[0]:
        return Stat("Weight", value, needs=last_weighed(now))
    aside = set_aside(history)
    kept = [
        weighed[day] / per if day in weighed.keys() - aside else None for day in days
    ]
    left = [weighed[day] / per if day in aside else None for day in days]
    return Stat(
        "Weight",
        value,
        (f"trend, {moved} in {ago} days", f"{moved}, {ago} days", moved)
        if ago
        else ("trend",),
        Lines(days, [trend.get(day) for day in days], kept, 2 / per, aside=left),
    )


def tdee(history: list[Estimate], has_tdee: bool, days: Days) -> Stat:
    if not history:
        return Stat("TDEE", needs=NO_WEIGHT)
    if not has_tdee:
        return Stat("TDEE", needs="Needs food, or age, height, activity and formula.")
    now = history[-1]
    low, high = now.tdee_range
    value = f"{now.tdee:.0f} kcal"
    note = "mostly a guess" if now.mostly_guess else f"{low:.0f} to {high:.0f}"
    if now.date < days[0]:
        return Stat("TDEE", value, (note,), needs=last_weighed(now))
    found = {day.date: day for day in history}
    return Stat(
        "TDEE",
        value,
        (note,),
        graph=Lines(
            days,
            [found[day].tdee if day in found else None for day in days],
            [],
            300,
            ranges=[found[day].tdee_range if day in found else None for day in days],
        ),
    )


def body_fat(
    profile: Profile, history: list[Estimate], readings: list[BodyFat], days: Days
) -> Stat:
    """The app's own estimate, from the readings there were by each day."""
    title = TITLES["body_fat"]
    if not history:
        return Stat(title, needs=NO_WEIGHT)
    lean = lean_mass(profile, history, readings, history[-1].date)
    if not lean:
        return Stat(title, needs=f"Log {wanted(profile)} to see this.")

    if lean.reading.method != "scale":
        # Leave out days before the first DEXA or estimate.
        readings = [reading for reading in readings if reading.method != "scale"]

    def on(place: int) -> LeanMass | None:
        day = history[place].date
        known = [reading for reading in readings if reading.date <= day]
        return lean_mass(profile, history[: place + 1], known, day)

    def share(kg: float, weight_kg: float) -> float:
        return 100 * (1 - kg / weight_kg)

    now = history[-1]
    value = f"{share(lean.kg, now.weight_kg):.1f}%"
    low, high = (share(kg, now.weight_kg) for kg in (lean.high, lean.low))
    span = f"{low:.0f} to {high:.0f}"
    notes = {
        "dexa": (f"{span}, from your DEXA", f"{span} DEXA"),
        "eye": (f"{span}, from your estimate", f"{span} est"),
        "scale": ("your scale's 7-day average", "scale, 7 days"),
    }[lean.reading.method]
    if now.date < days[0]:
        return Stat(title, value, notes, needs=last_weighed(now))
    found = {
        history[place].date: share(then.kg, history[place].weight_kg)
        for place in range(max(0, len(history) - len(days)), len(history))
        if (then := on(place))
    }
    if not found:
        return Stat(title, value, notes, needs="Weigh in again for a graph.")
    points = [found.get(day) for day in days]
    return Stat(title, value, notes, graph=Lines(days, points, [], 4))


@dataclass(frozen=True)
class Measured:
    """Every value there is of something that's measured, oldest first."""

    values: list[tuple[dt.date, float]]
    # Why there are no values, in few enough words for the Body screen's table.
    needs: str
    # A graph covers at least this much.
    least: float
    unit: str = ""
    places: int = 1
    dotted: bool = True

    def show(self, value: float) -> str:
        return f"{value:.{self.places}f}{self.unit}"

    def change_from(self, place: int) -> float:
        """How far the latest value is from another one, rounded as it's shown."""
        moved = self.values[-1][1] - self.values[place][1]
        return round(moved, self.places) + 0.0

    def signed(self, change: float) -> str:
        return f"{change:+.{self.places}f}" if change else "0"


def ratio(top: float | None, bottom: float | None) -> float | None:
    return top / bottom if top and bottom else None


def read_measured(records: Records, history: list[Estimate]) -> dict[str, Measured]:
    """BMI, the ratios and each measurement, in the units from settings."""
    height, unit = records.profile.height_cm, records.profile.measurement_unit

    def each(
        value: Callable[[Measurements], float | None],
    ) -> list[tuple[dt.date, float]]:
        found = [(entry.date, value(entry)) for entry in records.measurements]
        return [(day, amount) for day, amount in found if amount is not None]

    def length(name: str) -> Measured:
        per = CM_PER[unit]
        values = [(day, cm / per) for day, cm in each(attrgetter(name))]
        return Measured(values, "Needs measuring.", 4 / per, f" {unit}")

    bmi = [
        (day.date, day.weight_kg / (height / 100) ** 2)
        for day in history
        if height and day.date in records.weights
    ]
    hips = each(lambda entry: ratio(entry.waist_cm, entry.hip_cm))
    heights = each(lambda entry: ratio(entry.waist_cm, height))
    tall = "Needs a waist." if height else "Needs your height."
    return {
        "bmi": Measured(
            bmi, NO_WEIGHT if height else "Needs your height.", 1, dotted=False
        ),
        "waist_to_hip": Measured(hips, "Needs both on one day.", 0.04, places=2),
        "waist_to_height": Measured(heights, tall, 0.04, places=2),
        **{name: length(name) for name in LENGTHS},
    }


def measurement(name: str, measured: Measured, days: Days | None) -> Stat:
    """The last few, or the ones from `days` placed by date."""
    title = TITLES[name].replace("Left", "L").replace("Right", "R")
    title = (
        title.replace("upper ", "")
        .replace(" to height", "/ht")
        .replace(" to hip", "/hip")
    )
    found = measured.values
    if not found:
        return Stat(title, needs=measured.needs)
    last, now = found[-1]
    value = measured.show(now)
    note = ""
    if len(found) > 1:
        note = f"change {measured.signed(measured.change_from(-2))}"
    if days is None:
        days, values = zip(*found[-7:], strict=True)
    else:
        by_date = dict(found)
        values = [by_date.get(day) for day in days]
    if last < days[0]:
        needs = f"Last measured {date_of(last)}."
        return Stat(title, value, (note,), needs=needs)
    dots = values if measured.dotted else []
    graph = Lines(days, values, dots, measured.least, dated=True)
    return Stat(title, value, (note,), graph)


def day_targets(
    profile: Profile, kcal: int | None, per_kg: float | None
) -> dict[str, tuple[float, ...]]:
    """What a day's calories make each target, leaving out any that aren't known."""
    fibre: dict[str, tuple[float, ...]] = {}
    if profile.fibre:
        fibre["fibre_g"] = (profile.fibre,)
    if kcal is None:
        return fibre
    if per_kg is None:
        return fibre | {"kcal": (kcal,)}
    grams = macros(profile, kcal, per_kg)
    return fibre | {
        "kcal": (kcal,),
        "protein_g": grams.protein,
        "fat_g": (grams.fat,),
        "carbs_g": grams.carbs,
    }


def food(found: ThisWeek, count: int) -> dict[str, Stat]:
    records, today = found.records, found.day
    profile, given = records.profile, records.given
    per_kg = per_kg_by_week(found)

    def targets_on(day: dt.date, kcal: int | None) -> dict[str, tuple[float, ...]]:
        week = week_of(day, given)
        return day_targets(profile, kcal, per_kg.get(week) if week else None)

    week = week_of(today, given)
    now = targets_on(today, given[week].kcal if week else None)

    days = days_to(today - dt.timedelta(days=1), count)
    then = [targets_on(day, calories_on(day, records)) for day in days]
    eaten = {entry.date: entry for entry in records.food}
    stats = {}
    for name in ("kcal", *NUTRIENTS):
        unit = "kcal" if name == "kcal" else "g"
        values = [getattr(eaten.get(day), name, None) for day in days]
        logged = [value for value in values if value is not None]
        note = ""
        if target := now.get(name):
            least = "at least" if name == "fat_g" else "target"
            note = f"{least} {ends(round(target[0]), round(target[-1]))}"
        elif name != "fibre_g":
            note = "no target yet"
        title = TITLES[name]
        if not logged:
            needs = f"No {title.lower()} logged in {count} days."
            stats[name] = Stat(title, notes=(note,), needs=needs)
            continue
        marks = [targets.get(name, ()) for targets in then]
        value = f"{fmean(logged):.0f} {unit}"
        stats[name] = Stat(title, value, (note,), Bars(days, values, marks, unit))
    return stats


def read_stats(
    found: ThisWeek, count: int, *, all_daily: bool = False
) -> dict[str, Stat]:
    """Every stat over the last `count` days.

    Measurements show the last few instead, unless they're `all_daily`.
    """
    records, history = found.records, found.history
    days = days_to(found.day, count)
    unit, placed = records.profile.weight_unit, days if all_daily else None
    return {
        "weight": weight(history, records.weights, unit, days),
        "tdee": tdee(history, found.has_tdee, days),
        "body_fat": body_fat(records.profile, history, records.body_fat, days),
        **food(found, count),
        **{
            name: measurement(name, measured, placed)
            for name, measured in read_measured(records, history).items()
        },
    }
