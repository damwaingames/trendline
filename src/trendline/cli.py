import datetime as dt
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import platformdirs
import typer

from trendline import files
from trendline.describe import NUTRIENTS, describe, label, source
from trendline.entries import (
    KINDS,
    BodyFat,
    Entry,
    Food,
    Measurements,
    WeighIn,
    explain,
    number,
    number_range,
    percent_range,
)
from trendline.estimate import Estimate
from trendline.files import FileProblem, Unsourced
from trendline.profile import (
    CM_PER,
    HELP,
    KG_PER,
    WEEKDAYS,
    Formula,
    LengthUnit,
    Phase,
    Profile,
    WeightUnit,
    in_units,
)
from trendline.store import NewerData, Store
from trendline.targets import (
    BREAK_DUE,
    BREAK_OVERDUE,
    MOST_CHANGE,
    Break,
    Target,
    Week,
    macro_weight,
    macros,
    week_of,
    weeks_cutting,
)
lazy from trendline.app import TrendlineApp
lazy from trendline.model import KCAL_PER_KG
lazy from trendline.week import (
    missing_for,
    past_week,
    read_trend,
    this_week,
    weight_basis,
)

app = typer.Typer()
log = typer.Typer(no_args_is_help=True, help="Log a day's numbers.")
app.add_typer(log, name="log")
breaks = typer.Typer(no_args_is_help=True, help="Plan breaks, or enter past ones.")
app.add_typer(breaks, name="breaks")
days = typer.Typer(no_args_is_help=True, help="Give some days extra calories.")
app.add_typer(days, name="days")

SUFFIXES = {
    "%": "body_fat",
    "p": "protein_g",
    "f": "fat_g",
    "c": "carbs_g",
    "fi": "fibre_g",
}
METHODS = ("scale", "dexa", "eye", "skip")
MOSTLY_GUESS = "This is still mostly a guess. It needs more days of data."
NEEDS_TDEE = (
    "For a TDEE, log some calories. For a starting guess, use trendline "
    "profile to set your height, age, activity and formula."
)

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


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    data_dir: DataDir = DATA_DIR,
) -> None:
    """Trend weight, TDEE and weekly targets worked out from your own data.

    With no command, this opens the app.
    """
    ctx.obj = data_dir
    if ctx.invoked_subcommand is None:
        with input_errors(), Store(data_dir) as store:
            TrendlineApp(store).run()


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


def log_reading(
    ctx: typer.Context, method: str, body_fat: str, date: dt.datetime | None
) -> None:
    with input_errors(), Store(ctx.obj) as store:
        low, high = percent_range(body_fat)
        reading = {"date": day_or(date, dt.date.today()), "method": method}
        fat = BodyFat.model_validate(reading | {"low": low, "high": high})
        record(store, store.profile(), [fat])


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


@log.command("dexa")
def log_dexa(ctx: typer.Context, body_fat: str, date: Date = None) -> None:
    """Body fat from a DEXA scan: 31.5%. Today unless you give a date."""
    log_reading(ctx, "dexa", body_fat, date)


