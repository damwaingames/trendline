"""Apart from the model, so that simple commands can load it quickly."""

import datetime as dt
from typing import NamedTuple


class Estimate(NamedTuple):
    date: dt.date
    # The trend: the model's weight and its water, with the water smoothed.
    weight_kg: float
    tdee: float
    tdee_sd: float
    # That day's weigh-in wasn't used, as it was too far from the trend.
    set_aside: bool = False
    # How much of the trend is water that comes and goes with how much they eat, counted
    # from what they'd hold if they ate as much as their first guess at TDEE.
    food_water_kg: float = 0.0
    # How much more than usual they're assumed to have eaten that day, if it isn't logged.
    unlogged_kcal: float = 0.0

    @property
    def tdee_range(self) -> tuple[float, float]:
        return max(0, self.tdee - 2 * self.tdee_sd), self.tdee + 2 * self.tdee_sd

    @property
    def mostly_guess(self) -> bool:
        return self.tdee_sd > 250


def set_aside(history: list[Estimate]) -> set[dt.date]:
    """The dates of weigh-ins that the trend set aside."""
    return {day.date for day in history if day.set_aside}
