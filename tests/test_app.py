from datetime import date

import pytest
from factories import days_ago, log_loss
from textual.widgets import DataTable, Input, Label, OptionList
from textual.widgets._footer import FooterKey

from trendline.describe import ASIDE
from trendline.entries import KINDS, BodyFat, Food, Measurements, WeighIn
from trendline.profile import Profile
from trendline.store import Store


async def fill(pilot, **fields):
    for name, text in fields.items():
        pilot.app.screen.query_one(f"#{name}").value = text
        await pilot.pause()


def dates(pilot):
    return [
        pilot.app.screen.query_one(f"#{name}").value for name in ("weighed", "eaten")
    ]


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


def rows(pilot):
    table = pilot.app.screen.query_one(DataTable)
    return [[str(cell) for cell in table.get_row_at(n)] for n in range(table.row_count)]


def a_full_day(day):
    return [
        WeighIn(date=day, weight_kg=80.5),
        BodyFat(date=day, method="scale", device="Gym", low=33, high=33),
        BodyFat(date=day, method="dexa", low=30, high=30),
        Food(date=day, kcal=2000, protein_g=150),
        Measurements(date=day, waist_cm=90),
    ]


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
        assert store.read().weights == {days_ago(6 - n): 80.5 + n for n in range(7)}
        assert store.read().calories == {days_ago(7 - n): 2000 + n for n in range(7)}


def test_clearing_a_macro_empties_only_that_one(drive, settled, data_dir):
    food = Food(date=days_ago(5), kcal=2000, protein_g=150.123, fat_g=60)
    with Store(data_dir) as store:
        store.save(food, Food(date=days_ago(9), kcal=1800))

    async def steps(pilot):
        await pilot.press("5", *["down"] * 5, "enter")
        assert dates(pilot) == [str(days_ago(5))] * 2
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
    assert "56.0 kg, from the DEXA" in lean_mass()
    drive(swap_for_an_estimate)
    assert "56.0 kg (52.0 to 60.0)" in lean_mass()


def test_removing_takes_only_the_entry_that_was_picked(drive, settled, data_dir):
    day = days_ago(2)
    weight, scale, dexa, food, waist = a_full_day(day)
    with Store(data_dir) as store:
        store.save(weight, scale, dexa, food, waist)

    async def steps(pilot):
        await pilot.press("5", "d", "down", "down", "d")
        listed = pilot.app.screen.query_one(OptionList)
        shown = [str(option.prompt) for option in listed.options]
        assert len(shown) == 5
        await pilot.press("escape")
        assert "30 DEXA" in " ".join(rows(pilot)[2])
        place = next(n for n, text in enumerate(shown) if "DEXA" in text)
        await pilot.press("d", *["down"] * place)
        for no in ("enter", "n", "escape"):
            await pilot.press("enter")
            asked = str(pilot.app.screen.query(Label).first().render())
            assert "30%" in asked
            assert str(day.day) in asked
            await pilot.pause(0.6)
            await pilot.press(no)
            assert dexa in pilot.app.store.on(day)
        await pilot.press("enter", "y")
        assert "30 DEXA" not in " ".join(rows(pilot)[2])

    drive(steps)

    with Store(data_dir) as store:
        assert {e.key for e in store.on(day)} == {
            e.key for e in (weight, scale, food, waist)
        }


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
        await pilot.press("n")
        assert (weight.value, dates(pilot)[0]) == ("78", str(days_ago(6)))
        await fill(pilot, weighed=str(second))
        await pilot.press("y")
        assert (weight.value, dates(pilot)[0]) == ("79", str(second))
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().weights == {first: 80, second: 79}


def test_measurements_are_entered_then_edited(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(measurement_unit="in"))

    async def enter(pilot):
        await pilot.press("5", "m")
        await fill(pilot, waist="40", left_calf="15.5")
        await pilot.press("ctrl+s")

    async def edit(pilot):
        await pilot.press("5", "m")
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


def bottom_line(pilot):
    return "".join(
        part.text for part in pilot.app.screen._compositor.render_strips()[-1]
    )


def test_the_version_is_at_the_right_of_the_bottom_line(drive, settled, run):
    version = run("--version").output.split()[-1]

    async def steps(pilot):
        for key in "12345":
            await pilot.press(key)
            await pilot.pause()
            assert bottom_line(pilot).endswith(f" v{version} "), key
        await pilot.resize_terminal(76, 24)
        await pilot.pause()
        assert bottom_line(pilot).rstrip().endswith("Quit")

    drive(steps)


def test_typing_a_date_never_loads_another_day_on_the_way(drive, settled, data_dir):
    second, twentieth = date(2025, 12, 2), date(2025, 12, 20)
    with Store(data_dir) as store:
        store.save(
            WeighIn(date=second, weight_kg=80), WeighIn(date=twentieth, weight_kg=79)
        )

    async def steps(pilot):
        await pilot.press("l")
        pilot.app.screen.query_one("#weighed", Input).focus()
        await pilot.press("end", *["backspace"] * 10)
        shown = []
        for key in str(twentieth):
            await pilot.press("minus" if key == "-" else key)
            await pilot.pause()
            shown.append(pilot.app.screen.query_one("#weight", Input).value)
        assert dates(pilot)[0] == str(twentieth)
        assert shown == [""] * 9 + ["79"]

    drive(steps)


