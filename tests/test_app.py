import asyncio
from datetime import date, timedelta

import pytest
from textual.widgets import DataTable, Input, Label

from trendline.app import TrendlineApp
from trendline.entries import KINDS, BodyFat, Food, Measurements, WeighIn
from trendline.profile import Profile
from trendline.store import Store


@pytest.fixture
def drive(data_dir):
    """Open the app on an 80 x 24 terminal and follow some steps."""

    def drive(steps):
        async def session():
            with Store(data_dir) as store:
                async with TrendlineApp(store).run_test(size=(80, 24)) as pilot:
                    await steps(pilot)

        asyncio.run(session())

    return drive


async def fill(pilot, **fields):
    for name, text in fields.items():
        pilot.app.screen.query_one(f"#{name}").value = text
        await pilot.pause()


def test_a_new_user_is_asked_to_set_up(drive, data_dir):
    async def steps(pilot):
        await fill(pilot, weight_unit="lb", height_cm="67in", age="40")
        await fill(pilot, formula="midway", phase="cutting", goal_weight_kg="165")
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        profile = store.profile()
    assert (profile.age, profile.formula, profile.phase) == (40, "midway", "cutting")
    assert profile.height_cm == pytest.approx(170.18)
    assert profile.goal_weight_kg == pytest.approx(74.84, abs=0.01)
    assert (profile.protein, profile.fat_floor) == ((1.8, 1.8), 0.6)


@pytest.fixture
def settled(data_dir):
    """Someone who has already set up."""
    with Store(data_dir) as store:
        store.save_profile(Profile(scale="Bathroom"))


def days_ago(days):
    return date.today() - timedelta(days=days)


def test_a_weeks_backlog_goes_in_day_by_day(drive, settled, data_dir):
    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weighed=str(days_ago(6)))
        for day in range(7):
            await fill(pilot, weight=f"8{day}.5", kcal=f"200{day}")
            await pilot.press("ctrl+n")
            await pilot.pause()

    drive(steps)

    with Store(data_dir) as store:
        assert store.weights() == {days_ago(6 - n): 80.5 + n for n in range(7)}
        assert store.calories() == {days_ago(7 - n): 2000 + n for n in range(7)}


def test_clearing_a_macro_empties_only_that_one(drive, settled, data_dir):
    food = Food(date=days_ago(5), kcal=2000, protein_g=150.123, fat_g=60)
    with Store(data_dir) as store:
        store.save(food, Food(date=days_ago(9), kcal=1800))

    async def steps(pilot):
        await pilot.press("5", "enter")
        await fill(pilot, fat_g="")
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        assert store.find(food) == food.model_copy(update={"fat_g": None})


def test_targets_use_a_dexa_and_an_estimate_from_the_app(drive, run, data_dir):
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway", "--phase", "maintenance")
    run("log", "dexa", "40%", "--date", days_ago(3))

    def lean_mass():
        lines = run("targets").output.splitlines()
        return next(line for line in lines if line.startswith("Fat-free mass"))

    async def log_dexa(pilot):
        await pilot.press("l")
        await fill(pilot, weight="80", fat_dexa="30%")
        await pilot.press("ctrl+s")

    async def swap_for_an_estimate(pilot):
        await pilot.press("l")
        await fill(pilot, fat_dexa="", fat_eye="25-35")
        await pilot.press("ctrl+s")

    drive(log_dexa)
    assert "56.0 kg (56.0)" in lean_mass()
    drive(swap_for_an_estimate)
    assert "56.0 kg (52.0 to 60.0)" in lean_mass()


def test_removing_one_of_two_readings_asks_first(drive, settled, data_dir):
    scale, dexa = (
        BodyFat(date=days_ago(2), method=method, low=fat, high=fat)
        for method, fat in (("scale", 33), ("dexa", 30))
    )
    with Store(data_dir) as store:
        store.save(scale, dexa, WeighIn(date=days_ago(4), weight_kg=80))

    async def steps(pilot):
        await pilot.press("5")
        table = pilot.app.screen.query_one(DataTable)
        rows = [str(table.get_row_at(n)[1]) for n in range(table.row_count)]
        table.move_cursor(row=next(n for n, row in enumerate(rows) if "DEXA" in row))
        await pilot.press("d", "n")
        assert table.row_count == 3
        await pilot.press("d", "y")
        assert table.row_count == 2

    drive(steps)

    with Store(data_dir) as store:
        assert store.on(days_ago(2)) == [scale]


def test_changing_the_date_never_copies_one_day_onto_another(drive, settled, data_dir):
    first, second = days_ago(9), days_ago(5)
    with Store(data_dir) as store:
        store.save(
            WeighIn(date=first, weight_kg=80), WeighIn(date=second, weight_kg=79)
        )

    async def steps(pilot):
        await pilot.press("l")
        weight = pilot.app.screen.query_one("#weight", Input)
        await fill(pilot, weighed=str(first))
        assert weight.value == "80"
        await fill(pilot, weighed=str(days_ago(7)))
        assert weight.value == ""
        await fill(pilot, weight="78")
        await fill(pilot, weighed=str(days_ago(6)))
        assert weight.value == "78"
        await fill(pilot, weighed=str(second))
        assert weight.value == "79"
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        assert store.weights() == {first: 80, second: 79}


