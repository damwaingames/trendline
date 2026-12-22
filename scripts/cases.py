"""Save made-up people's inputs and trendline's answers, for trendline-core to match.

uv run python scripts/cases.py tests/cases.txt
"""

import datetime as dt
import math
import random
from collections.abc import Callable, Iterable
from dataclasses import asdict, fields
from pathlib import Path
from tempfile import TemporaryDirectory

import typer

from trendline.entries import BodyFat, Food, WeighIn
from trendline.estimate import Estimate
from trendline.model import KCAL_PER_KG, Settings, follow, formula_tdee
from trendline.planning import set_break
from trendline.profile import Profile
from trendline.records import Records
from trendline.store import Store
from trendline.targets import (
    Day,
    Goal,
    LeanMass,
    Week,
    goals,
    lean_mass,
    macros,
    split,
    weeks_cutting,
)
from trendline.week import ThisWeek, eats_more_unlogged, plan_week, this_week

ABOUT = """\
# Made-up inputs, and trendline's answers. Nobody real is in here.
# scripts/cases.py in trendline writes this, so don't edit it.
#
# A case starts with its function and who it's about, and ends with a blank line.
# Every other line is a name and its numbers, with one space between them. The inputs
# come first, then "answer", then the outputs. NaN is anything that's missing.
#
# answer   1: the outputs follow. 0: there isn't enough to go on. -1: refuse the input.
# formula  1: higher. 2: midway. 3: lower. 0: not chosen.
# phase    1: cutting. 2: maintenance. 3: bulking. 0: not chosen.
# limit    1: the weekly cap. 2: recent results. 3: losing too fast. 4: the calorie floor.
#          0: none of them.
# tl_goals gives three goals: weight, BMI, then body fat.
# method   1: DEXA. 2: an estimate by eye. 3: a scale. Scales have numbers, not names.
#
# Days on their own are counted from 1970-01-01.
#
# extra    What each day of the week gets on top of a plain day, from the week's start.
# replaces The calories each day had, if this week is being given again.
# without  What the target would be without that limit.
# used_    The body fat reading that lean mass was worked out from.
#
# lean_kg and lean_share go through the low reading then the high one, and for each of
# them, the low end of lean_loss then the high end.
#
# In a case, lines with a number for each day all start on the same one, which is
# "first_day" if there is one. But tl_follow's outputs start "offset" days later than its
# inputs, at the first weigh-in.
#
# Numbers have up to 12 significant digits. The answers were worked out from the inputs
# exactly as they're written here. A match is within 1e-9 * max(1, the answer's size).
"""

FORMULAS = (None, "higher", "midway", "lower")
PHASES = (None, "cutting", "maintenance", "bulking")
LIMITS = (None, "cap", "results", "too fast", "floor")
# Counted from 1, as a reading always has one.
METHODS = ("dexa", "eye", "scale")

EPOCH = dt.date(1970, 1, 1)
# Any Monday would do.
START = dt.date(2026, 1, 5)
TODAY = (START - EPOCH).days
NAN = math.nan

type Numbers = dict[str, list[float]]


def shown(value: float) -> str:
    """A number that Python's float, C's strtod and JavaScript's Number all read."""
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    # Adding 0.0 turns -0.0 into 0.
    return f"{value + 0.0:.12g}"


def known(value: float) -> float | None:
    return None if math.isnan(value) else value


def by_date(values: list[float], first: dt.date = START) -> dict[dt.date, float]:
    """A number for each day from the first on, without the missing ones."""
    return {
        first + dt.timedelta(days=n): value
        for n, value in enumerate(values)
        if not math.isnan(value)
    }


def formula(given: Numbers) -> Numbers | None:
    height, age, activity = (
        known(given[name][0]) for name in ("height_cm", "age", "activity")
    )
    profile = Profile(
        height_cm=height,
        age=age,
        activity=activity,
        formula=FORMULAS[int(given["formula"][0])],
    )
    weighed = WeighIn(date=START, weight_kg=given["weight_kg"][0])
    assert weighed.weight_kg is not None
    tdee = formula_tdee(profile, weighed.weight_kg)
    return None if tdee is None else {"tdee": [tdee]}


def trend(given: Numbers) -> Numbers:
    weights = by_date(given["weight_kg"])
    for day, kg in weights.items():
        WeighIn(date=day, weight_kg=kg)
    calories = by_date(given["kcal"])
    for day, kcal in calories.items():
        Food(date=day, kcal=kcal)
    settings = Settings(**{one.name: given[one.name][0] for one in fields(Settings)})
    found = list(follow(weights, calories, known(given["guess"][0]), settings))
    days = [day for day, _ in found]
    misses = [miss for _, miss in found]
    return {
        "offset": [(min(weights) - START).days],
        "trend_kg": [day.weight_kg for day in days],
        "tdee": [day.tdee for day in days],
        "tdee_sd": [day.tdee_sd for day in days],
        "set_aside": [day.set_aside for day in days],
        "food_water_kg": [day.food_water_kg for day in days],
        "unlogged_kcal": [day.unlogged_kcal for day in days],
        "miss_kg": [miss.kg if miss else NAN for miss in misses],
        "miss_variance": [miss.variance if miss else NAN for miss in misses],
    }


