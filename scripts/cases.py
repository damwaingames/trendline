"""Save made-up people's inputs and trendline's answers, for trendline-core to match.

uv run python scripts/cases.py tests/cases.txt
"""

import math
import random
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import typer
from answers import ANSWERS, NAN, TODAY, Inputs, Numbers, tl_follow

from trendline.model import KCAL_PER_KG, Settings

ABOUT = """\
# Made-up inputs, and trendline's answers. Nobody real is in here.
# scripts/cases.py in trendline writes this, so don't edit it.
#
# A case starts with its function and who it's about, and ends with a blank line.
# Every other line is a name and its numbers, with one space before each number. A name
# on its own is an empty list. The inputs come first, then "answer", then the outputs.
# NaN is anything that's missing.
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
# "extra", "replaces" and "days" have a number for each day of a week. It's the week from
# "start", but tl_week_due's "extra" and "saved_days" are for the week from
# "saved_start". tl_split's week has no dates.
# In tl_follow, the outputs start "offset" days later than the inputs, at the first
# weigh-in. Any other line with a number for each day starts on "first_day".
#
# start      The first day of a week.
# since      The day its targets were given. It's later than "start" if they were given
#            again partway through.
# has_tdee   1 if there's a weigh-in, and either food or a first guess at TDEE.
# extra      What each day gets on top of a plain day.
# replaces   What each day had, if this week is being given again. Days before today keep it.
# without    What the target would be without that limit, but with the others.
# used_      The body fat reading that lean mass was worked out from.
# unlogged_kcal  How much more than usual they're assumed to have eaten on a day they
#            didn't log. It's 0 if they did, or if they logged nothing in the 7 days
#            before. tl_eats_more_unlogged leaves out days with 0, also from averages.
# milestone  1 if there's a body fat goal too, even if it can't be worked out yet. The
#            body fat goal itself always has 0.
#            Each end of the body fat goal is (lean_kg - lean_share * weight_kg) /
#            (1 - goal_body_fat / 100 - lean_share). If the second part is below 0 for
#            every end, both parts change sign first. The goal is left out unless, for
#            every end, the first part is above 1e-9 and under 700 times the second.
#            If no goal is left, the answer is 0.
#
# lean_kg and lean_share go through the low reading then the high one, and for each of
# them, the low end of lean_loss then the high end.
#
# Numbers have up to 12 significant digits. The answers were worked out from the inputs
# exactly as they're written here. A match is within 1e-9 * max(1, the answer's size).
"""


def shown(value: float) -> str:
    """A number that Python's float, C's strtod and JavaScript's Number all read."""
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    # Adding 0.0 turns -0.0 into 0.
    return f"{value + 0.0:.12g}"


def case(function: str, who: str, inputs: Numbers, refused: bool) -> str:
    lines = {name: [shown(value) for value in inputs[name]] for name in inputs}
    # Read back, so that the answer is for exactly what's in the file.
    given = Inputs({name: [float(text) for text in lines[name]] for name in lines})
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


