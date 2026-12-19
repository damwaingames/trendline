"""A week's calories and macros, from the trend, the phase and the goal."""

import datetime as dt
from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Literal, NamedTuple
lazy from statistics import fmean

from trendline.entries import BodyFat
from trendline.estimate import Estimate
from trendline.profile import WEEKDAYS, Phase, Profile
lazy from trendline.model import KCAL_PER_KG

# Kcal a day, from one week to the next.
MOST_CHANGE = 150

# The share of the target rate that counts as meeting it.
ON_TARGET = 0.9

# The share of the target rate that's clearly too fast.
TOO_FAST = 1.2

# Weeks of cutting before a break is suggested, then pushed.
BREAK_DUE, BREAK_OVERDUE = 12, 16


class LeanMass(NamedTuple):
    """Fat-free mass now, worked out from one body fat reading."""

    # Each end of the reading with each end of the lean share: (kg, share).
    options: list[tuple[float, float]]
    reading: BodyFat

    @property
    def low(self) -> float:
        return min(kg for kg, _ in self.options)

    @property
    def high(self) -> float:
        return max(kg for kg, _ in self.options)

    @property
    def kg(self) -> float:
        return (self.low + self.high) / 2


def latest_reading(readings: list[BodyFat]) -> BodyFat | None:
    """The newest DEXA or estimate. A DEXA wins if they're from the same date."""
    known = [fat for fat in readings if fat.method != "scale" and fat.span]
    return max(known, key=lambda r: (r.date, r.method == "dexa"), default=None)


def weight_on(history: list[Estimate], day: dt.date) -> float:
    """The trend weight, or the nearest there is to that date."""
    place = (day - history[0].date).days
    return history[min(max(place, 0), len(history) - 1)].weight_kg


def lean_at(
    profile: Profile, history: list[Estimate], reading: BodyFat, weight_kg: float
) -> LeanMass:
    """Follow the weight from a reading to another weight, before or after it."""
    if not reading.span:
        raise ValueError("this reading is empty")
    then = weight_on(history, reading.date)
    options = [
        (then * (1 - fat / 100) - share / 100 * (then - weight_kg), share / 100)
        for fat in reading.span
        for share in profile.lean_loss
    ]
    return LeanMass(options, reading)


def scale_average(
    profile: Profile, readings: list[BodyFat], day: dt.date
) -> BodyFat | None:
    """The current scale's readings over the 7 days up to a date, as one."""
    spans = [
        fat.span
        for fat in readings
        if fat.method == "scale"
        and fat.device == profile.scale
        and 0 <= (day - fat.date).days < 7
        and fat.span
    ]
    if not spans:
        return None
    low, high = map(fmean, zip(*spans, strict=True))
    return BodyFat(date=day, method="scale", device=profile.scale, low=low, high=high)


def lean_mass(
    profile: Profile, history: list[Estimate], readings: list[BodyFat], day: dt.date
) -> LeanMass | None:
    """Start from the latest DEXA or estimate, then follow the weight since.

    Without one, use the scale's average up to `day`.
    """
    reading = latest_reading(readings)
    if reading is None and profile.scale_body_fat:
        reading = scale_average(profile, readings, day)
    if reading is None:
        return None
    return lean_at(profile, history, reading, history[-1].weight_kg)


class Goal(NamedTuple):
    name: str
    low: float
    high: float
    milestone: bool = False


def goals(profile: Profile, lean: LeanMass | None, weight_kg: float) -> list[Goal]:
    """Each goal as a weight in kg, leaving out any that can't be worked out yet."""
    found = []
    then_body_fat = profile.goal_body_fat is not None
    if profile.goal_weight_kg:
        kg = profile.goal_weight_kg
        found.append(Goal("weight", kg, kg, then_body_fat))
    if profile.goal_bmi and profile.height_cm:
        kg = profile.goal_bmi * (profile.height_cm / 100) ** 2
        found.append(Goal(f"BMI {profile.goal_bmi:g}", kg, kg, then_body_fat))
    if profile.goal_body_fat and lean:
        low, high = profile.goal_body_fat
        # The weight where what's left of the lean mass is all but the goal's fat.
        ends = [
            (kg - share * weight_kg) / (1 - fat / 100 - share)
            for kg, share in lean.options
            for fat in (low, high)
        ]
        name = f"{low:g}% body fat" if low == high else f"{low:g}-{high:g}% body fat"
        found.append(Goal(name, min(ends), max(ends)))
    return found


