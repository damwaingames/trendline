"""What a week's calories and macros are made of, and which week is which."""

import datetime as dt
from dataclasses import dataclass
from typing import Literal, NamedTuple

from trendline.entries import BodyFat
from trendline.estimate import Estimate
from trendline.profile import WEEKDAYS, Phase, Profile

# Kcal a day, from one week to the next.
MOST_CHANGE = 150

# Weeks of cutting before a break is suggested, then pushed.
BREAK_DUE, BREAK_OVERDUE = 12, 16


class LeanMass(NamedTuple):
    """Fat-free mass now, worked out from one body fat reading."""

    low: float
    # Halfway between the other two.
    kg: float
    high: float
    reading: BodyFat
    # For each end of the reading with each end of the lean share, which is from 0 to 1.
    each_kg: list[float]
    each_share: list[float]


GoalKind = Literal["weight", "bmi", "body fat"]


class Goal(NamedTuple):
    kind: GoalKind
    low: float
    high: float
    milestone: bool


def macro_weight(lean: LeanMass | None, aims: list[Goal]) -> float | None:
    """The kg that protein and fat are worked out from, if it's known."""
    return lean.kg if lean else aims[0].low if aims else None


class Macros(NamedTuple):
    protein: tuple[float, float]
    fat: float
    carbs: tuple[float, float]


def missing_settings(profile: Profile) -> list[str]:
    if profile.phase is None:
        return ["phase"]
    needed = {"cutting": ["rate", "calorie_floor"], "bulking": ["rate"]}
    names = needed.get(profile.phase, [])
    return [name for name in names if getattr(profile, name) is None]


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


def week_of(day: dt.date, given: dict[dt.date, Week]) -> dt.date | None:
    """The week whose target applies. It carries on until another is given."""
    return max((week for week in given if week <= day), default=None)
