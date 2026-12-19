import datetime as dt
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import platformdirs
import typer
from pydantic import ValidationError

from trendline.entries import BodyFat, Entry, Food, Measurements, WeighIn
from trendline.profile import (
    CM_PER,
    KG_PER,
    Formula,
    LengthUnit,
    Phase,
    Profile,
    WeightUnit,
)
from trendline.store import NewerData, Store

app = typer.Typer(no_args_is_help=True)
log = typer.Typer(no_args_is_help=True, help="Log a day's numbers.")
app.add_typer(log, name="log")

SUFFIXES = {"%": "body_fat", "p": "protein_g", "f": "fat_g", "c": "carbs_g"}
MACROS = ("protein_g", "fat_g", "carbs_g")

DATA_DIR = platformdirs.user_data_path("trendline", appauthor=False)
DataDir = Annotated[
    Path,
    typer.Option(envvar="TRENDLINE_DATA_DIR", help="Where your data is kept."),
]
Date = Annotated[
    dt.datetime | None,
    typer.Option(
        "--date", formats=["%Y-%m-%d"], help="The entry's date, such as 2026-01-31."
    ),
]


@app.callback()
def main(
    ctx: typer.Context,
    data_dir: DataDir = DATA_DIR,
) -> None:
    """Trend weight, TDEE and weekly targets worked out from your own data."""
    ctx.obj = data_dir


@contextmanager
def input_errors() -> Generator[None]:
    """Show rejected values and unreadable data as plain errors, not tracebacks."""
    try:
        yield
    except NewerData as error:
        typer.echo(error, err=True)
        raise typer.Exit(1) from None
    except ValidationError as error:
        first = error.errors()[0]
        name = " ".join(str(part) for part in first["loc"])
        raise typer.BadParameter(
            f"{name}: {first['msg']}" if name else first["msg"]
        ) from None


def number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise typer.BadParameter(f"can't read {text!r} as a number") from None


def read_values(
    values: list[str], plain: list[str], optional: tuple[str, ...]
) -> dict[str, float]:
    """Plain numbers fill `plain` in order. The rest say what they are with a suffix."""
    found: dict[str, float] = {}
    unnamed = iter(plain)
    for value in values:
        name = SUFFIXES.get(value[-1:].lower())
        if name is None:
            name = next(unnamed, None)
            if name is None:
                raise typer.BadParameter(f"{value!r} is one plain number too many")
        elif name not in optional:
            raise typer.BadParameter(f"{value!r} doesn't belong in this command")
        else:
            value = value[:-1]
        if name in found:
            raise typer.BadParameter(f"{name} is given twice")
        found[name] = number(value)
    if missing := next(unnamed, None):
        raise typer.BadParameter(f"{missing} is missing")
    return found


def describe(entry: Entry, profile: Profile) -> str:
    match entry:
        case WeighIn(weight_kg=float(kg)):
            shown = round(kg / KG_PER[profile.weight_unit], 2)
            return f"{shown:g} {profile.weight_unit}"
        case BodyFat(low=float(low)):
            return f"{low:g}% body fat"
        case Food():
            parts = [(entry.kcal, " kcal"), (entry.protein_g, "g protein")]
            parts += [(entry.fat_g, "g fat"), (entry.carbs_g, "g carbs")]
            return ", ".join(
                f"{value:g}{unit}" for value, unit in parts if value is not None
            )
    return "measurements"


def record(store: Store, profile: Profile, entries: list[Entry]) -> None:
    merged = []
    clash = False
    for entry in entries:
        if old := store.find(entry):
            clash = True
            entry = entry.onto(old)
            typer.echo(
                f"{entry.date} already has {describe(old, profile)}. "
                f"This would make it {describe(entry, profile)}."
            )
        merged.append(entry)
    if clash:
        typer.confirm("Replace?", abort=True)
    store.save(*merged)
    for entry in merged:
        typer.echo(f"Saved for {entry.date}: {describe(entry, profile)}")


def log_values(
    ctx: typer.Context,
    values: list[str],
    weighed: dt.date | None = None,
    eaten: dt.date | None = None,
) -> None:
    """Weight and body fat belong to `weighed`, calories and macros to `eaten`."""
    plain: list[str] = []
    optional: tuple[str, ...] = ()
    if weighed:
        plain.append("weight")
        optional += ("body_fat",)
    if eaten:
        plain.append("kcal")
        optional += MACROS
    found = read_values(values, plain, optional)

    with input_errors(), Store(ctx.obj) as store:
        profile = store.profile()
        entries: list[Entry] = []
        if weighed:
            kg = found["weight"] * KG_PER[profile.weight_unit]
            entries.append(WeighIn(date=weighed, weight_kg=kg))
            if "body_fat" in found:
                fat = found["body_fat"]
                entries.append(
                    BodyFat(
                        date=weighed,
                        method="scale",
                        device=profile.scale,
                        low=fat,
                        high=fat,
                    )
                )
        if eaten:
            macros = {name: found.get(name) for name in MACROS}
            entries.append(Food(date=eaten, kcal=found["kcal"], **macros))
        if weighed and eaten and found["kcal"] < found["weight"]:
            typer.confirm(
                f"That's a weight of {found['weight']:g} {profile.weight_unit} and "
                f"{found['kcal']:g} kcal. Weight goes first. Is that right?",
                abort=True,
            )
        record(store, profile, entries)


