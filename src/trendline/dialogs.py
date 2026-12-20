"""What the app's dialogs share."""

from collections.abc import Callable
from time import monotonic
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Click
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList

from trendline.entries import explain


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
        with VerticalScroll(classes="question", can_focus=False):
            yield Label(self.question, markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Yes Y", id="yes")
                yield Button("No N", id="no")

    def on_mount(self) -> None:
        self.opened = monotonic()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        yes = event.button.id == "yes"
        # The second click of a double click can land on Yes as the question opens.
        if not yes or monotonic() - self.opened > 0.5:
            self.dismiss(yes)


class Dialog[T](ModalScreen[T | None]):
    """Fields with buttons under them. It stays open until what's typed can be saved.

    It closes with what `save` returns, or with None if it's cancelled.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        ("ctrl+s", "save", "Save"),
        ("escape", "cancel", "Cancel"),
    ]
    SAVE = "Save ^S"
    # Buttons between Save and Cancel, by the action they run.
    EXTRA: ClassVar[dict[str, str]] = {}

    def fields(self) -> ComposeResult:
        raise NotImplementedError

    def save(self) -> T:
        raise NotImplementedError

    def compose(self) -> ComposeResult:
        yield from self.fields()
        yield Label(id="problem", markup=False)
        with Horizontal(classes="buttons"):
            yield Button(self.SAVE, id="save", variant="primary")
            for action, title in self.EXTRA.items():
                yield Button(title, id=action)
            yield Button("Cancel Esc", id="cancel")

    def save_then(self, act: Callable[[T], object]) -> None:
        problem = self.query_one("#problem", Label)
        try:
            result = self.save()
        except ValueError as error:
            problem.update(explain(error))
        else:
            problem.update("")
            act(result)

    def action_save(self) -> None:
        self.save_then(self.dismiss)

    def action_cancel(self) -> None:
        self.dismiss(None)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        await self.run_action(f"screen.{event.button.id}")


class Options(OptionList):
    def on_click(self, event: Click) -> None:
        """The second click of a double click can land here as the list opens."""
        if event.chain > 1:
            event.prevent_default()


class Pick[T](ModalScreen[T | None]):
    """A question with a list to pick the answer from."""

    BINDINGS: ClassVar[list[BindingType]] = [("escape", "dismiss(None)", "Cancel")]

    def __init__(self, question: str, options: list[str]) -> None:
        super().__init__()
        self.question, self.options = question, options

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label(self.question, markup=False)
            yield Options(*self.options, compact=True, markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel Esc")

    def on_button_pressed(self) -> None:
        self.dismiss(None)


class Form[T](Dialog[T]):
    """A few fields in a small box. Enter saves, like the button does."""

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield from super().compose()

    def typed(self, name: str) -> str:
        return self.query_one(f"#{name}", Input).value.strip()

    def on_input_submitted(self) -> None:
        self.action_save()


def field(title: str, name: str, value: str = "") -> ComposeResult:
    with Horizontal(classes="field"):
        yield Label(title)
        yield Input(value, id=name, compact=True)