def test_the_measuring_dialog_fits_at_80x24(drive, settled):
    async def steps(pilot):
        await pilot.press("5", "m")
        screen = pilot.app.screen
        assert screen.query("#right_ankle")
        for widget in screen.query("Input, Button, .field Label"):
            assert screen.region.contains_region(widget.region), widget
            assert widget.region.area, widget
        for label in screen.query(".field Label").results(Label):
            assert label.region.width > len(label.render().plain), label

    drive(steps)


@pytest.mark.parametrize(
    "mistake",
    [
        pytest.param({"kcal": "2o00"}, id="typo"),
        pytest.param({"fat_dexa": "130"}, id="impossible body fat"),
        pytest.param({"weighed": "2999-01-01"}, id="future"),
        pytest.param({"weighed": "2026-1-"}, id="half a date"),
        pytest.param({"weighed": "20260105"}, id="date without dashes"),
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
        assert store.read().weights == {}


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


def test_each_scale_has_its_own_field(drive, settled, data_dir):
    day = days_ago(2)
    old = BodyFat(date=day, method="scale", device="Gym", low=33, high=33)
    with Store(data_dir) as store:
        store.save(old, old.model_copy(update={"device": "Bathroom", "low": 30}))

    def shown(pilot):
        fields = [field for field in pilot.app.screen.query(".field") if field.display]
        return {
            str(field.query_one(Label).render()): field.query_one(Input)
            for field in fields
        }

    async def steps(pilot):
        await pilot.press("5", "down", "down", "enter")
        (gym,) = [field for name, field in shown(pilot).items() if "Gym" in name]
        assert gym.value == "33"
        gym.value = "31"
        await pilot.press("ctrl+n")
        assert not [name for name in shown(pilot) if "Gym" in name]
        await fill(pilot, fat_scale="32")
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        readings = {(fat.date, fat.device): fat.low for fat in store.all(BodyFat)}
    assert readings == {
        (day, "Gym"): 31,
        (day, "Bathroom"): 30,
        (days_ago(1), "Bathroom"): 32,
    }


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
        assert dates(pilot) == [str(days_ago(8)), str(days_ago(10))]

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
            assert str(shown[1]) == f"8{key}"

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


def test_the_log_has_one_row_per_day_with_empty_ones_for_missed_days(
    drive, settled, data_dir
):
    with Store(data_dir) as store:
        store.save(*a_full_day(days_ago(2)), WeighIn(date=days_ago(4), weight_kg=81))

    async def steps(pilot):
        await pilot.press("5")
        shown = rows(pilot)
        assert [str(days_ago(n)) in row[0] for n, row in enumerate(shown)] == [True] * 5
        assert [any(row[1:]) for row in shown] == [False, False, True, False, True]
        for text in ("80.5", "33 scale", "30 DEXA", "2000", "150p"):
            assert text in " ".join(shown[2])
        measured = pilot.app.screen.query_one(DataTable).ordered_columns[3]
        assert str(measured.label) == "M"
        assert [bool(row[3]) for row in shown] == [False, False, True, False, False]

    drive(steps)


def test_going_to_a_missed_day_and_filling_it_in(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save(WeighIn(date=days_ago(3), weight_kg=80))
    missed = days_ago(60)

    async def steps(pilot):
        await pilot.press("5", "g")
        await fill(pilot, date=str(missed))
        await pilot.press("enter", "enter")
        assert dates(pilot) == [str(missed)] * 2
        await fill(pilot, weight="85")
        await pilot.press("ctrl+s")
        table = pilot.app.screen.query_one(DataTable)
        assert "85" in rows(pilot)[table.cursor_row]
        await pilot.press("m")
        assert pilot.app.screen.query_one("#measured").value == str(missed)

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().weights == {missed: 85, days_ago(3): 80}


def test_brackets_move_a_month_and_stop_at_each_end(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save(WeighIn(date=days_ago(100), weight_kg=80))

    async def steps(pilot):
        def selected():
            row = pilot.app.screen.query_one(DataTable).cursor_row
            return date.fromisoformat(rows(pilot)[row][0].split()[1])

        await pilot.press("5", "left_square_bracket")
        back = selected()
        assert (date.today().month - back.month) % 12 == 1
        assert 28 <= (date.today() - back).days <= 31
        await pilot.press(*["left_square_bracket"] * 3)
        assert selected() == days_ago(100)
        await pilot.press(*["right_square_bracket"] * 5)
        assert selected() == date.today()

    drive(steps)


def test_the_log_and_its_keys_fit_in_80_columns(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(weight_unit="lb"))
        for n in range(40):
            day = days_ago(n)
            food = {"protein_g": 152, "fat_g": 65, "carbs_g": 251, "fibre_g": 28}
            weight, scale, _, _, waist = a_full_day(day)
            eye = BodyFat(date=day, method="eye", low=27.5, high=32.5)
            scale = scale.model_copy(update={"low": 34.5, "high": 34.5})
            store.save(weight, scale, eye, waist, Food(date=day, kcal=2150, **food))
        store.save(WeighIn(date=days_ago(0), weight_kg=150.55))

    async def steps(pilot):
        await pilot.press("5")
        await pilot.pause()
        assert rows(pilot)[0][1].endswith(ASIDE)
        assert pilot.app.screen.query_one(DataTable).max_scroll_x == 0
        assert max(key.region.right for key in pilot.app.screen.query(FooterKey)) <= 80

    drive(steps)


def test_enter_on_cancel_does_not_go_to_the_date(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save(WeighIn(date=days_ago(90), weight_kg=80))

    async def steps(pilot):
        await pilot.press("5", "g")
        await fill(pilot, date=str(days_ago(50)))
        pilot.app.screen.query_one("#cancel").focus()
        await pilot.press("enter")
        assert pilot.app.screen.query_one(DataTable).cursor_row == 0

    drive(steps)


def test_a_mistyped_year_adds_one_row_that_can_be_removed(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save(WeighIn(date=days_ago(1), weight_kg=80))

    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weighed=str(days_ago(3000)), weight="80")
        await pilot.press("ctrl+s", "5")
        assert len(rows(pilot)) == 3
        await pilot.press("end", "down", "down", "d", "enter")
        await pilot.pause(0.6)
        await pilot.click("#yes")
        assert len(rows(pilot)) == 2

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().weights == {days_ago(1): 80}


def test_food_that_moves_with_the_weigh_in_also_asks(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save(Food(date=days_ago(6), kcal=1800))

    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weight="80", kcal="2000", weighed=str(days_ago(5)))
        await pilot.press("n")
        assert dates(pilot) == [str(days_ago(0)), str(days_ago(1))]
        await pilot.press("ctrl+s")

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().weights == {days_ago(0): 80}
        assert store.read().calories == {days_ago(6): 1800, days_ago(1): 2000}


def test_a_double_click_in_the_list_does_not_also_say_yes(drive, settled, data_dir):
    day = days_ago(0)
    weight, scale, dexa, *_ = a_full_day(day)
    with Store(data_dir) as store:
        store.save(weight, scale, dexa)

    async def steps(pilot):
        await pilot.press("5", "d")
        listed = pilot.app.screen.query_one(OptionList).region
        last = (listed.x + 4, listed.y + 2)
        await pilot.click(offset=last)
        assert pilot.app.screen.query_one("#yes").region.contains(*last)
        await pilot.click(offset=last)
        await pilot.pause()
        assert len(pilot.app.store.on(day)) == 3

    drive(steps)


def test_save_and_next_leaves_a_date_that_is_already_today(drive, settled, data_dir):
    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weighed=str(days_ago(1)), eaten=str(days_ago(0)))
        await fill(pilot, kcal="2000")
        await pilot.press("ctrl+n")
        await pilot.pause()
        assert dates(pilot) == [str(days_ago(0))] * 2

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().calories == {days_ago(0): 2000}


def test_a_settings_help_text_shows_with_its_field(drive, settled):
    async def steps(pilot):
        await pilot.press("s")
        dialog = pilot.app.screen
        while pilot.app.focused.id != "scale_body_fat":
            await pilot.press("tab")
        await pilot.pause()
        panel = dialog.query_one(".dialog").region
        assert panel.contains_region(dialog.query_one("#scale_body_fat").region)
        assert panel.contains_region(dialog.query_one("#help_scale_body_fat").region)

    drive(steps)


def test_scale_body_fat_is_turned_off_in_settings(drive, settled, data_dir):
    async def steps(pilot):
        await pilot.press("s")
        setting = pilot.app.screen.query_one("#scale_body_fat")
        assert setting.value == "on"
        setting.value = "off"
        await pilot.press("ctrl+s")

    drive(steps)
    with Store(data_dir) as store:
        assert store.profile().scale_body_fat is False


def test_a_weigh_in_far_from_the_trend_is_saved_only_once_confirmed(
    drive, settled, data_dir
):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(1))

    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weight="89.2")
        await pilot.press("ctrl+s", "n")
        await pilot.pause()
        assert pilot.app.store.read().weights.get(days_ago(0)) is None
        await pilot.press("ctrl+s", "y")
        await pilot.pause()

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().weights[days_ago(0)] == 89.2


def test_one_question_covers_both_a_far_weigh_in_and_too_many_calories(
    drive, settled, data_dir
):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(2))

    async def steps(pilot):
        await pilot.press("l")
        await fill(pilot, weight="89.2", kcal="24000")
        await pilot.press("ctrl+s")
        await pilot.pause()
        asked = str(pilot.app.screen.query_one(".question Label", Label).render())
        assert "89.2 kg" in asked
        assert "24000 kcal" in asked
        await pilot.press("y")
        await pilot.pause()

    drive(steps)

    with Store(data_dir) as store:
        assert store.read().weights[days_ago(0)] == 89.2
        assert store.read().calories[days_ago(1)] == 24000