def on(number: float) -> dt.date:
    return EPOCH + dt.timedelta(days=int(number))


def with_settings(given: Numbers) -> Profile:
    """A phase and its settings, with a day type for each day's extra calories."""
    return Profile(
        phase=PHASES[int(given["phase"][0])],
        rate=known(given["rate"][0]),
        calorie_floor=known(given["calorie_floor"][0]),
        day_types={str(n): extra for n, extra in enumerate(given["extra"])},
    )


def types_from(start: dt.date) -> dict[dt.date, str]:
    return {start + dt.timedelta(days=n): str(n) for n in range(7)}


def given_week(
    start: float,
    kcal: float,
    phase: float,
    since: float | None = None,
    days: Iterable[float] = (),
    rate: float | None = None,
    floor: float | None = None,
) -> Week:
    first = on(start)
    return Week(
        first,
        first if since is None else on(since),
        int(kcal),
        None,
        int(kcal),
        [Day(first + dt.timedelta(n), "", 0, int(day)) for n, day in enumerate(days)],
        PHASES[int(phase)],
        rate,
        floor,
        Estimate(first, 90, 2500, 100),
    )


def planned(given: Numbers) -> Numbers | None:
    first, start, today = (
        on(given[name][0]) for name in ("first_day", "start", "today")
    )
    history = [
        Estimate(first + dt.timedelta(n), kg, given["tdee"][0], 100, False, water)
        for n, (kg, water) in enumerate(
            zip(given["trend_kg"], given["food_water_kg"], strict=True)
        )
    ]
    food = [
        Food(date=day, kcal=kcal) for day, kcal in by_date(given["kcal"], first).items()
    ]
    weeks = {
        on(week): given_week(week, kcal, phase, days=given["replaces"])
        for week, kcal, phase in zip(
            given["given_start"], given["given_kcal"], given["given_phase"], strict=True
        )
    }
    records = Records(
        with_settings(given), [], [], food, [], weeks, types_from(start), []
    )
    week = plan_week(records, history, today, start)
    return {
        "target": [week.kcal],
        "limit": [LIMITS.index(week.limit)],
        "without": [week.without],
        "days": [day.kcal for day in week.days],
    }


def shared_out(given: Numbers) -> Numbers | None:
    profile = Profile(
        day_types={str(n): extra for n, extra in enumerate(given["extra"])}
    )
    days = split(profile, START, int(given["kcal"][0]), types_from(START))
    return {"days": [day.kcal for day in days]}


def grams(given: Numbers) -> Numbers | None:
    low, high = given["protein"]
    profile = Profile(protein=(low, high), fat_floor=given["fat_floor"][0])
    found = macros(profile, given["kcal"][0], given["per_kg"][0])
    return {
        "protein_g": list(found.protein),
        "fat_g": [found.fat],
        "carbs_g": list(found.carbs),
    }


def lean(given: Numbers) -> Numbers | None:
    first, low, high = on(given["first_day"][0]), *given["lean_loss"]
    profile = Profile(
        lean_loss=(low, high),
        scale=str(given["scale"][0]),
        scale_body_fat=bool(given["use_scale"][0]),
    )
    history = [
        Estimate(first + dt.timedelta(n), kg, 2500, 100)
        for n, kg in enumerate(given["trend_kg"])
    ]
    names = ("day", "method", "scale", "low", "high")
    readings = [
        BodyFat(
            date=on(day),
            method=METHODS[int(method) - 1],
            device=str(device) if known(device) else "",
            low=known(low),
            high=known(high),
        )
        for day, method, device, low, high in zip(
            *(given[f"reading_{name}"] for name in names), strict=True
        )
    ]
    found = lean_mass(profile, history, readings, on(given["today"][0]))
    if found is None:
        return None
    assert found.reading.span
    return {
        "lean_kg": [kg for kg, _ in found.options],
        "lean_share": [share for _, share in found.options],
        "range_kg": [found.low, found.high],
        "middle_kg": [found.kg],
        "used_day": [(found.reading.date - EPOCH).days],
        "used_method": [METHODS.index(found.reading.method) + 1],
        "used_range": list(found.reading.span),
    }


def aims(given: Numbers) -> Numbers | None:
    low, high = given["goal_body_fat"]
    profile = Profile(
        height_cm=known(given["height_cm"][0]),
        goal_weight_kg=known(given["goal_weight_kg"][0]),
        goal_bmi=known(given["goal_bmi"][0]),
        goal_body_fat=None if math.isnan(low) else (low, high),
    )
    options = list(zip(given["lean_kg"], given["lean_share"], strict=True))
    reading = BodyFat(date=START, method="eye")
    lean = None if math.isnan(options[0][0]) else LeanMass(options, reading)
    # In the order of the outputs.
    places: list[Goal | None] = [None] * 3
    for goal in goals(profile, lean, given["weight_kg"][0]):
        kinds = ("weight" in goal.name, "BMI" in goal.name, "body fat" in goal.name)
        places[kinds.index(True)] = goal
    if not any(places):
        return None
    return {
        "low_kg": [goal.low if goal else NAN for goal in places],
        "high_kg": [goal.high if goal else NAN for goal in places],
        "milestone": [goal.milestone if goal else 0 for goal in places],
    }


