import random
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook

from trendline.entries import BodyFat, Food, Measurements, WeighIn
from trendline.estimate import Estimate
from trendline.profile import Profile
from trendline.records import Records
from trendline.targets import Week, rate_used, split
from trendline.week import calories_on, this_week


def days_ago(days):
    return date.today() - timedelta(days=days)


def workbook(path: Path, sheets: dict[str, list[list]]) -> Path:
    book = Workbook()
    del book["Sheet"]
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def day(number: int) -> datetime:
    return datetime(2026, 1, number)


def macrofactor(path: Path, weights: list[list], food: list[list]) -> Path:
    return workbook(
        path,
        {
            "Calories & Macros": [
                ["Date", "Calories (kcal)", "Fat (g)", "Carbs (g)", "Protein (g)"],
                *food,
            ],
            "Micronutrients": [
                ["Date", "Alcohol (g)", "B12, Cobalamin (mcg)", "Fiber (g)"],
                [day(1), 5, 2.4, 30],
                [day(2), None, 2.4, None],
            ],
            "Scale Weight": [["Date", "Weight (kg)", "Fat Percent"], *weights],
            "Weight Trend": [["Date", "Trend Weight (kg)"], [day(1), 55]],
            "Expenditure": [["Date", "Expenditure"], [day(1), 5555]],
        },
    )


def body_metrics(
    path: Path, *rows: tuple[object, dict[str, float]], **sheets: list[list]
) -> Path:
    """A MacroFactor export. Each row is a date and its values by column."""
    limbs = ("Ankle", "Bicep", "Calf", "Forearm", "Thigh", "Wrist")
    names = ["Bust", "Chest", "Hips", "Neck", "Shoulders", "Waist"]
    names += [f"{side} {limb}" for limb in limbs for side in ("Left", "Right")]
    fat = "Visual Body Fat Assessment"
    header = ["Date", *(f"{name} (in)" for name in names), f"{fat} (%)"]
    table = [[on, *(row.get(name) for name in (*names, fat))] for on, row in rows]
    return workbook(path, {"Body Metrics": [header, *table], **sheets})


def person(
    seed: int,
    tdee: float,
    missed: float = 0,
    swing: float = 0,
    rest: bool = False,
    food_from: int = 0,
    falls: float = 0,
    under: float = 500,
    days: int = 120,
    weekends: float | None = None,
) -> tuple[dict[date, float], dict[date, float]]:
    """Someone eating `under` kcal below a TDEE we know.

    `tdee` is what it is on the last day, after falling by `falls` a day.
    `swing` is kg of water that arrives over the last week. `rest` is a two-week
    break eating at TDEE, which brings 1.5 kg of water that then drains away.
    `weekends` is how much more they eat on them after 8 weeks, without logging it.
    It brings 1.5 kg of water for each 1000 kcal a day.
    """
    chance = random.Random(seed)
    kg = 90.0
    weights, calories, held = {}, {}, 0.0
    for number in range(days):
        on = date(2026, 1, 1) + timedelta(days=number)
        burned = tdee + falls * (days - 1 - number)
        resting = rest and 90 <= number < 104
        kcal = chance.gauss(burned if resting else burned - under, 250)
        unlogged = weekends is not None and number >= 56 and on.weekday() >= 5
        if unlogged:
            kcal += weekends or 0
        held += (1.5 * (weekends or 0) / 1000 * unlogged - held) / 5
        water = swing * max(0, number - 112) / 7 + 1.5 * resting
        if rest and 104 <= number < 111:
            water = 1.5 * (111 - number) / 7
        if chance.random() >= missed:
            weights[on] = kg + water + held + chance.gauss(0, 0.7)
        if chance.random() >= missed and number >= food_from and not unlogged:
            calories[on] = kcal
        kg += (kcal - burned) / 7700
    return weights, calories


