"""Trend weight and TDEE, worked out from weigh-ins and calories alone."""

import datetime as dt
from collections.abc import Iterator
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

# A weigh-in this many standard deviations from what the model expected is set aside,
# as a typo would be. Made-up people with no typos come no further out than 6.
SET_ASIDE_SD = 7
# Saving one this far out asks first. Made-up people with no typos get asked about
# once in 1,700 weigh-ins.
ASK_SD = 4


@dataclass(frozen=True)
class Settings:
    # With a lower drift_sd, the range misses the truth for made-up people whose
    # TDEE changes, as it does during a long cut.
    water_fade: float = 0.93
    water_sd: float = 1.0
    noise_sd: float = 0.5
    drift_sd: float = 15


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
    """A Kalman filter over three things: true weight, temporary water and TDEE.

    With each estimate comes how far out the model was about that day's weigh-in.
    One far from what it expected is set aside, unless the next one is closer to it
    than to the trend, which means the weight really has moved: with a new scale, say.
    """
    day, last = min(weights), max(weights)
    guess_sd = 500.0
    if guess is None:
        first_week = list(calories.values())[:7]
        guess = sum(first_week) / len(first_week) if first_week else 0.0
        guess_sd = 1000.0

    state = [weights[day], 0.0, guess]
    spread = [[100.0**2, 0, 0], [0, settings.water_sd**2, 0], [0, 0, guess_sd**2]]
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
        weight, water, tdee = state
        smooth_water += WATER_SHARE * (water - smooth_water)
        sd = spread[2][2] ** 0.5
        yield Estimate(day, weight + smooth_water, tdee, sd, aside), miss
        if day == last:
            return
        kcal, kcal_sd = _eaten(calories, day)
        state, spread = _next_day(state, spread, kcal, kcal_sd, settings)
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
    if not lately:
        return None, UNKNOWN_DAY_SD
    # Missed days in a row tend to be off in the same direction, as on a holiday.
    # With this, n of them are n times as uncertain as one, up to a limit.
    sd = MISSED_DAY_SD * (2 * min(lately) - 1) ** 0.5
    return sum(lately.values()) / len(lately), min(sd, UNKNOWN_DAY_SD)


def _miss(
    state: list[float], spread: list[list[float]], kg: float, settings: Settings
) -> Miss:
    seen = [row[0] + row[1] for row in spread]
    return Miss(kg - state[0] - state[1], seen[0] + seen[1] + settings.noise_sd**2)


def _weigh(
    state: list[float], spread: list[list[float]], miss: Miss
) -> tuple[list[float], list[list[float]]]:
    """Share out the surprise in a weigh-in by how unsure we are of each part."""
    seen = [row[0] + row[1] for row in spread]
    surprise, total = miss
    gain = [part / total for part in seen]
    state = [value + share * surprise for value, share in zip(state, gain, strict=True)]
    spread = [[spread[i][j] - gain[i] * seen[j] for j in range(3)] for i in range(3)]
    return state, spread


def _next_day(
    state: list[float],
    spread: list[list[float]],
    kcal: float | None,
    kcal_sd: float,
    settings: Settings,
) -> tuple[list[float], list[list[float]]]:
    """With no idea what was eaten, a change in weight says nothing about TDEE."""
    weight, water, tdee = state
    fade = settings.water_fade
    per_kcal = 0 if kcal is None else 1 / KCAL_PER_KG
    state = [weight + ((kcal or 0) - tdee) * per_kcal, water * fade, tdee]
    move = [[1, 0, -per_kcal], [0, fade, 0], [0, 0, 1]]
    half = [
        [sum(move[i][k] * spread[k][j] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]
    spread = [
        [sum(half[i][k] * move[j][k] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]
    spread[0][0] += 0.02**2 + (kcal_sd / KCAL_PER_KG) ** 2
    spread[1][1] += settings.water_sd**2 * (1 - fade**2)
    spread[2][2] += settings.drift_sd**2
    return state, spread