def cutting(given: Numbers) -> Numbers | None:
    history = [Estimate(on(given["first_weigh_in"][0]), 90, 2500, 100)]
    with TemporaryDirectory() as folder, Store(Path(folder)) as store:
        for first, last in zip(given["break_first"], given["break_last"], strict=True):
            set_break(store, on(first), on(last), None)
        breaks = store.breaks()
    weeks = {
        on(week): given_week(week, 2000, phase)
        for week, phase in zip(given["given_start"], given["given_phase"], strict=True)
    }
    return {"weeks": [weeks_cutting(history, breaks, weeks, on(given["today"][0]))]}


def due(given: Numbers) -> Numbers | None:
    today = on(given["today"][0])
    before = today - dt.timedelta(days=30)
    food = [Food(date=before, kcal=2500)] if given["has_tdee"][0] else []
    weeks, changed = {}, {}
    for start in given["saved_start"]:
        weeks[on(start)] = given_week(
            start,
            given["saved_kcal"][0],
            given["saved_phase"][0],
            since=given["saved_since"][0],
            days=given["saved_days"],
            rate=known(given["saved_rate"][0]),
            floor=known(given["saved_floor"][0]),
        )
        changed = types_from(on(start))
    profile = with_settings(given)
    weighed = [WeighIn(date=before, weight_kg=90)]
    records = Records(profile, weighed, [], food, [], weeks, changed, [])
    offer = this_week(records, today).offer
    return {
        "due": [offer is not None],
        "start": [(offer.start - EPOCH).days if offer else NAN],
    }


def eats_more(given: Numbers) -> Numbers | None:
    first = on(given["first_day"][0])
    history = [
        Estimate(day, 90, 2500, 100, unlogged_kcal=kcal)
        for day, kcal in by_date(given["unlogged_kcal"], first).items()
    ]
    food = [
        Food(date=day, kcal=kcal) for day, kcal in by_date(given["kcal"], first).items()
    ]
    weeks = {
        on(start): given_week(start, 2000, 1, since)
        for start, since in zip(given["given_start"], given["given_since"], strict=True)
    }
    records = Records(Profile(), [], [], food, [], weeks, {}, [])
    offer = given_week(given["start"][0], 2000, 1, given["since"][0])
    found = ThisWeek(
        offer.since, records, Profile(), history, True, [], [], None, offer=offer
    )
    return {"mention": [eats_more_unlogged(found)]}


ANSWERS: dict[str, Callable[[Numbers], Numbers | None]] = {
    "tl_formula_tdee": formula,
    "tl_follow": trend,
    "tl_split": shared_out,
    "tl_macros": grams,
    "tl_lean_mass": lean,
    "tl_goals": aims,
    "tl_weeks_cutting": cutting,
    "tl_week_due": due,
    "tl_eats_more_unlogged": eats_more,
    "tl_plan_week": planned,
}


def case(function: str, who: str, inputs: Numbers, refused: bool) -> str:
    lines = {name: [shown(value) for value in inputs[name]] for name in inputs}
    # Read back, so that the answer is for exactly what's in the file.
    given = {name: [float(text) for text in lines[name]] for name in lines}
    found = None
    try:
        found = ANSWERS[function](given)
        lines["answer"] = ["0" if found is None else "1"]
    except ValueError:
        # Anything else that goes wrong here is a mistake in this script.
        if not refused:
            raise
        lines["answer"] = ["-1"]
    else:
        if refused:
            raise RuntimeError(f"{function} didn't refuse {who}")
    for name, values in (found or {}).items():
        lines[name] = [shown(value) for value in values]
    return "\n".join(
        [f"case {function} {who}"]
        + [" ".join([name, *numbers]) for name, numbers in lines.items()]
    )


def several(
    function: str,
    usual: Numbers,
    changes: dict[str, Numbers],
    refused: dict[str, Numbers] | None = None,
) -> list[str]:
    """A case for each set of changes to the usual inputs."""
    return [
        case(function, who, usual | changed, bad)
        for group, bad in ((changes, False), (refused or {}, True))
        for who, changed in group.items()
    ]


def always(day: int) -> bool:
    return True


def person(
    seed: int,
    days: int,
    eats: Callable[[int], float] = lambda day: 2000,
    burns: Callable[[int], float] = lambda day: 2500,
    logs: Callable[[int], bool] = always,
    weighs: Callable[[int], bool] = always,
    reads_high: Callable[[int], float] = lambda day: 0,
    mistypes: dict[int, float] | None = None,
    guess: float = NAN,
) -> Numbers:
    """What someone logs, with days counted from a Monday.

    Eating 1,000 kcal a day more brings 1.5 kg of water over about a week.
    """
    chance = random.Random(seed)
    kg, water = 90.0, 0.0
    weights, calories = [], []
    for day in range(days):
        kcal = round(chance.gauss(eats(day), 150))
        on_scale = round(kg + water + reads_high(day) + chance.gauss(0, 0.6), 1)
        weights.append((mistypes or {}).get(day, on_scale) if weighs(day) else NAN)
        calories.append(kcal if logs(day) else NAN)
        kg += (kcal - burns(day)) / KCAL_PER_KG
        water += (1.5 * (kcal - 2500) / 1000 - water) / 5
    return {"weight_kg": weights, "kcal": calories, "guess": [guess]}


