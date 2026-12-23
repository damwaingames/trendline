"""The log screen, with going to a date and removing an entry."""

import datetime as dt
from itertools import pairwise
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.widgets import DataTable, Label

from trendline.describe import (
    ASIDE,
    describe,
    describe_day,
    describe_fully,
    short_date,
)
from trendline.dialogs import Ask, Form, FormInput, Pick
from trendline.entries import MAX_KCAL, Entry, possible_date, read_date
from trendline.estimate import set_aside
from trendline.logging_dialogs import daily_dialog, measurements_dialog
from trendline.page import DAY, Page, months_away
from trendline.profile import Profile
from trendline.store import Store
from trendline.week import read_trend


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


class GoTo(Form[dt.date]):
    SAVE = "Go"

    def __init__(self, day: dt.date) -> None:
        super().__init__()
        self.day = day

    def fields(self) -> ComposeResult:
        yield Label("Go to which date?")
        yield FormInput(str(self.day), id="date", compact=True)

    def save(self) -> dt.date:
        return possible_date(read_date(self.typed("date")))


class Remove(Pick[Entry]):
    """A day's entries, to pick the one to remove. It asks before closing with one."""

    def __init__(self, day: dt.date, entries: list[Entry], profile: Profile) -> None:
        super().__init__(
            f"Remove which from {short_date(day)}?",
            [describe(entry, profile) for entry in entries],
        )
        self.day, self.entries, self.profile = day, entries, profile

    def action_pick(self, place: int) -> None:
        entry = self.entries[place]
        details = describe_fully(entry, self.profile)

        def answered(yes: bool | None) -> None:
            if yes:
                self.dismiss(entry)

        question = f"Remove {details} from {short_date(self.day)}?"
        self.after_presses(lambda: self.app.push_screen(Ask(question), answered))


class Log(Page):
    """Everything logged, newest first."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("m", "measure", "Measure"),
        ("d,delete", "remove", "Remove"),
        ("g", "go_to", "Go to"),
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
        yield Label(id="set_aside")

    def on_screen_resume(self) -> None:
        self.reload(self.day)

    def reload(self, day: dt.date) -> None:
        """Read everything again, and select a date or the row nearest to it."""
        records = self.store.read()
        self.logged = {}
        for entries in records.logged:
            for entry in entries:
                self.logged.setdefault(entry.date, []).append(entry)
        found = self.visited | self.logged.keys()
        self.days = with_missed(found | {dt.date.today()}) if found else []
        aside = set_aside(read_trend(records)[0])

        table, profile = self.query_one(DataTable), records.profile
        table.clear(columns=True)
        unit = profile.weight_unit
        table.add_columns("Date", unit, "Food (kcal, grams)", "M", "Body fat %")
        for then in self.days:
            cells = describe_day(self.logged.get(then, []), profile, then in aside)
            table.add_row(f"{then:%a} {then}", *map(Text, cells))
        self.select(day)
        self.query_one(".empty").display = not self.logged
        reasons = ["too far from the trend"] if aside else []
        if records.not_counted:
            reasons.append(f"over {MAX_KCAL:,} kcal")
        key = self.query_one("#set_aside", Label)
        key.update(f"{ASIDE} set aside, {' or '.join(reasons)}")
        key.display = bool(reasons)

    @property
    def day(self) -> dt.date:
        """The date of the row that's selected."""
        row = self.query_one(DataTable).cursor_row
        return self.days[row] if self.days else dt.date.today()

    def select(self, day: dt.date) -> None:
        if self.days:
            nearest = min(self.days, key=lambda then: abs(then - day))
            self.query_one(DataTable).move_cursor(row=self.days.index(nearest))

    def go_to(self, day: dt.date | None) -> None:
        if not day:
            return
        if day in self.days:
            self.select(day)
        else:
            self.visited.add(day)
            self.reload(day)

    def action_go_to(self) -> None:
        self.app.push_screen(GoTo(self.day), self.go_to)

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
