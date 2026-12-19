"""The Plan screen: this week's days, the usual week, and breaks."""

import datetime as dt
from functools import partial
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.widgets import DataTable, Label, OptionList

from trendline.describe import short_date
from trendline.dialogs import Ask, Form, Pick, ending, field
from trendline.entries import not_in_future, number
from trendline.page import DAY, Page, refill
from trendline.planning import (
    remove_type,
    set_break,
    set_type,
    spelled,
    weekday,
    weekdays_of,
)
from trendline.profile import WEEKDAYS, Profile
from trendline.records import Records
from trendline.report import needed, past
from trendline.store import Store
from trendline.targets import Break, calories_on, week_extras, week_of
from trendline.week import ThisWeek, missing_for, past_week, this_week


class DayType(Pick[None]):
    """The day types, to pick one for a single date."""

    def __init__(self, store: Store, day: dt.date) -> None:
        profile = store.profile()
        usual = profile.usual_week.get(WEEKDAYS[day.weekday()], "")
        others = [name for name in profile.day_types if name != usual]
        super().__init__(
            f"What kind of day is {short_date(day)}?",
            [f"Usual ({usual or 'no type'})", *others],
        )
        self.store, self.day = store, day
        self.names = [None, *others]

    def on_mount(self) -> None:
        now = self.store.changed_days().get(self.day)
        place = self.names.index(now) if now in self.names else 0
        self.query_one(OptionList).highlighted = place

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.store.change_day(self.day, self.names[event.option_index])
        self.dismiss(None)


class TypeDialog(Form):
    """A day type's extra calories and weekdays. Without a name, it's a new one."""

    def __init__(self, store: Store, name: str) -> None:
        super().__init__()
        self.store, self.old = store, name

    def compose(self) -> ComposeResult:
        profile = self.store.profile()
        extra = profile.day_types.get(self.old)
        with Vertical(classes="question"):
            yield Label(self.old or "Add a day type.", markup=False)
            if not self.old:
                yield from field("Name", "name")
            yield from field(
                "Extra calories", "extra", "" if extra is None else f"{extra:g}"
            )
            yield from field(
                "Weekdays", "weekdays", " ".join(weekdays_of(profile, self.old))
            )
            yield from ending("Such as mon wed fri.")

    def save(self) -> None:
        name = self.old or self.typed("name")
        if not name:
            raise ValueError("Give it a name.")
        known = spelled(self.store.profile(), name)
        if not self.old and known in self.store.profile().day_types:
            raise ValueError(f"You already have {known}. Enter on it changes it.")
        weekdays = self.typed("weekdays").replace(",", " ").split()
        taken = [weekday(day) for day in weekdays]
        set_type(self.store, name, number(self.typed("extra") or "0"), taken)


class BreakDialog(Form):
    """A break's first and last days. Without one, it's a new one."""

    def __init__(self, store: Store, rest: Break | None) -> None:
        super().__init__()
        self.store, self.old = store, rest

    def compose(self) -> ComposeResult:
        first, last = self.old or (dt.date.today(), "")
        with Vertical(classes="question"):
            yield Label("Change this break." if self.old else "Add a break.")
            yield from field("First day", "first", str(first))
            yield from field("Last day", "last", str(last))
            yield from ending("Two weeks, if you leave the last day blank.")

    def save(self) -> None:
        first, last = self.typed("first"), self.typed("last")
        set_break(
            self.store,
            read_date(first),
            read_date(last) if last else None,
            self.old.first if self.old else None,
        )


class PastWeek(Form):
    """The date to work out a week from. The week is in `found` once it's done."""

    found: ThisWeek

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label("Work out a past week, as if you'd asked then.")
            yield from field("First day", "start")
            yield from ending(
                "It needs food on each of the 28 days before. Nothing is saved until "
                "you've seen the targets.",
                "Work out",
            )

    def save(self) -> None:
        start = not_in_future(read_date(self.typed("start")))
        records = self.store.read()
        if gaps := missing_for(records, start):
            raise ValueError(f"Log these first: {', '.join(gaps)}.")
        self.found = past_week(records, start)
        if needs := needed(self.found):
            raise ValueError(needs[0])


def read_date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"Give a date like 2026-01-31, not {text!r}.") from None


