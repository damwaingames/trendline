import datetime as dt
from collections.abc import Generator
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import platformdirs
import typer
from typer.models import OptionInfo

from trendline import files
from trendline.describe import (
    LENGTHS,
    NUTRIENTS,
    SHORT,
    describe,
    label,
)
from trendline.entries import (
    KINDS,
    MAX_KCAL,
    BodyFat,
    Entry,
    Food,
    Measurements,
    WeighIn,
    explain,
    not_over,
    number,
    percent_range,
    possible_date,
    read_date,
)
from trendline.files import FileProblem, Unsourced
from trendline.planning import (
    known_type,
    remove_type,
    rename_scale,
    save_settings,
    set_break,
    set_type,
    weekday,
    weekdays_of,
)
from trendline.profile import (
    CM_PER,
    HELP,
    KG_PER,
    Profile,
)
from trendline.settings import CHOICES, SETTINGS, show_setting
from trendline.store import NewerData, Store
from trendline.targets import Week
lazy from trendline.app import TrendlineApp
lazy from trendline.checks import questions
lazy from trendline.feedback import feedback
lazy from trendline.report import not_used, overlaps
lazy from trendline.summary import (
    MOSTLY_GUESS,
    NEEDS_TDEE,
    NEEDS_WEIGHT,
    needed,
    summary,
)
lazy from trendline.week import (
    missing_for,
    past_week,
    read_trend,
    this_week,
)

app = typer.Typer()
log = typer.Typer(no_args_is_help=True, help="Log a day's numbers.")
app.add_typer(log, name="log")
breaks = typer.Typer(no_args_is_help=True, help="Plan breaks, or enter past ones.")
app.add_typer(breaks, name="breaks")
days = typer.Typer(no_args_is_help=True, help="Give some days extra calories.")
app.add_typer(days, name="days")
scales = typer.Typer(no_args_is_help=True, help="Rename a scale.")
app.add_typer(scales, name="scales")

SUFFIXES = {"%": "body_fat"} | {short: name for name, short in SHORT.items()}
METHODS = ("scale", "dexa", "eye", "skip")

DATA_DIR = platformdirs.user_data_path("trendline", appauthor=False)
DataDir = Annotated[
    Path,
    typer.Option(envvar="TRENDLINE_DATA_DIR", help="Where your data is kept."),
]


def typed_date(text: str) -> dt.date:
    with input_errors():
        return read_date(text)


def logged_date(text: str) -> dt.date:
    with input_errors():
        return possible_date(read_date(text))


Date = Annotated[
    dt.date | None,
    typer.Option(
        "--date",
        parser=logged_date,
        metavar="YYYY-MM-DD",
        help="The entry's date, such as 2026-01-31.",
    ),
]
GivenDate = Annotated[
    dt.date, typer.Argument(parser=typed_date, help="Such as 2026-01-31.")
]


def show_version(asked: bool) -> None:
    if asked:
        typer.echo(f"trendline {version('trendline')}")
        raise typer.Exit


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    data_dir: DataDir = DATA_DIR,
    _version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=show_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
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
            kcal = not_over("Calories", found["kcal"], MAX_KCAL)
            entries.append(Food(date=eaten, kcal=kcal, **nutrients))
        if weighed and eaten and found["kcal"] < found["weight"]:
            typer.confirm(
                f"That's a weight of {found['weight']:g} {profile.weight_unit} and "
                f"{found['kcal']:g} kcal. Weight goes first. Is that right?",
                abort=True,
            )
        for question in questions(store.read(), entries):
            typer.confirm(question, abort=True)
        record(store, profile, entries)


def log_reading(
    ctx: typer.Context, method: str, body_fat: str, date: dt.date | None
) -> None:
    with input_errors(), Store(ctx.obj) as store:
        low, high = percent_range(body_fat)
        reading = {"date": date or dt.date.today(), "method": method}
        fat = BodyFat.model_validate(reading | {"low": low, "high": high})
        record(store, store.profile(), [fat])


