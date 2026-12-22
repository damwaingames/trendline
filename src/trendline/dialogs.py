"""What the app's dialogs share."""

from collections.abc import Callable
from time import monotonic
from typing import ClassVar, Self

from textual.app import ComposeResult
from textual.await_complete import AwaitComplete
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Click, Key
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, Input, Label, OptionList

from trendline.entries import explain


class Popup[T](ModalScreen[T]):
    """Opens over another screen. It ignores any presses after the one that closes it."""

    waiting = False

    @property
    def ready(self) -> bool:
        return self.is_active and not self.waiting

    def after_presses(self, callback: Callable[[], object]) -> None:
        """Ignore any presses that have already arrived, then call it.

        Calling it straight away would send them to whichever screen is on top next.
        """

        def stop_waiting() -> None:
            self.waiting = False
            callback()

        if self.ready:
            self.waiting = True
            self.app.call_later(stop_waiting)

    def dismiss(self, result: T | None = None) -> AwaitComplete:
        close = super().dismiss
        self.after_presses(lambda: close(result))
        return AwaitComplete.nothing()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        return self.ready

    def on_key(self, event: Key) -> None:
        if not self.ready:
            event.stop()

    def action_cancel(self) -> None:
        self.dismiss()


def run_popup_action(widget: Widget, action: str, *parameters: object) -> None:
    """Run an action of the popup that a widget is in, now.

    Textual's own widgets send it a message, which a later key can overtake.
    """
    popup = widget.screen
    if isinstance(popup, Popup) and popup.ready:
        getattr(popup, f"action_{action}")(*parameters)


class PopupButton(Button):
    """Runs the popup's action that has the same name as its id."""

    def press(self) -> Self:
        with self.prevent(Button.Pressed):
            super().press()
        run_popup_action(self, self.id or "")
        return self


class FormInput(Input):
    async def action_submit(self) -> None:
        run_popup_action(self, "save")


class Ask(Popup[bool]):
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
                yield PopupButton("Yes Y", id="yes")
                yield PopupButton("No N", id="no")

    def on_mount(self) -> None:
        self.opened = monotonic()

    def action_yes(self) -> None:
        # The second click of a double click can land on Yes as the question opens.
        if monotonic() - self.opened > 0.5:
            self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class Dialog[T](Popup[T | None]):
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

    def question(self) -> str | None:
        """What to ask before saving, if what's typed looks like a mistake."""
        return None

    def compose(self) -> ComposeResult:
        yield from self.fields()
        yield Label(id="problem", markup=False)
        with Horizontal(classes="buttons"):
            yield PopupButton(self.SAVE, id="save", variant="primary")
            for action, title in self.EXTRA.items():
                yield PopupButton(title, id=action)
            yield PopupButton("Cancel Esc", id="cancel")

    def save_then(self, callback: Callable[[T], object]) -> None:
        problem = self.query_one("#problem", Label)

        def save(yes: bool | None = True) -> None:
            if not yes:
                return
            try:
                result = self.save()
            except ValueError as error:
                problem.update(explain(error))
            else:
                problem.update("")
                callback(result)

        try:
            question = self.question()
        except ValueError as error:
            problem.update(explain(error))
            return
        if question:
            self.app.push_screen(Ask(question), save)
        else:
            save()

    def action_save(self) -> None:
        self.save_then(self.dismiss)


class Options(OptionList):
    def on_click(self, event: Click) -> None:
        """The second click of a double click can land here as the list opens."""
        if event.chain > 1:
            event.prevent_default()

    def action_select(self) -> None:
        if self.highlighted is not None:
            run_popup_action(self, "pick", self.highlighted)


class Pick[T](Popup[T | None]):
    """A question with a list to pick the answer from."""

    BINDINGS: ClassVar[list[BindingType]] = [("escape", "cancel", "Cancel")]

    def __init__(self, question: str, options: list[str]) -> None:
        super().__init__()
        self.question, self.options = question, options

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield Label(self.question, markup=False)
            yield Options(*self.options, compact=True, markup=False)
            with Horizontal(classes="buttons"):
                yield PopupButton("Cancel Esc", id="cancel")

    def action_pick(self, place: int) -> None:
        raise NotImplementedError


class Form[T](Dialog[T]):
    """A few fields in a small box. Enter saves, like the button does."""

    def compose(self) -> ComposeResult:
        with Vertical(classes="question"):
            yield from super().compose()

    def typed(self, name: str) -> str:
        return self.query_one(f"#{name}", Input).value.strip()


def field(title: str, name: str, value: str = "") -> ComposeResult:
    with Horizontal(classes="field"):
        yield Label(title)
        yield FormInput(value, id=name, compact=True)