PEOPLE = {
    "logs-every-day": person(1, 112, guess=2400),
    "skips-weekends": person(2, 112, logs=lambda day: day % 7 < 5),
    "eats-more-on-weekends-without-logging": person(
        3,
        140,
        eats=lambda day: 2000 if day % 7 < 5 else 4000,
        logs=lambda day: day % 7 < 5,
    ),
    "logs-three-days-a-week": person(4, 112, logs=lambda day: day % 7 in (0, 2, 4)),
    "stops-logging-food": person(5, 126, logs=lambda day: not 56 <= day < 91),
    "stops-logging-everything": person(
        6,
        126,
        logs=lambda day: not 50 <= day < 80,
        weighs=lambda day: not 50 <= day < 80,
    ),
    "mistypes-a-weigh-in": person(7, 84, mistypes={30: 9.1, 60: 78.4}),
    "mistypes-the-last-weigh-in": person(8, 42, mistypes={41: 98.4}, guess=2600),
    "types-pounds-for-a-week": person(
        9, 70, mistypes={day: 196.4 + day % 3 for day in range(40, 47)}
    ),
    "gets-a-scale-that-reads-8-kg-more": person(
        10, 98, reads_high=lambda day: 8 * (day >= 60)
    ),
    "gets-a-scale-that-reads-2-kg-more": person(
        11, 98, reads_high=lambda day: 2 * (day >= 60)
    ),
    "never-logs-food": person(12, 28, logs=lambda day: False),
    "logs-food-before-weighing": person(
        13,
        84,
        eats=lambda day: 2500 if day < 20 else 1800,
        weighs=lambda day: day >= 40,
    ),
    "logs-food-only-after-weighing": person(
        14, 24, logs=lambda day: day >= 12, weighs=lambda day: day < 10
    ),
    "weighs-in-weekly": person(15, 112, weighs=lambda day: day % 7 == 0),
    "weighs-in-once": person(16, 1, guess=2500),
    "bulks": person(17, 112, eats=lambda day: 2800),
    "crash-diets-then-stops": person(
        18, 140, eats=lambda day: 800 if 42 <= day < 98 else 2500
    ),
    "burns-more-and-more": person(19, 140, burns=lambda day: 2500 + 5 * day),
}
SETTINGS: Numbers = {name: [value] for name, value in asdict(Settings()).items()}


def last_weeks(who: str) -> Numbers:
    """What a plan needs from the last 40 days of someone's trend, ending today."""
    logged = PEOPLE[who]
    found = trend(logged | SETTINGS)
    kept = min(40, len(found["trend_kg"]))
    end = int(found["offset"][0]) + len(found["trend_kg"])
    return {
        "first_day": [TODAY - kept + 1],
        "trend_kg": found["trend_kg"][-kept:],
        "tdee": found["tdee"][-1:],
        "food_water_kg": found["food_water_kg"][-kept:],
        "kcal": logged["kcal"][end - kept : end],
    }


def formula_cases() -> list[str]:
    usual: Numbers = {
        "weight_kg": [70],
        "height_cm": [170],
        "age": [40],
        "activity": [1.5],
        "formula": [2],
    }
    return several(
        "tl_formula_tdee",
        usual,
        {
            "midway": {},
            "higher": {"formula": [1]},
            "lower": {"formula": [3]},
            "with-decimals": {
                "weight_kg": [83.7],
                "height_cm": [163.5],
                "age": [29.4],
                "activity": [1.375],
            },
            "no-height": {"height_cm": [NAN]},
            "no-age": {"age": [NAN]},
            "no-activity": {"activity": [NAN]},
            "no-formula": {"formula": [0]},
        },
        refused={
            "weight-of-0": {"weight_kg": [0]},
            "weight-of-700": {"weight_kg": [700]},
            "height-of-0": {"height_cm": [0]},
            "height-of-500": {"height_cm": [500]},
            "age-of-0": {"age": [0]},
            "activity-of-0": {"activity": [0]},
            "endless-activity": {"activity": [math.inf]},
        },
    )


def follow_cases() -> list[str]:
    logged: Numbers = {"weight_kg": [80, 80.4], "kcal": [2500, 2400], "guess": [NAN]}
    others: Numbers = {
        "water_fade": [0.85],
        "water_sd": [0.7],
        "unguessed_water_sd": [1.2],
        "noise_sd": [0.35],
        "drift_sd": [25],
        "first_climb_sd": [2],
        "climb_fade": [0.98],
        "climb_sd": [0.9],
        "food_water": [2.25],
        "food_water_sd": [0.75],
        "unlogged_sd": [400],
    }
    return several(
        "tl_follow",
        logged | SETTINGS,
        PEOPLE
        | {
            "tries-other-settings": person(20, 56, logs=lambda day: day % 7 < 5)
            | others
        },
        refused={
            "no-weigh-ins": {"weight_kg": [NAN, NAN]},
            "weight-of-0": {"weight_kg": [80, 0]},
            "weight-of-700": {"weight_kg": [80, 700]},
            "endless-weight": {"weight_kg": [80, math.inf]},
            "calories-below-0": {"kcal": [2500, -1]},
            "endless-calories": {"kcal": [2500, math.inf]},
        },
    )


