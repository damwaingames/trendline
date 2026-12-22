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
# In the order of tl_goals's outputs.
GOALS = ("weight", "bmi", "body fat")

EPOCH = dt.date(1970, 1, 1)
# Any Monday would do.
START = dt.date(2026, 1, 5)
TODAY = (START - EPOCH).days
NAN = math.nan

type Numbers = dict[str, list[float]]


class Inputs(dict[str, list[float]]):
    """A case's inputs. Mistakes in them raise a TypeError.

    trendline refuses bad input with a ValueError, which is saved as an answer. So each
    function reads all its inputs first, before trendline can refuse one of them.
    """

    def listed(self, name: str, count: int) -> list[float]:
        if len(self[name]) != count:
            raise TypeError(f"{name} has {len(self[name])} numbers, not {count}")
        return self[name]

    def together(self, *names: str) -> list[list[float]]:
        """Lists that go together, so they have to be the same length."""
        return [self.listed(name, len(self[names[0]])) for name in names]

    def one(self, name: str) -> float:
        return self.listed(name, 1)[0]

    def maybe(self, name: str) -> float | None:
        return known(self.one(name))

    def day(self, name: str) -> dt.date:
        return on(self.one(name))


def known(value: float) -> float | None:
    return None if math.isnan(value) else value


def whole(value: float) -> int:
    if not value.is_integer():
        raise TypeError(f"{value} isn't a whole number")
    return int(value)


def by_date(values: list[float], first: dt.date = START) -> dict[dt.date, float]:
    """A number for each day from the first on, without the missing ones."""
    return {
        first + dt.timedelta(days=n): value
        for n, value in enumerate(values)
        if not math.isnan(value)
    }


def tl_formula_tdee(given: Inputs) -> Numbers | None:
    kg = given.one("weight_kg")
    height, age, activity = (
        given.maybe(name) for name in ("height_cm", "age", "activity")
    )
    profile = Profile(
        height_cm=height,
        age=age,
        activity=activity,
        formula=FORMULAS[whole(given.one("formula"))],
    )
    WeighIn(date=START, weight_kg=kg)
    tdee = formula_tdee(profile, kg)
    return None if tdee is None else {"tdee": [tdee]}


def tl_follow(given: Inputs) -> Numbers:
    weights, calories = map(by_date, given.together("weight_kg", "kcal"))
    guess = given.maybe("guess")
    settings = Settings(**{one.name: given.one(one.name) for one in fields(Settings)})
    for day, kg in weights.items():
        WeighIn(date=day, weight_kg=kg)
    for day, kcal in calories.items():
        Food(date=day, kcal=kcal)
    found = list(follow(weights, calories, guess, settings))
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
    return EPOCH + dt.timedelta(days=whole(number))


def day_types(given: Inputs) -> dict[str, float]:
    """A day type for each day's extra calories."""
    return {str(n): extra for n, extra in enumerate(given.listed("extra", 7))}


def with_settings(given: Inputs) -> Profile:
    """A phase and its settings, with the day types."""
    return Profile(
        phase=PHASES[whole(given.one("phase"))],
        rate=given.maybe("rate"),
        calorie_floor=given.maybe("calorie_floor"),
        day_types=day_types(given),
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
        start=first,
        since=first if since is None else on(since),
        kcal=whole(kcal),
        limit=None,
        without=whole(kcal),
        days=[
            Day(first + dt.timedelta(n), type="", extra=0, kcal=whole(day))
            for n, day in enumerate(days)
        ],
        phase=PHASES[whole(phase)],
        rate=rate,
        floor=floor,
        now=Estimate(first, weight_kg=90, tdee=2500, tdee_sd=100),
    )


def standing(
    *,
    day: dt.date,
    profile: Profile,
    weigh_ins: list[WeighIn] | None = None,
    food: list[Food] | None = None,
    given: dict[dt.date, Week] | None = None,
    changed: dict[dt.date, str] | None = None,
    history: list[Estimate] | None = None,
    offer: Week | None = None,
) -> ThisWeek:
    """Where things stand on a day, with everything they've saved in its records."""
    records = Records(
        profile=profile,
        weigh_ins=weigh_ins or [],
        body_fat=[],
        food=food or [],
        measurements=[],
        given=given or {},
        changed=changed or {},
        breaks=[],
    )
    return ThisWeek(
        day=day,
        records=records,
        profile=profile,
        history=history or [],
        has_tdee=True,
        missing=[],
        readings=[],
        rest=None,
        offer=offer,
    )


def tl_plan_week(given: Inputs) -> Numbers:
    first, start, today = (given.day(name) for name in ("first_day", "start", "today"))
    tdee = given.one("tdee")
    trend, waters, calories = given.together("trend_kg", "food_water_kg", "kcal")
    history = [
        Estimate(
            first + dt.timedelta(n),
            weight_kg=kg,
            tdee=tdee,
            tdee_sd=100,
            food_water_kg=water,
        )
        for n, (kg, water) in enumerate(zip(trend, waters, strict=True))
    ]
    again = given.one("start") in given["given_start"]
    replaces = given.listed("replaces", 7 if again else 0)
    weeks = {
        on(week): given_week(week, kcal, phase, days=replaces)
        for week, kcal, phase in zip(
            *given.together("given_start", "given_kcal", "given_phase"), strict=True
        )
    }
    profile = with_settings(given)
    food = [Food(date=day, kcal=kcal) for day, kcal in by_date(calories, first).items()]
    now = standing(
        day=today,
        profile=profile,
        food=food,
        given=weeks,
        changed=types_from(start),
    )
    week = plan_week(now.records, history, today, start)
    return {
        "target": [week.kcal],
        "limit": [LIMITS.index(week.limit)],
        "without": [week.without],
        "days": [day.kcal for day in week.days],
    }


