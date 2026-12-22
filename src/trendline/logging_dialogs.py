"""The dialogs for logging weight, food, body fat and measurements."""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import ClassVar, Literal

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Input, Label

from trendline.describe import (
    LENGTHS,
    NUTRIENTS,
    ends,
    label,
    save_far_weight,
    save_high_calories,
    short_date,
)
from trendline.dialogs import Ask, Dialog
from trendline.entries import (
    ASK_KCAL,
    BodyFat,
    Entry,
    Food,
    Measurements,
    WeighIn,
    not_in_future,
    number,
    percent_range,
    read_date,
)
from trendline.page import DAY
from trendline.planning import scale_names
from trendline.profile import CM_PER, KG_PER
from trendline.store import Store
from trendline.week import far_from_trend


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
            day = not_in_future(read_date(event.value))
        except ValueError:
            return
        if day != self.day:
            self.post_message(self.Moved(self, day))

    def changes(self) -> list[Entry]:
        typed = self.query_one(f"#{self.date_id}", Input).value
        day = not_in_future(read_date(typed))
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


class EntriesDialog(Dialog[None]):
    BINDINGS: ClassVar[list[BindingType]] = [("ctrl+n", "save_next", "Save and next")]
    EXTRA: ClassVar[dict[str, str]] = {"save_next": "Save and next ^N"}

    def __init__(self, store: Store, *panels: DatePanel) -> None:
        super().__init__()
        self.store, self.panels = store, panels

    def fields(self) -> ComposeResult:
        with Horizontal(classes="dialog panels"):
            yield from self.panels

    def on_mount(self) -> None:
        self.focus_first()

    def focus_first(self) -> None:
        self.query_one(f"#{self.panels[0].boxes[0].id}").focus()

    def on_date_panel_moved(self, event: DatePanel.Moved) -> None:
        """Food stays on the day before the weigh-in, unless it was moved away."""
        if self.waiting:
            return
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

    def question(self) -> str | None:
        records, asked = self.store.read(), []
        for panel in self.panels:
            for entry in panel.changes():
                match entry:
                    case WeighIn(weight_kg=float(kg)):
                        far = far_from_trend(records, entry.date, kg)
                        if far:
                            asked.append(save_far_weight(far, records.profile))
                    case Food(kcal=float(kcal)) if kcal > ASK_KCAL:
                        asked.append(save_high_calories(kcal))
        return "\n\n".join(asked) or None

    def save(self) -> None:
        changed = [*panel.changes() for panel in self.panels]
        self.store.save(
            *(entry for entry in changed if not entry.empty),
            removing=[entry for entry in changed if entry.empty],
        )

    def action_save_next(self) -> None:
        self.save_then(self.next_day)

    def next_day(self, _: None) -> None:
        if self.panels[0].day >= dt.date.today():
            self.dismiss(None)
            return
        for panel in self.panels:
            panel.settle()
            if panel.day < dt.date.today():
                panel.move(panel.day + DAY)
        self.focus_first()


def daily_dialog(store: Store, weighed: dt.date, eaten: dt.date) -> EntriesDialog:
    profile = store.profile()
    unit = profile.weight_unit
    others = [name for name in scale_names(store) if name != profile.scale]
    morning = [
        amount(f"Weight ({unit})", "weight_kg", WeighIn, KG_PER[unit]),
        body_fat("Scale fat %", "fat_scale", "scale", profile.scale),
        *(
            body_fat(
                f"{name or 'Unnamed'} fat %", f"fat_{n}", "scale", name, extra=True
            )
            for n, name in enumerate(others)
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