def split_cases() -> list[str]:
    usual: Numbers = {"kcal": [2000], "extra": [0] * 7}
    return several(
        "tl_split",
        usual,
        {
            "one-hard-day": {"extra": [700] + [0] * 6},
            "every-day-the-same": {},
            "same-extra-every-day": {"extra": [300] * 7},
            "some-hard-days": {"extra": [450, 0, 450, 0, 450, 200, 0]},
            "decimals": {"extra": [120.7, 0, 33.3, 0, 250.1, 0, 81.9]},
            # These are halfway between whole numbers, so they go to the even one.
            "half-up-to-even": {"extra": [3.5] + [0] * 6},
            "half-down-to-even": {"kcal": [2001], "extra": [3.5] + [0] * 6},
        },
        refused={"extra-below-0": {"extra": [-1] + [0] * 6}},
    )


def macros_cases() -> list[str]:
    usual: Numbers = {
        "kcal": [2000],
        "per_kg": [50],
        "protein": [1.8, 2],
        "fat_floor": [0.6],
    }
    return several(
        "tl_macros",
        usual,
        {
            "usual": {},
            "with-decimals": {
                "kcal": [2137],
                "per_kg": [61.37],
                "protein": [1.4, 2],
                "fat_floor": [0.85],
            },
            "no-fat-floor": {"fat_floor": [0]},
            "carbs-only-with-less-protein": {"kcal": [650]},
            "no-room-for-carbs": {"kcal": [500]},
        },
        refused={
            "protein-of-0": {"protein": [0, 2]},
            "protein-the-wrong-way-round": {"protein": [2, 1.8]},
            "fat-floor-below-0": {"fat_floor": [-0.1]},
        },
    )


def lean_cases() -> list[str]:
    usual: Numbers = {
        "first_day": [TODAY - 2],
        "trend_kg": [100, 95, 90],
        "today": [TODAY],
        "lean_loss": [20, 25],
        "use_scale": [1],
        "scale": [1],
        "reading_day": [TODAY - 2],
        "reading_method": [1],
        "reading_scale": [NAN],
        "reading_low": [30],
        "reading_high": [30],
    }
    # Only the second and third are from the scale in use, in the last 7 days.
    scales: Numbers = {
        "reading_day": [TODAY - 7, TODAY - 6, TODAY, TODAY],
        "reading_method": [3] * 4,
        "reading_scale": [1, 1, 1, 2],
        "reading_low": [40, 31.2, 30.1, 20],
        "reading_high": [40, 31.2, 30.1, 20],
    }
    none: Numbers = {name: [] for name in scales}
    return several(
        "tl_lean_mass",
        usual,
        {
            "dexa": {},
            "range-by-eye": {
                "reading_method": [2],
                "reading_low": [25],
                "reading_high": [35],
            },
            "gained-since": {"trend_kg": [90, 92.5, 94.3]},
            "dexa-and-eye-on-one-day": {
                "reading_day": [TODAY - 1] * 2,
                "reading_method": [1, 2],
                "reading_scale": [NAN] * 2,
                "reading_low": [30, 27],
                "reading_high": [30, 29],
            },
            "eye-after-dexa": {
                "reading_day": [TODAY - 2, TODAY - 1],
                "reading_method": [1, 2],
                "reading_scale": [NAN] * 2,
                "reading_low": [30, 27],
                "reading_high": [30, 29],
            },
            "empty-reading-after-dexa": {
                "reading_day": [TODAY - 2, TODAY - 1],
                "reading_method": [1, 2],
                "reading_scale": [NAN] * 2,
                "reading_low": [30, NAN],
                "reading_high": [30, NAN],
            },
            "before-the-first-weigh-in": {"reading_day": [TODAY - 50]},
            "after-the-last-weigh-in": {
                "first_day": [TODAY - 20],
                "reading_day": [TODAY - 3],
            },
            "scale": scales,
            "dexa-before-scale": {
                name: [*usual[name], *values] for name, values in scales.items()
            },
            "scale-turned-off": scales | {"use_scale": [0]},
            "scale-with-no-readings": scales | {"scale": [3]},
            "no-readings": none,
        },
        refused={
            "body-fat-of-0": {"reading_low": [0]},
            "body-fat-of-100": {"reading_high": [100]},
            "body-fat-the-wrong-way-round": {"reading_low": [31]},
            "lean-loss-of-0": {"lean_loss": [0, 25]},
            "lean-loss-of-100": {"lean_loss": [20, 100]},
            "lean-loss-the-wrong-way-round": {"lean_loss": [25, 20]},
        },
    )


