"""What trendline answers for each of trendline-core's functions, from plain numbers."""

import datetime as dt
import math
from collections.abc import Callable, Iterable
from dataclasses import fields
from pathlib import Path
from tempfile import TemporaryDirectory

from trendline.entries import BodyFat, Food, WeighIn
from trendline.estimate import Estimate
from trendline.model import Settings, follow, formula_tdee
from trendline.planning import set_break
from trendline.profile import Profile
from trendline.records import Records
from trendline.store import Store
from trendline.targets import (
    Day,
    Goal,
    LeanMass,
    Week,
    goals,
    lean_mass,
    macros,
    split,
    weeks_cutting,
)
from trendline.week import ThisWeek, eats_more_unlogged, plan_week, this_week

FORMULAS = (None, "higher", "midway", "lower")
PHASES = (None, "cutting", "maintenance", "bulking")
LIMITS = (None, "cap", "results", "too fast", "floor")
# Counted from 1, as a reading always has one.
METHODS = ("dexa", "eye", "scale")

EPOCH = dt.date(1970, 1, 1)
# Any Monday would do.
START = dt.date(2026, 1, 5)
TODAY = (START - EPOCH).days
NAN = math.nan

type Numbers = dict[str, list[float]]


class Inputs(dict[str, list[float]]):
    def one(self, name: str) -> float:
        (value,) = self[name]
        return value

    def maybe(self, name: str) -> float | None:
        return known(self.one(name))

    def day(self, name: str) -> dt.date:
        return on(self.one(name))


def known(value: float) -> float | None:
    return None if math.isnan(value) else value


def by_date(values: list[float], first: dt.date = START) -> dict[dt.date, float]:
    """A number for each day from the first on, without the missing ones."""
    return {
        first + dt.timedelta(days=n): value
        for n, value in enumerate(values)
        if not math.isnan(value)
    }


def formula(given: Inputs) -> Numbers | None:
    height, age, activity = (
        given.maybe(name) for name in ("height_cm", "age", "activity")
    )
    profile = Profile(
        height_cm=height,
        age=age,
        activity=activity,
        formula=FORMULAS[int(given.one("formula"))],
    )
    weighed = WeighIn(date=START, weight_kg=given.one("weight_kg"))
    assert weighed.weight_kg is not None
    tdee = formula_tdee(profile, weighed.weight_kg)
    return None if tdee is None else {"tdee": [tdee]}


def trend(given: Inputs) -> Numbers:
    weights = by_date(given["weight_kg"])
    for day, kg in weights.items():
        WeighIn(date=day, weight_kg=kg)
    calories = by_date(given["kcal"])
    for day, kcal in calories.items():
        Food(date=day, kcal=kcal)
    settings = Settings(**{one.name: given[one.name][0] for one in fields(Settings)})
    found = list(follow(weights, calories, given.maybe("guess"), settings))
    days = [day for day, _ in found]
    misses = [miss for _, miss in found]
    return {
        "offset": [(min(weights) - START).days],
        "trend_kg": [day.weight_kg for day in days],
        "tdee": [day.tdee for day in days],
        "tdee_sd": [day.tdee_sd for day in days],
        "set_aside": [day.set_aside for day in days],
        "food_water_kg": [day.food_water_kg for day in days],
        "unlogged_kcal": [day.unlogged_kcal for day in days],
        "miss_kg": [miss.kg if miss else NAN for miss in misses],
        "miss_variance": [miss.variance if miss else NAN for miss in misses],
    }


def on(number: float) -> dt.date:
    return EPOCH + dt.timedelta(days=int(number))


def with_settings(given: Inputs) -> Profile:
    """A phase and its settings, with a day type for each day's extra calories."""
    return Profile(
        phase=PHASES[int(given.one("phase"))],
        rate=given.maybe("rate"),
        calorie_floor=given.maybe("calorie_floor"),
        day_types={str(n): extra for n, extra in enumerate(given["extra"])},
    )


def types_from(start: dt.date) -> dict[dt.date, str]:
    return {start + dt.timedelta(days=n): str(n) for n in range(7)}


def given_week(
    start: float,
    kcal: float,
    phase: float,
    since: float | None = None,
    days: Iterable[float] = (),
    rate: float | None = None,
    floor: float | None = None,
) -> Week:
    first = on(start)
    return Week(
        first,
        first if since is None else on(since),
        int(kcal),
        None,
        int(kcal),
        [Day(first + dt.timedelta(n), "", 0, int(day)) for n, day in enumerate(days)],
        PHASES[int(phase)],
        rate,
        floor,
        Estimate(first, 90, 2500, 100),
    )


def planned(given: Inputs) -> Numbers | None:
    first, start, today = (given.day(name) for name in ("first_day", "start", "today"))
    history = [
        Estimate(first + dt.timedelta(n), kg, given.one("tdee"), 100, False, water)
        for n, (kg, water) in enumerate(
            zip(given["trend_kg"], given["food_water_kg"], strict=True)
        )
    ]
    food = [
        Food(date=day, kcal=kcal) for day, kcal in by_date(given["kcal"], first).items()
    ]
    weeks = {
        on(week): given_week(week, kcal, phase, days=given["replaces"])
        for week, kcal, phase in zip(
            given["given_start"], given["given_kcal"], given["given_phase"], strict=True
        )
    }
    records = Records(
        with_settings(given), [], [], food, [], weeks, types_from(start), []
    )
    week = plan_week(records, history, today, start)
    return {
        "target": [week.kcal],
        "limit": [LIMITS.index(week.limit)],
        "without": [week.without],
        "days": [day.kcal for day in week.days],
    }


