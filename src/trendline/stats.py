"""What each stat shows on home: its latest value, a note and a graph."""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from statistics import fmean

from trendline.describe import NUTRIENTS, ends, label
from trendline.entries import BodyFat, Food
from trendline.graph import Cell, bars, lines
from trendline.model import Estimate, estimates, formula_tdee
from trendline.profile import KG_PER, Profile
from trendline.store import Store
from trendline.targets import (
    calories_on,
    goals,
    lean_mass,
    macro_weight,
    macros,
    week_of,
)

NO_WEIGHT = "Log a weight to see this."


def read_trend(store: Store) -> tuple[list[Estimate], bool]:
    """Each day's estimate, and whether there's anything to base a TDEE on."""
    weights, calories = store.weights(), store.calories()
    if not weights:
        return [], False
    guess = formula_tdee(store.profile(), weights[min(weights)])
    history = estimates(weights, calories, guess)
    return history, guess is not None or bool(calories)


@dataclass(frozen=True)
class Stat:
    title: str
    value: str = ""
    note: str = ""
    days: tuple[dt.date, ...] = ()
    # Draws the graph at a width and height. Without one, `needs` says why.
    draw: Callable[[int, int], list[list[Cell]]] | None = None
    needs: str = ""


def last_week(end: dt.date) -> tuple[dt.date, ...]:
    return tuple(end - dt.timedelta(days=ago) for ago in range(6, -1, -1))


def last_weighed(now: Estimate) -> str:
    return f"Last weighed {now.date.day} {now.date:%b %Y}."


def weight(
    history: list[Estimate], weighed: dict[dt.date, float], unit: str, today: dt.date
) -> Stat:
    if not history:
        return Stat("Weight", needs=NO_WEIGHT)
    per, days = KG_PER[unit], last_week(today)
    trend = {day.date: day.weight_kg / per for day in history}
    now, before = history[-1], history[-8:][0]
    ago = (now.date - before.date).days
    change = round(trend[now.date] - trend[before.date], 2) + 0.0
    value = f"{trend[now.date]:.1f} {unit}"
    if now.date < days[0]:
        return Stat("Weight", value, needs=last_weighed(now))
    dots = [weighed[day] / per if day in weighed else None for day in days]
    return Stat(
        "Weight",
        value,
        f"trend, {change:+.2f} in {ago} days" if ago else "trend",
        days,
        partial(lines, [trend.get(day) for day in days], dots, 2 / per),
    )


def tdee(history: list[Estimate], has_tdee: bool, today: dt.date) -> Stat:
    if not history:
        return Stat("TDEE", needs=NO_WEIGHT)
    if not has_tdee:
        return Stat("TDEE", needs="Needs food, or age, height, activity and formula.")
    now, days = history[-1], last_week(today)
    low, high = now.tdee_range
    value = f"{now.tdee:.0f} kcal"
    note = "mostly a guess" if now.mostly_guess else f"{low:.0f} to {high:.0f}"
    if now.date < days[0]:
        return Stat("TDEE", value, note, needs=last_weighed(now))
    found = {day.date: day.tdee for day in history}
    return Stat(
        "TDEE",
        value,
        note,
        days,
        partial(lines, [found.get(day) for day in days], [], 300),
    )


def day_targets(
    profile: Profile, kcal: int | None, per_kg: float | None
) -> dict[str, tuple[float, ...]]:
    """What a day's calories make each target, leaving out any that aren't known."""
    if kcal is None:
        return {}
    if per_kg is None:
        return {"kcal": (kcal,)}
    grams = macros(profile, kcal, per_kg)
    return {
        "kcal": (kcal,),
        "protein_g": grams.protein,
        "fat_g": (grams.fat,),
        "carbs_g": grams.carbs,
    }


def food(store: Store, history: list[Estimate], today: dt.date) -> dict[str, Stat]:
    profile, given, changed = store.profile(), store.targets(), store.changed_days()
    per_kg = None
    if history:
        lean = lean_mass(profile, history, store.all(BodyFat))
        per_kg = macro_weight(lean, goals(profile, lean, history[-1].weight_kg))
    week = week_of(today, given)
    now = day_targets(profile, given[week].kcal if week else None, per_kg)

    days = last_week(today - dt.timedelta(days=1))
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
        title = "Calories" if name == "kcal" else label(name)
        if not logged:
            needs = f"No {title.lower()} logged in 7 days."
            stats[name] = Stat(title, note=note, needs=needs)
            continue
        marks = [targets.get(name, ()) for targets in then]
        value = f"{fmean(logged):.0f} {unit}"
        stats[name] = Stat(title, value, note, days, partial(bars, values, marks))
    return stats


def read_stats(store: Store, today: dt.date) -> dict[str, Stat]:
    history, has_tdee = read_trend(store)
    unit = store.profile().weight_unit
    return {
        "weight": weight(history, store.weights(), unit, today),
        "tdee": tdee(history, has_tdee, today),
        **food(store, history, today),
    }
