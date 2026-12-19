import datetime as dt
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import platformdirs
import typer

from trendline import files
from trendline.entries import (
    BodyFat,
    Entry,
    Food,
    Measurements,
    WeighIn,
    explain,
    number,
    percent_range,
)
from trendline.files import FileProblem, Unsourced
from trendline.model import estimates, formula_tdee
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

SUFFIXES = {
    "%": "body_fat",
    "p": "protein_g",
    "f": "fat_g",
    "c": "carbs_g",
    "fi": "fibre_g",
}
NUTRIENTS = [name for name in Food.model_fields if name.endswith("_g")]
METHODS = ("scale", "dexa", "eye", "skip")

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
    except (NewerData, FileProblem) as error:
        typer.echo(error, err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        raise typer.BadParameter(explain(error)) from None


def read_values(
    values: list[str], plain: list[str], optional: tuple[str, ...]
) -> dict[str, float]:
    """Plain numbers fill `plain` in order. The rest say what they are with a suffix."""
    found: dict[str, float] = {}
    unnamed = iter(plain)
    for value in values:
        suffix = next((end for end in SUFFIXES if value.lower().endswith(end)), "")
        name = SUFFIXES.get(suffix)
        if name is None:
            name = next(unnamed, None)
            if name is None:
                raise typer.BadParameter(f"{value!r} is one plain number too many")
        elif name not in optional:
            raise typer.BadParameter(f"{value!r} doesn't belong in this command")
        else:
            value = value[: -len(suffix)]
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
            parts = [(entry.kcal, " kcal")]
            for name in NUTRIENTS:
                parts.append((getattr(entry, name), f"g {name.removesuffix('_g')}"))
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
    """Weight and body fat belong to `weighed`, calories and nutrients to `eaten`."""
    plain: list[str] = []
    optional: tuple[str, ...] = ()
    if weighed:
        plain.append("weight")
        optional += ("body_fat",)
    if eaten:
        plain.append("kcal")
        optional += tuple(NUTRIENTS)

    with input_errors(), Store(ctx.obj) as store:
        found = read_values(values, plain, optional)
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
            nutrients = {name: found.get(name) for name in NUTRIENTS}
            entries.append(Food(date=eaten, kcal=found["kcal"], **nutrients))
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
    """Calories, macros and fibre: 2400 180p 70f 250c 35fi. Yesterday by default."""
    day = day_or(date, dt.date.today() - dt.timedelta(days=1))
    log_values(ctx, values, eaten=day)


@log.command("all")
def log_all(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """This morning's weight, then yesterday's calories: 90.1 30% 2400 180p 70f 250c.

    Body fat, macros and fibre (35fi) can go anywhere. With --date, food goes on the day before it.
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
            with input_errors():
                cm = number(text) * CM_PER[unit]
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


def choose(question: str, options: tuple[str, ...]) -> str:
    def check(text: str) -> str:
        if text.strip().lower() not in options:
            raise typer.BadParameter(f"choose one of {', '.join(options)}")
        return text.strip().lower()

    return typer.prompt(f"{question} ({', '.join(options)})", value_proc=check)


def ask_sources(readings: list[Unsourced], scale: str) -> list[BodyFat]:
    """Ask where body fat readings came from, one run of dates at a time."""
    typer.echo(
        f"{len(readings)} body fat readings, {readings[0].date} to {readings[-1].date}, "
        "don't say where they came from."
    )
    sourced = []
    while readings:
        first, last = readings[0].date, readings[-1].date
        method = choose(f"From {first}, what were they?", METHODS)
        device = ""
        if method == "scale":
            device = typer.prompt("Which scale, and which mode?", default=scale)

        def until(text: str, first: dt.date = first) -> dt.date:
            try:
                day = dt.date.fromisoformat(text)
            except ValueError:
                raise typer.BadParameter("give a date like 2026-01-31") from None
            if day < first:
                raise typer.BadParameter(f"that's before {first}")
            return day

        end = typer.prompt("Until when?", default=str(last), value_proc=until)
        if method != "skip":
            sourced += [
                BodyFat.model_validate(
                    reading._asdict() | {"method": method, "device": device}
                )
                for reading in readings
                if reading.date <= end
            ]
        readings = [reading for reading in readings if reading.date > end]
    return sourced


@app.command("trend")
def show_trend(ctx: typer.Context) -> None:
    """Your trend weight and TDEE, from your own weigh-ins and calories."""
    with input_errors(), Store(ctx.obj) as store:
        weights, calories = store.weights(), store.calories()
        if not weights:
            typer.echo("Log a weight first, with trendline log weight.", err=True)
            raise typer.Exit(1)
        profile = store.profile()
        unit = profile.weight_unit
        guess = formula_tdee(profile, weights[min(weights)])
        now = estimates(weights, calories, guess)[-1]
        typer.echo(
            f"Trend weight on {now.date}: {now.weight_kg / KG_PER[unit]:.1f} {unit}"
        )
        if guess is None and not calories:
            typer.echo(
                "For a TDEE, log some calories. For a starting guess, use trendline "
                "profile to set your height, age, activity and formula."
            )
            return
        low, high = now.tdee_range
        typer.echo(f"TDEE: {now.tdee:.0f} kcal ({low:.0f} to {high:.0f})")
        if now.mostly_guess:
            typer.echo("This is still mostly a guess. It needs more days of data.")


@app.command("import")
def import_file(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Add entries from a MacroFactor export, a tracker spreadsheet or a CSV file."""
    with input_errors(), Store(ctx.obj) as store:
        entries, unsourced = files.read(path)
        known = {(fat.date, fat.low, fat.high) for fat in store.all(BodyFat)}
        if unsourced := [reading for reading in unsourced if reading not in known]:
            entries += ask_sources(unsourced, store.profile().scale)

        if len({entry.key for entry in entries}) < len(entries):
            raise FileProblem(
                "Two body fat readings on one day would have the same source. "
                "Nothing was saved."
            )

        added, updated, replacements = [], {}, {}
        for entry in entries:
            old = store.find(entry)
            if old is None:
                added.append(entry)
                continue
            filled, replaced = old.onto(entry), entry.onto(old)
            if filled != old:
                updated[entry.key] = filled
            if replaced != filled:
                replacements[entry.key] = replaced
        if replacements:
            days = sorted({str(entry.date) for entry in replacements.values()})
            typer.echo(
                f"{len(replacements)} saved entries differ from the file, "
                f"on {', '.join(days[:5])}"
                + (f" and {len(days) - 5} more days" if len(days) > 5 else "")
            )
            question = "Replace them with the file's, or keep yours?"
            if choose(question, ("replace", "keep")) == "replace":
                updated |= replacements
        store.save(*added, *updated.values())
        typer.echo(
            f"Added {len(added)}, updated {len(updated)}, "
            f"left {len(entries) - len(added) - len(updated)} as they were."
        )


@app.command("export")
def export_file(
    ctx: typer.Context, path: Annotated[Path, typer.Argument(dir_okay=False)]
) -> None:
    """Write every entry to a CSV file that import can read. Settings aren't included."""
    with input_errors(), Store(ctx.obj) as store:
        if path.exists():
            typer.confirm(f"{path} already exists. Overwrite it?", abort=True)
        entries = [
            entry
            for kind in (WeighIn, BodyFat, Food, Measurements)
            for entry in store.all(kind)
        ]
        files.write(path, entries)
        typer.echo(f"Wrote {len(entries)} entries to {path}")
