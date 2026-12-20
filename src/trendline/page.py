"""What every screen of the app shares."""

import datetime as dt
from calendar import monthrange
from importlib.metadata import version

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import DataTable, Footer, Label

from trendline.store import Store

DAY = dt.timedelta(days=1)
MUTED = "$text-muted"
PAGES = ("home", "charts", "body", "plan", "log")


def months_away(day: dt.date, months: int) -> dt.date:
    """The same day of another month, or that month's last day if it's shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return dt.date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def refill(table: DataTable, columns: list[str], rows: list[tuple]) -> None:
    """Replace every row, and select the same one again. Each starts with its key."""
    place, keys = table.cursor_row, [key.value for key in table.rows]
    names = [name for name, *_ in rows]
    if keys and keys[place] in names:
        place = names.index(keys[place])
    table.clear(columns=True)
    table.add_columns(*columns)
    for name, *cells in rows:
        table.add_row(*cells, key=name)
    if rows:
        table.move_cursor(row=min(place, len(rows) - 1))


class Version(Widget):
    """The version, or nothing if there isn't room for all of it."""

    def render(self) -> str:
        text = f"v{version('trendline')}"
        return text if len(text) <= self.size.width else ""


class Keys(Footer):
    """The footer, with the version in the space after the keys."""

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield Version()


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
        yield Keys(show_command_palette=False)

    def contents(self) -> ComposeResult:
        raise NotImplementedError