def macro_weight(lean: LeanMass | None, aims: list[Goal]) -> float | None:
    """The kg that protein and fat are worked out from, if it's known."""
    return lean.kg if lean else aims[0].low if aims else None


class Macros(NamedTuple):
    protein: tuple[float, float]
    fat: float
    carbs: tuple[float, float]


def macros(profile: Profile, kcal: float, per_kg: float) -> Macros:
    """Grams a day. Carbs get what's left, so more protein means fewer carbs."""
    low, high = (grams * per_kg for grams in profile.protein)
    fat = profile.fat_floor * per_kg
    most, least = (
        max(0, (kcal - 4 * protein - 9 * fat) / 4) for protein in (low, high)
    )
    return Macros((low, high), fat, (least, most))


def missing_settings(profile: Profile) -> list[str]:
    if profile.phase is None:
        return ["phase"]
    needed = {"cutting": ["rate", "calorie_floor"], "bulking": ["rate"]}
    names = needed.get(profile.phase, [])
    return [name for name in names if getattr(profile, name) is None]


def pace(profile: Profile, now: Estimate) -> float:
    """The kg a week to gain, or to lose if it's negative."""
    direction = {"cutting": -1, "bulking": 1}.get(profile.phase or "", 0)
    return direction * (profile.rate or 0) / 100 * now.weight_kg


class Break(NamedTuple):
    """Days spent eating at TDEE, counting both ends."""

    first: dt.date
    last: dt.date


class Day(NamedTuple):
    date: dt.date
    type: str
    extra: float
    kcal: int


# The rule that set a week's calories, if it wasn't just the TDEE and the rate.
Limit = Literal["cap", "results", "too fast", "floor"] | None


@dataclass(frozen=True)
class Week:
    """A week's calories, and what they were worked out from."""

    start: dt.date
    # The day these were given: after the start, if they replaced others that week.
    since: dt.date
    kcal: int
    limit: Limit
    # What the calories would be without that limit, but with the others.
    without: int
    # Any before `since` keep the calories they had.
    days: list[Day]
    phase: Phase | None
    rate: float | None
    floor: float | None
    now: Estimate

    @property
    def ahead(self) -> list[Day]:
        return [day for day in self.days if day.date >= self.since]

    @property
    def varies(self) -> bool:
        return any(day.kcal != self.kcal for day in self.ahead)


class Target(NamedTuple):
    """The average calories a day given for a week, and the phase it was for.

    Those given by older versions have no plan.
    """

    kcal: int
    phase: Phase | None
    plan: Week | None = None


def recent_results(
    profile: Profile,
    history: list[Estimate],
    eaten: dict[dt.date, float],
    today: dt.date,
    highest: int | None,
) -> tuple[int, Limit]:
    """The least to eat after a cut that all but met its rate, and why.

    That's what was eaten over the last 4 weeks, or more if the loss was clearly too
    fast. `highest` is the most that the weekly cap allows, if there's a target for the
    same phase before this one.
    """
    none = 0, None
    if profile.phase != "cutting" or len(history) < 29:
        return none
    then, now = history[-29], history[-1]
    if (today - now.date).days > 7:
        return none
    logged = [kcal for day, kcal in eaten.items() if then.date <= day < now.date]
    weekly, target = (now.weight_kg - then.weight_kg) / 4, pace(profile, now)
    if len(logged) < 14 or weekly > ON_TARGET * target:
        return none
    averaged = round(fmean(logged))
    if weekly < TOO_FAST * target:
        enough = round(fmean(logged) + (target - weekly) * KCAL_PER_KG / 7)
        raised = min(enough, highest or averaged + MOST_CHANGE)
        if raised > averaged:
            return raised, "too fast"
    return averaged, "results"


