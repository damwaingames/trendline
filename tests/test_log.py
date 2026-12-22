from datetime import date, timedelta

import pytest
from factories import log_loss

from trendline.entries import BodyFat, Food, Measurements, WeighIn
from trendline.store import Store

DAY = date(2026, 1, 2)
DAY_BEFORE = date(2026, 1, 1)


def test_log_defaults_to_weight_today_and_food_yesterday(run, saved):
    today = date.today()
    result = run("log", "all", "90.1", "30%", "2400", "180p", "70f", "250c", "35fi")

    assert result.exit_code == 0, result.output
    assert saved(WeighIn(date=today)).weight_kg == 90.1
    assert saved(BodyFat(date=today, method="scale")).low == 30
    food = saved(Food(date=today - timedelta(days=1)))
    assert (food.kcal, food.protein_g, food.fat_g) == (2400, 180, 70)
    assert (food.carbs_g, food.fibre_g) == (250, 35)


def test_date_is_the_entrys_own_date_for_single_logs(run, saved):
    run("log", "weight", "90.1", "--date", DAY)
    run("log", "food", "2400", "250c", "180p", "--date", DAY)

    assert saved(WeighIn(date=DAY)).weight_kg == 90.1
    assert saved(Food(date=DAY)).carbs_g == 250
    assert saved(Food(date=DAY_BEFORE)) is None


def test_second_entry_asks_and_no_keeps_the_first(run, saved):
    run("log", "weight", "90.1", "--date", DAY)
    refused = run("log", "all", "95", "2400", "--date", DAY, answers="n\n")

    assert refused.exit_code != 0
    assert "90.1" in refused.output
    assert saved(WeighIn(date=DAY)).weight_kg == 90.1
    assert saved(Food(date=DAY_BEFORE)) is None


def test_replacing_keeps_values_that_were_not_given(run, saved):
    run("log", "food", "2400", "180p", "70f", "250c", "--date", DAY)
    run("log", "food", "2500", "--date", DAY, answers="y\n")

    food = saved(Food(date=DAY))
    assert (food.kcal, food.protein_g) == (2500, 180)


def test_replacing_fibre_shows_the_old_and_new_amounts(run):
    run("log", "food", "2400", "35fi", "--date", DAY)
    result = run("log", "food", "2400", "21fi", "--date", DAY, answers="n\n")

    assert "35" in result.output
    assert "21" in result.output


def test_measurements_prompt_skips_blanks_and_retries_mistakes(run, saved):
    run("profile", "--measurement-unit", "in")
    answers = "oops\n40\n\n42.5\n" + "\n" * 16
    result = run("log", "measurements", "--date", DAY, answers=answers)

    assert result.exit_code == 0, result.output
    entry = saved(Measurements(date=DAY))
    assert entry.waist_cm == pytest.approx(101.6)
    assert entry.hip_cm is None
    assert entry.abdomen_cm == pytest.approx(107.95)


def test_editing_measurements_changes_only_what_is_typed(run, saved):
    run("log", "measurements", "--date", DAY, answers="100\n110\n" + "\n" * 17)
    run("log", "measurements", "--date", DAY, answers="y\n99\n" + "\n" * 18)

    entry = saved(Measurements(date=DAY))
    assert (entry.waist_cm, entry.hip_cm) == (99, 110)


def test_pounds_are_converted(run, saved):
    run("profile", "--weight-unit", "lb")
    run("log", "weight", "200", "--date", DAY)

    assert saved(WeighIn(date=DAY)).weight_kg == pytest.approx(90.718, abs=0.001)


def test_swapped_weight_and_calories_in_pounds_are_questioned(run, saved):
    run("profile", "--weight-unit", "lb")
    result = run("log", "all", "1500", "200", "--date", DAY, answers="n\n")

    assert result.exit_code != 0
    assert saved(WeighIn(date=DAY)) is None


def test_a_swapped_weight_is_questioned_before_how_far_it_is_from_the_trend(
    run, data_dir
):
    with Store(data_dir) as store:
        log_loss(store, end=DAY)
    weighed = DAY + timedelta(days=1)
    refused = run("log", "all", "400", "80", "--date", weighed, answers="n\n")

    assert refused.exit_code != 0
    assert "80 kcal" in refused.output


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(("all", "2400", "90.1"), id="weight and calories swapped"),
        pytest.param(("all", "90.1", "180p"), id="calories missing"),
        pytest.param(("food", "2400", "180p", "70p"), id="protein twice"),
        pytest.param(("food", "2400", "30%"), id="body fat in food"),
        pytest.param(("weight", "nan"), id="not a number"),
        pytest.param(("weight", "9O.1"), id="typo"),
        pytest.param(("weight", "90.1", "--date", "2999-01-01"), id="future"),
        pytest.param(("weight", "90.1", "--date", "0226-01-31"), id="mistyped year"),
        pytest.param(("weight", "90.1", "--date", "2026-1-5"), id="short date"),
    ],
)
def test_mistakes_are_rejected_without_saving(run, args):
    result = run("log", *args)

    assert result.exit_code == 2, result.output
    again = run("log", "all", "90.1", "30%", "2400")
    assert again.exit_code == 0, again.output


def test_removing_one_body_fat_reading_keeps_the_others(run, saved):
    run("log", "all", "90.1", "30%", "2400", "--date", DAY)
    run("log", "dexa", "26%", "--date", DAY)
    listed = run("log", "remove", DAY).output.splitlines()
    (number,) = [line.split(".")[0] for line in listed if "26%" in line]
    result = run("log", "remove", DAY, answers=f"{number}\n")

    assert result.exit_code == 0, result.output
    assert saved(BodyFat(date=DAY, method="dexa")) is None
    assert saved(BodyFat(date=DAY, method="scale")).low == 30
    assert saved(WeighIn(date=DAY)).weight_kg == 90.1
    assert saved(Food(date=DAY_BEFORE)).kcal == 2400


@pytest.mark.parametrize(
    "kg",
    [
        pytest.param("89.2", id="set aside"),
        pytest.param("84", id="used, but far enough to ask"),
    ],
)
def test_a_weigh_in_far_from_the_trend_asks_and_no_saves_nothing(
    run, saved, data_dir, kg
):
    with Store(data_dir) as store:
        log_loss(store, end=DAY)
    weighed = DAY + timedelta(days=1)
    refused = run("log", "weight", kg, "--date", weighed, answers="n\n")

    assert refused.exit_code != 0
    assert saved(WeighIn(date=weighed)) is None


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(("food", "24000"), id="food"),
        pytest.param(("all", "80", "24000"), id="weight and food"),
    ],
)
def test_calories_with_an_extra_zero_ask_and_no_saves_nothing(run, data_dir, args):
    refused = run("log", *args, "--date", DAY, answers="n\n")

    assert refused.exit_code != 0
    with Store(data_dir) as store:
        assert store.read().first_day is None
