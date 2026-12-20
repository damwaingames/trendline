import asyncio

import pytest
from factories import days_ago, log_loss, log_readings
from textual import events
from textual.widgets import Input

from trendline.app import TrendlineApp
from trendline.profile import Profile
from trendline.store import Store
from trendline.targets import Break

GAP = "gap"


@pytest.fixture
def press(tmp_path):
    """Open a dialog with some steps, then press keys with no gap, or a tiny one at GAP.

    Gives the screens and data there are afterwards. A step is a key, or the name of a
    field and what to type in it.
    """

    def press(steps, *keys):
        async def session(store):
            async with TrendlineApp(store).run_test(size=(80, 24)) as pilot:
                app = pilot.app
                for step in steps:
                    if isinstance(step, str):
                        await pilot.press(step)
                    else:
                        name, text = step
                        app.screen.query_one(f"#{name}", Input).value = text
                    await pilot.pause()
                before = store._db.total_changes
                assert len(app.screen_stack) > 1
                for key in keys:
                    if key == GAP:
                        for _ in range(2):
                            await asyncio.sleep(0)
                        continue
                    character = key if len(key) == 1 else None
                    app.post_message(events.Key(key, character))
                for _ in range(3):
                    await pilot.pause()
                return {
                    "screens": [type(screen).__name__ for screen in app.screen_stack],
                    "page": app.screen_stack[0].name,
                    "changes": store._db.total_changes - before,
                    "data": [*store._db.iterdump()],
                }

        with Store(tmp_path / "-".join(keys)) as store:
            store.save_profile(
                Profile(
                    height_cm=170,
                    age=40,
                    activity=1.5,
                    formula="midway",
                    phase="cutting",
                    rate=0.5,
                    scale="Gym",
                    day_types={"boxing": 350},
                )
            )
            log_loss(store, end=days_ago(4))
            log_readings(store, "Gym", 35, 34)
            log_readings(store, "Old", 40)
            store.save_break(Break(days_ago(60), days_ago(47)))
            return asyncio.run(session(store))

    return press


PAST_WEEK = ("4", "p", ("start", str(days_ago(5))))
REMOVE = ("5", "down", "d", "down")
TYPED_OVER = ("l", ("weight", "70"), ("weighed", str(days_ago(6))))
BREAK = ("4", "tab", "tab", "n", ("first", str(days_ago(300))))


@pytest.mark.parametrize(
    ("steps", "keys"),
    [
        pytest.param(
            ("5", "g", ("date", str(days_ago(50)))), ("enter", "enter"), id="go to"
        ),
        pytest.param(BREAK, ("enter", "escape"), id="break"),
        pytest.param(
            ("4", "tab", "n", ("name", "swim")), ("enter", "escape"), id="day type"
        ),
        pytest.param(PAST_WEEK, ("escape", "escape"), id="past week"),
        pytest.param(
            ("3", "r", "enter", ("name", "New")), ("enter", "escape"), id="rename scale"
        ),
        pytest.param(
            ("5", "l", ("weight", "79")), ("ctrl+n", "escape"), id="save and next"
        ),
        pytest.param(
            ("5", "l", ("weight", "79.5")),
            ("ctrl+s", "backspace"),
            id="edit after save",
        ),
        pytest.param(
            ("5", "l", ("weight", "79.5")),
            ("escape", "ctrl+s"),
            id="save after cancel",
        ),
        pytest.param(
            ("5", "g", ("date", str(days_ago(50)))),
            ("enter", GAP, "escape"),
            id="while closing",
        ),
        pytest.param(
            ("5", "m", ("waist", "80")), ("ctrl+s", "escape"), id="measurements"
        ),
        pytest.param(("2", "s", ("age", "41")), ("ctrl+s", "escape"), id="settings"),
        pytest.param(("e", "d"), ("escape", "enter"), id="widgets"),
        pytest.param(("4", "enter", "down"), ("enter", "enter"), id="type for one day"),
        pytest.param(("3", "r"), ("enter", "enter"), id="which scale"),
        pytest.param(REMOVE, ("enter", "escape"), id="which entry"),
        pytest.param((*REMOVE, "enter"), ("y", "escape"), id="remove entry?"),
        pytest.param(("4", "tab", "tab", "d"), ("n", "n"), id="remove break?"),
        pytest.param((*PAST_WEEK, "enter"), ("escape", "escape"), id="save week?"),
        pytest.param(TYPED_OVER, ("y", "escape"), id="replace what was typed?"),
    ],
)
def test_a_second_press_does_nothing_once_the_first_has_closed_the_dialog(
    press, steps, keys
):
    assert press(steps, *keys) == press(steps, keys[0])
