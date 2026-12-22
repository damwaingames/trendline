"""Trend weight and TDEE, worked out from weigh-ins and calories alone."""

import datetime as dt
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import NamedTuple

from trendline.estimate import Estimate
from trendline.profile import Profile

KCAL_PER_KG = 7700
# How far off a day's calories might be: guessed from recent days, or unknown.
MISSED_DAY_SD = 600
UNKNOWN_DAY_SD = 3000

# Mifflin-St Jeor's two published constants, and halfway between them.
FORMULAS = {"higher": 5, "midway": -78, "lower": -161}

# How much of each new day's water goes into the trend weight. Without any, the trend
# sat above the weigh-ins all through a long loss that was faster than the model
# expected, because the lasting gap was taken for water. Smoothing it keeps one day's
# swing from moving the trend much.
WATER_SHARE = 0.25

# How many days water takes to follow a change in what's eaten.
FOOD_WATER_DAYS = 5

# A weigh-in this many standard deviations from what the model expected is set aside,
# as a typo would be. Made-up people with no typos come no further out than 6.
SET_ASIDE_SD = 7


@dataclass(frozen=True)
class Settings:
    water_fade: float = 0.93
    water_sd: float = 1.0
    noise_sd: float = 0.5
    drift_sd: float = 10
    # For how fast TDEE is climbing or falling. Without this, it lagged far behind for
    # made-up people who got more active all through a cut.
    climb_fade: float = 0.995
    climb_sd: float = 0.35
    # The kg of water that comes with eating 1,000 kcal a day more, and goes with
    # eating less. People differ a lot, so it's worked out for each of them.
    food_water: float = 1.5
    food_water_sd: float = 1.5


class Miss(NamedTuple):
    kg: float
    variance: float

    @property
    def sds(self) -> float:
        """How many standard deviations out it was."""
        return abs(self.kg) / self.variance**0.5


def formula_tdee(profile: Profile, weight_kg: float) -> float | None:
    """A first guess for someone with no history, if their profile is filled in."""
    height, age = profile.height_cm, profile.age
    if not (height and age and profile.activity and profile.formula):
        return None
    resting = 10 * weight_kg + 6.25 * height - 5 * age + FORMULAS[profile.formula]
    return resting * profile.activity


def estimates(
    weights: dict[dt.date, float],
    calories: dict[dt.date, float],
    guess: float | None = None,
    settings: Settings = Settings(),
) -> list[Estimate]:
    """An estimate for each day, using only what was logged by then."""
    return [day for day, _ in follow(weights, calories, guess, settings)]


def follow(
    weights: dict[dt.date, float],
    calories: dict[dt.date, float],
    guess: float | None,
    settings: Settings,
) -> Iterator[tuple[Estimate, Miss | None]]:
    """A Kalman filter over six things.

    They're true weight, temporary water, water from food, TDEE, how fast TDEE is
    climbing, and how much water comes with 1,000 kcal a day.

    With each estimate comes how far out the model was about that day's weigh-in.
    One far from what it expected is set aside, unless the next one is closer to it
    than to the trend, which means the weight really has moved: with a new scale, say.
    """
    first, last = min(weights), max(weights)
    # Food from before the first weigh-in shows how much water has already gone.
    day = min([first, *calories])
    guess_sd, first_water_sd = 500.0, settings.water_sd
    if guess is None:
        first_week = list(calories.values())[:7]
        guess = sum(first_week) / len(first_week) if first_week else 0.0
        guess_sd = 1000.0
        # They may have just started eating less, with nothing to show it.
        first_water_sd = 1.5

    # With no water from food yet, as if everyone was at maintenance before.
    state = [weights[first], 0.0, 0.0, guess, 0.0, settings.food_water]
    # TDEE is most likely steady at first, so it starts out surer than it would become.
    unsure = [100.0, first_water_sd, 0.0, guess_sd, 1.5, settings.food_water_sd]
    spread = [[sd**2 * (i == j) for j in range(6)] for i, sd in enumerate(unsure)]
    smooth_water = 0.0
    # The last weigh-in, if it was set aside.
    held: float | None = None
    while True:
        miss, aside = None, False
        if day in weights:
            kg = weights[day]
            miss = _miss(state, spread, kg, settings)
            if held is not None and abs(kg - held) < abs(miss.kg):
                # The spread now covers the whole jump, so this one is never set aside.
                spread[0][0] += miss.kg**2
                miss = _miss(state, spread, kg, settings)
            aside = miss.sds > SET_ASIDE_SD
            if not aside:
                state, spread = _weigh(state, spread, miss)
            held = kg if aside else None
        weight, water, food_water, tdee, _, _ = state
        smooth_water += WATER_SHARE * (water + food_water - smooth_water)
        if day >= first:
            sd = spread[3][3] ** 0.5
            yield Estimate(day, weight + smooth_water, tdee, sd, aside), miss
        if day == last:
            return
        kcal, kcal_sd = _eaten(calories, day)
        state, spread = _next_day(state, spread, kcal, kcal_sd, guess, settings)
        day += dt.timedelta(days=1)


