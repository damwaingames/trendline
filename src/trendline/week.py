"""This week's targets: the saved ones, and new ones when they're due."""

import datetime as dt
from dataclasses import dataclass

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


def read_trend(store: Store) -> tuple[list[Estimate], bool]:
    """Each day's estimate, and whether there's anything to base a TDEE on."""
    weights, calories = store.weights(), store.calories()
    if not weights:
        return [], False
    guess = formula_tdee(store.profile(), weights[min(weights)])
    history = estimates(weights, calories, guess)
    return history, guess is not None or bool(calories)


@dataclass(frozen=True)
class ThisWeek:
    # With the phase for today, which is maintenance during a break.
    profile: Profile
    history: list[Estimate]
    has_tdee: bool
    missing: list[str]
    # The break that's on now, or the next one.
    rest: Break | None
    saved: Week | None
    offer: Week | None
    # The week before the one to show, to compare it with.
    before: Week | None


def this_week(store: Store, today: dt.date) -> ThisWeek:
    """Work out the week without saving anything."""
    profile, given, changed = store.profile(), store.targets(), store.changed_days()
    rest = next((rest for rest in store.breaks() if rest.last >= today), None)
    if rest and rest.first <= today:
        profile = profile.model_copy(update={"phase": "maintenance"})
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
    return ThisWeek(profile, history, has_tdee, missing, rest, saved, offer, before)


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


def weight_basis(
    profile: Profile, week: Week, history: list[Estimate], readings: list[BodyFat]
) -> tuple[LeanMass | None, list[Goal]]:
    """Fat-free mass and goals, from the trend weight when the week was given."""
    then = [day for day in history if day.date < week.now.date] + [week.now]
    lean = lean_mass(profile, then, readings)
    return lean, goals(profile, lean, week.now.weight_kg)


def per_kg_of(store: Store, found: ThisWeek, week: Week) -> float | None:
    """The kg that a week's protein and fat are worked out from, if it's known."""
    readings = store.all(BodyFat)
    return macro_weight(*weight_basis(found.profile, week, found.history, readings))