def shared_out(given: Inputs) -> Numbers | None:
    profile = Profile(
        day_types={str(n): extra for n, extra in enumerate(given["extra"])}
    )
    days = split(profile, START, int(given.one("kcal")), types_from(START))
    return {"days": [day.kcal for day in days]}


def grams(given: Inputs) -> Numbers | None:
    low, high = given["protein"]
    profile = Profile(protein=(low, high), fat_floor=given.one("fat_floor"))
    found = macros(profile, given.one("kcal"), given.one("per_kg"))
    return {
        "protein_g": list(found.protein),
        "fat_g": [found.fat],
        "carbs_g": list(found.carbs),
    }


def lean(given: Inputs) -> Numbers | None:
    first, low, high = given.day("first_day"), *given["lean_loss"]
    profile = Profile(
        lean_loss=(low, high),
        scale=str(given.one("scale")),
        scale_body_fat=bool(given.one("use_scale")),
    )
    history = [
        Estimate(first + dt.timedelta(n), kg, 2500, 100)
        for n, kg in enumerate(given["trend_kg"])
    ]
    names = ("day", "method", "scale", "low", "high")
    readings = [
        BodyFat(
            date=on(day),
            method=METHODS[int(method) - 1],
            device=str(device) if known(device) else "",
            low=known(low),
            high=known(high),
        )
        for day, method, device, low, high in zip(
            *(given[f"reading_{name}"] for name in names), strict=True
        )
    ]
    found = lean_mass(profile, history, readings, given.day("today"))
    if found is None:
        return None
    assert found.reading.span
    return {
        "lean_kg": [kg for kg, _ in found.options],
        "lean_share": [share for _, share in found.options],
        "range_kg": [found.low, found.high],
        "middle_kg": [found.kg],
        "used_day": [(found.reading.date - EPOCH).days],
        "used_method": [METHODS.index(found.reading.method) + 1],
        "used_range": list(found.reading.span),
    }


def aims(given: Inputs) -> Numbers | None:
    low, high = given["goal_body_fat"]
    profile = Profile(
        height_cm=given.maybe("height_cm"),
        goal_weight_kg=given.maybe("goal_weight_kg"),
        goal_bmi=given.maybe("goal_bmi"),
        goal_body_fat=None if math.isnan(low) else (low, high),
    )
    options = list(zip(given["lean_kg"], given["lean_share"], strict=True))
    reading = BodyFat(date=START, method="eye")
    lean = None if math.isnan(options[0][0]) else LeanMass(options, reading)
    # In the order of the outputs.
    places: list[Goal | None] = [None] * 3
    for goal in goals(profile, lean, given.one("weight_kg")):
        kinds = ("weight" in goal.name, "BMI" in goal.name, "body fat" in goal.name)
        places[kinds.index(True)] = goal
    if not any(places):
        return None
    return {
        "low_kg": [goal.low if goal else NAN for goal in places],
        "high_kg": [goal.high if goal else NAN for goal in places],
        "milestone": [goal.milestone if goal else 0 for goal in places],
    }


def cutting(given: Inputs) -> Numbers | None:
    history = [Estimate(given.day("first_weigh_in"), 90, 2500, 100)]
    with TemporaryDirectory() as folder, Store(Path(folder)) as store:
        for first, last in zip(given["break_first"], given["break_last"], strict=True):
            set_break(store, on(first), on(last), None)
        breaks = store.breaks()
    weeks = {
        on(week): given_week(week, 2000, phase)
        for week, phase in zip(given["given_start"], given["given_phase"], strict=True)
    }
    return {"weeks": [weeks_cutting(history, breaks, weeks, given.day("today"))]}


def due(given: Inputs) -> Numbers | None:
    today = given.day("today")
    before = today - dt.timedelta(days=30)
    food = [Food(date=before, kcal=2500)] if given.one("has_tdee") else []
    weeks, changed = {}, {}
    for start in given["saved_start"]:
        weeks[on(start)] = given_week(
            start,
            given.one("saved_kcal"),
            given.one("saved_phase"),
            since=given.one("saved_since"),
            days=given["saved_days"],
            rate=given.maybe("saved_rate"),
            floor=given.maybe("saved_floor"),
        )
        changed = types_from(on(start))
    profile = with_settings(given)
    weighed = [WeighIn(date=before, weight_kg=90)]
    records = Records(profile, weighed, [], food, [], weeks, changed, [])
    offer = this_week(records, today).offer
    return {
        "due": [offer is not None],
        "start": [(offer.start - EPOCH).days if offer else NAN],
    }


def eats_more(given: Inputs) -> Numbers | None:
    first = given.day("first_day")
    history = [
        Estimate(day, 90, 2500, 100, unlogged_kcal=kcal)
        for day, kcal in by_date(given["unlogged_kcal"], first).items()
    ]
    food = [
        Food(date=day, kcal=kcal) for day, kcal in by_date(given["kcal"], first).items()
    ]
    weeks = {
        on(start): given_week(start, 2000, 1, since)
        for start, since in zip(given["given_start"], given["given_since"], strict=True)
    }
    records = Records(Profile(), [], [], food, [], weeks, {}, [])
    offer = given_week(given.one("start"), 2000, 1, given.one("since"))
    found = ThisWeek(
        offer.since, records, Profile(), history, True, [], [], None, offer=offer
    )
    return {"mention": [eats_more_unlogged(found)]}


ANSWERS: dict[str, Callable[[Inputs], Numbers | None]] = {
    "tl_formula_tdee": formula,
    "tl_follow": trend,
    "tl_split": shared_out,
    "tl_macros": grams,
    "tl_lean_mass": lean,
    "tl_goals": aims,
    "tl_weeks_cutting": cutting,
    "tl_week_due": due,
    "tl_eats_more_unlogged": eats_more,
    "tl_plan_week": planned,
}
