"""How well the model predicts someone's weight, in numbers that are safe to share.

Nobody knows their true TDEE, so these are scores for what can be checked: the next
weigh-in, and the change in weight over 4 weeks. Scores from different people can be
added up to find the settings that suit everyone best.
"""

import datetime as dt
import math
from collections.abc import Iterable
from dataclasses import replace
from statistics import fmean

from trendline.estimate import Estimate, set_aside
from trendline.model import KCAL_PER_KG, Miss, Settings, follow, formula_tdee
from trendline.records import Records

AHEAD = dt.timedelta(days=28)
NEAR = dt.timedelta(days=3)
# Someone's first weeks say more about their first guess than about the settings.
WARM_UP = dt.timedelta(days=28)
# Water that comes or goes with a bigger change than this would hide a miss in TDEE.
STEADY_KCAL = 200
FEWEST_FORECASTS = 8

NOW = Settings()
# Each setting is tried a bit lower and higher than now, with the others left alone.
TRIED = {
    "water_fade": (0.9, 0.955),
    "water_sd": (0.7, 1.4),
    "noise_sd": (0.35, 0.7),
    "drift_sd": (4, 25),
    "climb_sd": (0.1, 0.9),
    "food_water": (0.75, 2.25),
    "food_water_sd": (0.75, 3),
    "unlogged_sd": (400, 1600),
}

INTRO = """\
# How well trendline predicted your weight, for improving how it works out TDEE.
# trendline doesn't send this anywhere. It has none of your weights, calories, TDEE,
# dates, body fat or measurements.
"""
ABOUT_SCORES = """\
# For the settings now, then with one of them lower or higher:
#   how well it predicted your next weigh-in (higher is better)
#   how far out its 4-week predictions were, as a % of your weight (lower is better)
#   which way it was out on average: + if you weighed less than it predicted
"""

Days = dict[dt.date, float]
Found = list[tuple[Estimate, Miss | None]]


def between(days: Days, start: dt.date, end: dt.date) -> list[float]:
    return [value for day, value in days.items() if start <= day < end]


def near(weights: Days, day: dt.date) -> list[float]:
    """The weigh-ins within three days of a date, to average out daily noise."""
    return between(weights, day - NEAR, day + NEAR + dt.timedelta(days=1))


def likelihood(found: Iterable[tuple[Estimate, Miss | None]], ready: dt.date) -> float:
    """Average log likelihood of each weigh-in, given everything before it."""
    misses = [miss for day, miss in found if miss and day.date >= ready]
    return fmean(-(math.log(m.variance) + m.kg**2 / m.variance) / 2 for m in misses)


def forecast_starts(weights: Days, calories: Days) -> list[dt.date]:
    """A day a week from which 4 weeks can be predicted and then checked."""
    first = max(min(weights), min(calories)) + WARM_UP
    last = max(weights) - AHEAD
    days = [first + dt.timedelta(days=n) for n in range(0, (last - first).days + 1, 7)]

    def usable(day: dt.date) -> bool:
        before = between(calories, day - AHEAD, day)
        after = between(calories, day, day + AHEAD)
        return (
            min(len(before), len(after)) >= 14
            and abs(fmean(after) - fmean(before)) <= STEADY_KCAL
            and min(len(near(weights, on)) for on in (day, day + AHEAD)) >= 2
        )

    return [day for day in days if usable(day)]


def forecast_miss(
    history: dict[dt.date, Estimate], weights: Days, calories: Days, day: dt.date
) -> float:
    """How far out the change over 4 weeks was, as a % of their weight."""
    eaten = between(calories, day, day + AHEAD)
    before = [
        history[on] for n in range(28) if (on := day - dt.timedelta(n)) in history
    ]
    more = [then.unlogged_kcal for then in before if then.date not in calories]
    # Days they don't log count as the model would count them.
    kcal = fmean(eaten)
    if more:
        kcal += fmean(more) * (AHEAD.days - len(eaten)) / AHEAD.days
    expected = (kcal - history[day].tdee) * AHEAD.days / KCAL_PER_KG
    weighed = fmean(near(weights, day))
    return 100 * (expected - fmean(near(weights, day + AHEAD)) + weighed) / weighed


def feedback(records: Records, version: str) -> str:
    """The file's text. It's TOML, so that it's easy to read and to add up."""
    weights, calories = dict(records.weights), records.calories
    if not weights or not calories:
        raise ValueError("Log your weight and food first.")
    guess = formula_tdee(records.profile, weights[min(weights)])

    def run(settings: Settings) -> Found:
        return list(follow(weights, calories, guess, settings))

    # A typo would count for more than everything else together.
    for day in set_aside([day for day, _ in run(NOW)]):
        del weights[day]
    starts = forecast_starts(weights, calories)
    if len(starts) < FEWEST_FORECASTS:
        raise ValueError(
            "There isn't enough to go on yet. It takes about 4 months of logging your "
            "weight and food on most days."
        )

    def scores(settings: Settings) -> str:
        found = run(settings)
        history = {day.date: day for day, _ in found}
        misses = [forecast_miss(history, weights, calories, day) for day in starts]
        return (
            f"[{likelihood(found, min(starts)):.4f}, "
            f"{fmean(map(abs, misses)):.2f}, {fmean(misses):.2f}]"
        )

    rows = {"now": scores(NOW)}
    for name, values in TRIED.items():
        for way, value in zip(("lower", "higher"), values, strict=True):
            rows[f"{name}_{way}"] = scores(replace(NOW, **{name: value}))

    first = max(min(weights), min(calories))
    last = min(max(weights), max(calories))
    weeks = ((last - first).days + 1) / 7
    end = last + dt.timedelta(days=1)
    lines = [
        f'version = "{version}"',
        "# To the nearest 4.",
        f"weeks = {4 * round(weeks / 4)}",
        "# In a usual week.",
        f"weigh_ins = {round(len(between(weights, first, end)) / weeks)}",
        f"days_of_food = {round(len(between(calories, first, end)) / weeks)}",
    ]
    table = [f"{name} = {row}" for name, row in rows.items()]
    return "\n".join([INTRO, *lines, "", f"{ABOUT_SCORES}[scores]", *table, ""])
