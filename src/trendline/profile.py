from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from trendline.entries import Amount, Length, Percent, Weight

WeightUnit = Literal["kg", "lb"]
LengthUnit = Literal["cm", "in"]
Formula = Literal["higher", "midway", "lower"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Phase = Literal["cutting", "maintenance", "bulking"]

WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KG_PER = {"kg": 1.0, "lb": 0.45359237}
CM_PER = {"cm": 1.0, "in": 2.54}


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
    # Extra kcal for each type of day, and the type each weekday usually is.
    day_types: dict[str, Amount] = {}
    usual_week: dict[Weekday, str] = {}