@log.command("weight")
def log_weight(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """Weight, and body fat if you have it: 90.1 30%. Today unless you give a date."""
    day = date or dt.date.today()
    log_values(ctx, values, weighed=day)


@log.command("food")
def log_food(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """Calories, macros and fibre: 2400 180p 70f 250c 35fi. Yesterday by default."""
    day = date or dt.date.today() - dt.timedelta(days=1)
    log_values(ctx, values, eaten=day)


@log.command("all")
def log_all(ctx: typer.Context, values: list[str], date: Date = None) -> None:
    """This morning's weight, then yesterday's calories: 90.1 30% 2400 180p 70f 250c.

    Body fat, macros and fibre (35fi) can go anywhere. With --date, food goes on the day before it.
    """
    day = date or dt.date.today()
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
        day = date or dt.date.today()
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
        for name in LENGTHS:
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
    date: GivenDate,
) -> None:
    """Shows what's logged on a date, and asks which one to remove."""
    with input_errors(), Store(ctx.obj) as store:
        profile, entries = store.profile(), store.on(date)
        if not entries:
            typer.echo(f"Nothing is logged on {date}.", err=True)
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


def choice_option(name: str) -> OptionInfo:
    return typer.Option(
        help=HELP.get(name),
        metavar="|".join(CHOICES[name]),
        autocompletion=lambda: [*CHOICES[name], "none"],
    )


@app.command("profile")
def edit_profile(
    ctx: typer.Context,
    age: str | None = None,
    height_cm: Annotated[
        str | None,
        typer.Option(
            "--height", help="Such as 170cm or 67in. In your unit if you leave it out."
        ),
    ] = None,
    weight_unit: Annotated[str | None, choice_option("weight_unit")] = None,
    measurement_unit: Annotated[str | None, choice_option("measurement_unit")] = None,
    scale: Annotated[
        str | None,
        typer.Option(help=HELP["scale"]),
    ] = None,
    scale_body_fat: Annotated[
        bool | None,
        typer.Option(help=HELP["scale_body_fat"]),
    ] = None,
    activity: Annotated[
        str | None,
        typer.Option(help=HELP["activity"]),
    ] = None,
    formula: Annotated[str | None, choice_option("formula")] = None,
    phase: Annotated[str | None, choice_option("phase")] = None,
    rate: Annotated[str | None, typer.Option(help=HELP["rate"])] = None,
    calorie_floor: str | None = None,
    goal_weight_kg: Annotated[
        str | None,
        typer.Option(
            "--goal-weight",
            help="Such as 68kg or 150lb. In your unit if you leave it out.",
        ),
    ] = None,
    goal_bmi: Annotated[str | None, typer.Option(help="A BMI.")] = None,
    goal_body_fat: Annotated[str | None, typer.Option(help="Such as 20-25.")] = None,
    lean_loss: Annotated[
        str | None,
        typer.Option(help=HELP["lean_loss"]),
    ] = None,
    protein: Annotated[
        str | None,
        typer.Option(help=HELP["protein"]),
    ] = None,
    fat_floor: Annotated[
        str | None,
        typer.Option(help=HELP["fat_floor"]),
    ] = None,
    fibre: Annotated[str | None, typer.Option(help=HELP["fibre"])] = None,
    dress_size: Annotated[str | None, choice_option("dress_size")] = None,
    bra_size: Annotated[str | None, choice_option("bra_size")] = None,
    trouser_size: Annotated[str | None, choice_option("trouser_size")] = None,
    shirt_size: Annotated[str | None, choice_option("shirt_size")] = None,
    jacket_size: Annotated[str | None, choice_option("jacket_size")] = None,
) -> None:
    """Show your settings, or change the ones you give.

    Use none to clear a setting, or to put back its default.
    """
    # Each option's parameter has its setting's name, so they're read together here.
    typed = {name: text for name, text in ctx.params.items() if text is not None}
    if scale_body_fat is not None:
        typed["scale_body_fat"] = "on" if scale_body_fat else "off"
    with input_errors(), Store(ctx.obj) as store:
        if typed:
            save_settings(store, store.profile(), typed)
        profile = store.profile()
    for name, title in SETTINGS.items():
        typer.echo(f"{title}: {show_setting(profile, name) or 'not set'}")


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
            day = typed_date(text)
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
        records = store.read()
        history, has_tdee = read_trend(records)
        if not history:
            typer.echo(NEEDS_WEIGHT, err=True)
            raise typer.Exit(1)
        now, unit = history[-1], records.profile.weight_unit
        typer.echo(
            f"Trend weight on {now.date}: {now.weight_kg / KG_PER[unit]:.1f} {unit}"
        )
        if has_tdee:
            low, high = now.tdee_range
            typer.echo(f"TDEE: {now.tdee:.0f} kcal ({low:.0f} to {high:.0f})")
            if now.mostly_guess:
                typer.echo(MOSTLY_GUESS)
        else:
            typer.echo(NEEDS_TDEE)
        for line in not_used(records):
            typer.echo(line)


@breaks.command("add")
def add_break(
    ctx: typer.Context,
    start: GivenDate,
    until: Annotated[
        dt.date | None,
        typer.Option(
            parser=typed_date,
            metavar="YYYY-MM-DD",
            help="The last day. Two weeks if left out.",
        ),
    ] = None,
) -> None:
    """Two weeks at your TDEE, or as long as you say. Past or future.

    Adding one with the same start changes when it ends.
    """
    with input_errors(), Store(ctx.obj) as store:
        first, last = set_break(store, start, until, old=start)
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
    start: GivenDate,
) -> None:
    """Remove the break that starts on a date."""
    with input_errors(), Store(ctx.obj) as store:
        if not store.remove_break(start):
            raise typer.BadParameter(f"no break starts on {start}")
    typer.echo(f"Removed: the break from {start}")


