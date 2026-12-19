import re
from datetime import date, timedelta

import pytest
from factories import accept, log_loss, old_target
from textual.events import MouseDown, MouseUp
from textual.widgets import OptionList

from trendline.entries import BodyFat, Food, WeighIn
from trendline.profile import WEEKDAYS, Profile
from trendline.store import Store


def days_ago(days):
    return date.today() - timedelta(days=days)


def rows(pilot, table):
    found = pilot.app.screen.query_one(f"#{table}")
    return [[str(cell) for cell in found.get_row_at(n)] for n in range(found.row_count)]


def report(pilot):
    return pilot.app.screen.query_one("#report Label").render().plain


@pytest.fixture
def boxing(data_dir):
    """On 2377 kcal a day since two days ago, with 350 extra for boxing today."""
    today = WEEKDAYS[date.today().weekday()]
    with Store(data_dir) as store:
        store.save_profile(
            Profile(
                height_cm=170,
                age=40,
                activity=1.5,
                formula="midway",
                phase="maintenance",
                day_types={"boxing": 350, "rest": 0},
                usual_week={today: "boxing"},
            )
        )
        store.save(WeighIn(date=days_ago(3), weight_kg=80))
        accept(store, days_ago(2))


def test_changing_a_date_leaves_the_usual_week_alone(drive, run, boxing, data_dir):
    async def steps(pilot):
        await pilot.press("4")
        before = rows(pilot, "week")
        # 2377 less 350 / 7 is 2327, before the extra.
        assert [row[1:] for row in before[1:4]] == [
            ["", "2327"],
            ["boxing", "2677"],
            ["", "2327"],
        ]
        await pilot.press("down", "down", "enter", "down", "enter")
        after = rows(pilot, "week")
        assert "rest" in after[2][1]
        hint = pilot.app.screen.query_one("#hint").render().plain
        assert "new targets" in hint
        assert [row for n, row in enumerate(after) if n != 2] == [
            row for n, row in enumerate(before) if n != 2
        ]
        await pilot.press("1")
        assert "a to accept" in report(pilot)

    drive(steps)
    with Store(data_dir) as store:
        assert store.changed_days() == {days_ago(0): "rest"}
        assert list(store.profile().usual_week.values()) == ["boxing"]
    assert f"{days_ago(0)}: rest" in run("days", "list").output


async def fill(pilot, **fields):
    for name, text in fields.items():
        pilot.app.screen.query_one(f"#{name}").value = text
        await pilot.pause()


def problem(pilot):
    return pilot.app.screen.query_one("#problem").render().plain


def test_day_types_are_added_edited_and_removed(drive, run, settled, data_dir):
    async def steps(pilot):
        await pilot.press("4", "tab", "n")
        await fill(pilot, name="Boxing", extra="300", weekdays="mon, Wednesday fri")
        await pilot.press("ctrl+s")
        assert rows(pilot, "types") == [["Boxing", "300", "Mon Wed Fri"]]

        await pilot.press("enter")
        await fill(pilot, extra="250")
        await pilot.press("ctrl+s")
        assert rows(pilot, "types") == [["Boxing", "250", "Mon Wed Fri"]]
        assert "Boxing: 250 extra, mon wed fri" in run("days", "list").output

        await pilot.press("n")
        for name in ("boxing", ""):
            await fill(pilot, name=name, extra="100")
            await pilot.press("ctrl+s")
            assert problem(pilot)
        await pilot.press("escape")
        assert rows(pilot, "types") == [["Boxing", "250", "Mon Wed Fri"]]

        run("days", "change", days_ago(0), "boxing")
        await pilot.press("d", "n")
        assert len(rows(pilot, "types")) == 1
        await pilot.press("d", "y")
        assert rows(pilot, "types") == []
        assert run("days", "list").output == ""

    drive(steps)


def test_breaks_are_added_edited_and_removed(drive, run, settled, data_dir):
    start, ten_days = days_ago(-10), days_ago(-19)

    async def steps(pilot):
        await pilot.press("4", "tab", "tab", "n")
        await pilot.click("#last")
        assert pilot.app.focused.id == "last"
        await fill(pilot, first=str(start))
        await pilot.press("ctrl+s")
        assert run("breaks", "list").output == f"{start} to {days_ago(-23)}\n"
        assert rows(pilot, "breaks")[0][2] == "14"

        await pilot.press("n")
        for first, last in ((days_ago(-20), ""), (start, ""), (ten_days, start)):
            await fill(pilot, first=str(first), last=str(last))
            await pilot.press("ctrl+s")
            assert str(start) in problem(pilot) or str(ten_days) in problem(pilot)
        await pilot.press("escape")
        assert len(rows(pilot, "breaks")) == 1

        await pilot.press("enter")
        await fill(pilot, first=str(days_ago(-11)), last=str(ten_days))
        await pilot.press("ctrl+s")
        assert run("breaks", "list").output == f"{days_ago(-11)} to {ten_days}\n"
        assert rows(pilot, "breaks")[0][2] == "9"

        run("breaks", "add", days_ago(60))
        await pilot.press("1", "4", "up", "down", "d", "n", "d", "y")
        assert run("breaks", "list").output.startswith(str(days_ago(-11)))
        await pilot.press("d", "y", "d", "enter")
        assert rows(pilot, "breaks") == []

    drive(steps)


