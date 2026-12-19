"""The app: everything the commands can log, on screen."""

import datetime as dt
from functools import partial
from typing import ClassVar

from textual.app import App
from textual.binding import Binding, BindingType
from textual.color import Color

from trendline.body import Body
from trendline.charts import Charts
from trendline.home import Home
from trendline.log import Log
from trendline.logging_dialogs import daily_dialog
from trendline.page import DAY, PAGES
from trendline.plan import Plan
from trendline.settings_dialog import SettingsDialog
from trendline.store import Store

SCREENS = {"home": Home, "charts": Charts, "body": Body, "plan": Plan, "log": Log}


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
        for name in PAGES:
            self.add_mode(name, partial(SCREENS[name], name, store))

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