def goals_cases() -> list[str]:
    usual: Numbers = {
        "weight_kg": [90],
        "goal_weight_kg": [75],
        "goal_bmi": [22],
        "height_cm": [200],
        "goal_body_fat": [20, 20],
        "lean_kg": [68] * 4,
        "lean_share": [0.2] * 4,
    }
    no_body_fat: Numbers = {"goal_body_fat": [NAN] * 2}
    no_lean: Numbers = {"lean_kg": [NAN] * 4, "lean_share": [NAN] * 4}
    return several(
        "tl_goals",
        usual,
        {
            "every-goal": {},
            "ranges": {
                "weight_kg": [87.3],
                "goal_body_fat": [18, 24],
                "lean_kg": [64.1, 63.8, 59.7, 59.4],
                "lean_share": [0.15, 0.25, 0.15, 0.25],
            },
            "already-leaner-than-the-goal": {"goal_body_fat": [30, 35]},
            "no-body-fat-goal": no_body_fat,
            "no-lean-mass-yet": no_lean,
            "no-height": {"height_cm": [NAN]},
            "only-body-fat": {"goal_weight_kg": [NAN], "goal_bmi": [NAN]},
            "no-goals": no_body_fat | {"goal_weight_kg": [NAN], "goal_bmi": [NAN]},
            "only-body-fat-with-no-lean-mass-yet": no_lean
            | {"goal_weight_kg": [NAN], "goal_bmi": [NAN]},
        },
        refused={
            "weight-goal-of-0": {"goal_weight_kg": [0]},
            "weight-goal-of-700": {"goal_weight_kg": [700]},
            "bmi-goal-of-0": {"goal_bmi": [0]},
            "height-of-500": {"height_cm": [500]},
            "body-fat-goal-of-0": {"goal_body_fat": [0, 20]},
            "body-fat-goal-of-100": {"goal_body_fat": [20, 100]},
            "body-fat-goal-the-wrong-way-round": {"goal_body_fat": [24, 18]},
        },
    )


def weeks_cutting_cases() -> list[str]:
    usual: Numbers = {
        "first_weigh_in": [TODAY - 100],
        "break_first": [],
        "break_last": [],
        "given_start": [TODAY - 100],
        "given_phase": [1],
        "today": [TODAY],
    }

    def rest(*days: tuple[int, int]) -> Numbers:
        return {
            "break_first": [TODAY + first for first, _ in days],
            "break_last": [TODAY + last for _, last in days],
        }

    def given(*weeks: tuple[int, int]) -> Numbers:
        return {
            "given_start": [TODAY + start for start, _ in weeks],
            "given_phase": [phase for _, phase in weeks],
        }

    return several(
        "tl_weeks_cutting",
        usual,
        {
            "after-a-break": rest((-35, -22)),
            "no-breaks": {},
            "nothing-given-yet": given(),
            "break-ended-yesterday": rest((-14, -1)),
            "last-day-of-a-break": rest((-13, 0)),
            "break-planned": rest((7, 20)),
            "two-breaks": rest((-80, -67), (-40, -27)),
            "six-days-of-maintenance": given((-100, 1), (-30, 2), (-24, 1)),
            "a-week-of-maintenance": given((-100, 1), (-30, 2), (-23, 1)),
            "started-with-three-days-of-maintenance": given((-20, 2), (-17, 1)),
            "bulked-first": given((-100, 3), (-45, 1)),
            "no-phase-at-first": given((-100, 0), (-45, 1)),
            "maintenance-only-in-a-break": rest((-35, -22))
            | given((-100, 1), (-35, 2), (-20, 1)),
            "maintenance-until-today": given((-100, 1), (-10, 2)),
            "maintenance-given-for-later": given((-100, 1), (7, 2)),
        },
        refused={
            "break-ends-before-it-starts": rest((-22, -35)),
            "breaks-overlap": rest((-40, -27), (-30, -17)),
        },
    )


def week_due_cases() -> list[str]:
    usual: Numbers = {
        "today": [TODAY],
        "has_tdee": [1],
        "phase": [1],
        "rate": [0.5],
        "calorie_floor": [1500],
        "extra": [0] * 7,
        "saved_start": [TODAY - 7],
        "saved_since": [TODAY - 7],
        "saved_kcal": [2000],
        "saved_days": [2000] * 7,
        "saved_phase": [1],
        "saved_rate": [0.5],
        "saved_floor": [1500],
    }
    none: Numbers = {name: [] for name in usual if name.startswith("saved_")}
    midweek: Numbers = {"saved_start": [TODAY - 3], "saved_since": [TODAY - 3]}
    maintenance: Numbers = {"phase": [2], "saved_phase": [2], "saved_rate": [NAN]}
    hard_day: Numbers = {"saved_days": [2600] + [1900] * 6}
    return several(
        "tl_week_due",
        usual,
        {
            "a-week-later": {},
            "first-week": none,
            "six-days-later": {
                "saved_start": [TODAY - 6],
                "saved_since": [TODAY - 6],
            },
            "same-day": {"saved_start": [TODAY], "saved_since": [TODAY]},
            "three-weeks-later": {
                "saved_start": [TODAY - 21],
                "saved_since": [TODAY - 21],
            },
            "new-phase-midweek": midweek | {"phase": [3]},
            "new-rate-midweek": midweek | {"rate": [0.75]},
            "new-floor-midweek": midweek | {"calorie_floor": [1600]},
            "new-rate-ignored-in-maintenance": midweek | maintenance | {"rate": [0.75]},
            "new-hard-day-midweek": midweek | {"extra": [0] * 6 + [700]},
            "hard-day-as-planned": midweek | hard_day | {"extra": [700] + [0] * 6},
            "hard-day-moved-before-these-were-given": midweek
            | hard_day
            | {"saved_since": [TODAY - 1], "extra": [0, 700, 0, 0, 0, 0, 0]},
            "no-phase": none | {"phase": [0]},
            "cutting-without-a-rate": none | {"rate": [NAN]},
            "cutting-without-a-floor": none | {"calorie_floor": [NAN]},
            "bulking-without-a-rate": none | {"phase": [3], "rate": [NAN]},
            "bulking-without-a-floor": none | {"phase": [3], "calorie_floor": [NAN]},
            "maintenance-without-either": none
            | {"phase": [2], "rate": [NAN], "calorie_floor": [NAN]},
            "nothing-to-base-tdee-on": none | {"has_tdee": [0]},
        },
        refused={
            "rate-of-0": {"rate": [0]},
            "floor-of-0": {"calorie_floor": [0]},
            "extra-below-0": {"extra": [-1] + [0] * 6},
        },
    )


