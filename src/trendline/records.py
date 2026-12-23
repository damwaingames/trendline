"""Everything saved, read at one time."""

import datetime as dt
from dataclasses import dataclass
from functools import cached_property

from trendline.entries import MAX_KCAL, BodyFat, Food, Measurements, WeighIn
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
        """Each day's kcal, without any over the most that can be used."""
        return {
            day.date: day.kcal
            for day in self.food
            if day.kcal is not None and day.kcal <= MAX_KCAL
        }

    @cached_property
    def not_counted(self) -> list[dt.date]:
        """Days with more calories saved than can be used."""
        return [day.date for day in self.food if day.kcal and day.kcal > MAX_KCAL]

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


def phase_on(records: Records, day: dt.date) -> tuple[Profile, Break | None]:
    """The profile with that day's phase, and the break that's on then or next."""
    profile = records.profile
    rest = next((rest for rest in records.breaks if rest.last >= day), None)
    if rest and rest.first <= day:
        profile = profile.model_copy(update={"phase": "maintenance"})
    return profile, rest
