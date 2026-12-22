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


@dataclass(frozen=True, kw_only=True)
class Settings:
    water_fade: float = 0.93
    water_sd: float = 1.0
    # With no first guess, they may have just started eating less, with nothing to show
    # it, so more of a change in weight could be water.
    unguessed_water_sd: float = 1.5
    noise_sd: float = 0.5
    drift_sd: float = 10
    # For how fast TDEE is climbing or falling. Without this, it lagged far behind for
    # made-up people who got more active all through a cut. TDEE is most likely steady
    # at first, so it starts out surer than it would become.
    first_climb_sd: float = 1.5
    climb_fade: float = 0.995
    climb_sd: float = 0.35
    # The kg of water that comes with eating 1,000 kcal a day more, and goes with
    # eating less. People differ a lot, so it's worked out for each of them.
    food_water: float = 1.5
    food_water_sd: float = 1.5
    # How much more or less than usual someone might eat on days they don't log, in kcal.
    # It's worked out for each of them, so that it isn't mistaken for a change in TDEE.
    # Only `Eaten.unlogged` of it is counted, so it can be more than they really eat.
    unlogged_sd: float = 800


class Miss(NamedTuple):
    kg: float
    variance: float

    @property
    def sds(self) -> float:
        """How many standard deviations out it was."""
        return abs(self.kg) / self.variance**0.5


class Eaten(NamedTuple):
    """A day's calories."""

    kcal: float
    # How far off they might be.
    sd: float = 0.0
    # How much to add of what they tend to eat on unlogged days, from 0 to 1.
    unlogged: float = 0.0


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

    They're true weight, temporary water, TDEE, how fast TDEE is climbing, how much
    water comes with 1,000 kcal a day, and how much more they eat on unlogged days.

    With each estimate comes how far out the model was about that day's weigh-in.
    One far from what it expected is set aside, unless the next one is closer to it
    than to the trend, which means the weight really has moved: with a new scale, say.
    """
    day, last = min(weights), max(weights)
    guess_sd, first_water_sd = 500.0, settings.water_sd
    if guess is None:
        first_week = list(calories.values())[:7]
        guess = sum(first_week) / len(first_week) if first_week else 0.0
        guess_sd = 1000.0
        first_water_sd = max(first_water_sd, settings.unguessed_water_sd)

    # What they've eaten lately, as if everyone was at maintenance before. Food from
    # before the first weigh-in shows how much water has already gone.
    lately = guess
    for then in sorted(calories):
        if 0 < (day - then).days <= 28:
            lately += (calories[then] - lately) / FOOD_WATER_DAYS

    food_water = settings.food_water * (lately - guess) / 1000
    state = [weights[day] - food_water, 0.0, guess, 0.0, settings.food_water, 0.0]
    unsure = [
        100.0,
        first_water_sd,
        guess_sd,
        settings.first_climb_sd,
        settings.food_water_sd,
        settings.unlogged_sd,
    ]
    spread = [[sd**2 * (i == j) for j in range(6)] for i, sd in enumerate(unsure)]
    smooth_water, smooth_food_water = 0.0, food_water
    # The same as `lately`, but of `Eaten.unlogged`.
    lately_unlogged = 0.0
    # The last weigh-in, if it was set aside.
    held: float | None = None
    while True:
        miss, aside = None, False
        # What each part adds to the scale. Unlogged food brings water too.
        shows = [
            1.0,
            1.0,
            0.0,
            0.0,
            (lately - guess) / 1000,
            state[4] * lately_unlogged / 1000,
        ]
        if day in weights:
            kg = weights[day]
            miss = _miss(state, spread, shows, kg, settings)
            if held is not None and abs(kg - held) < abs(miss.kg):
                # The spread now covers the whole jump, so this one is never set aside.
                spread[0][0] += miss.kg**2
                miss = _miss(state, spread, shows, kg, settings)
            aside = miss.sds > SET_ASIDE_SD
            if not aside:
                state, spread = _weigh(state, spread, shows, miss)
            held = kg if aside else None
        weight, water, tdee, _, per_1000, unlogged = state
        food_water = per_1000 * shows[4] + unlogged * shows[5]
        smooth_water += WATER_SHARE * (water - smooth_water)
        smooth_food_water += WATER_SHARE * (food_water - smooth_food_water)
        sd = spread[2][2] ** 0.5
        trend = weight + smooth_water + smooth_food_water
        eaten = _eaten(calories, day)
        more = eaten.unlogged * unlogged if eaten else 0.0
        yield Estimate(day, trend, tdee, sd, aside, smooth_food_water, more), miss
        if day == last:
            return
        state, spread = _next_day(state, spread, eaten, settings)
        if eaten:
            lately += (eaten.kcal - lately) / FOOD_WATER_DAYS
            lately_unlogged += (eaten.unlogged - lately_unlogged) / FOOD_WATER_DAYS
        day += dt.timedelta(days=1)


def _eaten(calories: dict[dt.date, float], day: dt.date) -> Eaten | None:
    """What was logged, or a guess from recent days if there are any."""
    if day in calories:
        return Eaten(calories[day])
    lately = {
        ago: calories[then]
        for ago in range(1, 29)
        if (then := day - dt.timedelta(days=ago)) in calories
    }
    # After a week without food logged, they may well not be eating as they were.
    if not lately or min(lately) > 7:
        return None
    # Missed days in a row tend to be off in the same direction, as on a holiday.
    # With this, n of them are n times as uncertain as one.
    sd = MISSED_DAY_SD * (2 * min(lately) - 1) ** 0.5
    # The fewer days they log, the less there is to show what's usual for them. Without
    # this, TDEE was far out for made-up people who logged three days a week or fewer.
    # Squaring it helped them without losing as much for people who skip weekends.
    logged = len(lately) / 28
    return Eaten(sum(lately.values()) / len(lately), sd, logged**2)


def _dot(ones: list[float], others: list[float]) -> float:
    return sum(one * other for one, other in zip(ones, others, strict=True))


def _miss(
    state: list[float],
    spread: list[list[float]],
    shows: list[float],
    kg: float,
    settings: Settings,
) -> Miss:
    variance = _dot(shows, [_dot(shows, row) for row in spread])
    return Miss(kg - _dot(shows, state), variance + settings.noise_sd**2)


def _weigh(
    state: list[float], spread: list[list[float]], shows: list[float], miss: Miss
) -> tuple[list[float], list[list[float]]]:
    """Share out the surprise in a weigh-in by how unsure we are of each part."""
    seen = [_dot(shows, row) for row in spread]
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
    eaten: Eaten | None,
    settings: Settings,
) -> tuple[list[float], list[list[float]]]:
    def carry(values: Iterable[float]) -> list[float]:
        weight, water, tdee, climb, per_1000, unlogged = values
        water *= settings.water_fade
        # With no idea what they ate, a change in weight says nothing about TDEE.
        if eaten:
            weight += (eaten.unlogged * unlogged - tdee) / KCAL_PER_KG
            tdee += climb
            climb *= settings.climb_fade
        return [weight, water, tdee, climb, per_1000, unlogged]

    state = carry(state)
    spread = [carry(column) for column in zip(*map(carry, spread), strict=True)]
    kcal_sd = eaten.sd if eaten else UNKNOWN_DAY_SD
    spread[0][0] += 0.02**2 + (kcal_sd / KCAL_PER_KG) ** 2
    spread[1][1] += settings.water_sd**2 * (1 - settings.water_fade**2)
    spread[2][2] += settings.drift_sd**2
    if eaten:
        state[0] += eaten.kcal / KCAL_PER_KG
        spread[3][3] += settings.climb_sd**2
    return state, spread