def _eaten(calories: dict[dt.date, float], day: dt.date) -> tuple[float | None, float]:
    """A day's calories and how far off they might be, guessed if they're missing."""
    if day in calories:
        return calories[day], 0.0
    lately = {
        ago: calories[then]
        for ago in range(1, 29)
        if (then := day - dt.timedelta(days=ago)) in calories
    }
    # After a week without food logged, they may well not be eating as they were.
    if not lately or min(lately) > 7:
        return None, UNKNOWN_DAY_SD
    # Missed days in a row tend to be off in the same direction, as on a holiday.
    # With this, n of them are n times as uncertain as one.
    sd = MISSED_DAY_SD * (2 * min(lately) - 1) ** 0.5
    return sum(lately.values()) / len(lately), sd


def _on_scale(values: list[float]) -> float:
    """What a scale shows: the weight and both kinds of water."""
    return sum(values[:3])


def _miss(
    state: list[float], spread: list[list[float]], kg: float, settings: Settings
) -> Miss:
    variance = _on_scale([_on_scale(row) for row in spread]) + settings.noise_sd**2
    return Miss(kg - _on_scale(state), variance)


def _weigh(
    state: list[float], spread: list[list[float]], miss: Miss
) -> tuple[list[float], list[list[float]]]:
    """Share out the surprise in a weigh-in by how unsure we are of each part."""
    seen = [_on_scale(row) for row in spread]
    gain = [part / miss.variance for part in seen]
    state = [value + share * miss.kg for value, share in zip(state, gain, strict=True)]
    spread = [
        [value - share * part for value, part in zip(row, seen, strict=True)]
        for row, share in zip(spread, gain, strict=True)
    ]
    return state, spread


def _next_day(
    state: list[float],
    spread: list[list[float]],
    kcal: float | None,
    kcal_sd: float,
    guess: float,
    settings: Settings,
) -> tuple[list[float], list[list[float]]]:
    per_kcal, share = 1 / KCAL_PER_KG, 1 / FOOD_WATER_DAYS
    climbs, climb_fade, climb_sd = 1, settings.climb_fade, settings.climb_sd
    if kcal is None:
        # A change in weight says nothing about TDEE, or whether it's climbing.
        kcal, per_kcal, share = 0.0, 0.0, 0.0
        climbs, climb_fade, climb_sd = 0, 1.0, 0.0
    above = (kcal - guess) / 1000

    def carry(values: Iterable[float]) -> list[float]:
        weight, water, food_water, tdee, climb, per_1000 = values
        return [
            weight - tdee * per_kcal,
            water * settings.water_fade,
            food_water + (per_1000 * above - food_water) * share,
            tdee + climb * climbs,
            climb * climb_fade,
            per_1000,
        ]

    state = carry(state)
    state[0] += kcal * per_kcal
    spread = [carry(column) for column in zip(*map(carry, spread), strict=True)]
    spread[0][0] += 0.02**2 + (kcal_sd / KCAL_PER_KG) ** 2
    spread[1][1] += settings.water_sd**2 * (1 - settings.water_fade**2)
    spread[3][3] += settings.drift_sd**2
    spread[4][4] += climb_sd**2
    return state, spread
