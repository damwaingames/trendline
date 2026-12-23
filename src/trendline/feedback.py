"""How well the model predicts someone's weight, for them to share if they choose to.

Nobody knows their true TDEE, so these are scores for what can be checked: the next
weigh-in, and the change in weight over 4 weeks. Both are in kg. If either was a share
of their weight, comparing the two would give a rough idea of what they weigh.
"""

import datetime as dt
import math
from collections.abc import Collection, Iterable
from itertools import pairwise
from statistics import fmean, median
from typing import NamedTuple

from trendline.estimate import Estimate, set_aside
from trendline.model import KCAL_PER_KG, Miss, estimates, follow
from trendline.records import Records

AHEAD = dt.timedelta(days=28)
NEAR = dt.timedelta(days=3)
# Someone's first weeks say more about their first guess than about the settings.
WARM_UP = dt.timedelta(days=28)
# Water that comes or goes with a bigger change than this would hide a miss in TDEE.
STEADY_KCAL = 200
FEWEST_FORECASTS = 8

# The model's usual settings.
NOW = {
    "water_fade": 0.93,
    "water_sd": 1.0,
    "unguessed_water_sd": 1.5,
    "noise_sd": 0.5,
    "drift_sd": 10,
    "first_climb_sd": 1.5,
    "climb_fade": 0.995,
    "climb_sd": 0.35,
    "food_water": 1.5,
    "food_water_sd": 1.5,
    "unlogged_sd": 800,
}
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

# The fewest weeks for each. Someone who has logged for years would stand out otherwise.
WEEKS = {104: "104 or more", 52: "52 to 103", 26: "26 to 51", 0: "25 or fewer"}

INTRO = """\
# How well trendline predicted your weight, for improving how it works out TDEE.
# trendline doesn't send this anywhere. It has none of your weights, calories, TDEE,
# dates, body fat or measurements. From the scores, someone who knows how trendline
# works could make a rough guess at whether you eat more on days you don't log, and
# maybe at your weight, if it varies more from day to day than most people's.
"""
ABOUT_SCORES = """\
# With the settings above, then with one of them changed:
#   how well it predicted your next weigh-in (higher is better)
#   how far out its 4-week predictions were, in kg (lower is better)
#   which way they were out on average: + if you weighed less than it predicted
"""

Days = dict[dt.date, float]


class Scores(NamedTuple):
    next_weigh_in: float
    four_weeks_kg: float
    # Above zero if they weighed less than it predicted.
    direction_kg: float


def between(days: Days, start: dt.date, end: dt.date) -> list[float]:
    dates = (start + dt.timedelta(days=n) for n in range((end - start).days))
    return [days[on] for on in dates if on in days]


def near(weights: Days, day: dt.date) -> list[float]:
    """The weigh-ins within three days of a date, to average out daily noise."""
    return between(weights, day - NEAR, day + NEAR + dt.timedelta(days=1))


def likelihood(
    found: Iterable[tuple[Estimate, Miss | None]],
    ready: dt.date,
    skip: Collection[dt.date] = (),
) -> float:
    """Average log likelihood of each weigh-in, given everything before it."""
    misses = [
        miss
        for day, miss in found
        if miss and day.date >= ready and day.date not in skip
    ]
    return fmean(-(math.log(m.variance) + m.kg**2 / m.variance) / 2 for m in misses)


def forecast_miss(weights: Days, day: dt.date, kcal: float, tdee: float) -> float:
    """How many kg out it is to predict 4 weeks from what they ate and their TDEE."""
    expected = (kcal - tdee) * AHEAD.days / KCAL_PER_KG
    return expected - (fmean(near(weights, day + AHEAD)) - fmean(near(weights, day)))


def forecast_starts(
    weights: Days, calories: Days, odd: Collection[dt.date]
) -> list[dt.date]:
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
            and not any(day - NEAR <= on <= day + AHEAD + NEAR for on in odd)
        )

    return [day for day in days if usable(day)]


def eaten_after(
    history: dict[dt.date, Estimate], calories: Days, day: dt.date
) -> float:
    """What they ate a day over the next 4 weeks.

    Days they don't log count as the model would have counted them by then.
    """
    logged = between(calories, day, day + AHEAD)
    before = [
        history[on] for n in range(28) if (on := day - dt.timedelta(n)) in history
    ]
    more = [then.unlogged_kcal for then in before if then.date not in calories]
    missed = 1 - len(logged) / AHEAD.days
    return fmean(logged) + (fmean(more) * missed if more else 0)


def measure(weights: Days, calories: Days) -> dict[str, Scores]:
    """Scores for the settings now, and for each one that's tried."""
    if not weights or not calories:
        raise ValueError("Log your weight and food first.")

    # Without the formula's first guess, as that depends on their height and age.
    odd = set_aside(estimates(weights, calories, **NOW))
    starts = forecast_starts(weights, calories, odd)
    if len(starts) < FEWEST_FORECASTS:
        raise ValueError(
            "There isn't enough to go on yet. It takes about 4 months of weighing in at "
            "least twice a week and logging food on at least half of days."
        )
    # A typo, or a change of scale, would count for more than everything else together.
    # The weigh-in after one is a surprise too.
    days = sorted(weights)
    skip = odd | {later for day, later in pairwise(days) if day in odd}

    def scores(settings: dict[str, float]) -> Scores:
        found = follow(weights, calories, **settings)
        history = {day.date: day for day, _ in found}
        misses = [
            forecast_miss(
                weights, day, eaten_after(history, calories, day), history[day].tdee
            )
            for day in starts
        ]
        return Scores(
            likelihood(found, min(starts), skip),
            fmean(map(abs, misses)),
            fmean(misses),
        )

    return {"now": scores(NOW)} | {
        f"{name} {value}": scores(NOW | {name: value})
        for name, values in TRIED.items()
        for value in values
    }


def logged_days(days: Days, first: dt.date, last: dt.date) -> list[int]:
    """How many days they logged it in each week, without the weeks when they didn't."""
    starts = [
        first + dt.timedelta(weeks=n) for n in range(((last - first).days + 1) // 7)
    ]
    counts = [len(between(days, on, on + dt.timedelta(days=7))) for on in starts]
    return [count for count in counts if count]


def feedback(records: Records, version: str) -> str:
    """The file's text. It's TOML, so that it's easy to read and to add up."""
    weights, calories = records.weights, records.calories
    scores = measure(weights, calories)
    first = max(min(weights), min(calories))
    last = min(max(weights), max(calories))
    weighed, ate = (logged_days(days, first, last) for days in (weights, calories))
    weeks = next(
        name for fewest, name in WEEKS.items() if min(len(weighed), len(ate)) >= fewest
    )
    return "\n".join(
        [
            INTRO,
            f'version = "{version}"',
            f'weeks = "{weeks}"',
            "# In a usual week.",
            f"weigh_ins = {round(median(weighed))}",
            f"days_of_food = {round(median(ate))}",
            "",
            "# How trendline's model is set up. These aren't about you.",
            "[settings]",
            *(f"{name} = {value}" for name, value in NOW.items()),
            "",
            f"{ABOUT_SCORES}[scores]",
            *(
                f'"{name}" = [{row.next_weigh_in:.3f}, {row.four_weeks_kg:.2f}, '
                f"{row.direction_kg:.2f}]"
                for name, row in scores.items()
            ),
            "",
        ]
    )