@log.command("estimate")
def log_estimate(ctx: typer.Context, body_fat: str, date: Date = None) -> None:
    """Your own estimate of your body fat, as a range if you like: 28-32%."""
    log_reading(ctx, "eye", body_fat, date)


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
            typed[name] = typer.prompt(
                f"{label(name)} ({unit})",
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


@log.command("remove")
def remove_entry(
    ctx: typer.Context,
    date: Annotated[dt.datetime, typer.Argument(formats=["%Y-%m-%d"])],
) -> None:
    """Shows what's logged on a date, and asks which one to remove."""
    with input_errors(), Store(ctx.obj) as store:
        profile, entries = store.profile(), store.on(date.date())
        if not entries:
            typer.echo(f"Nothing is logged on {date.date()}.", err=True)
            raise typer.Exit(1)
        for place, entry in enumerate(entries, 1):
            typer.echo(f"{place}. {describe(entry, profile)}")

        def pick(text: str) -> Entry | None:
            if not text.strip():
                return None
            places = {str(place): entry for place, entry in enumerate(entries, 1)}
            if text.strip() not in places:
                raise typer.BadParameter(f"give a number from 1 to {len(entries)}")
            return places[text.strip()]

        chosen = typer.prompt(
            "Remove which number? Press Enter for none",
            default="",
            show_default=False,
            value_proc=pick,
        )
        if chosen is None:
            typer.echo("Nothing removed.")
            return
        store.save(removing=[chosen])
        typer.echo(f"Removed from {chosen.date}: {describe(chosen, profile)}")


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
        typer.Option(help=HELP["scale"]),
    ] = None,
    activity: Annotated[
        float | None,
        typer.Option(help=HELP["activity"]),
    ] = None,
    formula: Annotated[
        Formula | None,
        typer.Option(help=HELP["formula"]),
    ] = None,
    phase: Phase | None = None,
    rate: Annotated[float | None, typer.Option(help=HELP["rate"])] = None,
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
        typer.Option(help=HELP["lean_loss"]),
    ] = None,
    protein: Annotated[
        str | None,
        typer.Option(help=HELP["protein"]),
    ] = None,
    fat_floor: Annotated[
        float | None,
        typer.Option(help=HELP["fat_floor"]),
    ] = None,
    fibre: Annotated[str | None, typer.Option(help=f"{HELP['fibre']} Or none.")] = None,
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
            "fat_floor": fat_floor,
        }
        changes: dict[str, object] = {k: v for k, v in plain.items() if v is not None}
        parsed = {
            "height_cm": (height, lambda text: in_units(text, CM_PER)),
            "goal_weight_kg": (goal_weight, lambda text: number(text) * kg),
            "goal_bmi": (goal_bmi, number),
            "goal_body_fat": (goal_body_fat, percent_range),
            "lean_loss": (lean_loss, percent_range),
            "protein": (protein, number_range),
            "fibre": (fibre, number),
        }
        for name, (text, parse) in parsed.items():
            if text is not None:
                clear = text == "none" and name.startswith(("goal_", "fibre"))
                changes[name] = None if clear else parse(text)
        if changes:
            store.save_profile(Profile.model_validate(old.model_dump() | changes))
        for name, value in store.profile():
            if name in ("day_types", "usual_week", "widgets"):
                continue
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


def need_weight(history: list[Estimate]) -> None:
    if not history:
        typer.echo("Log a weight first, with trendline log weight.", err=True)
        raise typer.Exit(1)


@app.command("trend")
def show_trend(ctx: typer.Context) -> None:
    """Your trend weight and TDEE, from your own weigh-ins and calories."""
    with input_errors(), Store(ctx.obj) as store:
        history, has_tdee = read_trend(store)
        need_weight(history)
        now, unit = history[-1], store.profile().weight_unit
        typer.echo(
            f"Trend weight on {now.date}: {now.weight_kg / KG_PER[unit]:.1f} {unit}"
        )
        if not has_tdee:
            typer.echo(NEEDS_TDEE)
            return
        low, high = now.tdee_range
        typer.echo(f"TDEE: {now.tdee:.0f} kcal ({low:.0f} to {high:.0f})")
        if now.mostly_guess:
            typer.echo(MOSTLY_GUESS)


def span(low: float, high: float, places: int = 0) -> str:
    """A range such as 78 to 112, or one number when both ends look the same."""
    ends = [f"{end:.{places}f}" for end in (low, high)]
    return " to ".join(dict.fromkeys(ends))


@breaks.command("add")
def add_break(
    ctx: typer.Context,
    start: Annotated[dt.datetime, typer.Argument(formats=["%Y-%m-%d"])],
    until: Annotated[
        dt.datetime | None,
        typer.Option(formats=["%Y-%m-%d"], help="The last day. Two weeks if left out."),
    ] = None,
) -> None:
    """Two weeks at your TDEE, or as long as you say. Past or future.

    Adding one with the same start changes when it ends.
    """
    first = start.date()
    last = until.date() if until else first + dt.timedelta(days=13)
    if last < first:
        raise typer.BadParameter(f"that ends before it starts, on {first}")
    with input_errors(), Store(ctx.obj) as store:
        for other in store.breaks():
            if other.first != first and other.first <= last and first <= other.last:
                raise typer.BadParameter(
                    f"that overlaps the break from {other.first} to {other.last}"
                )
        store.save_break(Break(first, last))
    typer.echo(f"Saved: a break from {first} to {last}")


