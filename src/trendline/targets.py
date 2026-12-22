"""A week's calories and macros, from the trend, the phase and the goal."""

import datetime as dt
from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Literal, NamedTuple
lazy from statistics import fmean

from trendline.describe import ends
from trendline.entries import MAX_KG, BodyFat
from trendline.estimate import Estimate
from trendline.profile import WEEKDAYS, Phase, Profile
lazy from trendline.model import KCAL_PER_KG

# Kcal a day, from one week to the next.
MOST_CHANGE = 150

# The TDEE estimate can lag behind, so what someone ate and lost over the last 4 weeks
# is better evidence, and can overrule it. Water that went because they're eating less
# isn't counted. Both limits are shares of the target rate.

# From here, the rate counts as met, so calories aren't cut below what was eaten.
# It's under 1 so that small wobbles in the trend don't flip the calories.
ON_TARGET = 0.9

# Past here, the loss is clearly too fast, so calories go up to slow it down.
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
    kind: Literal["weight", "bmi", "body fat"]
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
        found.append(Goal("weight", "weight", kg, kg, then_body_fat))
    if profile.goal_bmi and profile.height_cm:
        kg = profile.goal_bmi * (profile.height_cm / 100) ** 2
        name = f"BMI {profile.goal_bmi:g}"
        found.append(Goal("bmi", name, kg, kg, then_body_fat))
    if profile.goal_body_fat and lean:
        low, high = profile.goal_body_fat
        # The weight is where what's left of the lean mass is all but the goal's fat:
        # the first number divided by the second.
        parts = [
            (kg - share * weight_kg, 1 - fat / 100 - share)
            for kg, share in lean.options
            for fat in (low, high)
        ]
        # Gaining mostly lean weight can make both numbers negative.
        if all(bottom < 0 for _, bottom in parts):
            parts = [(-top, -bottom) for top, bottom in parts]
        # Some goals are never reached, such as 75% fat when 25% of any gain is lean.
        # Rounding can leave a tiny number where there should be 0.
        if all(1e-9 < top < MAX_KG * bottom for top, bottom in parts):
            weights = [top / bottom for top, bottom in parts]
            name = f"{ends(low, high)}% body fat"
            found.append(Goal("body fat", name, min(weights), max(weights)))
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
    # Only water that went. What comes back is too uncertain to count as extra loss.
    water = min(0, now.food_water_kg - then.food_water_kg)
    weekly = (now.weight_kg - then.weight_kg - water) / 4
    target = pace(profile, now)
    if len(logged) < 14 or weekly > ON_TARGET * target:
        return none
    averaged = round(fmean(logged))
    if weekly < TOO_FAST * target:
        enough = round(fmean(logged) + (target - weekly) * KCAL_PER_KG / 7)
        raised = min(enough, highest or averaged + MOST_CHANGE)
        if raised > averaged:
            return raised, "too fast"
    return averaged, "results"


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


def week_of(day: dt.date, given: dict[dt.date, Week]) -> dt.date | None:
    """The week whose target applies. It carries on until another is given."""
    return max((week for week in given if week <= day), default=None)


def weeks_cutting(
    history: list[Estimate],
    breaks: list[Break],
    given: dict[dt.date, Week],
    today: dt.date,
) -> int:
    """Full weeks since the last break or other phase, or since the first weigh-in.

    After a cutting target, a spell in another phase only counts if it lasted a week.
    """
    starts = [rest.last + dt.timedelta(days=1) for rest in breaks if rest.last < today]
    cutting = {
        week: given[week].phase == "cutting"
        for week in sorted(given)
        if week <= today and not any(rest.first <= week <= rest.last for rest in breaks)
    } | {today: True}
    spells = [(next(weeks), cut) for cut, weeks in groupby(cutting, key=cutting.get)]
    for n, ((left, cut), (back, _)) in enumerate(pairwise(spells)):
        if not cut and (n == 0 or (back - left).days >= 7):
            starts.append(back)
    return (today - max(starts, default=history[0].date)).days // 7