async def press_mouse(pilot, x, y):
    """As a terminal sends it, so that the app counts double clicks itself."""
    for kind in (MouseDown, MouseUp):
        pilot.app.post_message(
            kind(None, x, y, 0, 0, 1, False, False, False, screen_x=x, screen_y=y)
        )
        await pilot.pause()


def test_a_double_click_on_a_day_does_not_also_pick_a_type(drive, data_dir):
    types = {f"type {n}": n for n in range(6)}
    with Store(data_dir) as store:
        store.save_profile(Profile(day_types=types))

    async def steps(pilot):
        await pilot.press("4")
        week = pilot.app.screen.query_one("#week").region
        last = (week.x + 14, week.y + 7)
        pilot.app.screen.query_one("#week").move_cursor(row=6, column=1)
        await press_mouse(pilot, *last)
        assert pilot.app.screen.query_one(OptionList).region.contains(*last)
        await press_mouse(pilot, *last)
        assert pilot.app.store.changed_days() == {}
        await pilot.press("down", "enter")
        assert len(pilot.app.store.changed_days()) == 1

    drive(steps)


def test_long_names_leave_room_for_all_seven_days(drive, data_dir):
    names = [f"{n} upper body and a long swim afterwards" for n in range(2)]
    today = WEEKDAYS[date.today().weekday()]
    with Store(data_dir) as store:
        store.save_profile(
            Profile(day_types=dict.fromkeys(names, 0), usual_week={today: names[0]})
        )
        store.change_day(days_ago(0), names[1])

    async def steps(pilot):
        await pilot.press("4")
        week = pilot.app.screen.query_one("#week")
        assert week.max_scroll_x
        assert week.scrollable_content_region.height == 8

    drive(steps)


@pytest.fixture
def losing(run, data_dir):
    """Cutting, with all that the week from ten days ago needs, and a later DEXA."""
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway", "--calorie-floor", "1500")
    run("profile", "--phase", "cutting", "--rate", "0.5")
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(10))
        for n, percent in ((30, 30), (2, 20)):
            store.save(
                BodyFat(date=days_ago(n), method="dexa", low=percent, high=percent)
            )


def asked(pilot):
    return pilot.app.screen.query_one("Ask Label").render().plain


async def work_out(pilot, day):
    await pilot.press("4", "p")
    await fill(pilot, start=str(day))
    await pilot.press("enter")


def targets(data_dir):
    with Store(data_dir) as store:
        return store.targets()


def test_a_past_week_is_the_same_as_on_the_command_line(drive, run, losing, data_dir):
    def macros(text):
        return re.findall(r"^(Protein|Fat|Carbs)\b[: ]+\D*(\d.*) g", text, re.MULTILINE)

    shown = []

    async def steps(pilot):
        await work_out(pilot, days_ago(10))
        shown.append(asked(pilot))
        assert not targets(data_dir)
        await pilot.press("y")

    drive(steps)
    saved = targets(data_dir)
    result = run("targets", "--from", days_ago(10), answers="y\n")
    assert result.exit_code == 0, result.output
    assert list(saved) == [days_ago(10)]
    assert saved == targets(data_dir)
    assert f"{saved[days_ago(10)].kcal} kcal" in shown[0]
    assert len(macros(shown[0])) == 3
    assert macros(shown[0]) == macros(result.output)


def test_a_past_week_that_cannot_be_worked_out_says_why(drive, run, losing, data_dir):
    with Store(data_dir) as store:
        (eaten,) = [f for f in store.all(Food) if f.date == days_ago(25)]
        store.save(removing=[eaten])

    async def steps(pilot):
        await work_out(pilot, days_ago(10))
        assert str(days_ago(25)) in problem(pilot)
        assert str(days_ago(24)) not in problem(pilot)

    drive(steps)
    assert not targets(data_dir)


def test_a_past_week_cannot_start_tomorrow(drive, run, losing, data_dir):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(-1), weighed=1)

    async def steps(pilot):
        await work_out(pilot, days_ago(-1))
        assert problem(pilot)

    drive(steps)


def test_a_past_week_needs_a_phase(drive, run, losing, data_dir):
    with Store(data_dir) as store:
        store.save_profile(store.profile().model_copy(update={"phase": None}))

    async def steps(pilot):
        await work_out(pilot, days_ago(10))
        assert "phase" in problem(pilot)

    drive(steps)


def test_a_past_week_shows_the_weeks_it_would_replace(drive, losing, data_dir):
    ended, before, after = days_ago(18), days_ago(12), days_ago(8)
    with Store(data_dir) as store:
        for week, kcal in ((ended, 2700), (before, 3000), (after, 2900)):
            old_target(store, week, kcal, "cutting")
    old = targets(data_dir)

    async def steps(pilot):
        await work_out(pilot, days_ago(10))
        # At most 150 below the week before.
        assert all(kcal in asked(pilot) for kcal in ("3000", "2900", "2850"))
        assert "2700" not in asked(pilot)
        await pilot.press("n")
        assert targets(data_dir) == old

        await work_out(pilot, days_ago(10))
        await pilot.press("y")

    drive(steps)
    kcal = {day: target.kcal for day, target in targets(data_dir).items()}
    assert kcal == {ended: 2700, before: 3000, days_ago(10): 2850}