def plan_week(
    profile: Profile,
    history: list[Estimate],
    eaten: dict[dt.date, float],
    given: dict[dt.date, Target],
    changed: dict[dt.date, str],
    today: dt.date,
    start: dt.date | None = None,
) -> Week:
    """This week's calories.

    `given` is the target for each week so far. `changed` is the type of any date
    that isn't following the usual week. Without a `start`, today is in the latest
    week or starts a new one.
    """

    def same_phase(week: dt.date) -> bool:
        return week not in given or given[week].phase in (None, profile.phase)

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

    working, reason = recent_results(profile, history, eaten, today, highest)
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
        days[:gone] = days_given(start, given[start], profile, changed)[:gone]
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


def rate_used(profile: Profile) -> float | None:
    return None if profile.phase == "maintenance" else profile.rate


def week_extras(
    profile: Profile, start: dt.date, changed: dict[dt.date, str]
) -> list[tuple[dt.date, str, float]]:
    """Each day's type and the extra calories that gives it."""
    days = [start + dt.timedelta(days=n) for n in range(7)]
    usual = [profile.usual_week.get(WEEKDAYS[day.weekday()], "") for day in days]
    types = [changed.get(day, name) for day, name in zip(days, usual, strict=True)]
    return [
        (day, name, profile.day_types.get(name, 0))
        for day, name in zip(days, types, strict=True)
    ]


def split(
    profile: Profile, start: dt.date, kcal: int, changed: dict[dt.date, str]
) -> list[Day]:
    """A week's calories shared out so that they still average `kcal` a day."""
    extras = week_extras(profile, start, changed)
    plain = kcal - fmean(extra for _, _, extra in extras)
    return [Day(day, name, extra, round(plain + extra)) for day, name, extra in extras]


def days_given(
    start: dt.date, target: Target, profile: Profile, changed: dict[dt.date, str]
) -> list[Day]:
    if target.plan:
        return target.plan.days
    return split(profile, start, target.kcal, changed)


def week_of(day: dt.date, given: dict[dt.date, Target]) -> dt.date | None:
    """The week whose target applies. It carries on until another is given."""
    return max((week for week in given if week <= day), default=None)


def calories_on(
    day: dt.date,
    profile: Profile,
    given: dict[dt.date, Target],
    changed: dict[dt.date, str],
) -> int | None:
    week = week_of(day, given)
    if week is None:
        return None
    if (day - week).days < 7:
        return days_given(week, given[week], profile, changed)[(day - week).days].kcal
    ahead = (day - week).days % 7
    start = day - dt.timedelta(days=ahead)
    return split(profile, start, given[week].kcal, changed)[ahead].kcal


def weeks_cutting(
    history: list[Estimate],
    breaks: list[Break],
    given: dict[dt.date, Target],
    today: dt.date,
) -> int:
    """Full weeks since the last break or other phase, or since the first weigh-in.

    After a cutting target, a spell in another phase only counts if it lasted a week.
    """
    starts = [rest.last + dt.timedelta(days=1) for rest in breaks if rest.last < today]
    cutting = {
        week: given[week].phase in (None, "cutting")
        for week in sorted(given)
        if not any(rest.first <= week <= rest.last for rest in breaks)
    } | {today: True}
    spells = [(next(weeks), cut) for cut, weeks in groupby(cutting, key=cutting.get)]
    for n, ((left, cut), (back, _)) in enumerate(pairwise(spells)):
        if not cut and (n == 0 or (back - left).days >= 7):
            starts.append(back)
    return (today - max(starts, default=history[0].date)).days // 7