def last_weeks(who: str, days: int | None = None) -> Numbers:
    """What a plan needs from the last 40 days of someone's trend, ending today.

    With `days`, today is that many days after they started.
    """
    logged = PEOPLE[who]
    logged = logged | {name: logged[name][:days] for name in ("weight_kg", "kcal")}
    found = tl_follow(Inputs(logged | SETTINGS))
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
            | others,
            "less-sure-about-water-than-without-a-guess": person(22, 28)
            | {"water_sd": [2]},
            # These two are 6.75 and 7.03 standard deviations out, on either side of 7.
            "weighs-in-just-near-enough": person(21, 52, mistypes={50: 91.3}),
            "weighs-in-just-too-far": person(21, 52, mistypes={50: 91.5}),
            "mistypes-then-skips-two-days": person(
                23,
                42,
                weighs=lambda day: day not in (31, 32),
                mistypes={30: 98.4, 33: 98.2},
            ),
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
            "eye-and-dexa-on-one-day": {
                "reading_day": [TODAY - 1] * 2,
                "reading_method": [2, 1],
                "reading_scale": [NAN] * 2,
                "reading_low": [27, 30],
                "reading_high": [29, 30],
            },
            "dexa-after-today": {"reading_day": [TODAY + 2]},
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
            "scale-read-again-after-today": scales
            | {"reading_day": [TODAY - 7, TODAY - 6, TODAY, TODAY + 2]}
            | {"reading_scale": [1] * 4},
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
            "body-fat-goal-never-reached": {
                "goal_body_fat": [75, 75],
                "lean_share": [0.25] * 4,
            },
            "body-fat-goal-past-that": {
                "goal_body_fat": [76, 76],
                "lean_share": [0.25] * 4,
            },
            "body-fat-goal-reached-at-one-end": {
                "goal_body_fat": [70, 80],
                "lean_share": [0.15, 0.25, 0.15, 0.25],
            },
            "body-fat-goal-just-under-700": {"goal_body_fat": [72.8, 72.8]},
            "body-fat-goal-just-over-700": {"goal_body_fat": [72.9, 72.9]},
            "too-little-lean-mass-for-the-share": {"lean_kg": [18] * 4},
            "body-fat-never-changes": {"lean_kg": [72] * 4, "lean_share": [0.8] * 4}
            | {"goal_body_fat": [30, 30]},
            # The first part should be 0, but rounding leaves 7e-15.
            "body-fat-never-changes-but-for-rounding": {
                "goal_body_fat": [42, 42],
                "lean_kg": [52.2] * 4,
                "lean_share": [0.58] * 4,
            },
            "gaining-mostly-lean-weight": {
                "weight_kg": [60],
                "lean_kg": [45] * 4,
                "lean_share": [0.9, 0.95, 0.9, 0.95],
            },
            "lean-share-on-both-sides-of-the-goal": {
                "weight_kg": [60],
                "lean_kg": [45] * 4,
                "lean_share": [0.6, 0.95, 0.6, 0.95],
            },
            "only-a-body-fat-goal-never-reached": {
                "goal_weight_kg": [NAN],
                "goal_bmi": [NAN],
                "goal_body_fat": [75, 75],
                "lean_share": [0.25] * 4,
            },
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
            "three-weeks-after-a-break": rest((-34, -21)),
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
            "maintenance-given-for-later": given((7, 2)),
            "maintenance-then-a-break": rest((-35, -22))
            | given((-100, 1), (-70, 2), (-49, 1)),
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
            "new-rate-six-days-later": {
                "saved_start": [TODAY - 6],
                "saved_since": [TODAY - 6],
                "rate": [0.75],
            },
            "same-day": {"saved_start": [TODAY], "saved_since": [TODAY]},
            "three-weeks-later": {
                "saved_start": [TODAY - 21],
                "saved_since": [TODAY - 21],
            },
            "new-phase-midweek": midweek | {"phase": [3]},
            "new-rate-midweek": midweek | {"rate": [0.75]},
            "a-week-later-but-given-again-since": {"saved_since": [TODAY - 3]},
            "new-bulking-rate-midweek": midweek
            | {"phase": [3], "saved_phase": [3], "rate": [0.75]},
            "new-floor-midweek": midweek | {"calorie_floor": [1600]},
            "new-floor-midweek-in-maintenance": midweek
            | maintenance
            | {"calorie_floor": [1600]},
            "no-floor-in-maintenance": midweek
            | maintenance
            | {"calorie_floor": [NAN], "saved_floor": [NAN]},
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

    def one_day_a_week(place: int) -> Numbers:
        """Four weeks to yesterday with only this day of each unlogged, from 0 to 6."""
        return {
            "first_day": [TODAY - 28],
            "unlogged_kcal": [400 if n % 7 == place else 0 for n in range(28)],
            "kcal": [NAN if n % 7 == place else 2000 for n in range(28)],
        }

    def given(start: int) -> Numbers:
        return {"given_start": [TODAY + start], "given_since": [TODAY + start]}

    usual: Numbers = {
        "given_start": [],
        "given_since": [],
        "start": [TODAY],
        "since": [TODAY],
    }
    who = "eats-more-on-weekends-without-logging"
    logged = PEOPLE[who]
    real: Numbers = {
        "first_day": [TODAY - 70],
        "unlogged_kcal": tl_follow(Inputs(logged | SETTINGS))["unlogged_kcal"][-70:],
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
            "only-yesterday-and-the-same-day-each-week": one_day_a_week(6),
            "only-7-days-ago-and-the-same-day-each-week": one_day_a_week(0),
            "nothing-logged-last-week": {
                "kcal": [2000, 2000, 2000, 2000, 2000, NAN, NAN] * 3 + [NAN] * 7
            },
            "mentioned-4-weeks-ago": weekends(*[400] * 8) | given(-28),
            "mentioned-29-days-ago": weekends(*[400] * 9) | given(-29),
            "mentioned-29-days-ago-then-given-again": weekends(*[400] * 9)
            | {"given_start": [TODAY - 29], "given_since": [TODAY - 26]},
            "mentioned-two-weeks-ago-but-not-last-week": weekends(*[400] * 6)
            | {
                "kcal": [
                    NAN if n % 7 >= 5 or 28 <= n < 35 else 2000 for n in range(42)
                ],
                "given_start": [TODAY - 14, TODAY - 7],
                "given_since": [TODAY - 14, TODAY - 7],
            },
            "mentioned-when-last-week-was-given-again": one_day_a_week(2)
            | {"given_start": [TODAY - 7], "given_since": [TODAY - 4]},
            "unlogged-today-but-not-last-week": {
                "unlogged_kcal": [0, 0, 0, 0, 0, 400, 400] * 3 + [0] * 7 + [400],
                "kcal": [2000, 2000, 2000, 2000, 2000, NAN, NAN] * 3
                + [2000] * 7
                + [NAN],
            },
            "only-true-since-given-again-midweek": {
                "start": [TODAY - 3],
                "given_start": [TODAY - 3],
                "given_since": [TODAY - 3],
            },
            "one-big-day-each-weekend": {
                "unlogged_kcal": [0, 0, 0, 0, 0, 250, 330] * 4
            },
            # After a week with no food logged, there's no guess at what they ate.
            "logged-nothing-for-10-days": {
                "unlogged_kcal": [0] * 5
                + [400] * 7
                + [0] * 7
                + [400, 400]
                + [0] * 5
                + [400, 400],
                "kcal": [2000] * 5
                + [NAN] * 10
                + [2000] * 4
                + [NAN, NAN]
                + [2000] * 5
                + [NAN, NAN],
            },
            "mentioned-5-weeks-ago": weekends(*[400] * 9) | given(-35),
            "not-true-last-week": weekends(200, 400, 400, 400, 400) | given(-7),
            "given-again-midweek": weekends(400, 400, 400, 400, 400)
            | {
                "start": [TODAY - 3],
                "given_start": [TODAY - 3],
                "given_since": [TODAY - 3],
            },
        },
        refused={"calories-below-0": {"kcal": [-1] * 28}},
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
            "stops-logging-everything": last_weeks("stops-logging-everything", 100)
            | first,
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
            "maintenance-with-a-rate-left-over": first | {"phase": [2]},
            "maintenance-under-the-floor": first
            | {"phase": [2], "calorie_floor": [2600]},
            "bulking": first | {"phase": [3], "calorie_floor": [NAN]},
            "bulking-under-the-floor": first | {"phase": [3], "calorie_floor": [3200]},
            "cap-on-a-rise": before((-7, 1700, 1)),
            "cap-after-13-days": before((-13, 2400, 1)),
            "cap-after-two-weeks": before((-14, 2400, 1)),
            "cap-from-the-latest-week": before((-21, 2600, 1), (-7, 2100, 1)),
            "cap-with-a-later-week-given": before((-7, 2300, 1), (7, 1900, 1)),
            "no-cap-from-before-maintenance": before((-14, 2600, 1), (-7, 2500, 2)),
            "cap-over-the-floor": {"calorie_floor": [2100]},
            "cap-over-results": lost(2) | {"kcal": [2100] * 28 + [NAN]},
            "no-cap-after-another-phase": before((-7, 2300, 2)),
            "results": first | lost(2),
            "results-just-under-the-rate": first | lost(1.63),
            "just-too-slow-for-results": first | lost(1.61),
            "just-too-slow-for-too-fast": first | lost(2.15),
            "too-fast": first | lost(2.2),
            "far-too-fast": first | lost(4),
            "far-too-fast-with-a-week-before": lost(4) | before((-7, 2200, 1)),
            "too-fast-but-capped": lost(4) | before((-7, 2100, 1)),
            "too-fast-after-half-a-calorie": first
            | lost(2.2)
            | {"kcal": [2300, 2301] * 14 + [NAN]},
            "results-the-same-as-the-target": first
            | lost(2)
            | {"kcal": [2005] * 28 + [NAN]},
            "floor-the-same-as-the-target": first | {"calorie_floor": [2005]},
            "steady-water": first | lost(2) | {"food_water_kg": [-0.8] * 29},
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
            "last-weighed-yesterday": first
            | lost(2)
            | {"first_day": [TODAY - 29], "kcal": [1800] + [2300] * 27 + [NAN]},
            "last-weighed-yesterday-then-ate-a-lot": first
            | lost(2)
            | {"first_day": [TODAY - 29], "kcal": [1800] + [2300] * 27 + [5000]},
            "last-weighed-a-week-ago": first
            | lost(2)
            | {"first_day": [TODAY - 35], "kcal": [1800] * 14 + [2300] * 14 + [NAN]},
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
            "given-again-two-weeks-after-another": before((-14, 2400, 1), (-6, 2300, 1))
            | {"start": [TODAY - 6], "replaces": [2300] * 7},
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
    path.write_text("".join(f"{part}\n\n" for part in (ABOUT.rstrip(), *cases())))


if __name__ == "__main__":
    typer.run(main)