@breaks.command("list")
def list_breaks(ctx: typer.Context) -> None:
    """Every break, past and planned."""
    with input_errors(), Store(ctx.obj) as store:
        for rest in store.breaks():
            typer.echo(f"{rest.first} to {rest.last}")


@breaks.command("remove")
def remove_break(
    ctx: typer.Context,
    start: Annotated[dt.datetime, typer.Argument(formats=["%Y-%m-%d"])],
) -> None:
    """Remove the break that starts on a date."""
    with input_errors(), Store(ctx.obj) as store:
        if not store.remove_break(start.date()):
            raise typer.BadParameter(f"no break starts on {start.date()}")
    typer.echo(f"Removed: the break from {start.date()}")


@days.command("list")
def list_day_types(ctx: typer.Context) -> None:
    """Your day types, and any dates you've changed from today on."""
    with input_errors(), Store(ctx.obj) as store:
        profile = store.profile()
        for name, extra in profile.day_types.items():
            usual = [day for day in WEEKDAYS if profile.usual_week.get(day) == name]
            typer.echo(f"{name}: {extra:g} extra, {' '.join(usual)}")
        for day, name in store.changed_days().items():
            if day >= dt.date.today():
                typer.echo(f"{day}: {name}")


def weekday(text: str) -> str:
    """The short form of Mon, tues or Monday. Anything else is left to be rejected."""
    typed = text.strip().lower()
    names = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    found = (name[:3] for name in names if len(typed) >= 3 and name.startswith(typed))
    return next(found, typed)


def spelled(profile: Profile, name: str) -> str:
    """The name as it was first typed, so Boxing and boxing are one type."""
    if name in profile.day_types:
        return name
    same = (known for known in profile.day_types if known.lower() == name.lower())
    return next(same, name)


def without_type(profile: Profile, name: str) -> dict[str, str]:
    return {day: kind for day, kind in profile.usual_week.items() if kind != name}


@days.command("set")
def set_day_type(
    ctx: typer.Context,
    name: str,
    extra: Annotated[float, typer.Argument(help="Extra kcal on these days, or 0.")],
    weekdays: Annotated[
        list[str] | None, typer.Argument(help="When it usually falls: mon wed fri.")
    ] = None,
) -> None:
    """Name a kind of day, such as: boxing 300 mon wed fri.

    This replaces what that name had. A weekday it takes leaves its old type.
    """
    with input_errors(), Store(ctx.obj) as store:
        old = store.profile()
        name = spelled(old, name)
        taken = [weekday(day) for text in weekdays or [] for day in text.split(",")]
        changes = {
            "day_types": old.day_types | {name: extra},
            "usual_week": without_type(old, name) | dict.fromkeys(taken, name),
        }
        store.save_profile(Profile.model_validate(old.model_dump() | changes))
    typer.echo(f"Saved: {name}, {extra:g} kcal extra, {' '.join(taken)}")


def known_type(profile: Profile, name: str) -> str:
    name = spelled(profile, name)
    if name not in profile.day_types:
        known = ", ".join(profile.day_types) or "none yet"
        raise typer.BadParameter(f"no day type called {name!r}. You have: {known}")
    return name


@days.command("remove")
def remove_day_type(ctx: typer.Context, name: str) -> None:
    """Remove a day type, from your usual week and from any dates you changed."""
    with input_errors(), Store(ctx.obj) as store:
        profile = store.profile()
        name = known_type(profile, name)
        changes = {
            "day_types": {k: v for k, v in profile.day_types.items() if k != name},
            "usual_week": without_type(profile, name),
        }
        for day, used in store.changed_days().items():
            if used == name:
                store.change_day(day, None)
        store.save_profile(profile.model_copy(update=changes))
    typer.echo(f"Removed: {name}")


