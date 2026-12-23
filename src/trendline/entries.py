"""The raw records a person logs. Always metric, whatever units they type."""

import datetime as dt
from contextlib import suppress
from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)


def number(text: object) -> float:
    try:
        return float(str(text))
    except ValueError:
        raise ValueError(f"can't read {str(text)!r} as a number") from None


def number_range(text: str) -> tuple[float, float]:
    """Both ends of '20-25', or the same number twice for '20'."""
    low, _, high = text.partition("-")
    return number(low), number(high or low)


def percent_range(text: str) -> tuple[float, float]:
    return number_range(text.replace("%", ""))


def explain(error: ValueError) -> str:
    if not isinstance(error, ValidationError):
        return str(error)
    first = error.errors()[0]
    name = " ".join(str(part) for part in first["loc"])
    return f"{name}: {first['msg']}" if name else first["msg"]


def read_date(text: str) -> dt.date:
    """Only a date written in full. Python also reads 20260131 and 2026-W05-6."""
    text = text.strip()
    with suppress(ValueError):
        day = dt.date.fromisoformat(text)
        if str(day) == text:
            return day
    raise ValueError(f"Give a date like 2026-01-31, not {text!r}.")


def not_too_old(day: dt.date) -> dt.date:
    """Refuse mistyped years, like 0226.

    The trend covers every day since the first weigh-in, so one that old would make it
    very slow. In Excel, a small number in a date cell is a date in the early 1900s.
    """
    if day.year < 1950:
        raise ValueError(f"{day} is too long ago. Check the year.")
    return day


def over(what: str, value: float, most: float) -> str:
    """What to say about a value that's more than trendline-core can use, if it is."""
    if value > most:
        return f"{what}: {value:,.10g} is over the most it can be, {most:,}"
    return ""


def not_over(what: str, value: float, most: float) -> float:
    """Refuse more than trendline-core can use.

    Like `possible_date`, this is only for what's typed or imported. Anything saved
    before there was a limit still has to open.
    """
    if problem := over(what, value, most):
        raise ValueError(problem)
    return value


def possible_date(day: dt.date) -> dt.date:
    if day > dt.date.today():
        raise ValueError(f"{day} is in the future")
    return not_too_old(day)


Amount = Annotated[float, Field(ge=0)]
MAX_KCAL = 1_000_000
Percent = Annotated[float, Field(gt=0, lt=100)]
Length = Annotated[float, Field(gt=0, lt=500)]
MAX_KG = 700
Weight = Annotated[float, Field(gt=0, lt=MAX_KG)]


class Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    table: ClassVar[str]
    keys: ClassVar[tuple[str, ...]] = ("date",)

    # A saved one can be from tomorrow, after flying west over the date line, say. So
    # `possible_date` is only for dates that are typed or imported.
    date: dt.date

    @property
    def key(self) -> tuple:
        """What makes this the same entry as another: saving replaces a match."""
        return self.table, *(getattr(self, name) for name in self.keys)

    @property
    def empty(self) -> bool:
        names = type(self).model_fields.keys() - set(self.keys)
        return all(getattr(self, name) is None for name in names)

    def onto(self, existing: Self) -> Self:
        """The existing entry, with this one's values replacing its own."""
        return existing.model_copy(update=self.model_dump(exclude_none=True))


class WeighIn(Entry):
    table = "weigh_in"

    weight_kg: Weight | None = None


class BodyFat(Entry):
    table = "body_fat"
    keys = ("date", "method", "device")

    method: Literal["dexa", "eye", "scale"]
    device: str = ""
    low: Percent | None = None
    high: Percent | None = None

    @property
    def span(self) -> tuple[float, float] | None:
        """Both ends, unless the reading is empty."""
        if self.low is None or self.high is None:
            return None
        return self.low, self.high

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.span and self.span[0] > self.span[1]:
            raise ValueError("the low end of the range is above the high end")
        return self


class Food(Entry):
    table = "food"

    kcal: Amount | None = None
    protein_g: Amount | None = None
    fat_g: Amount | None = None
    carbs_g: Amount | None = None
    fibre_g: Amount | None = None


class Measurements(Entry):
    table = "measurements"

    waist_cm: Length | None = None
    hip_cm: Length | None = None
    abdomen_cm: Length | None = None
    neck_cm: Length | None = None
    shoulders_cm: Length | None = None
    chest_cm: Length | None = None
    underbust_cm: Length | None = None
    left_upper_arm_cm: Length | None = None
    right_upper_arm_cm: Length | None = None
    left_forearm_cm: Length | None = None
    right_forearm_cm: Length | None = None
    left_wrist_cm: Length | None = None
    right_wrist_cm: Length | None = None
    left_thigh_cm: Length | None = None
    right_thigh_cm: Length | None = None
    left_calf_cm: Length | None = None
    right_calf_cm: Length | None = None
    left_ankle_cm: Length | None = None
    right_ankle_cm: Length | None = None


KINDS: tuple[type[Entry], ...] = (WeighIn, BodyFat, Food, Measurements)