def tl_split(given: Inputs) -> Numbers:
    kcal = whole(given.one("kcal"))
    profile = Profile(day_types=day_types(given))
    days = split(profile, START, kcal, types_from(START))
    return {"days": [day.kcal for day in days]}


def tl_macros(given: Inputs) -> Numbers:
    kcal, per_kg = given.one("kcal"), given.one("per_kg")
    low, high = given.listed("protein", 2)
    profile = Profile(protein=(low, high), fat_floor=given.one("fat_floor"))
    found = macros(profile, kcal, per_kg)
    return {
        "protein_g": list(found.protein),
        "fat_g": [found.fat],
        "carbs_g": list(found.carbs),
    }


def tl_lean_mass(given: Inputs) -> Numbers | None:
    first, today = given.day("first_day"), given.day("today")
    names = [f"reading_{name}" for name in ("day", "method", "scale", "low", "high")]
    columns = given.together(*names)
    low, high = given.listed("lean_loss", 2)
    profile = Profile(
        lean_loss=(low, high),
        scale=str(given.one("scale")),
        scale_body_fat=bool(given.one("use_scale")),
    )
    history = [
        Estimate(first + dt.timedelta(n), kg, 2500, 100)
        for n, kg in enumerate(given["trend_kg"])
    ]
    readings = [
        BodyFat(
            date=on(day),
            method=METHODS[whole(method) - 1],
            device=str(device) if known(device) else "",
            low=known(low),
            high=known(high),
        )
        for day, method, device, low, high in zip(*columns, strict=True)
    ]
    found = lean_mass(profile, history, readings, today)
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


def tl_goals(given: Inputs) -> Numbers | None:
    weight_kg = given.one("weight_kg")
    kilos, shares = given.listed("lean_kg", 4), given.listed("lean_share", 4)
    low, high = given.listed("goal_body_fat", 2)
    profile = Profile(
        height_cm=given.maybe("height_cm"),
        goal_weight_kg=given.maybe("goal_weight_kg"),
        goal_bmi=given.maybe("goal_bmi"),
        goal_body_fat=None if math.isnan(low) else (low, high),
    )
    options = list(zip(kilos, shares, strict=True))
    reading = BodyFat(date=START, method="eye")
    lean = None if math.isnan(options[0][0]) else LeanMass(options, reading)
    found = {goal.kind: goal for goal in goals(profile, lean, weight_kg)}
    if not found:
        return None
    places = [found.get(kind) for kind in GOALS]
    return {
        "low_kg": [goal.low if goal else NAN for goal in places],
        "high_kg": [goal.high if goal else NAN for goal in places],
        "milestone": [goal.milestone if goal else 0 for goal in places],
    }


def tl_weeks_cutting(given: Inputs) -> Numbers:
    history = [Estimate(given.day("first_weigh_in"), 90, 2500, 100)]
    today = given.day("today")
    weeks = {
        on(week): given_week(week, 2000, phase)
        for week, phase in zip(
            *given.together("given_start", "given_phase"), strict=True
        )
    }
    rests = zip(*given.together("break_first", "break_last"), strict=True)
    with TemporaryDirectory() as folder, Store(Path(folder)) as store:
        for first, last in rests:
            set_break(store, on(first), on(last), None)
        breaks = store.breaks()
    return {"weeks": [weeks_cutting(history, breaks, weeks, today)]}


def tl_week_due(given: Inputs) -> Numbers:
    today = given.day("today")
    before = today - dt.timedelta(days=30)
    food = [Food(date=before, kcal=2500)] if given.one("has_tdee") else []
    names = ("start", "kcal", "phase", "since", "rate", "floor")
    saved = given.together(*(f"saved_{name}" for name in names))
    days = given.listed("saved_days", 7 * len(given["saved_start"]))
    weeks, changed = {}, {}
    # There's one at most.
    for start, kcal, phase, since, rate, floor in zip(*saved, strict=True):
        week = given_week(start, kcal, phase, since, days, known(rate), known(floor))
        weeks[week.start] = week
        changed = types_from(week.start)
    now = standing(
        day=today,
        profile=with_settings(given),
        weigh_ins=[WeighIn(date=before, weight_kg=90)],
        food=food,
        given=weeks,
        changed=changed,
    )
    offer = this_week(now.records, today).offer
    return {
        "due": [offer is not None],
        "start": [(offer.start - EPOCH).days if offer else NAN],
    }


def tl_eats_more_unlogged(given: Inputs) -> Numbers:
    first = given.day("first_day")
    unlogged, calories = given.together("unlogged_kcal", "kcal")
    history = [
        Estimate(day, 90, 2500, 100, unlogged_kcal=kcal)
        for day, kcal in by_date(unlogged, first).items()
    ]
    weeks = {
        on(start): given_week(start, 2000, 1, since)
        for start, since in zip(
            *given.together("given_start", "given_since"), strict=True
        )
    }
    offer = given_week(given.one("start"), 2000, 1, given.one("since"))
    food = [Food(date=day, kcal=kcal) for day, kcal in by_date(calories, first).items()]
    now = standing(
        day=offer.since,
        profile=Profile(),
        food=food,
        given=weeks,
        history=history,
        offer=offer,
    )
    return {"mention": [eats_more_unlogged(now)]}


ANSWERS: dict[str, Callable[[Inputs], Numbers | None]] = {
    answer.__name__: answer
    for answer in (
        tl_formula_tdee,
        tl_follow,
        tl_week_due,
        tl_plan_week,
        tl_split,
        tl_weeks_cutting,
        tl_eats_more_unlogged,
        tl_lean_mass,
        tl_goals,
        tl_macros,
    )
}