@days.command("change")
def change_day(
    ctx: typer.Context,
    date: Annotated[dt.datetime, typer.Argument(formats=["%Y-%m-%d"])],
    name: Annotated[
        str | None, typer.Argument(help="Leave out to go back to the usual one.")
    ] = None,
) -> None:
    """Change what one date is, without changing your usual week."""
    with input_errors(), Store(ctx.obj) as store:
        if name is not None:
            name = known_type(store.profile(), name)
        store.change_day(date.date(), name)
    typer.echo(f"Saved: {date.date()} is {name or 'back to usual'}")


def show_week(week: Week, now: Estimate, unit: WeightUnit) -> None:
    low, high = now.tdee_range
    typer.echo(
        f"Week from {week.start}, on a TDEE of {now.tdee:.0f} kcal "
        f"({low:.0f} to {high:.0f}), last weighed {now.date}"
    )
    if now.mostly_guess:
        typer.echo(MOSTLY_GUESS)
    average = " on average" if week.varies else ""
    typer.echo(f"Calories: {week.kcal} kcal a day{average}")
    if week.limit == "results":
        typer.echo(
            "Over the last 4 weeks you lost weight close to your target rate, or faster, "
            f"on this much, so it stays. Without that, this would be {week.without} kcal."
        )
        return
    if week.limit == "too fast":
        typer.echo(
            "Over the last 4 weeks you lost weight much faster than your target rate, so "
            f"this is higher. Without that, this would be {week.without} kcal. It goes up "
            f"by at most {MOST_CHANGE} kcal a week."
        )
        return
    if week.limit == "floor":
        typer.echo(
            "That's the least that keeps every day at your floor. Without it, this would "
            f"be {week.without} kcal."
        )
    elif week.limit == "cap":
        typer.echo(
            f"Targets change by at most {MOST_CHANGE} kcal a week. Without that, this "
            f"would be {week.without} kcal."
        )
    change = (week.kcal - now.tdee) * 7 / KCAL_PER_KG
    if abs(change) < 0.005:
        typer.echo("Expected: no change in weight")
    else:
        typer.echo(
            f"Expected: {'lose' if change < 0 else 'gain'} "
            f"{abs(change) / now.weight_kg:.2%} "
            f"({abs(change) / KG_PER[unit]:.2f} {unit}) a week"
        )


def show_macros(profile: Profile, week: Week, per_kg: float) -> None:
    grams = macros(profile, week.kcal, per_kg)
    typer.echo(f"Protein: {span(*grams.protein)} g")
    typer.echo(f"Fat: at least {grams.fat:.0f} g")
    if not week.varies:
        typer.echo(f"Carbs: {span(*grams.carbs)} g")
    if any(0 in macros(profile, day.kcal, per_kg).carbs for day in week.ahead):
        typer.echo("On some days, your protein and fat alone use up the calories.")


def show_days(profile: Profile, week: Week, per_kg: float | None) -> None:
    for day in week.ahead:
        line = f"{day.date:%a %d %b}: {day.kcal} kcal"
        if per_kg:
            line += f", {span(*macros(profile, day.kcal, per_kg).carbs)} g carbs"
        typer.echo(line + (f" ({day.type})" if day.type else ""))


def confirm_replacing(week: Week, given: dict[dt.date, Target]) -> None:
    """Ask first, if a past week shares days with any that are saved."""
    last = week.start + dt.timedelta(days=6)
    overlapping = [day for day in given if week.start <= day <= last]
    before = week_of(week.start - dt.timedelta(days=1), given)
    if before and (week.start - before).days < 7:
        overlapping.insert(0, before)
    if not overlapping:
        return
    typer.echo("This overlaps weeks you already have:")
    for day in overlapping:
        fate = f"ends early, before {week.start}" if day < week.start else "is replaced"
        typer.echo(f"  from {day}: {given[day].kcal} kcal a day, {fate}")
    typer.echo(f"New, from {week.start}: {week.kcal} kcal a day")
    typer.confirm("Replace?", abort=True)


