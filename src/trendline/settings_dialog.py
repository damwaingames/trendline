"""The settings dialog."""

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.events import DescendantFocus
from textual.widgets import Button, Input, Label, Select

from trendline.dialogs import Dialog
from trendline.profile import HELP, Profile
from trendline.settings import CHOICES, SETTINGS, change_settings, show_setting
from trendline.store import Store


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
                            allow_blank=Profile.model_fields[name].default is None,
                            id=name,
                            compact=True,
                        )
                    else:
                        yield Input(value, id=name, compact=True)
                if name in HELP:
                    yield Label(HELP[name], id=f"help_{name}", classes="help")
        yield Label(id="problem", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Save ^S", id="save", variant="primary")
            yield Button("Cancel Esc", id="cancel")

    def on_descendant_focus(self, event: DescendantFocus) -> None:
        """Scrolling to a field stops before its help, so go on to that as well."""
        for text in self.query(f"#help_{event.widget.id}"):
            self.call_after_refresh(text.scroll_visible, animate=False)

    def save(self) -> None:
        typed = {}
        for name in SETTINGS:
            value = self.query_one(
                f"#{name}", Select if name in CHOICES else Input
            ).value
            text = "" if value is Select.NULL else str(value).strip()
            if text != show_setting(self.old, name):
                typed[name] = text
        self.store.save_profile(change_settings(self.old, typed))