def eats_more_cases() -> list[str]:
    def weekends(*weeks: float) -> Numbers:
        """How much more they seem to eat each weekend, oldest week first."""
        return {
            "first_day": [TODAY - 7 * len(weeks)],
            "unlogged_kcal": [
                kcal for more in weeks for kcal in (0, 0, 0, 0, 0, more, more)
            ],
            "kcal": [2000, 2000, 2000, 2000, 2000, NAN, NAN] * len(weeks),
        }

    def given(start: int) -> Numbers:
        return {"given_start": [TODAY + start], "given_since": [TODAY + start]}

    usual: Numbers = given(0) | {
        "given_start": [],
        "given_since": [],
        "start": [TODAY],
        "since": [TODAY],
    }
    who = "eats-more-on-weekends-without-logging"
    logged = PEOPLE[who]
    real: Numbers = {
        "first_day": [TODAY - 70],
        "unlogged_kcal": trend(logged | SETTINGS)["unlogged_kcal"][-70:],
        "kcal": logged["kcal"][-70:],
    }
    return several(
        "tl_eats_more_unlogged",
        weekends(400, 400, 400, 400) | usual,
        {
            "every-weekend": {},
            who: real,
            f"{who}-mentioned-last-week": real | given(-7),
            "exactly-300": weekends(300, 300, 300, 300),
            "just-under-300": weekends(400, 400, 299.9, 400),
            "one-week-all-logged": weekends(400, 0, 400, 400),
            "only-three-weeks": weekends(400, 400, 400),
            "nothing-logged-last-week": {
                "kcal": [2000, 2000, 2000, 2000, 2000, NAN, NAN] * 3 + [NAN] * 7
            },
            "mentioned-4-weeks-ago": weekends(*[400] * 8) | given(-28),
            "mentioned-5-weeks-ago": weekends(*[400] * 9) | given(-35),
            "not-true-last-week": weekends(200, 400, 400, 400, 400) | given(-7),
            "given-again-midweek": {
                "start": [TODAY - 3],
                "given_start": [TODAY - 3],
                "given_since": [TODAY - 3],
            },
        },
    )


