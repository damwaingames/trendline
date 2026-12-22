"""How entries read to a person, on the command line and in the app."""

import datetime as dt

from trendline.entries import BodyFat, Entry, Food, Measurements, WeighIn
from trendline.profile import CM_PER, KG_PER, Profile
lazy from trendline.week import Far

# Mark a weigh-in that the trend set aside, in the log and on graphs. On a graph,
# an arrow means it's past the top or bottom.
ASIDE, ABOVE, BELOW = "×", "↑", "↓"
NUTRIENTS = [name for name in Food.model_fields if name.endswith("_g")]
SOURCES = {"dexa": "DEXA", "eye": "estimate", "scale": "scale"}
# What the log command calls each one.
SHORT = {"protein_g": "p", "fat_g": "f", "carbs_g": "c", "fibre_g": "fi"}
LENGTHS = [name for name in Measurements.model_fields if name.endswith("_cm")]


def date_of(day: dt.date) -> str:
    return f"{day.day} {day:%b %Y}"


def short_date(day: dt.date) -> str:
    """Mon 10 Aug, with the year if it isn't this one."""
    year = "" if day.year == dt.date.today().year else f" {day.year}"
    return f"{day:%a} {day.day} {day:%b}{year}"


def ends(low: float, high: float) -> str:
    return f"{low:g}" if low == high else f"{low:g}-{high:g}"


def label(name: str) -> str:
    """A field's name as words: left_calf_cm is Left calf."""
    words = name.removesuffix("_cm").removesuffix("_kg").removesuffix("_g")
    return words.replace("_", " ").capitalize()


def source(fat: BodyFat) -> str:
    name = SOURCES[fat.method]
    return f"{name}, {fat.device}" if fat.device else name


def wanted(profile: Profile) -> str:
    """The body fat to log when there's none to work from."""
    if profile.scale_body_fat:
        return "a DEXA, an estimate or a scale reading"
    return "a DEXA or an estimate"


def describe_day(
    entries: list[Entry], profile: Profile, set_aside: bool = False
) -> list[str]:
    """A day's weight, food, whether it has measurements, and body fat, kept short.

    A weight that the trend set aside is marked.
    """
    sources = SOURCES | {"eye": "est"}
    weight, fat, food, measured = "", [], [], ""
    for entry in entries:
        match entry:
            case WeighIn(weight_kg=float(kg)):
                weight = f"{round(kg / KG_PER[profile.weight_unit], 2):g}"
                if set_aside:
                    weight += ASIDE
            case BodyFat(low=float(low), high=float(high)):
                fat.append(f"{ends(low, high)} {sources[entry.method]}")
            case Food():
                amounts = {"kcal": ""} | SHORT
                for name, unit in amounts.items():
                    if (value := getattr(entry, name)) is not None:
                        food.append(f"{value:.0f}{unit}")
            case Measurements():
                measured = "✓"
    return [weight, " ".join(food), measured, " ".join(fat)]


def describe(entry: Entry, profile: Profile) -> str:
    match entry:
        case WeighIn(weight_kg=float(kg)):
            shown = round(kg / KG_PER[profile.weight_unit], 2)
            return f"{shown:g} {profile.weight_unit}"
        case BodyFat(low=float(low), high=float(high)):
            return f"{ends(low, high)}% body fat ({source(entry)})"
        case Food():
            parts = [(entry.kcal, " kcal")]
            for name in NUTRIENTS:
                parts.append((getattr(entry, name), f"g {name.removesuffix('_g')}"))
            return ", ".join(
                f"{value:g}{unit}" for value, unit in parts if value is not None
            )
    return "measurements"


def save_far_weight(far: Far, profile: Profile) -> str:
    """Whether to save a weigh-in that's far from what the trend expected."""
    unit = profile.weight_unit
    shown, expected, gap = (
        round(value / KG_PER[unit], 1)
        for value in (far.kg, far.expected_kg, far.kg - far.expected_kg)
    )
    way = "above" if gap > 0 else "below"
    question = (
        f"Save {shown:g} {unit}? It's {abs(gap):g} {unit} {way} the "
        f"{expected:g} {unit} your trend expected."
    )
    if far.set_aside:
        question += (
            " The trend will set it aside unless your next weigh-in agrees with it."
        )
    return question


def save_high_calories(kcal: float) -> str:
    """Whether to save a day's calories that look like a typo."""
    return f"Save {kcal:g} kcal? Check it doesn't have an extra digit."


def describe_fully(entry: Entry, profile: Profile) -> str:
    """With each measurement, which `describe` leaves out."""
    if not isinstance(entry, Measurements):
        return describe(entry, profile)
    unit = profile.measurement_unit
    taken = [
        f"{label(name).lower()} {round(cm / CM_PER[unit], 2):g} {unit}"
        for name in LENGTHS
        if (cm := getattr(entry, name)) is not None
    ]
    return f"measurements ({', '.join(taken)})"
