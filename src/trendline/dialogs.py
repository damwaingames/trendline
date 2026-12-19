"""What the app's dialogs share."""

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
            with Horizontal():
                yield Button("Yes Y", id="yes")
                yield Button("No N", id="no")

    def on_mount(self) -> None:
        self.opened = monotonic()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        yes = event.button.id == "yes"
        # The second click of a double click can land on Yes as the question opens.
        if not yes or monotonic() - self.opened > 0.5:
            self.dismiss(yes)


class Dialog(ModalScreen[bool]):
    """Fields with buttons under them. It stays open until what's typed can be saved."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("ctrl+s", "save", "Save"),
        ("escape", "cancel", "Cancel"),
    ]

    def save(self) -> None:
        raise NotImplementedError

    def saved(self) -> bool:
        problem = ""
        try:
            self.save()
        except ValueError as error:
            problem = explain(error)
        self.query_one("#problem", Label).update(problem)
        return not problem

    def action_save(self) -> None:
        if self.saved():
            self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)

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
            with Horizontal():
                yield Button("Cancel Esc")

    def on_button_pressed(self) -> None:
        self.dismiss(None)


class Form(Dialog):
    """A few fields. Enter saves, like the button does."""

    def typed(self, name: str) -> str:
        return self.query_one(f"#{name}", Input).value.strip()

    def on_input_submitted(self) -> None:
        self.action_save()


def field(title: str, name: str, value: str = "") -> ComposeResult:
    with Horizontal(classes="field"):
        yield Label(title)
        yield Input(value, id=name, compact=True)


def ending(note: str, action: str = "Save") -> ComposeResult:
    yield Label(note, classes="help")
    yield Label(id="problem", markup=False)
    with Horizontal():
        yield Button(f"{action} ^S", id="save", variant="primary")
        yield Button("Cancel Esc", id="cancel")
