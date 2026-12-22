"""Everything saved, read at one time."""

import datetime as dt
from dataclasses import dataclass
from functools import cached_property

from trendline.entries import BodyFat, Food, Measurements, WeighIn
from trendline.profile import Profile
from trendline.targets import Break, Week


@dataclass(frozen=True)
class Records:
    """This doesn't change when something is saved, so read it again after that."""

    # With the phase from settings, even during a break.
    profile: Profile
    # Every list here is oldest first.
    weigh_ins: list[WeighIn]
    body_fat: list[BodyFat]
    food: list[Food]
    measurements: list[Measurements]
    # What was given for each week, by the week's first day.
    given: dict[dt.date, Week]
    # Dates whose type isn't the usual one for that weekday.
    changed: dict[dt.date, str]
    breaks: list[Break]

    @cached_property
    def weights(self) -> dict[dt.date, float]:
        """Every weigh-in in kg, by date."""
        return {
            day.date: day.weight_kg
            for day in self.weigh_ins
            if day.weight_kg is not None
        }

    @cached_property
    def calories(self) -> dict[dt.date, float]:
        return {day.date: day.kcal for day in self.food if day.kcal is not None}

    @property
    def logged(
        self,
    ) -> tuple[list[WeighIn], list[BodyFat], list[Food], list[Measurements]]:
        return self.weigh_ins, self.body_fat, self.food, self.measurements

    @property
    def first_day(self) -> dt.date | None:
        """The first date with anything logged, if there is one."""
        return min(
            (entries[0].date for entries in self.logged if entries), default=None
        )
