"""Reading, showing and clearing settings, for the profile command and the app."""

from typing import get_args

from pydantic import ValidationError

from trendline.describe import ends
from trendline.entries import (
    MAX_KCAL,
    not_over,
    number,
    number_range,
    over,
    percent_range,
)
from trendline.profile import (
    CM_PER,
    KG_PER,
    MOST,
    Formula,
    LengthUnit,
    Phase,
    Profile,
    WeightUnit,
    in_units,
)
from trendline.sizes import GARMENTS
from trendline.targets import rate_used

# Units come first, so the values after them are read in the new ones.
SETTINGS = {
    "weight_unit": "Weight unit",
    "measurement_unit": "Measurement unit",
    "height_cm": "Height",
    "age": "Age",
    "activity": "Activity",
    "formula": "Formula",
    "phase": "Phase",
    "rate": "Rate",
    "calorie_floor": "Calorie floor",
    "goal_weight_kg": "Goal weight",
    "goal_bmi": "Goal BMI",
    "goal_body_fat": "Goal body fat %",
    "lean_loss": "Lean share %",
    "protein": "Protein",
    "fat_floor": "Fat floor",
    "fibre": "Fibre target",
    "scale": "Scale",
    "scale_body_fat": "Use its body fat",
    "dress_size": "Dress sizes",
    "bra_size": "Bra sizes",
    "trouser_size": "Trouser sizes",
    "shirt_size": "Shirt sizes",
    "jacket_size": "Jacket sizes",
}
CHOICES = {
    "weight_unit": get_args(WeightUnit),
    "measurement_unit": get_args(LengthUnit),
    "formula": get_args(Formula),
    "phase": get_args(Phase),
    "scale_body_fat": ("on", "off"),
    **{garment.setting: ("off", *garment.charts) for garment in GARMENTS},
}


def show_setting(profile: Profile, name: str) -> str:
    match name, getattr(profile, name):
        case _, None:
            return ""
        case "height_cm", cm:
            unit = profile.measurement_unit
            return f"{round(cm / CM_PER[unit], 2):g}{unit}"
        case "goal_weight_kg", kg:
            unit = profile.weight_unit
            return f"{round(kg / KG_PER[unit], 2):g}{unit}"
        case _, bool(on):
            return "on" if on else "off"
        case _, (low, high):
            return ends(low, high)
        case _, float(value):
            return f"{value:g}"
        case _, value:
            return value


def read_setting(name: str, text: str, units: dict[str, str]) -> object:
    match name:
        case "height_cm":
            return in_units(text, CM_PER, units["measurement_unit"])
        case "goal_weight_kg":
            return in_units(text, KG_PER, units["weight_unit"])
        case "goal_body_fat" | "lean_loss":
            return percent_range(text)
        case "protein":
            return number_range(text)
        case "scale":
            return text
        case _ if name in CHOICES:
            for choice in CHOICES[name]:
                if text.casefold() == choice.casefold():
                    return choice
            raise ValueError(f"choose one of {', '.join(CHOICES[name])}")
    return number(text)


def change_settings(old: Profile, typed: dict[str, str]) -> Profile:
    """Blank or none clears a setting, or puts back its default."""
    values = old.model_dump()
    for name, title in SETTINGS.items():
        if name not in typed:
            continue
        text = typed[name].strip()
        if text.lower() in ("", "none"):
            values[name] = Profile.model_fields[name].default
        else:
            try:
                values[name] = read_setting(name, text, values)
            except ValueError as error:
                raise ValueError(f"{title}: {error}") from None
            if name in MOST:
                not_over(title, values[name], MOST[name])
    try:
        return Profile.model_validate(values)
    except ValidationError as error:
        first = error.errors()[0]
        title = SETTINGS[str(first["loc"][0])]
        raise ValueError(f"{title}: {first['msg']}") from None


def over_limits(profile: Profile, extras: dict[str, float]) -> list[str]:
    """What to say about each setting saved before there was a limit, if it's over.

    `extras` has the extra calories of each day type that's in use.
    """
    amounts = [
        (SETTINGS["rate"], rate_used(profile), MOST["rate"]),
        (SETTINGS["calorie_floor"], profile.calorie_floor, MOST["calorie_floor"]),
        *(
            (f"Extra calories for {name}", extra, MAX_KCAL)
            for name, extra in extras.items()
        ),
    ]
    problems = [over(what, value or 0, most) for what, value, most in amounts]
    return [problem for problem in problems if problem]
