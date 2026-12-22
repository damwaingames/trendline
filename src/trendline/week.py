"""This week's targets: the saved ones, and new ones when they're due."""

import datetime as dt
from dataclasses import dataclass, replace
from statistics import fmean
from typing import Literal, NamedTuple

from trendline.entries import BodyFat
from trendline.estimate import Estimate
from trendline.model import KCAL_PER_KG, estimates, formula_tdee
from trendline.profile import Profile
from trendline.records import Records
from trendline.targets import (
    BREAK_DUE,
    BREAK_OVERDUE,
    MOST_CHANGE,
    Break,
    Goal,
    LeanMass,
    Week,
    goals,
    lean_mass,
    macro_weight,
    missing_settings,
    pace,
    rate_used,
    recent_results,
    split,
    week_extras,
    week_of,
    weeks_cutting,
)

# In kcal a day, on days they don't log.
MUCH_MORE = 300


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

    @property
    def week(self) -> Week | None:
        """The one to show."""
        return self.offer or self.saved

    @property
    def needs(self) -> Literal["settings", "weight", "tdee"] | None:
        """What to set or log first, before there can be new targets."""
        if self.missing:
            return "settings"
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
    records = found.records
    weeks = weeks_cutting(found.history, records.breaks, records.given, today)
    return BreakDue(weeks, weeks >= BREAK_OVERDUE) if weeks >= BREAK_DUE else None


def eats_more_unlogged(found: ThisWeek) -> bool:
    """Whether to mention that they seem to eat much more on days they don't log.

    It has to look that way in each of the 4 weeks before the targets were given, as
    fewer could be an illness or a holiday. They also have to have logged some food in
    the last one, in case they're ill now.
    It isn't mentioned if it was already true for targets given in those 4 weeks.
    """
    more = {day.date: day.unlogged_kcal for day in found.history if day.unlogged_kcal}

    def before(day: dt.date, weeks: int) -> list[dt.date]:
        """The 7 days that ended that many weeks before a day."""
        return [day - dt.timedelta(weeks * 7 + n) for n in range(1, 8)]

    def much_more(day: dt.date) -> bool:
        weeks = [[more[on] for on in before(day, n) if on in more] for n in range(4)]
        return any(on in found.records.calories for on in before(day, 0)) and all(
            week and fmean(week) >= MUCH_MORE for week in weeks
        )

    week = found.week
    if week is None or not much_more(week.since):
        return False
    return not any(
        0 < (week.start - start).days <= 28 and much_more(given.since)
        for start, given in found.records.given.items()
    )


def plan_week(
    records: Records,
    history: list[Estimate],
    today: dt.date,
    start: dt.date | None = None,
) -> Week:
    """This week's calories.

    Without a `start`, today is in the latest week or starts a new one.
    """
    profile, _ = phase_on(records, today)
    given, changed = records.given, records.changed

    def same_phase(week: dt.date) -> bool:
        return week not in given or given[week].phase == profile.phase

    if start is None:
        start = max(given, default=today)
        if (today - start).days >= 7 or not same_phase(start):
            start = today
    extra = [extra for _, _, extra in week_extras(profile, start, changed)]

    now = history[-1]
    wanted = capped = round(now.tdee + pace(profile, now) * KCAL_PER_KG / 7)
    highest = None
    before = max((week for week in given if week < start), default=None)
    if before and same_phase(before):
        most = MOST_CHANGE * max(1, (start - before).days // 7)
        last = given[before].kcal
        highest = last + most
        capped = min(max(wanted, last - most), highest)

    working, reason = recent_results(profile, history, records.calories, today, highest)
    # The floor is for the plainest day, so the average has to sit above it.
    floor = round((profile.calorie_floor or 0) + fmean(extra) - min(extra))
    if max(capped, working) < floor:
        kcal, limit, without = floor, "floor", max(capped, working)
    elif capped < working:
        kcal, limit, without = working, reason, max(capped, floor)
    elif capped != wanted:
        kcal, limit, without = capped, "cap", max(wanted, working, floor)
    else:
        kcal, limit, without = wanted, None, wanted

    days = split(profile, start, kcal, changed)
    if start in given:
        gone = (today - start).days
        days[:gone] = given[start].days[:gone]
    return Week(
        start,
        today,
        kcal,
        limit,
        without,
        days,
        profile.phase,
        rate_used(profile),
        profile.calorie_floor,
        now,
    )


def calories_on(day: dt.date, records: Records) -> int | None:
    given = records.given
    week = week_of(day, given)
    if week is None:
        return None
    if (day - week).days < 7:
        return given[week].days[(day - week).days].kcal
    ahead = (day - week).days % 7
    start = day - dt.timedelta(days=ahead)
    return split(records.profile, start, given[week].kcal, records.changed)[ahead].kcal


def week_at(records: Records, day: dt.date, until: dt.date = dt.date.max) -> ThisWeek:
    """Where things stand on a day, before its targets. The trend stops at `until`."""
    profile, rest = phase_on(records, day)
    history, has_tdee = read_trend(records, until)
    return ThisWeek(
        day,
        records,
        profile,
        history,
        has_tdee,
        missing_settings(profile),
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
    if not found.needs and (
        saved is None
        or (today - saved.start).days >= 7
        or outdated(saved, found.profile, records.changed)
    ):
        offer = plan_week(records, found.history, today)
    before = saved
    if saved and not offer:
        week = week_of(saved.start - dt.timedelta(days=1), given)
        before = given[week] if week else None
    return replace(found, saved=saved, offer=offer, before=before)


def missing_for(records: Records, start: dt.date) -> list[str]:
    """What has to be logged before the week from a past date can be worked out."""
    before = [start - dt.timedelta(days=n) for n in range(28, 0, -1)]
    found = [f"food on {day}" for day in before if day not in records.calories]
    if not records.weights.keys() & {start, before[-1]}:
        found.append(f"a weigh-in on {before[-1]} or {start}")
    return found


def past_week(records: Records, start: dt.date) -> ThisWeek:
    """Work out the week from a past date, with only what was logged by then."""
    found = week_at(records, start, until=start)
    if found.needs:
        return found
    return replace(found, offer=plan_week(records, found.history, start, start))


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
