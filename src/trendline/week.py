"""This week's targets: the saved ones, and new ones when they're due."""

import datetime as dt
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import zip_longest
from typing import Literal, NamedTuple

from trendline.entries import MAX_KCAL, BodyFat
from trendline.estimate import Estimate
from trendline.model import (
    LeanMasses,
    estimates,
    formula_tdee,
    goals,
    mentions_unlogged,
    plan_week,
    split,
    week_due,
    weeks_cutting,
)
from trendline.profile import FOR_A_GUESS, Profile
from trendline.records import Records, phase_on
from trendline.settings import over_limits
from trendline.targets import (
    BREAK_DUE,
    BREAK_OVERDUE,
    Break,
    Goal,
    LeanMass,
    Week,
    macro_weight,
    missing_settings,
    week_extras,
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


def guess_too_far(records: Records) -> bool:
    """Whether their settings make a first guess at TDEE that's too far out to use."""
    profile, weights = records.profile, records.weights
    return (
        bool(weights)
        and all(getattr(profile, name) for name in FOR_A_GUESS)
        and formula_tdee(profile, weights[min(weights)]) is None
    )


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
    # What to say about each setting that's over its limit.
    over: list[str]
    # Body fat, up to that day.
    readings: list[BodyFat]
    # The break that's on now, or the next one.
    rest: Break | None
    saved: Week | None = None
    offer: Week | None = None
    # The week before the one to show, to compare it with.
    before: Week | None = None

    @cached_property
    def lean_masses(self) -> LeanMasses:
        return LeanMasses(self.profile, self.history, self.readings)

    @property
    def week(self) -> Week | None:
        """The one to show."""
        return self.offer or self.saved

    @property
    def needs(self) -> Literal["settings", "limits", "weight", "tdee"] | None:
        """What to set or log first, before there can be new targets."""
        if self.missing:
            return "settings"
        if self.over:
            return "limits"
        if not self.history:
            return "weight"
        return None if self.has_tdee else "tdee"


class OnBreak(NamedTuple):
    last: dt.date


class BreakPlanned(NamedTuple):
    first: dt.date
    last: dt.date


class BreakDue(NamedTuple):
    weeks: int
    overdue: bool


def break_news(found: ThisWeek) -> OnBreak | BreakPlanned | BreakDue | None:
    """The break that's on or planned, or whether it's time for one."""
    today, rest = found.day, found.rest
    if rest:
        return OnBreak(rest.last) if rest.first <= today else BreakPlanned(*rest)
    if found.profile.phase != "cutting" or not found.history:
        return None
    weeks = weeks_cutting(found.records, found.history, today)
    return BreakDue(weeks, weeks >= BREAK_OVERDUE) if weeks >= BREAK_DUE else None


def eats_more_unlogged(found: ThisWeek) -> bool:
    """Whether to mention that they seem to eat much more on days they don't log."""
    week = found.week
    return bool(week) and mentions_unlogged(found.records, found.history, week)


def calories_on(day: dt.date, records: Records) -> int | None:
    given = records.given
    week = week_of(day, given)
    if week is None:
        return None
    if (day - week).days < 7:
        return given[week].days[(day - week).days].kcal
    ahead = (day - week).days % 7
    start = day - dt.timedelta(days=ahead)
    days = split(records.profile, start, given[week].kcal, records.changed)
    return days[ahead].kcal if days else None


def week_at(records: Records, day: dt.date, until: dt.date = dt.date.max) -> ThisWeek:
    """Where things stand on a day, before its targets. The trend stops at `until`."""
    profile, rest = phase_on(records, day)
    history, has_tdee = read_trend(records, until)
    # Of the week that new targets would start, or the one they'd replace.
    recent = [start for start in records.given if (day - start).days < 7]
    extras = {
        name: extra
        for start in (day, *recent)
        for _, name, extra in week_extras(profile, start, records.changed)
    }
    return ThisWeek(
        day,
        records,
        profile,
        history,
        has_tdee,
        missing_settings(profile),
        over_limits(profile, extras),
        [fat for fat in records.body_fat if fat.date <= day],
        rest,
    )


def this_week(records: Records, today: dt.date) -> ThisWeek:
    given = records.given
    found = week_at(records, today)

    saved = offer = None
    week = week_of(today, given)
    if week and found.history:
        saved = given[week]
    if not found.needs and (start := week_due(records, today, found.has_tdee)):
        offer = plan_week(records, found.history, today, start)
    before = saved
    if saved and not offer:
        week = week_of(saved.start - dt.timedelta(days=1), given)
        before = given[week] if week else None
    return replace(found, saved=saved, offer=offer, before=before)


def missing_for(records: Records, start: dt.date) -> list[str]:
    """What has to be logged before the week from a past date can be worked out."""
    before = [start - dt.timedelta(days=n) for n in range(28, 0, -1)]
    too_much = f", as what's there is over {MAX_KCAL:,} kcal"
    found = [
        f"food on {day}{too_much if day in records.not_counted else ''}"
        for day in before
        if day not in records.calories
    ]
    if not records.weights.keys() & {start, before[-1]}:
        found.append(f"a weigh-in on {before[-1]} or {start}")
    return found


def past_week(records: Records, start: dt.date) -> ThisWeek:
    """Work out the week from a past date, with only what was logged by then."""
    found = week_at(records, start, until=start)
    if found.needs:
        return found
    return replace(found, offer=plan_week(records, found.history, start, start))


def weight_basis(
    found: ThisWeek, week: Week, last: dt.date | None = None
) -> tuple[LeanMass | None, list[Goal]]:
    """Fat-free mass and goals, from the trend weight when the week was given.

    The scale's average is from then too, or up to `last` if it had no readings yet.
    That's today unless it's given, and no reading after it is used.
    """
    last, on = last or found.day, found.lean_masses.on
    lean = on(week.now, week.since, last) or on(week.now, last, last)
    return lean, goals(found.profile, lean, week.now.weight_kg)


def per_kg_by_week(found: ThisWeek) -> dict[dt.date, float | None]:
    """The kg each saved week's protein and fat are worked out from, if it's known.

    Each uses the body fat readings there were by its last day.
    """
    if not found.history:
        return {}
    given = found.records.given
    starts = sorted(start for start in given if start <= found.day)
    ends = [start - dt.timedelta(days=1) for start in starts[1:]]
    return {
        start: macro_weight(*weight_basis(found, given[start], last))
        for start, last in zip_longest(starts, ends, fillvalue=found.day)
    }
