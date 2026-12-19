"""This week's targets: the saved ones, and new ones when they're due."""

import datetime as dt
from dataclasses import dataclass, replace

from trendline.entries import BodyFat
from trendline.estimate import Estimate
from trendline.model import estimates, formula_tdee
from trendline.profile import Profile
from trendline.store import Store
from trendline.targets import (
    Break,
    Goal,
    LeanMass,
    Target,
    Week,
    days_given,
    goals,
    lean_mass,
    macro_weight,
    missing_settings,
    plan_week,
    rate_used,
    split,
    week_of,
)


def read_trend(
    store: Store, until: dt.date = dt.date.max
) -> tuple[list[Estimate], bool]:
    """Each day's estimate, and whether there's anything to base a TDEE on.

    It stops at the last weigh-in, and food from that day on isn't used.
    """
    weights = {day: kg for day, kg in store.weights().items() if day <= until}
    calories = store.calories()
    if not weights:
        return [], False
    guess = formula_tdee(store.profile(), weights[min(weights)])
    history = estimates(weights, calories, guess)
    return history, guess is not None or bool(calories)


def phase_on(store: Store, day: dt.date) -> tuple[Profile, Break | None]:
    """The profile with that day's phase, and the break that's on then or next."""
    profile = store.profile()
    rest = next((rest for rest in store.breaks() if rest.last >= day), None)
    if rest and rest.first <= day:
        profile = profile.model_copy(update={"phase": "maintenance"})
    return profile, rest


@dataclass(frozen=True)
class ThisWeek:
    day: dt.date
    # With the phase for today, which is maintenance during a break.
    profile: Profile
    history: list[Estimate]
    has_tdee: bool
    missing: list[str]
    # Body fat, up to that day.
    readings: list[BodyFat]
    # The break that's on now, or the next one.
    rest: Break | None
    saved: Week | None
    offer: Week | None
    # The week before the one to show, to compare it with.
    before: Week | None


def this_week(store: Store, today: dt.date) -> ThisWeek:
    """Work out the week without saving anything."""
    given, changed = store.targets(), store.changed_days()
    profile, rest = phase_on(store, today)
    missing = missing_settings(profile)
    history, has_tdee = read_trend(store)

    saved = offer = None
    week = week_of(today, given)
    if week and history:
        saved = as_week(week, given[week], profile, history, changed)
    if (
        not missing
        and has_tdee
        and (
            saved is None
            or (today - saved.start).days >= 7
            or outdated(saved, profile, changed)
        )
    ):
        offer = plan_week(profile, history, store.calories(), given, changed, today)
    before = saved
    if saved and not offer:
        week = week_of(saved.start - dt.timedelta(days=1), given)
        before = as_week(week, given[week], profile, history, changed) if week else None
    readings = readings_by(store, today)
    return ThisWeek(
        today, profile, history, has_tdee, missing, readings, rest, saved, offer, before
    )


def readings_by(store: Store, day: dt.date) -> list[BodyFat]:
    return [fat for fat in store.all(BodyFat) if fat.date <= day]


def missing_for(store: Store, start: dt.date) -> list[str]:
    """What has to be logged before the week from a past date can be worked out."""
    if start.toordinal() <= 28:
        raise ValueError(f"{start} is too early")
    weights, eaten = store.weights(), store.calories()
    before = [start - dt.timedelta(days=n) for n in range(28, 0, -1)]
    found = [f"food on {day}" for day in before if day not in eaten]
    if not weights.keys() & {start, before[-1]}:
        found.append(f"a weigh-in on {before[-1]} or {start}")
    return found


def past_week(store: Store, start: dt.date) -> ThisWeek:
    """Work out the week from a past date, with only what was logged by then."""
    profile, rest = phase_on(store, start)
    missing = missing_settings(profile)
    history, has_tdee = read_trend(store, start)
    offer = None
    if history and not missing:
        eaten, given, changed = store.calories(), store.targets(), store.changed_days()
        offer = plan_week(profile, history, eaten, given, changed, start, start)
    readings = readings_by(store, start)
    return ThisWeek(
        start, profile, history, has_tdee, missing, readings, rest, None, offer, None
    )


def as_week(
    start: dt.date,
    target: Target,
    profile: Profile,
    history: list[Estimate],
    changed: dict[dt.date, str],
) -> Week:
    """A saved target. One from an older version is taken to fit today's settings."""
    if target.plan:
        return target.plan
    by_then = [day for day in history if day.date <= start] or history[:1]
    return Week(
        start,
        start,
        target.kcal,
        None,
        target.kcal,
        days_given(start, target, profile, changed),
        target.phase or profile.phase,
        rate_used(profile),
        profile.calorie_floor,
        by_then[-1],
    )


def outdated(week: Week, profile: Profile, changed: dict[dt.date, str]) -> bool:
    """The phase, rate, floor or day types aren't what they were."""
    days = split(profile, week.start, week.kcal, changed)
    ahead = [day.kcal for day in days if day.date >= week.since]
    settings = profile.phase, rate_used(profile), profile.calorie_floor
    return (week.phase, week.rate, week.floor) != settings or ahead != [
        day.kcal for day in week.ahead
    ]


def weight_basis(found: ThisWeek, week: Week) -> tuple[LeanMass | None, list[Goal]]:
    """Fat-free mass and goals, from the trend weight when the week was given.

    The scale's average is from then too, or up to now if it had no readings yet.
    """
    then = [day for day in found.history if day.date < week.now.date] + [week.now]
    lean = lean_mass(found.profile, then, found.readings, week.since) or lean_mass(
        found.profile, then, found.readings, found.day
    )
    return lean, goals(found.profile, lean, week.now.weight_kg)


def per_kg_by_week(
    found: ThisWeek, given: dict[dt.date, Target], changed: dict[dt.date, str]
) -> dict[dt.date, float | None]:
    """The kg each saved week's protein and fat are worked out from, if it's known.

    Each uses the body fat readings there were by its last day.
    """
    if not found.history:
        return {}
    starts = sorted(start for start in given if start <= found.day)
    lasts = [start - dt.timedelta(days=1) for start in starts[1:]] + [found.day]
    per_kg = {}
    for start, last in zip(starts, lasts, strict=False):
        week = as_week(start, given[start], found.profile, found.history, changed)
        readings = [fat for fat in found.readings if fat.date <= last]
        then = replace(found, day=last, readings=readings)
        per_kg[start] = macro_weight(*weight_basis(then, week))
    return per_kg