class Editable(DataTable):
    """A list that can be added to and removed from."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("n", "screen.add", "Add"),
        ("d,delete", "screen.remove", "Remove"),
    ]

    @property
    def chosen(self) -> str:
        """The key of the row that's selected, or nothing in an empty list."""
        keys = [key.value or "" for key in self.rows]
        return keys[self.cursor_row] if keys else ""


class Plan(Page):
    BINDINGS: ClassVar[list[BindingType]] = [("p", "past", "Past week")]
    SUB_TITLE = "Enter: edit, Tab: next list"

    def __init__(self, name: str, store: Store) -> None:
        super().__init__(name, store)
        # By the key of each one's row.
        self.breaks: dict[str, Break] = {}

    def contents(self) -> ComposeResult:
        yield DataTable(id="week", cursor_type="row")
        yield Editable(id="types", cursor_type="row")
        yield Editable(id="breaks", cursor_type="row")

    def on_screen_resume(self) -> None:
        self.reload()

    def reload(self) -> None:
        records = self.store.read()
        self.show_week(records)
        self.show_types(records.profile)
        self.show_breaks(records.breaks)

    def show_week(self, records: Records) -> None:
        """The seven days that today is in, counted from when targets were given."""
        today, profile = dt.date.today(), records.profile
        given, changed = records.given, records.changed
        start = today - (today - (week_of(today, given) or today)).days % 7 * DAY
        rows = []
        for day, name, _ in week_extras(profile, start, changed):
            usual = profile.usual_week.get(WEEKDAYS[day.weekday()], "")
            if name != usual:
                name = f"{name}, usually {usual or 'no type'}"
            kcal = calories_on(day, profile, given, changed)
            rows.append((str(day), short_date(day), Text(name), str(kcal or "")))
        refill(
            self.query_one("#week", DataTable), ["This week", "Type", "Calories"], rows
        )
        offer = this_week(records, today).offer
        hint = "Home has new targets to accept" if offer else self.SUB_TITLE or ""
        self.query_one("#hint", Label).update(hint)

    def show_types(self, profile: Profile) -> None:
        rows = []
        for name, extra in profile.day_types.items():
            usual = " ".join(weekdays_of(profile, name)).title()
            rows.append((name, Text(name), f"{extra:g}", usual))
        title = "Day types" if rows else "Day types (none yet, N adds one)"
        columns = [title, "Extra calories", "Usually on"]
        refill(self.query_one("#types", DataTable), columns, rows)

    def show_breaks(self, breaks: list[Break]) -> None:
        """Newest first, so a long history doesn't hide what's planned."""
        self.breaks = {str(rest.first): rest for rest in reversed(breaks)}
        rows = [
            (key, short_date(first), short_date(last), str((last - first).days + 1))
            for key, (first, last) in self.breaks.items()
        ]
        title = "Breaks" if rows else "Breaks (none yet, N adds one)"
        refill(self.query_one("#breaks", DataTable), [title, "Last day", "Days"], rows)

    def open(self, table: str, key: str) -> None:
        """What edits a row, or adds one without a key."""
        match table:
            case "week":
                self.app.push_screen(DayType(self.store, dt.date.fromisoformat(key)))
            case "types":
                self.app.push_screen(TypeDialog(self.store, key))
            case "breaks":
                self.app.push_screen(BreakDialog(self.store, self.breaks.get(key)))

    def action_add(self) -> None:
        if isinstance(self.focused, Editable):
            self.open(self.focused.id or "", "")

    def action_remove(self) -> None:
        table = self.focused
        if not isinstance(table, Editable) or not (key := table.chosen):
            return
        if table.id == "breaks":
            first, last = self.breaks[key]
            question = (
                f"Remove the break from {short_date(first)} to {short_date(last)}?"
            )
            act = partial(self.store.remove_break, first)
        else:
            question = (
                f"Remove {key}? It also goes from your usual week, and from any dates "
                "you changed to it."
            )
            act = partial(remove_type, self.store, key)

        def remove(yes: bool | None) -> None:
            if yes:
                act()
                self.reload()

        self.app.push_screen(Ask(question), remove)

    def action_past(self) -> None:
        form = PastWeek(self.store)

        def ask(done: bool | None) -> None:
            week = form.found.offer if done else None
            if not week:
                return

            def save(yes: bool | None) -> None:
                if yes:
                    self.store.save_target(week)
                    self.reload()

            question = past(form.found, week)
            self.app.push_screen(Ask(question), save)

        self.app.push_screen(form, ask)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.open(event.data_table.id or "", event.row_key.value or "")
