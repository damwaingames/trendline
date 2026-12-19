"""The log screen, with going to a date and removing an entry."""

import datetime as dt
from itertools import pairwise
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, OptionList

from trendline.describe import describe, describe_day, describe_fully, short_date
from trendline.dialogs import Ask, Dialog, Pick
from trendline.entries import KINDS, Entry, WeighIn
from trendline.logging_dialogs import daily_dialog, measurements_dialog
from trendline.page import DAY, Page, months_away
from trendline.profile import Profile
from trendline.store import Store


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


class Remove(Pick[Entry]):
    """A day's entries, to pick the one to remove. It asks before closing with one."""

    def __init__(self, day: dt.date, entries: list[Entry], profile: Profile) -> None:
        super().__init__(
            f"Remove which from {short_date(day)}?",
            [describe(entry, profile) for entry in entries],
        )
        self.day, self.entries, self.profile = day, entries, profile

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
