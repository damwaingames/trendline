"""What every screen of the app shares."""

import datetime as dt
from calendar import monthrange

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Footer, Label

from trendline.store import Store

DAY = dt.timedelta(days=1)
MUTED = "$text-muted"
PAGES = ("home", "charts", "body", "plan", "log")


def months_away(day: dt.date, months: int) -> dt.date:
    """The same day of another month, or that month's last day if it's shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return dt.date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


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
