"""The app: everything the commands can log, on screen."""

import datetime as dt
from calendar import monthrange
from collections.abc import Callable, Collection
from dataclasses import dataclass
from functools import partial
from itertools import pairwise
from math import ceil
from textwrap import wrap
from time import monotonic
from typing import ClassVar, Literal, get_args

from rich.segment import Segment
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.color import Color
from textual.containers import Container, Grid, Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.message import Message
from textual.reactive import reactive
from textual.screen import ModalScreen, Screen
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Input,
    Label,
    OptionList,
    Select,
    SelectionList,
)

from trendline.describe import (
    LENGTHS,
    NUTRIENTS,
    describe,
    describe_day,
    describe_fully,
    ends,
    label,
)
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
from trendline.graph import Cell
from trendline.profile import (
    CM_PER,
    HELP,
    KG_PER,
    Formula,
    LengthUnit,
    Phase,
    Profile,
    WeightUnit,
    in_units,
)
from trendline.report import Section, fit, read_report
from trendline.stats import TITLES, Stat, read_stats
from trendline.store import Store
from trendline.targets import Week
from trendline.week import this_week

DAY = dt.timedelta(days=1)
MUTED = "$text-muted"


def months_away(day: dt.date, months: int) -> dt.date:
    """The same day of another month, or that month's last day if it's shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return dt.date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def short_date(day: dt.date) -> str:
    """Mon 10 Aug, with the year if it isn't this one."""
    year = "" if day.year == dt.date.today().year else f" {day.year}"
    return f"{day:%a} {day.day} {day:%b}{year}"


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
}
CHOICES = {
    "weight_unit": get_args(WeightUnit),
    "measurement_unit": get_args(LengthUnit),
    "formula": get_args(Formula),
    "phase": get_args(Phase),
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
        case _, (low, high):
            return ends(low, high)
        case _, float(value):
            return f"{value:g}"
        case _, value:
            return value


def read_setting(name: str, text: str, weight_unit: str, length_unit: str) -> object:
    match name:
        case "height_cm":
            return in_units(text, CM_PER, length_unit)
        case "goal_weight_kg":
            return in_units(text, KG_PER, weight_unit)
        case "goal_body_fat" | "lean_loss":
            return percent_range(text)
        case "protein":
            return number_range(text)
        case "scale":
            return text
    return number(text)


class Ask(ModalScreen[bool]):
    """A yes or no question. No is selected, so Enter on its own changes nothing."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("y,Y", "dismiss(True)", "Yes"),
        ("n,N,escape", "dismiss(False)", "No"),
    ]
    AUTO_FOCUS = "#no"

    def __init__(self, question: str) -> None:
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label(self.question, markup=False)
            with Horizontal():
                yield Button("Yes Y", id="yes")
                yield Button("No N", id="no")

    def on_mount(self) -> None:
        self.opened = monotonic()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        yes = event.button.id == "yes"
        # The second click of a double click can land on Yes as the question opens.
        if not yes or monotonic() - self.opened > 0.5:
            self.dismiss(yes)


class Dialog(ModalScreen[bool]):
    """Fields with buttons under them. It stays open until what's typed can be saved."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("ctrl+s", "save", "Save"),
        ("escape", "cancel", "Cancel"),
    ]

    def save(self) -> None:
        raise NotImplementedError

    def saved(self) -> bool:
        problem = ""
        try:
            self.save()
        except ValueError as error:
            problem = explain(error)
        self.query_one("#problem", Label).update(problem)
        return not problem

    def action_save(self) -> None:
        if self.saved():
            self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        await self.run_action(f"screen.{event.button.id}")


