from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from trendline.entries import Amount, Length, Percent, Weight, number
from trendline.sizes import (
    BraSystem,
    DressSystem,
    JacketSystem,
    ShirtSystem,
    TrouserSystem,
)

WeightUnit = Literal["kg", "lb"]
LengthUnit = Literal["cm", "in"]
Formula = Literal["higher", "midway", "lower"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Phase = Literal["cutting", "maintenance", "bulking"]

WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Home's widgets to begin with. The first one is large.
WIDGETS = ("weight", "tdee", "kcal", "protein_g", "fat_g", "carbs_g", "fibre_g")
KG_PER = {"kg": 1.0, "lb": 0.45359237}
CM_PER = {"cm": 1.0, "in": 2.54}

# Clothing sizes differ from brand to brand.
GUIDE = "Only a guide: brands cut differently."

HELP = {
    "scale": "Your scale and its mode. A new name here starts a new section in the "
    "scale report, so change it after a reset or a change of mode. To rename past "
    "readings too, press R on Body or use trendline scales rename.",
    "scale_body_fat": "Uses your scale's last 7 days for macros and goals, until you log a "
    "DEXA or an estimate. Home scales vary a lot.",
    "activity": "1.2 for mostly sitting, up to 1.9 for very active. Only for the "
    "starting TDEE.",
    "formula": "Which starting TDEE guess to use. Only matters for the first weeks.",
    "rate": "% of body weight a week.",
    "lean_loss": "% of weight lost or gained assumed to be lean, such as 15-25.",
    "protein": "Grams a day per kg of fat-free mass: 1.8 or 1.4-2.0.",
    "fat_floor": "The least fat a day, in grams per kg of fat-free mass. The usual "
    "advice is partly about your body making its own sex hormones, so it can be lower "
    "if yours come from medication.",
    "fibre": "Grams a day to aim for. Without one, home shows no target.",
    "dress_size": f"Shown on Body, worked out from chest, waist and hip. {GUIDE}",
    "bra_size": f"Shown on Body, worked out from underbust and chest. {GUIDE}",
    "trouser_size": f"Shown on Body, worked out from waist. {GUIDE}",
    "shirt_size": f"Shown on Body, worked out from neck. {GUIDE}",
    "jacket_size": f"Shown on Body, worked out from chest. {GUIDE}",
}


def in_units(text: str, sizes: dict[str, float], default: str) -> float:
    """'170cm' or '67in' in the first unit's terms. No unit means the default one."""
    for unit, size in sizes.items():
        if text.endswith(unit):
            return number(text.removesuffix(unit)) * size
    return number(text) * sizes[default]


def _ordered(span: tuple[float, float]) -> tuple[float, float]:
    if span[0] > span[1]:
        raise ValueError("the low end of the range is above the high end")
    return span


PercentRange = Annotated[tuple[Percent, Percent], AfterValidator(_ordered)]
Positive = Annotated[float, Field(gt=0)]
PerKg = Annotated[tuple[Positive, Positive], AfterValidator(_ordered)]


class Profile(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    age: Positive | None = None
    height_cm: Length | None = None
    weight_unit: WeightUnit = "kg"
    measurement_unit: LengthUnit = "cm"
    scale: str = ""
    # Whether its readings count when there's no DEXA or estimate.
    scale_body_fat: bool = True
    activity: Positive | None = None
    formula: Formula | None = None
    phase: Phase | None = None
    rate: Positive | None = None
    calorie_floor: Positive | None = None
    goal_weight_kg: Weight | None = None
    goal_bmi: Positive | None = None
    goal_body_fat: PercentRange | None = None
    lean_loss: PercentRange = (15, 25)
    protein: PerKg = (1.8, 1.8)
    fat_floor: Amount = 0.6
    # Grams a day.
    fibre: Positive | None = None
    # Extra kcal for each type of day, and the type each weekday usually is.
    day_types: dict[str, Amount] = {}
    usual_week: dict[Weekday, str] = {}
    widgets: tuple[str, ...] = WIDGETS
    # The size system for each garment on the Body screen.
    dress_size: Literal["off"] | DressSystem = "off"
    bra_size: Literal["off"] | BraSystem = "off"
    trouser_size: Literal["off"] | TrouserSystem = "off"
    shirt_size: Literal["off"] | ShirtSystem = "off"
    jacket_size: Literal["off"] | JacketSystem = "off"

    @model_validator(mode="before")
    @classmethod
    def _one_setting_for_sizes(cls, data: object) -> object:
        """Saved before each garment had its own setting, sizes turned on UK for both."""
        if isinstance(data, dict) and "sizes" in data:
            data = dict(data)
            if data.pop("sizes"):
                data.setdefault("dress_size", "UK")
                data.setdefault("bra_size", "UK")
        return data
