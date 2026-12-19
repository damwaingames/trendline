"""How entries read to a person, on the command line and in the app."""

from trendline.entries import BodyFat, Entry, Food, Measurements, WeighIn
from trendline.profile import KG_PER, Profile

NUTRIENTS = [name for name in Food.model_fields if name.endswith("_g")]
LENGTHS = [name for name in Measurements.model_fields if name.endswith("_cm")]


def ends(low: float, high: float) -> str:
    return f"{low:g}" if low == high else f"{low:g}-{high:g}"


def label(name: str) -> str:
    """A field's name as words: left_calf_cm is Left calf."""
    words = name.removesuffix("_cm").removesuffix("_kg").removesuffix("_g")
    return words.replace("_", " ").capitalize()


def source(fat: BodyFat) -> str:
    name = {"dexa": "DEXA", "eye": "estimate", "scale": "scale"}[fat.method]
    return f"{name}, {fat.device}" if fat.device else name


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
