"""What to ask before saving entries that look like typos."""

import datetime as dt
from collections.abc import Iterable

from trendline.entries import Entry, Food, WeighIn
from trendline.model import Settings, follow, formula_tdee
from trendline.profile import KG_PER
from trendline.records import Records

# How many standard deviations a weigh-in can be from what the trend expected. Made-up
# people with no typos get asked about once in 1,700 weigh-ins.
ASK_SD = 4
# It's the same for everyone, and far more than a day's food. So it only ever asks
# about typing, such as an extra zero, and not about how much someone ate.
ASK_KCAL = 10_000


def questions(records: Records, entries: Iterable[Entry]) -> list[str]:
    asked = []
    for entry in entries:
        match entry:
            case WeighIn(weight_kg=float(kg)):
                asked.append(_far_weight(records, entry.date, kg))
            case Food(kcal=float(kcal)) if kcal > ASK_KCAL:
                asked.append(
                    f"Save {kcal:g} kcal? Check it doesn't have an extra digit."
                )
    return [question for question in asked if question]


def _far_weight(records: Records, day: dt.date, kg: float) -> str:
    """A question if the weigh-in is far from what the trend expected."""
    weights = {then: was for then, was in records.weights.items() if then < day}
    weights[day] = kg
    guess = formula_tdee(records.profile, weights[min(weights)])
    *_, (now, miss) = follow(weights, records.calories, guess, Settings())
    if not miss or miss.sds <= ASK_SD:
        return ""
    unit = records.profile.weight_unit
    shown, expected, gap = (
        round(value / KG_PER[unit], 1) for value in (kg, kg - miss.kg, abs(miss.kg))
    )
    way = "above" if miss.kg > 0 else "below"
    question = (
        f"Save {shown:g} {unit}? It's {gap:g} {unit} {way} the "
        f"{expected:g} {unit} your trend expected."
    )
    if now.set_aside:
        question += (
            " The trend will set it aside unless your next weigh-in agrees with it."
        )
    return question
