"""A week's calories and macros, from the trend, the phase and the goal."""

import datetime as dt
from statistics import fmean
from typing import Literal, NamedTuple

from trendline.entries import BodyFat
from trendline.model import KCAL_PER_KG, Estimate
from trendline.profile import Profile

# Kcal a day, from one week to the next.
MOST_CHANGE = 150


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


def lean_mass(
    profile: Profile, history: list[Estimate], readings: list[BodyFat]
) -> LeanMass | None:
    """Start from the latest DEXA or estimate, then follow the weight since."""
    newest = sorted(readings, key=lambda r: (r.date, r.method == "dexa"), reverse=True)
    for reading in newest:
        if reading.method == "scale" or reading.low is None or reading.high is None:
            continue
        day = (reading.date - history[0].date).days
        then = history[min(max(day, 0), len(history) - 1)].weight_kg
        lost = then - history[-1].weight_kg
        options = [
            (then * (1 - fat / 100) - share / 100 * lost, share / 100)
            for fat in (reading.low, reading.high)
            for share in profile.lean_loss
        ]
        return LeanMass(options, reading)
    return None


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


class Week(NamedTuple):
    start: dt.date
    kcal: int
    limit: Literal["cap", "results", "floor"] | None
    # What the calories would be without that limit, but with the others.
    without: int


def working_calories(
    profile: Profile,
    history: list[Estimate],
    eaten: dict[dt.date, float],
    today: dt.date,
) -> int | None:
    """What was eaten over the last 4 weeks, if that cut already met its rate."""
    if profile.phase != "cutting" or len(history) < 29:
        return None
    then, now = history[-29], history[-1]
    if (today - now.date).days > 7:
        return None
    logged = [kcal for day, kcal in eaten.items() if then.date <= day < now.date]
    if len(logged) < 14 or (now.weight_kg - then.weight_kg) / 4 > pace(profile, now):
        return None
    return round(fmean(logged))


def plan_week(
    profile: Profile,
    history: list[Estimate],
    eaten: dict[dt.date, float],
    given: dict[dt.date, int],
    today: dt.date,
) -> Week:
    """This week's calories. `given` is the target for each week so far."""
    now = history[-1]
    wanted = capped = round(now.tdee + pace(profile, now) * KCAL_PER_KG / 7)
    recent = [week for week in given if (today - week).days < 7]
    start = max(recent, default=today)
    if before := max((week for week in given if week < start), default=None):
        most = MOST_CHANGE * ((start - before).days // 7)
        capped = min(max(wanted, given[before] - most), given[before] + most)

    working = working_calories(profile, history, eaten, today) or 0
    floor = round(profile.calorie_floor or 0)
    if max(capped, working) < floor:
        return Week(start, floor, "floor", max(capped, working))
    if capped < working:
        return Week(start, working, "results", max(capped, floor))
    if capped != wanted:
        return Week(start, capped, "cap", max(wanted, working, floor))
    return Week(start, wanted, None, wanted)
