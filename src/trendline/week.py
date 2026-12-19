"""This week's targets: the saved ones, and new ones when they're due."""

import datetime as dt
from dataclasses import dataclass, replace

from trendline.entries import BodyFat
from trendline.estimate import Estimate
from trendline.model import estimates, formula_tdee
from trendline.profile import Profile
from trendline.records import Records
from trendline.targets import (
    Break,
    Goal,
    LeanMass,
    Week,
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
    records: Records, until: dt.date = dt.date.max
) -> tuple[list[Estimate], bool]:
    """Each day's estimate, and whether there's anything to base a TDEE on.

    It stops at the last weigh-in, and food from that day on isn't used.
    """
    weights = {day: kg for day, kg in records.weights.items() if day <= until}
    if not weights:
        return [], False
    guess = formula_tdee(records.profile, weights[min(weights)])
    history = estimates(weights, records.calories, guess)
    return history, guess is not None or bool(records.calories)


def phase_on(records: Records, day: dt.date) -> tuple[Profile, Break | None]:
    """The profile with that day's phase, and the break that's on then or next."""
    profile = records.profile
    rest = next((rest for rest in records.breaks if rest.last >= day), None)
    if rest and rest.first <= day:
        profile = profile.model_copy(update={"phase": "maintenance"})
    return profile, rest


@dataclass(frozen=True)
class ThisWeek:
    day: dt.date
    # What the rest was worked out from, whatever its date.
    records: Records
    # With the phase for today, which is maintenance during a break.
    profile: Profile
    history: list[Estimate]
    has_tdee: bool
    missing: list[str]
    # Body fat, up to that day.
    readings: list[BodyFat]
    # The break that's on now, or the next one.
    rest: Break | None
    saved: Week | None = None
    offer: Week | None = None
    # The week before the one to show, to compare it with.
    before: Week | None = None


def this_week(records: Records, today: dt.date) -> ThisWeek:
    given, changed = records.given, records.changed
    profile, rest = phase_on(records, today)
    missing = missing_settings(profile)
    history, has_tdee = read_trend(records)

    saved = offer = None
    week = week_of(today, given)
    if week and history:
        saved = given[week]
    if (
        not missing
        and has_tdee
        and (
            saved is None
            or (today - saved.start).days >= 7
            or outdated(saved, profile, changed)
        )
    ):
        offer = plan_week(profile, history, records.calories, given, changed, today)
    before = saved
    if saved and not offer:
        week = week_of(saved.start - dt.timedelta(days=1), given)
        before = given[week] if week else None
    return ThisWeek(
        today,
        records,
        profile,
        history,
        has_tdee,
        missing,
        readings_by(records, today),
        rest,
        saved,
        offer,
        before,
    )


def readings_by(records: Records, day: dt.date) -> list[BodyFat]:
    return [fat for fat in records.body_fat if fat.date <= day]


def missing_for(records: Records, start: dt.date) -> list[str]:
    """What has to be logged before the week from a past date can be worked out."""
    if start.toordinal() <= 28:
        raise ValueError(f"{start} is too early")
    before = [start - dt.timedelta(days=n) for n in range(28, 0, -1)]
    found = [f"food on {day}" for day in before if day not in records.calories]
    if not records.weights.keys() & {start, before[-1]}:
        found.append(f"a weigh-in on {before[-1]} or {start}")
    return found


def past_week(records: Records, start: dt.date) -> ThisWeek:
    """Work out the week from a past date, with only what was logged by then."""
    profile, rest = phase_on(records, start)
    missing = missing_settings(profile)
    history, has_tdee = read_trend(records, start)
    offer = None
    if history and not missing:
        offer = plan_week(
            profile,
            history,
            records.calories,
            records.given,
            records.changed,
            start,
            start,
        )
    return ThisWeek(
        start,
        records,
        profile,
        history,
        has_tdee,
        missing,
        readings_by(records, start),
        rest,
        offer=offer,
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


def per_kg_by_week(found: ThisWeek) -> dict[dt.date, float | None]:
    """The kg each saved week's protein and fat are worked out from, if it's known.

    Each uses the body fat readings there were by its last day.
    """
    if not found.history:
        return {}
    given = found.records.given
    starts = sorted(start for start in given if start <= found.day)
    lasts = [start - dt.timedelta(days=1) for start in starts[1:]] + [found.day]
    per_kg = {}
    for start, last in zip(starts, lasts, strict=False):
        readings = [fat for fat in found.readings if fat.date <= last]
        then = replace(found, day=last, readings=readings)
        per_kg[start] = macro_weight(*weight_basis(then, given[start]))
    return per_kg
