"""What trendline asks trendline-core, which does the calculations.

This is the only module with its day numbers, its codes and NaN. Everything else has
dates, names and None.
"""

import datetime as dt
from bisect import bisect_right
from collections.abc import Iterable
from math import isfinite, nan
from typing import Any, NamedTuple

from trendline_core import (
    TL_FORMULA_HIGHER,
    TL_FORMULA_LOWER,
    TL_FORMULA_MIDWAY,
    TL_FORMULA_NOT_CHOSEN,
    TL_LIMIT_CAP,
    TL_LIMIT_FLOOR,
    TL_LIMIT_NONE,
    TL_LIMIT_RESULTS,
    TL_LIMIT_TOO_FAST,
    TL_METHOD_DEXA,
    TL_METHOD_EYE,
    TL_METHOD_SCALE,
    TL_PHASE_BULKING,
    TL_PHASE_CUTTING,
    TL_PHASE_MAINTENANCE,
    TL_PHASE_NOT_CHOSEN,
    tl_eats_more_unlogged,
    tl_follow,
    tl_formula_tdee,
    tl_goals,
    tl_lean_mass,
    tl_macros,
    tl_plan_week,
    tl_split,
    tl_week_due,
    tl_weeks_cutting,
)

from trendline.entries import MAX_KCAL, BodyFat
from trendline.estimate import Estimate
from trendline.profile import Formula, Phase, Profile
from trendline.records import Records, phase_on
from trendline.targets import (
    Day,
    Goal,
    GoalKind,
    LeanMass,
    Limit,
    Macros,
    Week,
    rate_used,
    week_extras,
)

KCAL_PER_KG = 7700
# Kcal either way. Only targets saved for settings with no upper limit are past this.
MAX_TARGET = 1_000_000_000

EPOCH = dt.date(1970, 1, 1)
FORMULAS: dict[Formula | None, int] = {
    None: TL_FORMULA_NOT_CHOSEN,
    "higher": TL_FORMULA_HIGHER,
    "midway": TL_FORMULA_MIDWAY,
    "lower": TL_FORMULA_LOWER,
}
PHASES: dict[Phase | None, int] = {
    None: TL_PHASE_NOT_CHOSEN,
    "cutting": TL_PHASE_CUTTING,
    "maintenance": TL_PHASE_MAINTENANCE,
    "bulking": TL_PHASE_BULKING,
}
LIMITS: dict[int, Limit] = {
    TL_LIMIT_NONE: None,
    TL_LIMIT_CAP: "cap",
    TL_LIMIT_RESULTS: "results",
    TL_LIMIT_TOO_FAST: "too fast",
    TL_LIMIT_FLOOR: "floor",
}
METHODS = {"dexa": TL_METHOD_DEXA, "eye": TL_METHOD_EYE, "scale": TL_METHOD_SCALE}


class Miss(NamedTuple):
    """How far a weigh-in was above what the model expected."""

    kg: float
    variance: float

    @property
    def sds(self) -> float:
        """How many standard deviations out it was."""
        return abs(self.kg) / self.variance**0.5


def _number(day: dt.date) -> int:
    return (day - EPOCH).days


def _date(number: int) -> dt.date:
    return EPOCH + dt.timedelta(days=number)


def _or_nan(value: float | None) -> float:
    return nan if value is None else value


def _days(first: dt.date, last: dt.date) -> list[dt.date]:
    return [first + dt.timedelta(days=n) for n in range((last - first).days + 1)]


def _each(values: dict[dt.date, float], days: Iterable[dt.date]) -> list[float]:
    return [values.get(day, nan) for day in days]


def formula_tdee(profile: Profile, weight_kg: float) -> float | None:
    """A first guess for someone with no history, if their profile is filled in.

    There's none if it's too far out for `follow`, as activity has no upper limit.
    """
    guess = tl_formula_tdee(
        weight_kg=weight_kg,
        height_cm=_or_nan(profile.height_cm),
        age=_or_nan(profile.age),
        activity=_or_nan(profile.activity),
        formula=FORMULAS[profile.formula],
    )
    return None if guess is None or abs(guess) > MAX_KCAL else guess


def follow(
    weights: dict[dt.date, float],
    calories: dict[dt.date, float],
    guess: float | None = None,
    **settings: float,
) -> list[tuple[Estimate, Miss | None]]:
    """Each day's estimate, and how far out the model was about its weigh-in."""
    logged = weights.keys() | calories.keys()
    days = _days(min(logged), max(logged))
    found = tl_follow(
        _each(weights, days), _each(calories, days), _or_nan(guess), **settings
    )
    history = map(
        Estimate,
        _days(min(weights), max(weights)),
        found["trend_kg"],
        found["tdee"],
        found["tdee_sd"],
        found["set_aside"],
        found["food_water_kg"],
        found["unlogged_kcal"],
        strict=True,
    )
    misses = map(Miss, found["miss_kg"], found["miss_variance"], strict=True)
    return [
        (day, miss if day.date in weights else None)
        for day, miss in zip(history, misses, strict=True)
    ]