def day_or(date: dt.datetime | None, default: dt.date) -> dt.date:
    return date.date() if date else default


@log.command("weight")
def log_weight(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """Weight, and body fat if you have it: 90.1 30%. Today unless you give a date."""
    day = day_or(date, dt.date.today())
    log_values(ctx, values, weighed=day)


@log.command("food")
def log_food(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """Calories and macros: 2400 180p 70f 250c. Yesterday unless you give a date."""
    day = day_or(date, dt.date.today() - dt.timedelta(days=1))
    log_values(ctx, values, eaten=day)


@log.command("all")
def log_all(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """This morning's weight, then yesterday's calories: 90.1 30% 2400 180p 70f 250c.

    Body fat and macros can go anywhere. With --date, food goes on the day before it.
    """
    day = day_or(date, dt.date.today())
    log_values(ctx, values, weighed=day, eaten=day - dt.timedelta(days=1))


@log.command("measurements")
def log_measurements(ctx: typer.Context, date: Date = None) -> None:
    """Asks for each measurement in turn. Press Enter to skip one or keep what's there."""
    with input_errors(), Store(ctx.obj) as store:
        unit = store.profile().measurement_unit
        day = day_or(date, dt.date.today())
        old = store.find(Measurements(date=day))
        if old:
            typer.confirm(f"{day} already has measurements. Change them?", abort=True)

        def read(name: str, shown: str, text: str) -> float | None:
            if text == shown:
                return None
            cm = number(text) * CM_PER[unit]
            with input_errors():
                Measurements.model_validate({"date": day, name: cm})
            return cm

        typed = {}
        for name in Measurements.model_fields:
            if name in Measurements.keys:
                continue
            current = getattr(old, name, None)
            shown = "" if current is None else f"{current / CM_PER[unit]:.2f}"
            label = name.removesuffix("_cm").replace("_", " ").capitalize()
            typed[name] = typer.prompt(
                f"{label} ({unit})",
                default=shown,
                show_default=bool(shown),
                value_proc=lambda text, name=name, shown=shown: read(name, shown, text),
            )
        if all(value is None for value in typed.values()):
            typer.echo("Nothing to save.")
            return
        new = Measurements(date=day, **typed)
        store.save(new.onto(old) if old else new)
        typer.echo(f"Saved measurements for {day}")


def percent_range(text: str) -> tuple[float, float]:
    low, _, high = text.replace("%", "").partition("-")
    return number(low), number(high or low)


def centimetres(text: str) -> float:
    for unit, cm in CM_PER.items():
        if text.endswith(unit):
            return number(text.removesuffix(unit)) * cm
    raise typer.BadParameter("give height with its unit, such as 170cm or 67in")


@app.command("profile")
def edit_profile(
    ctx: typer.Context,
    age: float | None = None,
    height: Annotated[
        str | None, typer.Option(help="With its unit: 170cm or 67in.")
    ] = None,
    weight_unit: WeightUnit | None = None,
    measurement_unit: LengthUnit | None = None,
    scale: Annotated[
        str | None,
        typer.Option(help="Your scale and its mode. Change it when either changes."),
    ] = None,
    activity: Annotated[
        float | None,
        typer.Option(
            help="1.2 for mostly sitting, up to 1.9 for very active. Only for the starting TDEE."
        ),
    ] = None,
    formula: Annotated[
        Formula | None,
        typer.Option(
            help="Which starting TDEE guess to use. Only matters for the first weeks."
        ),
    ] = None,
    phase: Phase | None = None,
    rate: Annotated[float | None, typer.Option(help="% of body weight a week.")] = None,
    calorie_floor: float | None = None,
    goal_weight: Annotated[
        str | None, typer.Option(help="In your unit, or none.")
    ] = None,
    goal_bmi: Annotated[str | None, typer.Option(help="A BMI, or none.")] = None,
    goal_body_fat: Annotated[
        str | None, typer.Option(help="Such as 20-25, or none.")
    ] = None,
    lean_loss: Annotated[
        str | None,
        typer.Option(help="% of lost weight assumed to be lean, such as 15-25."),
    ] = None,
) -> None:
    """Show your settings, or change the ones you give."""
    with input_errors(), Store(ctx.obj) as store:
        old = store.profile()
        kg = KG_PER[weight_unit or old.weight_unit]
        plain = {
            "age": age,
            "weight_unit": weight_unit,
            "measurement_unit": measurement_unit,
            "scale": scale,
            "activity": activity,
            "formula": formula,
            "phase": phase,
            "rate": rate,
            "calorie_floor": calorie_floor,
        }
        changes: dict[str, object] = {k: v for k, v in plain.items() if v is not None}
        parsed = {
            "height_cm": (height, centimetres),
            "goal_weight_kg": (goal_weight, lambda text: number(text) * kg),
            "goal_bmi": (goal_bmi, number),
            "goal_body_fat": (goal_body_fat, percent_range),
            "lean_loss": (lean_loss, percent_range),
        }
        for name, (text, parse) in parsed.items():
            if text is not None:
                clear = text == "none" and name.startswith("goal_")
                changes[name] = None if clear else parse(text)
        if changes:
            store.save_profile(Profile.model_validate(old.model_dump() | changes))
        for name, value in store.profile():
            typer.echo(f"{name}: {'not set' if value in (None, '') else value}")