@scales.command("rename")
def rename(
    ctx: typer.Context,
    old: Annotated[
        str, typer.Argument(help='Its name now, or "" if it doesn\'t have one.')
    ],
    new: str,
) -> None:
    """Change a scale's name, on its past readings too.

    After a reset, give it a new name in your profile instead, to compare it afresh.
    """
    with input_errors(), Store(ctx.obj) as store:
        new = rename_scale(store, old, new)
    typer.echo(f"Renamed: {old or 'the unnamed scale'} is now {new}")


@days.command("list")
def list_day_types(ctx: typer.Context) -> None:
    """Your day types, and any dates you've changed from today on."""
    with input_errors(), Store(ctx.obj) as store:
        profile = store.profile()
        for name, extra in profile.day_types.items():
            usual = " ".join(weekdays_of(profile, name))
            typer.echo(f"{name}: {extra:g} extra, {usual}")
        for day, name in store.changed_days().items():
            if day >= dt.date.today():
                typer.echo(f"{day}: {name}")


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
        taken = [weekday(day) for text in weekdays or [] for day in text.split(",")]
        name = set_type(store, name, extra, taken)
    typer.echo(f"Saved: {name}, {extra:g} kcal extra, {' '.join(taken)}")


@days.command("remove")
def remove_day_type(ctx: typer.Context, name: str) -> None:
    """Remove a day type, from your usual week and from any dates you changed."""
    with input_errors(), Store(ctx.obj) as store:
        name = remove_type(store, name)
    typer.echo(f"Removed: {name}")


@days.command("change")
def change_day(
    ctx: typer.Context,
    date: GivenDate,
    name: Annotated[
        str | None, typer.Argument(help="Leave out to go back to the usual one.")
    ] = None,
) -> None:
    """Change what one date is, without changing your usual week."""
    with input_errors(), Store(ctx.obj) as store:
        if name is not None:
            name = known_type(store.profile(), name)
        store.change_day(date, name)
    typer.echo(f"Saved: {date} is {name or 'back to usual'}")


def confirm_replacing(week: Week, given: dict[dt.date, Week]) -> None:
    """Ask first, if a past week shares days with any that are saved."""
    lines = overlaps(week, given)
    if not lines:
        return
    typer.echo("\n".join(lines))
    typer.echo(f"New, from {week.start}: {week.kcal} kcal a day")
    typer.confirm("Replace?", abort=True)


@app.command("targets")
def show_targets(
    ctx: typer.Context,
    start: Annotated[
        dt.date | None,
        typer.Option(
            "--from",
            parser=logged_date,
            metavar="YYYY-MM-DD",
            help="Work out the week from a past date, as if you'd asked then.",
        ),
    ] = None,
) -> None:
    """This week's calories and macros, for your phase and rate."""
    with input_errors(), Store(ctx.obj) as store:
        today = start or dt.date.today()
        records = store.read()
        if start and (gaps := missing_for(records, today)):
            typer.echo("Nothing was saved. Log these first:", err=True)
            for gap in gaps:
                typer.echo(f"  {gap}", err=True)
            raise typer.Exit(1)
        found = past_week(records, today) if start else this_week(records, today)
        week = found.week
        if week is None or found.needs:
            typer.echo("\n".join([needed(found), *not_used(records)]), err=True)
            raise typer.Exit(1)
        if found.offer:
            if start:
                confirm_replacing(week, records.given)
            store.save_target(week)
    typer.echo("\n".join([summary(found, week), *not_used(records)]))


@app.command("import")
def import_file(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Add entries from a MacroFactor export or a CSV file."""
    with input_errors(), Store(ctx.obj) as store:
        entries, unsourced, estimates = files.read(path)
        known = {(fat.date, fat.low, fat.high) for fat in store.all(BodyFat)}
        if unsourced := [reading for reading in unsourced if reading not in known]:
            entries += ask_sources(unsourced, store.profile().scale)
        if new := [fat for fat in estimates if store.find(fat) != fat]:
            question = (
                f"Add the file's visual body fat estimates ({len(new)} new)? "
                "They can change your targets."
            )
            if typer.confirm(question):
                entries += new

        added, updated, replacements = files.changes(entries, store)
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


@app.command("feedback")
def feedback_file(
    ctx: typer.Context, path: Annotated[Path, typer.Argument(dir_okay=False)]
) -> None:
    """Write a file on how well trendline predicts your weight. It isn't sent anywhere."""
    with input_errors(), Store(ctx.obj) as store:
        if path.suffix.lower() != ".toml":
            raise FileProblem(f"{path.name} needs to end in .toml")
        try:
            text = feedback(store.read(), version("trendline"))
        except ValueError as error:
            typer.echo(error, err=True)
            raise typer.Exit(1) from None
        if path.exists():
            typer.confirm(f"{path} already exists. Overwrite it?", abort=True)
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as error:
            raise FileProblem(f"can't write {path}: {error.strerror}") from None
        typer.echo(
            f"Wrote {path}. It has scores in it, and none of your weights or calories. "
            "trendline doesn't send it anywhere."
        )