def estimates(
    weights: dict[dt.date, float],
    calories: dict[dt.date, float],
    guess: float | None = None,
    **settings: float,
) -> list[Estimate]:
    """An estimate for each day, using only what was logged by then."""
    return [day for day, _ in follow(weights, calories, guess, **settings)]


def split(
    profile: Profile, start: dt.date, kcal: int, changed: dict[dt.date, str]
) -> list[Day]:
    """A week's calories shared out so that they still average `kcal` a day.

    There are no days if that or their extras are too far out to use.
    """
    extras = week_extras(profile, start, changed)
    extra = [extra for _, _, extra in extras]
    if abs(kcal) > MAX_TARGET or max(extra) > MAX_KCAL:
        return []
    days = tl_split(kcal=kcal, extra=extra)
    return [Day(*extra, kcal) for extra, kcal in zip(extras, days, strict=True)]


def _settings(profile: Profile) -> dict[str, Any]:
    return {
        "phase": PHASES[profile.phase],
        "rate": _or_nan(rate_used(profile)),
        "calorie_floor": _or_nan(profile.calorie_floor),
    }


def _usable(given: dict[dt.date, Week]) -> dict[dt.date, Week]:
    """The saved weeks in date order, without any that are too far out to use."""
    return {
        start: week
        for start, week in sorted(given.items())
        if max(abs(kcal) for kcal in (week.kcal, *(day.kcal for day in week.days)))
        <= MAX_TARGET
    }


def week_due(records: Records, today: dt.date, has_tdee: bool) -> dt.date | None:
    """The day that new targets' week starts, if it's time for any."""
    profile, _ = phase_on(records, today)
    given = _usable(records.given)
    now = [start for start in given if 0 <= (today - start).days < 7]
    saved = given[max(now or given)] if given else None
    # A week that's over is due whatever its days were.
    start = saved.start if saved and (today - saved.start).days < 7 else today
    extras = week_extras(profile, start, records.changed)
    due = tl_week_due(
        today=_number(today),
        has_tdee=has_tdee,
        **_settings(profile),
        extra=[extra for _, _, extra in extras],
        saved=None
        if saved is None
        else {
            "start": _number(saved.start),
            "since": _number(saved.since),
            "kcal": saved.kcal,
            "days": [day.kcal for day in saved.days],
            "phase": PHASES[saved.phase],
            "rate": _or_nan(saved.rate),
            "floor": _or_nan(saved.floor),
        },
    )
    return None if due is None else _date(due)


def plan_week(
    records: Records,
    history: list[Estimate],
    today: dt.date,
    start: dt.date,
) -> Week:
    """The targets for the week from `start`."""
    profile, _ = phase_on(records, today)
    given = _usable(records.given)
    old = given[start].days if start in given else []
    extras = week_extras(profile, start, records.changed)
    plan = tl_plan_week(
        first_day=_number(history[0].date),
        trend_kg=[day.weight_kg for day in history],
        food_water_kg=[day.food_water_kg for day in history],
        kcal=_each(records.calories, (day.date for day in history)),
        tdee=history[-1].tdee,
        today=_number(today),
        start=_number(start),
        **_settings(profile),
        extra=[extra for _, _, extra in extras],
        given_start=[_number(day) for day in given],
        given_kcal=[week.kcal for week in given.values()],
        given_phase=[PHASES[week.phase] for week in given.values()],
        replaces=[day.kcal for day in old],
    )
    days = [Day(*extra, kcal) for extra, kcal in zip(extras, plan["days"], strict=True)]
    gone = max(0, (today - start).days)
    return Week(
        start,
        today,
        plan["target"],
        LIMITS[plan["limit"]],
        plan["without"],
        # The days that have gone keep their old types too.
        [*old[:gone], *days[gone:]],
        profile.phase,
        rate_used(profile),
        profile.calorie_floor,
        history[-1],
    )


def weeks_cutting(records: Records, history: list[Estimate], today: dt.date) -> int:
    """Full weeks since the last break or other phase, or since the first weigh-in."""
    given = sorted(records.given.items())
    return tl_weeks_cutting(
        first_weigh_in=_number(history[0].date),
        break_first=[_number(rest.first) for rest in records.breaks],
        break_last=[_number(rest.last) for rest in records.breaks],
        given_start=[_number(start) for start, _ in given],
        given_phase=[PHASES[week.phase] for _, week in given],
        today=_number(today),
    )


def mentions_unlogged(records: Records, history: list[Estimate], week: Week) -> bool:
    """Whether to mention, with a week's targets, that they seem to eat much more on
    days they don't log.
    """
    given = sorted(records.given.items())
    first = history[0].date
    days = _days(first, max(history[-1].date, week.since))
    unlogged = {day.date: day.unlogged_kcal for day in history}
    return tl_eats_more_unlogged(
        first_day=_number(first),
        unlogged_kcal=_each(unlogged, days),
        kcal=_each(records.calories, days),
        given_start=[_number(start) for start, _ in given],
        given_since=[_number(each.since) for _, each in given],
        start=_number(week.start),
        since=_number(week.since),
    )


