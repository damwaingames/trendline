"""Compare the TDEE model with an 84-day regression on someone's own history.

The settings in GRID are tuned on the first half, by how well they predict each next
weigh-in. The rest keep their defaults.
Everything is judged on the second half, by forecasting weight 28 days ahead.

    uv run python scripts/backtest.py FOLDER_WITH_TRENDLINE_DB
"""

import datetime as dt
from collections.abc import Callable
from itertools import product
from pathlib import Path
from statistics import fmean, linear_regression

import typer

from trendline.feedback import AHEAD, NEAR, Days, between, likelihood, near
from trendline.model import KCAL_PER_KG, Settings, estimates, follow
from trendline.store import Store

WARM_UP = dt.timedelta(days=14)
GRID = [
    Settings(water_fade=fade, water_sd=water, noise_sd=noise, drift_sd=drift)
    for fade, water, noise, drift in product(
        (0.8, 0.85, 0.9, 0.93, 0.96),
        (0.5, 0.7, 1.0, 1.4, 2.0),
        (0.2, 0.35, 0.5, 0.7),
        (5, 10, 15, 25, 40),
    )
]


def regression(weights: Days, calories: Days, day: dt.date) -> float:
    start = max(day - dt.timedelta(days=84), min(calories))
    used = {on: kg for on, kg in weights.items() if start <= on <= day}
    slope = linear_regression([on.toordinal() for on in used], list(used.values()))[0]
    return fmean(between(calories, start, day)) - slope * KCAL_PER_KG


def judge(
    name: str,
    tdee_on: Callable[[dt.date], float],
    starts: list[dt.date],
    weights: Days,
    calories: Days,
) -> None:
    misses = []
    for day in starts:
        end = day + AHEAD
        balance = fmean(between(calories, day, end)) - tdee_on(day)
        forecast = balance * AHEAD.days / KCAL_PER_KG
        misses.append(
            forecast - (fmean(near(weights, end)) - fmean(near(weights, day)))
        )
    week = dt.timedelta(days=7)
    moves = [abs(tdee_on(day + week) - tdee_on(day)) for day in starts]
    typer.echo(
        f"{name:18} average miss {fmean(map(abs, misses)):.2f} kg, "
        f"worst {max(map(abs, misses)):.2f}, bias {fmean(misses):+.2f}, "
        f"weekly change {fmean(moves):.0f} kcal"
    )


def main(folder: Path) -> None:
    with Store(folder) as store:
        records = store.read()
    weights, calories = records.weights, records.calories
    split = min(calories) + (max(calories) - min(calories)) / 2
    tuning = (
        {day: kg for day, kg in weights.items() if day < split},
        {day: kcal for day, kcal in calories.items() if day < split},
    )
    ready = min(calories) + WARM_UP

    def score(settings: Settings) -> float:
        return likelihood(follow(*tuning, None, settings), ready)

    tuned = max(GRID, key=score)
    typer.echo(f"Tuned on {min(calories)} to {split}: {tuned}")
    for name, settings in (("current", Settings()), ("tuned", tuned)):
        typer.echo(f"  {name} likelihood {score(settings):.3f}")

    # Scoring a date uses weigh-ins around it, so stay clear of the tuning half.
    first, last = split + NEAR, min(max(calories), max(weights)) - AHEAD - NEAR
    days = [first + dt.timedelta(days=n) for n in range((last - first).days + 1)]
    starts = [
        day
        for day in days
        if near(weights, day)
        and near(weights, day + AHEAD)
        and between(calories, day, day + AHEAD)
    ]
    typer.echo(f"Judged on {len(starts)} overlapping forecasts from {first} on")
    for name, settings in (("current settings", Settings()), ("tuned settings", tuned)):
        found = {
            day.date: day.tdee
            for day in estimates(weights, calories, settings=settings)
        }
        judge(name, found.__getitem__, starts, weights, calories)
    judge(
        "84-day regression",
        lambda day: regression(weights, calories, day),
        starts,
        weights,
        calories,
    )


if __name__ == "__main__":
    typer.run(main)