def plan_cases() -> list[str]:
    usual: Numbers = {
        "first_day": [TODAY - 28],
        "trend_kg": [90.0] * 29,
        "tdee": [2500],
        "food_water_kg": [0] * 29,
        "kcal": [2300] * 28 + [NAN],
        "today": [TODAY],
        "start": [TODAY],
        "phase": [1],
        "rate": [0.5],
        "calorie_floor": [1500],
        "extra": [0] * 7,
        "given_start": [TODAY - 7],
        "given_kcal": [2300],
        "given_phase": [1],
        "replaces": [],
    }

    def before(*weeks: tuple[int, int, int]) -> Numbers:
        """The day, calories and phase of the weeks given before."""
        return {
            "given_start": [TODAY + start for start, _, _ in weeks],
            "given_kcal": [kcal for _, kcal, _ in weeks],
            "given_phase": [phase for _, _, phase in weeks],
        }

    def lost(kg: float) -> Numbers:
        """A steady loss over the last 4 weeks. The rate they chose is 1.8 kg."""
        return {"trend_kg": [90 + kg * (28 - n) / 28 for n in range(29)]}

    first = before()
    maintenance: Numbers = {"phase": [2], "rate": [NAN], "calorie_floor": [NAN]}
    hard_day: Numbers = {"extra": [700] + [0] * 6}
    # A plain loop makes the average a bit under 2083.5, which rounds down.
    # fmt: off
    fiddly = [
        1953.7, 2239.0, 2205.5, 2002.0, 2098.2, 2079.8, 2160.6, 2215.5, 1937.5, 1911.3,
        2234.3, 2073.1, 2204.9, 1900.8, 2078.2, 2188.6, 1991.5, 2278.1, 2260.6, 1912.2,
        1910.2, 2116.6, 2275.7, 2052.5, 1986.6, 2068.8, 1911.6, 2090.6, NAN,
    ]
    # fmt: on
    return several(
        "tl_plan_week",
        usual,
        {
            "cap": {},
            "skips-weekends": last_weeks("skips-weekends") | before((-7, 2050, 1)),
            "logs-three-days-a-week": last_weeks("logs-three-days-a-week") | first,
            "stops-logging-everything": last_weeks("stops-logging-everything") | first,
            "burns-more-and-more": last_weeks("burns-more-and-more")
            | before((-7, 2300, 1)),
            "crash-diets-then-stops": last_weeks("crash-diets-then-stops")
            | maintenance
            | before((-49, 1500, 1)),
            "bulks": last_weeks("bulks")
            | before((-7, 2700, 3))
            | {"phase": [3], "rate": [0.25], "calorie_floor": [NAN]},
            "first-week": first,
            "first-week-of-history": first
            | {
                "first_day": [TODAY - 6],
                "trend_kg": [90.0] * 7,
                "food_water_kg": [0] * 7,
                "kcal": [2300] * 6 + [NAN],
            },
            "maintenance": maintenance | first,
            "bulking": first | {"phase": [3], "calorie_floor": [NAN]},
            "bulking-under-the-floor": first | {"phase": [3], "calorie_floor": [3200]},
            "cap-on-a-rise": before((-7, 1700, 1)),
            "cap-after-13-days": before((-13, 2400, 1)),
            "cap-after-two-weeks": before((-14, 2400, 1)),
            "cap-from-the-latest-week": before((-21, 2600, 1), (-7, 2100, 1)),
            "no-cap-after-another-phase": before((-7, 2300, 2)),
            "results": first | lost(2),
            "results-just-under-the-rate": first | lost(1.63),
            "just-too-slow-for-results": first | lost(1.61),
            "just-too-slow-for-too-fast": first | lost(2.15),
            "too-fast": first | lost(2.2),
            "far-too-fast": first | lost(4),
            "far-too-fast-with-a-week-before": lost(4) | before((-7, 2200, 1)),
            "too-fast-but-capped": lost(4) | before((-7, 2100, 1)),
            "results-over-the-floor": first | lost(2) | {"calorie_floor": [2100]},
            "floor-over-results": first | lost(2) | {"calorie_floor": [2400]},
            "lost-only-water": first
            | lost(2)
            | {"food_water_kg": [-n / 28 for n in range(29)]},
            "water-came-back": first
            | lost(2)
            | {"food_water_kg": [n / 28 for n in range(29)]},
            "ate-the-day-before-but-not-28-days-ago": first
            | lost(2)
            | {"kcal": [NAN] + [2200] * 27 + [5000]},
            "13-days-logged": first | lost(2) | {"kcal": [2300] * 13 + [NAN] * 16},
            "14-days-logged": first | lost(2) | {"kcal": [2300] * 14 + [NAN] * 15},
            "28-days-of-history": first
            | {
                "first_day": [TODAY - 27],
                "trend_kg": lost(4)["trend_kg"][1:],
                "food_water_kg": [0] * 28,
                "kcal": [2300] * 28,
            },
            "last-weighed-a-week-ago": first | lost(2) | {"first_day": [TODAY - 35]},
            "last-weighed-8-days-ago": first | lost(2) | {"first_day": [TODAY - 36]},
            "results-only-count-when-cutting": first | lost(2) | maintenance,
            "floor": first | {"calorie_floor": [2100]},
            "floor-with-a-hard-day": first | hard_day | {"calorie_floor": [1950]},
            "hard-days-every-day": first
            | {"extra": [900, 700, 800, 700, 900, 700, 750], "calorie_floor": [1950]},
            "given-again-midweek": before((-10, 2300, 1), (-3, 2150, 1))
            | hard_day
            | {
                "start": [TODAY - 3],
                "replaces": [2151, 2152, 2153, 2154, 2155, 2156, 2157],
            },
            "half-down-to-even": maintenance | first | {"tdee": [2500.5]},
            "half-up-to-even": maintenance | first | {"tdee": [2501.5]},
            "floor-half-to-even": first | {"calorie_floor": [2100.5]},
            "average-half-to-even": first
            | lost(2)
            | {"kcal": [2300, 2301] * 14 + [NAN]},
            "average-that-needs-careful-adding": first | lost(2) | {"kcal": fiddly},
        },
        refused={
            "rate-of-0": {"rate": [0]},
            "rate-below-0": {"rate": [-0.5]},
            "floor-of-0": {"calorie_floor": [0]},
            "extra-below-0": {"extra": [-1] + [0] * 6},
            "calories-below-0": {"kcal": [-1] + [2300] * 27 + [NAN]},
        },
    )


def cases() -> list[str]:
    return [
        *formula_cases(),
        *follow_cases(),
        *week_due_cases(),
        *plan_cases(),
        *split_cases(),
        *weeks_cutting_cases(),
        *eats_more_cases(),
        *lean_cases(),
        *goals_cases(),
        *macros_cases(),
    ]


def main(path: Path) -> None:
    path.write_text("\n\n".join([ABOUT.rstrip(), *cases()]) + "\n")


if __name__ == "__main__":
    typer.run(main)