def test_measurements_are_entered_then_edited(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(measurement_unit="in"))

    async def enter(pilot):
        await pilot.press("5", "m")
        await fill(pilot, waist="40", left_calf="15.5")
        await pilot.press("ctrl+s")

    async def edit(pilot):
        await pilot.press("5", "enter")
        await fill(pilot, left_calf="", hip="42")
        await pilot.press("ctrl+s")

    drive(enter)
    drive(edit)

    with Store(data_dir) as store:
        (entry,) = store.all(Measurements)
    assert entry.date == date.today()
    assert entry.waist_cm == pytest.approx(101.6)
    assert entry.hip_cm == pytest.approx(106.68)
    assert entry.left_calf_cm is None


@pytest.mark.parametrize(
    "mistake",
    [
        pytest.param({"kcal": "2o00"}, id="typo"),
        pytest.param({"fat_dexa": "130"}, id="impossible body fat"),
        pytest.param({"weighed": "2999-01-01"}, id="future"),
        pytest.param({"weighed": "2026-1-"}, id="half a date"),
    ],
)
def test_a_mistake_keeps_the_dialog_open_and_saves_nothing(
    drive, settled, data_dir, mistake
):
    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weight="80", **mistake)
        dialog = pilot.app.screen
        await pilot.press("ctrl+s")
        assert pilot.app.screen is dialog
        assert str(dialog.query_one("#problem", Label).render())

    drive(steps)

    with Store(data_dir) as store:
        assert store.weights() == {}


def test_changing_one_setting_leaves_the_rest_exact(drive, run, data_dir):
    run("profile", "--weight-unit", "lb", "--goal-weight", "163.333", "--rate", "0.5")
    run("profile", "--goal-bmi", "24", "--height", "66.6667in", "--fat-floor", "0.3")
    run("days", "set", "boxing", "300", "mon")
    with Store(data_dir) as store:
        before = store.profile()

    async def steps(pilot):
        await pilot.press("s")
        await fill(pilot, goal_bmi="", fat_floor="", weight_unit="kg")
        await pilot.press("ctrl+s")

    drive(steps)

    changed = {"goal_bmi": None, "fat_floor": 0.6, "weight_unit": "kg"}
    with Store(data_dir) as store:
        assert store.profile() == before.model_copy(update=changed)


def test_an_old_scale_is_only_used_for_the_reading_that_was_opened(
    drive, settled, data_dir
):
    old = BodyFat(date=days_ago(2), method="scale", device="Gym", low=33, high=33)
    with Store(data_dir) as store:
        store.save(old)

    async def steps(pilot):
        await pilot.press("5", "enter")
        await fill(pilot, fat_scale="31")
        await pilot.press("ctrl+n")
        await fill(pilot, fat_scale="32")
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        readings = [(fat.date, fat.device, fat.low) for fat in store.all(BodyFat)]
    assert readings == [(days_ago(2), "Gym", 31), (days_ago(1), "Bathroom", 32)]


@pytest.mark.parametrize(
    ("key", "field", "back", "value"),
    [
        pytest.param("l", "weighed", 1, {"weight": "80"}, id="weighed yesterday"),
        pytest.param("l", "weighed", 2, {"weight": "80"}, id="weighed two days ago"),
        pytest.param("l", "eaten", 2, {"kcal": "2000"}, id="eaten two days ago"),
        pytest.param("m", "measured", 1, {"waist": "90"}, id="measured yesterday"),
    ],
)
def test_an_entry_is_saved_on_the_date_that_was_typed(
    drive, settled, data_dir, key, field, back, value
):
    async def steps(pilot):
        await pilot.press("5", key)
        await fill(pilot, **{field: str(days_ago(back))}, **value)
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        saved = [entry.date for kind in KINDS for entry in store.all(kind)]
    assert saved == [days_ago(back)]


def test_save_and_next_moves_each_date_by_one_day(drive, settled):
    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weighed=str(days_ago(9)), eaten=str(days_ago(11)))
        await pilot.press("ctrl+n")
        await pilot.pause()
        dates = [
            pilot.app.screen.query_one(f"#{n}").value for n in ("weighed", "eaten")
        ]
        assert dates == [str(days_ago(8)), str(days_ago(10))]

    drive(steps)


def test_each_screen_is_reached_by_its_number_and_by_mouse(drive, settled):
    async def steps(pilot):
        for key, screen in enumerate(("home", "charts", "body", "plan", "log"), 1):
            await pilot.press(str(key))
            assert pilot.app.current_mode == screen
            await pilot.press("escape")
            assert pilot.app.current_mode == "home"
            await pilot.click(f"#to_{screen}")
            assert pilot.app.current_mode == screen

    drive(steps)


def test_a_day_logged_from_any_screen_shows_in_the_log(drive, settled):
    async def steps(pilot):
        await pilot.press("5")
        for key in "12345":
            await pilot.press(key, "l")
            await fill(pilot, weight=f"8{key}")
            await pilot.press("ctrl+s", "5")
            (row,) = pilot.app.screen.query_one(DataTable).rows
            shown = pilot.app.screen.query_one(DataTable).get_row(row)
            assert str(shown[1]) == f"8{key} kg"

    drive(steps)


def test_digits_in_a_dialog_do_not_switch_screens(drive, settled):
    async def steps(pilot):
        await pilot.press("l", "5", "4")
        dialog = pilot.app.screen
        assert dialog.query_one("#weight", Input).value == "54"
        dialog.query_one("#save").focus()
        await pilot.press("3")
        assert pilot.app.screen is dialog

    drive(steps)