class LeanMasses:
    """Lean mass on any day of a history.

    The lists for trendline-core are only made once, as years of data need it for
    hundreds of days.
    """

    def __init__(
        self, profile: Profile, history: list[Estimate], readings: list[BodyFat]
    ) -> None:
        self._profile, self._first = profile, history[0].date
        self._trend = [day.weight_kg for day in history]
        readings = sorted(readings, key=lambda fat: fat.date)
        self._dates = [fat.date for fat in readings]
        self._days = [_number(fat.date) for fat in readings]
        self._methods = [METHODS[fat.method] for fat in readings]
        # 0 is the scale in settings, even if it has no name. The others are all 1.
        self._scales = [fat.device != profile.scale for fat in readings]
        self._lows = [_or_nan(fat.low) for fat in readings]
        self._highs = [_or_nan(fat.high) for fat in readings]
        self._readings: dict[tuple, BodyFat] = {}
        for fat in readings:
            self._readings.setdefault((fat.date, METHODS[fat.method], fat.span), fat)

    def on(
        self, now: Estimate, today: dt.date, until: dt.date = dt.date.max
    ) -> LeanMass | None:
        """From the newest DEXA or estimate, and the weight lost or gained by `now`.

        Without one, it's from the average of their scale's readings over the 7 days up
        to `today`. Readings after `until` aren't used.
        """
        before = self._trend[: max(0, (now.date - self._first).days)]
        count = bisect_right(self._dates, until)
        found = tl_lean_mass(
            first_day=_number(self._first),
            trend_kg=[*before, now.weight_kg],
            today=_number(today),
            lean_loss=self._profile.lean_loss,
            use_scale=self._profile.scale_body_fat,
            scale=0,
            reading_day=self._days[:count],
            reading_method=self._methods[:count],
            reading_scale=self._scales[:count],
            reading_low=self._lows[:count],
            reading_high=self._highs[:count],
        )
        if found is None:
            return None
        day, (low, high) = _date(found["used_day"]), found["used_range"]
        if found["used_method"] == TL_METHOD_SCALE:
            scale = self._profile.scale
            reading = BodyFat(
                date=day, method="scale", device=scale, low=low, high=high
            )
        else:
            reading = self._readings[day, found["used_method"], (low, high)]
        least, most = found["range_kg"]
        each = found["lean_kg"], found["lean_share"]
        return LeanMass(least, found["middle_kg"], most, reading, *each)


def lean_mass(
    profile: Profile, history: list[Estimate], readings: list[BodyFat], today: dt.date
) -> LeanMass | None:
    """What it is at the end of a history, or nothing if there are no weigh-ins."""
    if not history:
        return None
    return LeanMasses(profile, history, readings).on(history[-1], today)


def lean_between(
    profile: Profile, reading: BodyFat, then_kg: float, now_kg: float
) -> float:
    """Lean mass at one weight, from a DEXA or estimate taken at another."""
    day = _number(reading.date)
    found = tl_lean_mass(
        first_day=day,
        trend_kg=[then_kg, now_kg],
        today=day,
        lean_loss=profile.lean_loss,
        use_scale=False,
        scale=0,
        reading_day=[day],
        reading_method=[METHODS[reading.method]],
        reading_scale=[0],
        reading_low=[_or_nan(reading.low)],
        reading_high=[_or_nan(reading.high)],
    )
    if found is None:
        raise ValueError("this needs a DEXA or an estimate with a body fat %")
    return found["middle_kg"]


def goals(profile: Profile, lean: LeanMass | None, weight_kg: float) -> list[Goal]:
    """Each goal as a weight in kg, leaving out any that can't be worked out yet."""
    found = tl_goals(
        weight_kg=weight_kg,
        goal_weight_kg=_or_nan(profile.goal_weight_kg),
        goal_bmi=_or_nan(profile.goal_bmi),
        height_cm=_or_nan(profile.height_cm),
        goal_body_fat=profile.goal_body_fat or (nan, nan),
        lean_kg=lean.each_kg if lean else [nan] * 4,
        lean_share=lean.each_share if lean else [nan] * 4,
    )
    if found is None:
        return []
    kinds: list[GoalKind] = ["weight", "bmi", "body fat"]
    ranges = found["low_kg"], found["high_kg"]
    aims = map(Goal, kinds, *ranges, found["milestone"], strict=True)
    return [goal for goal in aims if isfinite(goal.low)]


def macros(profile: Profile, kcal: float, per_kg: float) -> Macros:
    """Grams a day. Carbs get what's left, so more protein means fewer carbs."""
    found = tl_macros(
        kcal=kcal, per_kg=per_kg, protein=profile.protein, fat_floor=profile.fat_floor
    )
    (low, high), (least, most) = found["protein_g"], found["carbs_g"]
    return Macros((low, high), found["fat_g"], (least, most))