def dieter(
    seed: int, eats: float, water: float, before: int = 56
) -> tuple[dict[date, float], dict[date, float]]:
    """Someone whose TDEE is always 2500, through a 12-week diet.

    They eat at TDEE for `before` days first, and for 8 weeks after. `water` is the kg that
    drains away as it starts and comes back once it ends.
    """
    chance = random.Random(seed)
    kg, lost = 90.0, 0.0
    weights, calories = {}, {}
    for number in range(before + 140):
        on = date(2026, 1, 1) + timedelta(days=number)
        dieting = before <= number < before + 84
        lost += (water * dieting - lost) / 5
        weights[on] = kg - lost + chance.gauss(0, 0.6)
        calories[on] = chance.gauss(*((eats, 40) if dieting else (2500, 250)))
        kg += (calories[on] - 2500) / 7700
    return weights, calories


JAN = date(2026, 1, 1)


def follow_targets(seed, rate, weeks, tdee=2800, climbs=0):
    """Cut by eating what the app says, while TDEE climbs from `tdee` by `climbs` a day.

    Returns the kcal below TDEE they ate each day, and what their rate asked for.
    """
    chance = random.Random(seed)
    # The formula's guess for them is 2800.
    profile = Profile(
        phase="cutting",
        rate=rate,
        calorie_floor=1500,
        height_cm=175,
        age=40,
        activity=1.392,
        formula="midway",
    )
    records = Records(profile, [], [], [], [], {}, {}, [])
    kg, lost = 120.0, 0.0
    under, asked = [], []
    for number in range(weeks * 7):
        on = JAN + timedelta(days=number)
        burned = tdee + climbs * number
        records = replace(
            records,
            weigh_ins=[
                *records.weigh_ins,
                WeighIn(date=on, weight_kg=kg - lost + chance.gauss(0, 0.6)),
            ],
        )
        if number % 7 == 0 and (week := this_week(records, on).offer):
            records.given[week.start] = week
        kcal = (calories_on(on, records) or 0) + chance.gauss(0, 100)
        records = replace(records, food=[*records.food, Food(date=on, kcal=kcal)])
        under.append(burned - kcal)
        asked.append(rate / 100 * kg * 7700 / 7)
        lost += (1.5 - lost) / 5
        kg -= under[-1] / 7700
    return under, asked


def steady_loss():
    """100 kg down to 90 kg over 100 days."""
    return [
        Estimate(JAN + timedelta(days=n), 100 - n / 10, 2500, 100) for n in range(101)
    ]


def reading(days, method, low, high):
    on = JAN + timedelta(days=days)
    return BodyFat(date=on, method=method, low=low, high=high)


def week_of_targets(start, kcal, phase, profile=None):
    """A week given on its first day, with nothing limiting its calories."""
    profile = (profile or Profile()).model_copy(update={"phase": phase})
    return Week(
        start,
        start,
        kcal,
        None,
        kcal,
        split(profile, start, kcal, {}),
        phase,
        rate_used(profile),
        profile.calorie_floor,
        Estimate(start, 80, 2500, 100),
    )


def save_week(store, start, kcal, phase):
    """Targets given on a day, with the settings there are."""
    store.save_target(week_of_targets(start, kcal, phase, store.profile()))


def log_loss(store, *, end, weighed=0, lost=0.07):
    """Someone losing `lost` kg a day on 2000 kcal, with 35 days up to a date."""
    for n in range(36):
        day = end - timedelta(days=n)
        if n >= weighed:
            store.save(WeighIn(date=day, weight_kg=80 + lost * n))
        if n:
            store.save(Food(date=day, kcal=2000))


def scale_reading(days, percent, device="Gym"):
    """A reading from 100 days of losing 10 kg, counted from the first day."""
    return reading(days, "scale", percent, percent).model_copy(
        update={"device": device}
    )


def in_inches(**lengths):
    return Measurements(
        date=date.today(),
        **{f"{name}_cm": inches * 2.54 for name, inches in lengths.items()},
    )


def in_cm(**lengths):
    return Measurements(
        date=date.today(), **{f"{name}_cm": cm for name, cm in lengths.items()}
    )


def accept(store, day):
    """Take the targets that were on offer on a day."""
    week = this_week(store.read(), day).offer
    assert week
    store.save_target(week)


def log_readings(store, device, *percents):
    """A scale's readings, one a day going back from today."""
    for n, percent in enumerate(percents):
        day = date.today() - timedelta(days=n)
        store.save(
            BodyFat(date=day, method="scale", device=device, low=percent, high=percent)
        )
