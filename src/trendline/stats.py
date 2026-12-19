"""What each stat shows on home: its latest value, a note and a graph."""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import fmean

from trendline.describe import LENGTHS, NUTRIENTS, ends, label
from trendline.entries import BodyFat, Food, Measurements
from trendline.estimate import Estimate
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
)
from trendline.profile import CM_PER, KG_PER, Profile
from trendline.store import Store
from trendline.targets import LeanMass, calories_on, lean_mass, macros, week_of
from trendline.week import ThisWeek, per_kg_of

NO_WEIGHT = "Log a weight to see this."
TITLES = {"weight": "Weight", "tdee": "TDEE", "kcal": "Calories"} | {
    name: label(name) for name in (*NUTRIENTS, "body_fat", *LENGTHS)
}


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

    def draw(self, width: int, height: int) -> list[list[Cell]]:
        columns = [x // 2 for x in line_dots(width, len(self.days))]
        down = line_scale([*self.points, *self.dots], self.least, height - 1)
        rows = lines(self.points, self.dots, down, width, height - 1)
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
        rows = bars(values, targets, per, width, height - 1)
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
    return f"Last weighed {now.date.day} {now.date:%b %Y}."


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
    dots = [weighed[day] / per if day in weighed else None for day in days]
    return Stat(
        "Weight",
        value,
        (f"trend, {moved} in {ago} days", f"{moved}, {ago} days", moved)
        if ago
        else ("trend",),
        Lines(days, [trend.get(day) for day in days], dots, 2 / per),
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
    """The app's own estimate, from the DEXAs and estimates there were by each day."""
    title = TITLES["body_fat"]
    if not history:
        return Stat(title, needs=NO_WEIGHT)
    lean = lean_mass(profile, history, readings)
    if not lean:
        return Stat(title, needs="Log a DEXA or an estimate to see this.")

    def on(place: int) -> LeanMass | None:
        day = history[place].date
        known = [reading for reading in readings if reading.date <= day]
        return lean_mass(profile, history[: place + 1], known)

    def share(kg: float, weight_kg: float) -> float:
        return 100 * (1 - kg / weight_kg)

    now = history[-1]
    value = f"{share(lean.kg, now.weight_kg):.1f}%"
    low, high = (share(kg, now.weight_kg) for kg in (lean.high, lean.low))
    note = f"{low:.0f} to {high:.0f}"
    if now.date < days[0]:
        return Stat(title, value, (note,), needs=last_weighed(now))
    found = {
        history[place].date: share(then.kg, history[place].weight_kg)
        for place in range(max(0, len(history) - len(days)), len(history))
        if (then := on(place))
    }
    if not found:
        return Stat(title, value, (note,), needs="Weigh in again for a graph.")
    points = [found.get(day) for day in days]
    return Stat(title, value, (note,), graph=Lines(days, points, [], 4))


def measurement(
    name: str, taken: list[Measurements], unit: str, days: Days | None
) -> Stat:
    """The last few, or the ones from `days` placed by date."""
    title = TITLES[name].replace("Left", "L").replace("Right", "R")
    title = title.replace("upper ", "")
    found = [
        (entry.date, cm / CM_PER[unit])
        for entry in taken
        if (cm := getattr(entry, name)) is not None
    ]
    if not found:
        return Stat(title, needs="Log measurements to see this.")
    last, now = found[-1]
    value, note = f"{now:.1f} {unit}", ""
    if len(found) > 1:
        note = f"change {round(now - found[-2][1], 1) + 0.0:+.1f}"
    if days is None:
        days, values = zip(*found[-7:], strict=True)
    else:
        by_date = dict(found)
        values = [by_date.get(day) for day in days]
    if last < days[0]:
        needs = f"Last measured {last.day} {last:%b %Y}."
        return Stat(title, value, (note,), needs=needs)
    graph = Lines(days, values, values, 4 / CM_PER[unit], dated=True)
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


def food(store: Store, found: ThisWeek, today: dt.date, count: int) -> dict[str, Stat]:
    profile, given, changed = store.profile(), store.targets(), store.changed_days()
    per_kg = per_kg_of(store, found, found.saved) if found.saved else None
    week = week_of(today, given)
    now = day_targets(profile, given[week].kcal if week else None, per_kg)

    days = days_to(today - dt.timedelta(days=1), count)
    then = [
        day_targets(profile, calories_on(day, profile, given, changed), per_kg)
        for day in days
    ]
    eaten = {entry.date: entry for entry in store.all(Food)}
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
    store: Store,
    found: ThisWeek,
    today: dt.date,
    count: int,
    *,
    all_daily: bool = False,
) -> dict[str, Stat]:
    """Every stat over the last `count` days.

    Measurements show the last few instead, unless they're `all_daily`.
    """
    history, days = found.history, days_to(today, count)
    unit, cm_or_in = store.profile().weight_unit, store.profile().measurement_unit
    taken = store.all(Measurements)
    measured = days if all_daily else None
    return {
        "weight": weight(history, store.weights(), unit, days),
        "tdee": tdee(history, found.has_tdee, days),
        "body_fat": body_fat(store.profile(), history, store.all(BodyFat), days),
        **food(store, found, today, count),
        **{name: measurement(name, taken, cm_or_in, measured) for name in LENGTHS},
    }
