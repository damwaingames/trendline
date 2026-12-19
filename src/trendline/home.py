"""The home screen, its widgets and the dialog for choosing them."""

import datetime as dt
from collections.abc import Collection
from math import ceil
from textwrap import wrap
from typing import ClassVar

from rich.segment import Segment
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container, Grid, Horizontal, Vertical
from textual.content import Content
from textual.reactive import reactive
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Button, Label, SelectionList

from trendline.charts import open_chart
from trendline.dialogs import Dialog
from trendline.graph import Cell
from trendline.page import MUTED, Page
from trendline.report import Section, fit, read_report
from trendline.stats import TITLES, Stat, read_stats
from trendline.store import Store
from trendline.targets import Week
from trendline.week import this_week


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
        if self.stat.graph:
            rows += self.stat.graph.draw(wide, high)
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
        ("enter", "chart", "Chart"),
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
        self.read()
        await self.show_chosen(self.found.records.profile.widgets)
        self.draw()

    def read(self) -> None:
        self.found = this_week(self.store.read(), dt.date.today())

    async def show_chosen(self, names: tuple[str, ...]) -> None:
        """Show the chosen widgets, if they aren't the ones on screen."""
        if names == tuple(tile.id for tile in self.query(Tile)):
            return
        grid, rows = self.query_one(Grid), ceil((len(names) - 1) / self.ACROSS)
        with self.app.batch_update():
            await grid.remove_children()
            grid.styles.grid_rows = "8fr" + " 7fr" * rows
            grid.styles.min_height = 8 + 7 * rows
            await grid.mount(*(Tile(id=name) for name in names))
        self.query(Tile).first().focus()

    def draw(self) -> None:
        found, today = self.found, self.found.day
        self.offer, self.sections = found.offer, read_report(found)
        stats = read_stats(found, self.days)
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

    async def action_chart(self) -> None:
        chosen = next(tile.id for tile in self.query(Tile) if tile.has_focus)
        await open_chart(self.app, chosen or "")

    def action_days(self) -> None:
        self.days = {7: 14, 14: 28, 28: 7}[self.days]
        self.draw()

    def action_widgets(self) -> None:
        self.app.push_screen(WidgetsDialog(self.store))

    def action_scroll_report(self, pages: int) -> None:
        panel = self.query_one("#report")
        panel.scroll_relative(y=pages * panel.size.height, animate=False)

    def action_accept(self) -> None:
        if self.offer:
            week = self.offer
            self.store.save_target(week)
            self.read()
            self.draw()