@app.command("targets")
def show_targets(
    ctx: typer.Context,
    start: Annotated[
        dt.datetime | None,
        typer.Option(
            "--from",
            formats=["%Y-%m-%d"],
            help="Work out the week from a past date, as if you'd asked then.",
        ),
    ] = None,
) -> None:
    """This week's calories and macros, for your phase and rate."""
    today = day_or(start, dt.date.today())
    if today > dt.date.today():
        raise typer.BadParameter(f"{today} is in the future")
    with input_errors(), Store(ctx.obj) as store:
        if start and (gaps := missing_for(store, today)):
            typer.echo("Nothing was saved. Log these first:", err=True)
            for gap in gaps:
                typer.echo(f"  {gap}", err=True)
            raise typer.Exit(1)
        found = past_week(store, today) if start else this_week(store, today)
        profile, coming = found.profile, found.rest
        resting = coming is not None and coming.first <= today
        if found.missing:
            options = ", ".join(f"--{name.replace('_', '-')}" for name in found.missing)
            typer.echo(f"Set these first with trendline profile: {options}", err=True)
            raise typer.Exit(1)
        need_weight(found.history)
        week = found.offer or found.saved
        if week is None or not found.has_tdee:
            typer.echo(NEEDS_TDEE, err=True)
            raise typer.Exit(1)
        if found.offer:
            if start:
                confirm_replacing(week, store.targets())
            store.save_target(week)
        history, rests = found.history, store.breaks()
        given = {day: last for day, last in store.targets().items() if day <= today}
        readings = [fat for fat in store.all(BodyFat) if fat.date <= today]
        lean, aims = weight_basis(profile, week, history, readings)

    now, unit = week.now, profile.weight_unit
    kg = KG_PER[unit]
    show_week(week, now, unit)

    per_kg = macro_weight(lean, aims)
    if per_kg:
        show_macros(profile, week, per_kg)
    if lean:
        typer.echo(
            f"Fat-free mass: {lean.kg / kg:.1f} {unit} "
            f"({span(lean.low / kg, lean.high / kg, 1)}), "
            f"from the {source(lean.reading)} on {lean.reading.date}"
        )
        if lean.reading.date < history[0].date:
            typer.echo(
                "That's from before your first weigh-in, so it assumes you weighed the "
                "same then. If you didn't, log your weight from that date."
            )
    elif aims:
        typer.echo(
            "Protein and fat are for your goal weight, because there's no DEXA or "
            "estimate of your body fat yet."
        )
    else:
        typer.echo(
            "For protein, fat and carbs, set a goal weight, or log a DEXA or an "
            "estimate of your body fat."
        )

    if week.varies:
        show_days(profile, week, per_kg)

    if coming and resting:
        typer.echo(f"Break: until {coming.last}. Ask for targets again when it's over.")
    elif coming:
        typer.echo(
            f"Break planned: {coming.first} to {coming.last}. Ask for targets again "
            "when it starts."
        )
    elif profile.phase == "cutting":
        weeks = weeks_cutting(history, rests, given, today)
        if weeks >= BREAK_OVERDUE:
            typer.echo(
                f"Break overdue: you've been cutting for {weeks} weeks. Take two weeks at "
                "your TDEE now, with trendline breaks add."
            )
        elif weeks >= BREAK_DUE:
            typer.echo(
                f"Break due: you've been cutting for {weeks} weeks. Plan two weeks at your "
                f"TDEE before week {BREAK_OVERDUE}, with trendline breaks add."
            )

    for goal in aims:
        typer.echo(
            f"{'Milestone' if goal.milestone else 'Goal'}: "
            f"{span(goal.low / kg, goal.high / kg, 1)} {unit} ({goal.name})"
        )
    if profile.goal_bmi and not profile.height_cm:
        typer.echo("To see your goal BMI as a weight, set your height.")
    if profile.goal_body_fat and not lean:
        typer.echo(
            "To see your goal body fat as a weight, log a DEXA or an estimate of "
            "your body fat."
        )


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
        entries = [*store.all(kind) for kind in KINDS]
        files.write(path, entries)
        typer.echo(f"Wrote {len(entries)} entries to {path}")