class SettingsDialog(Dialog):
    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.old = store.profile()

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog"):
            yield Label("Settings. Leave anything blank that you don't want to give.")
            for name, title in SETTINGS.items():
                value = show_setting(self.old, name)
                with Horizontal(classes="field"):
                    yield Label(title)
                    if name in CHOICES:
                        options = [(choice, choice) for choice in CHOICES[name]]
                        yield Select(
                            options,
                            value=value or Select.NULL,
                            allow_blank=not name.endswith("_unit"),
                            id=name,
                            compact=True,
                        )
                    else:
                        yield Input(value, id=name, compact=True)
                if name in HELP:
                    yield Label(HELP[name], classes="help")
        yield Label(id="problem", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Save ^S", id="save", variant="primary")
            yield Button("Cancel Esc", id="cancel")

    def save(self) -> None:
        chosen = {name: self.query_one(f"#{name}", Select).value for name in CHOICES}
        changes: dict[str, object] = {
            name: None if value is Select.NULL else value
            for name, value in chosen.items()
        }
        units = str(chosen["weight_unit"]), str(chosen["measurement_unit"])
        for name in SETTINGS.keys() - CHOICES.keys():
            text = self.query_one(f"#{name}", Input).value.strip()
            if text == show_setting(self.old, name):
                continue
            blank = Profile.model_fields[name].default
            changes[name] = read_setting(name, text, *units) if text else blank
        self.store.save_profile(Profile.model_validate(self.old.model_dump() | changes))


@dataclass(frozen=True)
class Box:
    """One field of a dialog, and the part of an entry it shows and changes."""

    id: str
    label: str
    entry: Callable[..., Entry]
    show: Callable[[Entry], str]
    read: Callable[[str], dict[str, float | None]]
    # Hidden on dates that have nothing for it.
    extra: bool = False


def amount(title: str, name: str, entry: Callable[..., Entry], per: float = 1) -> Box:
    def show(found: Entry) -> str:
        value = getattr(found, name)
        return "" if value is None else f"{round(value / per, 2):g}"

    def read(text: str) -> dict[str, float | None]:
        return {name: number(text) * per if text else None}

    return Box(name.removesuffix("_kg").removesuffix("_cm"), title, entry, show, read)


def body_fat(
    title: str,
    name: str,
    method: Literal["dexa", "eye", "scale"],
    device: str = "",
    *,
    extra: bool = False,
) -> Box:
    def show(found: Entry) -> str:
        match found:
            case BodyFat(low=float(low), high=float(high)):
                return ends(low, high)
        return ""

    def read(text: str) -> dict[str, float | None]:
        low, high = percent_range(text) if text else (None, None)
        return {"low": low, "high": high}

    entry = partial(BodyFat, method=method, device=device)
    return Box(name, title, entry, show, read, extra)


class DatePanel(Vertical):
    """Fields that belong to one date. Changing the date loads what it has."""

    @dataclass
    class Moved(Message):
        """Someone typed another date, which isn't loaded yet."""

        panel: DatePanel
        day: dt.date

    def __init__(
        self, title: str, date_id: str, day: dt.date, boxes: list[Box], store: Store
    ) -> None:
        super().__init__()
        self.title, self.date_id, self.day = title, date_id, day
        self.boxes, self.store = boxes, store
        self.loaded = dict.fromkeys((box.id for box in boxes), "")

    def compose(self) -> ComposeResult:
        with Horizontal(classes="field"):
            yield Label(self.title)
            yield Input(str(self.day), id=self.date_id, compact=True)
        for box in self.boxes:
            kind = "field extra" if box.extra else "field"
            with Horizontal(id=f"row_{box.id}", classes=kind):
                yield Label(box.label, markup=False)
                yield Input(id=box.id, compact=True)

    def on_mount(self) -> None:
        self.load(self.day)

    def saved_on(self, day: dt.date) -> dict[str, str]:
        """What each field shows for a date, or nothing if it has no entries."""
        found = [self.store.find(box.entry(date=day)) for box in self.boxes]
        return {
            box.id: box.show(entry)
            for box, entry in zip(self.boxes, found, strict=True)
            if entry
        }

    def typed(self) -> set[str]:
        """The fields that have been changed."""
        return {
            name
            for name, text in self.loaded.items()
            if self.query_one(f"#{name}", Input).value.strip() != text
        }

    def load(self, day: dt.date) -> None:
        """Show what a date has. With nothing there, keep what's been typed."""
        saved = self.saved_on(day)
        kept = set() if saved else self.typed()
        self.day = day
        self.loaded = {name: saved.get(name, "") for name in self.loaded}
        for name in self.loaded.keys() - kept:
            self.query_one(f"#{name}", Input).value = self.loaded[name]
        for box in self.boxes:
            shown = not box.extra or box.id in saved or box.id in kept
            self.query_one(f"#row_{box.id}").display = shown

    def settle(self) -> None:
        """What's on screen is saved now, so nothing counts as typed."""
        for name in self.loaded:
            self.loaded[name] = self.query_one(f"#{name}", Input).value.strip()

    def move(self, day: dt.date) -> None:
        self.load(day)
        self.show_date()

    def show_date(self) -> None:
        self.query_one(f"#{self.date_id}", Input).value = str(self.day)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != self.date_id:
            return
        try:
            day = WeighIn(date=dt.date.fromisoformat(event.value)).date
        except ValueError:
            return
        if day != self.day:
            self.post_message(self.Moved(self, day))

    def changes(self) -> list[Entry]:
        day = dt.date.fromisoformat(self.query_one(f"#{self.date_id}", Input).value)
        changed: dict[tuple, Entry] = {}
        for box in self.boxes:
            blank = box.entry(date=day)
            text = self.query_one(f"#{box.id}", Input).value.strip()
            if text == self.loaded[box.id]:
                continue
            old = changed.get(blank.key) or self.store.find(blank) or blank
            new = old.model_dump() | box.read(text)
            changed[blank.key] = type(old).model_validate(new)
        return list(changed.values())


class EntriesDialog(Dialog):
    BINDINGS: ClassVar[list[BindingType]] = [("ctrl+n", "save_next", "Save and next")]

    def __init__(self, store: Store, *panels: DatePanel) -> None:
        super().__init__()
        self.store, self.panels = store, panels

    def compose(self) -> ComposeResult:
        with Horizontal(classes="dialog panels"):
            yield from self.panels
        yield Label(id="problem", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Save ^S", id="save", variant="primary")
            yield Button("Save and next ^N", id="save_next")
            yield Button("Cancel Esc", id="cancel")

    def on_mount(self) -> None:
        self.focus_first()

    def focus_first(self) -> None:
        self.query_one(f"#{self.panels[0].boxes[0].id}").focus()

    def on_date_panel_moved(self, event: DatePanel.Moved) -> None:
        """Food stays on the day before the weigh-in, unless it was moved away."""
        first, *others = self.panels
        moves = {event.panel: event.day}
        if event.panel is first:
            together = [panel for panel in others if panel.day == first.day - DAY]
            moves |= dict.fromkeys(together, event.day - DAY)

        def move(yes: bool | None) -> None:
            if not yes:
                event.panel.show_date()
                return
            for panel, day in moves.items():
                panel.move(day)

        taken = [
            short_date(day)
            for panel, day in moves.items()
            if panel.typed() and panel.saved_on(day)
        ]
        if not taken:
            move(True)
            return
        have = "already has entries" if len(taken) == 1 else "already have entries"
        question = f"{' and '.join(taken)} {have}. Replace what you've typed?"
        self.app.push_screen(Ask(question), move)

    def save(self) -> None:
        changed = [*panel.changes() for panel in self.panels]
        self.store.save(
            *(entry for entry in changed if not entry.empty),
            removing=[entry for entry in changed if entry.empty],
        )

    def action_save_next(self) -> None:
        if not self.saved():
            return
        if self.panels[0].day >= dt.date.today():
            self.dismiss(True)
            return
        for panel in self.panels:
            panel.settle()
            if panel.day < dt.date.today():
                panel.move(panel.day + DAY)
        self.focus_first()


def daily_dialog(store: Store, weighed: dt.date, eaten: dt.date) -> EntriesDialog:
    profile = store.profile()
    unit = profile.weight_unit
    scales = {fat.device for fat in store.all(BodyFat) if fat.method == "scale"}
    morning = [
        amount(f"Weight ({unit})", "weight_kg", WeighIn, KG_PER[unit]),
        body_fat("Scale fat %", "fat_scale", "scale", profile.scale),
        *(
            body_fat(
                f"{name or 'Unnamed'} fat %", f"fat_{n}", "scale", name, extra=True
            )
            for n, name in enumerate(sorted(scales - {profile.scale}))
        ),
        body_fat("DEXA fat %", "fat_dexa", "dexa"),
        body_fat("Estimated fat %", "fat_eye", "eye"),
    ]
    intake = [amount("Calories", "kcal", Food)]
    intake += [amount(f"{label(name)} (g)", name, Food) for name in NUTRIENTS]
    return EntriesDialog(
        store,
        DatePanel("Weighed on", "weighed", weighed, morning, store),
        DatePanel("Eaten on", "eaten", eaten, intake, store),
    )


def measurements_dialog(store: Store, day: dt.date) -> EntriesDialog:
    unit = store.profile().measurement_unit
    boxes = [
        amount(f"{label(name)} ({unit})", name, Measurements, CM_PER[unit])
        for name in LENGTHS
    ]
    return EntriesDialog(store, DatePanel("Measured on", "measured", day, boxes, store))


class TickList(SelectionList[str]):
    """Textual's own list shows an X in every box, and only changes its colour."""

    def render_line(self, y: int) -> Strip:
        strip, place = super().render_line(y), self.scroll_offset.y + y
        if place >= self.option_count:
            return strip
        if self.get_option_at_index(place).value in self.selected:
            return strip
        left, inside, *rest = strip
        return Strip([left, Segment(" ", inside.style), *rest])


class WidgetsDialog(Dialog):
    """Every stat, to tick the ones home shows and put them in order."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("u", "move_up", "Move up"),
        ("d", "move_down", "Move down"),
    ]

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        chosen = store.profile().widgets
        self.order = [*chosen, *(name for name in TITLES if name not in chosen)]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Space shows or hides a widget. The first one is large.")
            yield TickList(id="widgets", compact=True)
        yield Label(id="problem", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Save ^S", id="save", variant="primary")
            yield Button("Move up U", id="move_up")
            yield Button("Move down D", id="move_down")
            yield Button("Cancel Esc", id="cancel")

    def on_mount(self) -> None:
        self.fill(self.store.profile().widgets, 0)

    def fill(self, chosen: Collection[str], highlighted: int) -> None:
        listed = self.query_one(SelectionList)
        listed.clear_options()
        listed.add_options((TITLES[name], name, name in chosen) for name in self.order)
        listed.highlighted = highlighted
        listed.focus()

    def move(self, by: int) -> None:
        listed = self.query_one(SelectionList)
        old = listed.highlighted or 0
        new = min(max(old + by, 0), len(self.order) - 1)
        self.order.insert(new, self.order.pop(old))
        self.fill(listed.selected, new)

    def action_move_up(self) -> None:
        self.move(-1)

    def action_move_down(self) -> None:
        self.move(1)

    def save(self) -> None:
        selected = self.query_one(SelectionList).selected
        chosen = tuple(name for name in self.order if name in selected)
        if not chosen:
            raise ValueError("Tick at least one.")
        profile = self.store.profile()
        self.store.save_profile(profile.model_copy(update={"widgets": chosen}))


def with_missed(days: set[dt.date]) -> list[dt.date]:
    """Newest first, with the missed days between, except in gaps of over a year."""
    newest_first = sorted(days, reverse=True)
    filled = newest_first[:1]
    for later, earlier in pairwise(newest_first):
        gap = (later - earlier).days
        if gap <= 366:
            filled += [later - n * DAY for n in range(1, gap)]
        filled.append(earlier)
    return filled


class GoTo(Dialog):
    """Asks for a date. It's in `day` once the dialog closes."""

    def __init__(self, day: dt.date) -> None:
        super().__init__()
        self.day = day

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label("Go to which date?")
            yield Input(str(self.day), id="date", compact=True)
            yield Label(id="problem", markup=False)
            with Horizontal():
                yield Button("Go", id="save", variant="primary")
                yield Button("Cancel Esc", id="cancel")

    def save(self) -> None:
        date = self.query_one("#date", Input).value
        self.day = WeighIn.model_validate({"date": date}).date

    def on_input_submitted(self) -> None:
        self.action_save()


class Remove(ModalScreen[Entry | None]):
    """A day's entries, to pick the one to remove. It asks before closing with one."""

    BINDINGS: ClassVar[list[BindingType]] = [("escape", "dismiss(None)", "Cancel")]

    def __init__(self, day: dt.date, entries: list[Entry], profile: Profile) -> None:
        super().__init__()
        self.day, self.entries, self.profile = day, entries, profile

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label(f"Remove which from {short_date(self.day)}?")
            yield OptionList(
                *(Text(describe(entry, self.profile)) for entry in self.entries),
                compact=True,
            )
            with Horizontal():
                yield Button("Cancel Esc")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self.app.screen is not self:
            return
        entry = self.entries[event.option_index]
        details = describe_fully(entry, self.profile)

        def answered(yes: bool | None) -> None:
            if yes:
                self.dismiss(entry)

        question = f"Remove {details} from {short_date(self.day)}?"
        self.app.push_screen(Ask(question), answered)

    def on_button_pressed(self) -> None:
        self.dismiss(None)


class Page(Screen[None]):
    """One of the app's main screens, under the bar that switches between them."""

    def __init__(self, name: str, store: Store) -> None:
        super().__init__(name)
        self.store = store

    def compose(self) -> ComposeResult:
        with Horizontal(id="bar"):
            for key, page in enumerate(PAGES, 1):
                yield Label(
                    f"[@click=app.switch_mode('{page}')] {key} {page.title()} [/]",
                    id=f"to_{page}",
                    classes="current" if page == self.name else "",
                )
            yield Label(self.sub_title or "", id="hint", markup=False)
        yield from self.contents()
        yield Footer(show_command_palette=False)

    def contents(self) -> ComposeResult:
        yield Label("Nothing here yet.", classes="empty")


def fit_heading(title: str, value: str, across: str, width: int) -> str:
    """A title and its value between two corners, with as much space as there's room for."""
    room = width - 2
    short = value.partition(" ")[0]
    afters = [f" {value} ", f"{value} ", f" {short} ", f"{short} ", short]
    for before in (f"{across} {title} ", f" {title} "):
        for after in afters if value else [""]:
            if len(before) + len(after) <= room:
                return before + across * (room - len(before) - len(after)) + after
    return f" {title} "[:room].ljust(room, across)


class Tile(Widget, can_focus=True):
    """One stat in a box, with a heavier edge while it's selected."""

    stat = reactive(Stat(""))

    def render(self) -> Content:
        left, across, right = "┏━┓" if self.has_focus else "┌─┐"
        edge = "$text" if self.has_focus else MUTED
        heading = fit_heading(self.stat.title, self.stat.value, across, self.size.width)
        wide, high = self.size.width - 4, self.size.height - 3
        note = next((note for note in self.stat.notes if len(note) <= wide), "")
        rows: list[list[Cell]] = [[(note, MUTED)]]
        if self.stat.draw:
            rows += self.stat.draw(wide, high)
        else:
            rows += [[(line, "")] for line in wrap(self.stat.needs, max(1, wide))]
        rows += [[("", "")]] * (self.size.height - 2 - len(rows))

        side, bottom = ("┃", "┗━┛") if self.has_focus else ("│", "└─┘")
        pieces: list[Cell] = [(f"{left}{heading}{right}\n", edge)]
        for row in rows:
            space = " " * (wide - sum(len(text) for text, _ in row))
            pieces += [(f"{side} ", edge), *row, (f"{space} {side}\n", edge)]
        end = bottom[0] + across * (self.size.width - 2) + bottom[2]
        return Content.assemble(*pieces, (end, edge))


class Home(Page):
    """The main stats at a glance."""

    # Widgets in a row, under the large one.
    ACROSS = 3
    BINDINGS: ClassVar[list[BindingType]] = [
        ("enter", "app.switch_mode('charts')", "Chart"),
        ("a", "accept", "Accept"),
        ("e", "widgets", "Widgets"),
        ("w", "days", "Days"),
        Binding("escape", "app.switch_mode('home')", show=False),
        Binding("pageup", "scroll_report(-1)", show=False),
        Binding("pagedown", "scroll_report(1)", show=False),
        Binding("left", "move(-1)", show=False),
        Binding("right", "move(1)", show=False),
        Binding("up", f"move({-ACROSS})", show=False),
        Binding("down", f"move({ACROSS})", show=False),
    ]

    def __init__(self, name: str, store: Store) -> None:
        super().__init__(name, store)
        self.offer: Week | None = None
        self.sections: list[Section] = []
        self.days = 7

    def action_move(self, by: int) -> None:
        tiles = [*self.query(Tile)]
        now = next((n for n, tile in enumerate(tiles) if tile.has_focus), 0)
        new = 1 if now == 0 and by == self.ACROSS else max(0, now + by)
        last = len(tiles) - 1
        if new > last and (now - 1) // self.ACROSS < (last - 1) // self.ACROSS:
            new = last
        if new <= last:
            tiles[new].focus()

    def contents(self) -> ComposeResult:
        with Horizontal():
            with Container(id="report"):
                yield Label(markup=False)
            with Container(id="tiles"):
                yield Grid()

    async def on_screen_resume(self) -> None:
        await self.show_chosen()
        self.reload()

    async def show_chosen(self) -> None:
        """Show the chosen widgets, if they aren't the ones on screen."""
        names, shown = self.store.profile().widgets, [*self.query(Tile)]
        if names == tuple(tile.id for tile in shown):
            return
        grid, rows = self.query_one(Grid), ceil((len(names) - 1) / self.ACROSS)
        with self.app.batch_update():
            await grid.remove_children()
            grid.styles.grid_rows = "8fr" + " 7fr" * rows
            grid.styles.min_height = 8 + 7 * rows
            await grid.mount(*(Tile(id=name) for name in names))
        self.query(Tile).first().focus()

    def reload(self) -> None:
        today = dt.date.today()
        found = this_week(self.store, today)
        self.offer, self.sections = found.offer, read_report(self.store, found, today)
        stats = read_stats(self.store, found, today, self.days)
        for tile in self.query(Tile):
            tile.stat = stats[tile.id or ""]
        self.query_one("#hint", Label).update(
            f"{today:%a} {today.day} {today:%b} · last {self.days} days"
        )
        self.on_resize()
        self.refresh_bindings()

    def on_resize(self) -> None:
        space = self.query_one("#report").size
        text = fit(self.sections, max(1, space.width), space.height)
        self.query_one("#report Label", Label).update(text)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        return action != "accept" or self.offer is not None

    def action_days(self) -> None:
        self.days = {7: 14, 14: 28, 28: 7}[self.days]
        self.reload()

    def action_widgets(self) -> None:
        self.app.push_screen(WidgetsDialog(self.store))

    def action_scroll_report(self, pages: int) -> None:
        panel = self.query_one("#report")
        panel.scroll_relative(y=pages * panel.size.height, animate=False)

    def action_accept(self) -> None:
        if self.offer:
            week = self.offer
            self.store.save_target(week)
            self.reload()


class Log(Page):
    """Everything logged, newest first."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("m", "measure", "Measure"),
        ("d,delete", "remove", "Remove"),
        ("g", "go_to", "Go to date"),
        Binding("left_square_bracket", "month(-1)", show=False),
        Binding("right_square_bracket", "month(1)", show=False),
    ]

    SUB_TITLE = "Enter edits a day, [ ] moves a month"

    def __init__(self, name: str, store: Store) -> None:
        super().__init__(name, store)
        self.logged: dict[dt.date, list[Entry]] = {}
        # The date of each row, newest first.
        self.days: list[dt.date] = []
        # Dates that someone went to, which might have nothing logged.
        self.visited: set[dt.date] = set()

    def contents(self) -> ComposeResult:
        yield DataTable(cursor_type="row")
        yield Label("Nothing logged yet. Press L to log a day.", classes="empty")

    def on_screen_resume(self) -> None:
        self.reload(self.day)

    def reload(self, day: dt.date) -> None:
        """Read everything again, and select a date or the row nearest to it."""
        self.logged = {}
        for kind in KINDS:
            for entry in self.store.all(kind):
                self.logged.setdefault(entry.date, []).append(entry)
        found = self.visited | self.logged.keys()
        self.days = with_missed(found | {dt.date.today()}) if found else []

        table, profile = self.query_one(DataTable), self.store.profile()
        table.clear(columns=True)
        unit = profile.weight_unit
        table.add_columns("Date", unit, "Food (kcal, grams)", "M", "Body fat %")
        for then in self.days:
            cells = describe_day(self.logged.get(then, []), profile)
            table.add_row(f"{then:%a} {then}", *map(Text, cells))
        self.select(day)
        self.query_one(".empty").display = not self.logged

    @property
    def day(self) -> dt.date:
        """The date of the row that's selected."""
        row = self.query_one(DataTable).cursor_row
        return self.days[row] if self.days else dt.date.today()

    def select(self, day: dt.date) -> None:
        if self.days:
            nearest = min(self.days, key=lambda then: abs(then - day))
            self.query_one(DataTable).move_cursor(row=self.days.index(nearest))

    def go_to(self, day: dt.date) -> None:
        if day in self.days:
            self.select(day)
        else:
            self.visited.add(day)
            self.reload(day)

    def action_go_to(self) -> None:
        dialog = GoTo(self.day)
        self.app.push_screen(
            dialog, lambda going: self.go_to(dialog.day) if going else None
        )

    def action_month(self, by: int) -> None:
        """Stops at each end, and at the next row if there's a long gap."""
        if not self.days:
            return
        day = months_away(self.day, by)
        if by < 0:
            self.select(
                next((then for then in self.days if then <= day), self.days[-1])
            )
        else:
            after = (then for then in reversed(self.days) if then >= day)
            self.select(next(after, self.days[0]))

    def action_measure(self) -> None:
        self.app.push_screen(measurements_dialog(self.store, self.day))

    def action_remove(self) -> None:
        entries = self.logged.get(self.day)
        if not entries:
            return

        def remove(entry: Entry | None) -> None:
            if entry:
                self.store.save(removing=[entry])
                self.reload(self.day)

        self.app.push_screen(Remove(self.day, entries, self.store.profile()), remove)

    def on_data_table_row_selected(self) -> None:
        self.app.push_screen(daily_dialog(self.store, self.day, self.day))


PAGES = {"home": Home, "charts": Page, "body": Page, "plan": Page, "log": Log}


class TrendlineApp(App[None]):
    TITLE = "trendline"
    CSS_PATH = "app.tcss"
    DEFAULT_MODE = "home"
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding(str(key), f"switch_mode('{page}')", page.title(), show=False)
        for key, page in enumerate(PAGES, 1)
    ] + [
        ("escape", "switch_mode('home')", "Home"),
        ("l", "log_day", "Log a day"),
        ("s", "settings", "Settings"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        for name, page in PAGES.items():
            self.add_mode(name, partial(page, name, store))

    def get_css_variables(self) -> dict[str, str]:
        """Adds an orange for the target line on the background, and one on the bars."""
        variables = super().get_css_variables()
        bar = Color.parse(variables["primary"])
        light, dark = "#ffc470", "#963f00"
        variables["target"] = light if self.current_theme.dark else dark
        variables["target-on-bar"] = light if bar.brightness < 0.55 else dark
        return variables

    def on_mount(self) -> None:
        if self.store.is_new():
            self.action_settings()

    def action_log_day(self) -> None:
        today = dt.date.today()
        self.push_screen(daily_dialog(self.store, today, today - DAY))

    def action_settings(self) -> None:
        self.push_screen(SettingsDialog(self.store))
