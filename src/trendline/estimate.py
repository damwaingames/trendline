"""Apart from the model, so that simple commands can load it quickly."""

import datetime as dt
from typing import NamedTuple


class Estimate(NamedTuple):
    date: dt.date
    # The trend: the model's weight and its water, with the water smoothed.
    weight_kg: float
    tdee: float
    tdee_sd: float

    @property
    def tdee_range(self) -> tuple[float, float]:
        return max(0, self.tdee - 2 * self.tdee_sd), self.tdee + 2 * self.tdee_sd

    @property
    def mostly_guess(self) -> bool:
        return self.tdee_sd > 250
