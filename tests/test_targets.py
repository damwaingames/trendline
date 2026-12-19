import re
from datetime import date, timedelta

import pytest
from factories import reading, steady_loss

from trendline.entries import BodyFat, Food, WeighIn
from trendline.profile import Profile
from trendline.store import Store
from trendline.targets import lean_mass


def shown(result, label):
    """The numbers on the line that starts with a label."""
    assert result.exit_code == 0, result.output
    lines = [line for line in result.output.splitlines() if line.startswith(label)]
    assert lines, result.output
    return [float(number) for number in re.findall(r"-?\d+(?:\.\d+)?", lines[0])]


@pytest.fixture
def start(run):
    """Someone new at 80 kg, whose TDEE starts at 1.5 x 1584.5 = 2376.75 kcal."""
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway", "--calorie-floor", "1500")
    run("log", "weight", "80")


@pytest.fixture
def save(data_dir):
    def save(*entries):
        with Store(data_dir) as store:
            store.save(*entries)

    return save


@pytest.mark.parametrize(
    ("phase", "kcal", "carbs"),
    [
        # 0.5% of 80 kg is 0.4 kg a week, or 440 kcal a day.
        pytest.param("cutting", 1937, 308, id="cutting"),
        pytest.param("maintenance", 2377, 418, id="maintenance ignores the rate"),
        pytest.param("bulking", 2817, 528, id="bulking"),
    ],
)
def test_targets_for_each_phase(run, start, save, phase, kcal, carbs):
    run("profile", "--phase", phase, "--rate", "0.5")
    save(BodyFat(date=date.today(), method="dexa", low=30, high=30))
    result = run("targets")

    # Fat-free mass is 70% of 80 kg.
    assert shown(result, "Calories") == [kcal]
    assert shown(result, "Fat-free mass")[0] == 56
    assert shown(result, "Protein") == [101]
    assert shown(result, "Fat:") == [34]
    assert shown(result, "Carbs") == [carbs]


def test_targets_says_which_settings_are_missing(run, start):
    run("profile", "--phase", "cutting")
    result = run("targets")

    assert result.exit_code == 1
    assert "--rate" in result.output
    assert "Calories" not in result.output


def test_targets_needs_something_to_base_a_tdee_on(run):
    run("log", "weight", "80")
    run("profile", "--phase", "maintenance")
    result = run("targets")

    assert result.exit_code == 1
    assert "Calories" not in result.output


@pytest.mark.parametrize(
    ("readings", "expected"),
    [
        # 60 kg at 100 kg, then 15 to 25% of the 10 kg lost since.
        pytest.param([(0, "dexa", 40, 40)], (57.5, 58, 58.5), id="DEXA"),
        pytest.param([(0, "eye", 38, 42)], (55.5, 58, 60.5), id="estimate"),
        pytest.param(
            [(0, "dexa", 40, 40), (100, "eye", 30, 30)], (63, 63, 63), id="latest wins"
        ),
        pytest.param(
            [(100, "dexa", 40, 40), (100, "eye", 30, 30)],
            (54, 54, 54),
            id="DEXA beats an estimate on the same day",
        ),
        pytest.param(
            [(0, "dexa", 40, 40), (100, "scale", 10, 10)],
            (57.5, 58, 58.5),
            id="scale is ignored",
        ),
    ],
)
def test_lean_mass_follows_the_weight_lost_since_a_reading(readings, expected):
    lean = lean_mass(Profile(), steady_loss(), [reading(*given) for given in readings])

    assert lean is not None
    assert (lean.low, lean.kg, lean.high) == pytest.approx(expected)


@pytest.fixture
def cut(run, start, save):
    """Cutting on 1937 kcal a day, with 56 kg of fat-free mass."""
    run("profile", "--phase", "cutting", "--rate", "0.5")
    save(BodyFat(date=date.today(), method="dexa", low=30, high=30))


@pytest.mark.parametrize(
    ("settings", "protein", "fat", "carbs"),
    [
        pytest.param(["--protein", "1.4-2"], [78, 112], [34], [297, 330], id="range"),
        pytest.param(["--fat-floor", "0.3"], [101], [17], [346], id="low fat floor"),
        pytest.param(
            ["--rate", "2", "--calorie-floor", "600"], [101], [34], [0], id="no room"
        ),
    ],
)
def test_macros_follow_the_settings(run, cut, settings, protein, fat, carbs):
    run("profile", *settings)
    result = run("targets")

    assert shown(result, "Protein") == protein
    assert shown(result, "Fat:") == fat
    assert shown(result, "Carbs") == carbs


def test_without_a_dexa_or_estimate_macros_use_goal_weight(run, start):
    run("profile", "--phase", "maintenance", "--goal-weight", "70")
    result = run("targets")

    assert shown(result, "Protein") == [126]
    assert shown(result, "Fat:") == [42]
    assert "goal weight" in result.output


def test_goals_are_shown_as_weights(run, cut):
    run("profile", "--goal-bmi", "24", "--goal-body-fat", "20-25")
    result = run("targets")

    # 24 x 1.7 squared.
    assert shown(result, "Milestone")[0] == 69.4
    # Leanest: 65.45 kg loses 14.55 kg, a quarter of it lean, and 80% of it is
    # then the 52.36 kg of fat-free mass left. Heaviest: 73.33 kg, with 15% lean.
    assert shown(result, "Goal")[:2] == [65.5, 73.3]


def test_calorie_floor_wins_and_shows_the_rate_it_allows(run, cut):
    run("profile", "--calorie-floor", "2100")
    result = run("targets")

    assert shown(result, "Calories") == [2100]
    # 276.75 kcal a day under TDEE is 0.25 kg a week, or 0.31% of 80 kg.
    assert shown(result, "Expected") == [0.31, 0.25]


@pytest.fixture
def given(data_dir):
    """Save targets as if they were worked out some days ago."""

    def given(**kcal_by_day):
        with Store(data_dir) as store:
            for ago, kcal in kcal_by_day.items():
                store.save_target(date.today() - timedelta(days=int(ago[1:])), kcal)

    return given


@pytest.mark.parametrize(
    ("earlier", "expected"),
    [
        pytest.param({"_7": 2300}, 2150, id="down"),
        pytest.param({"_7": 1600}, 1750, id="up"),
        pytest.param({"_10": 2300, "_3": 2150}, 2150, id="again in the same week"),
        pytest.param({"_3": 2300}, 1937, id="still setting up in the first week"),
        pytest.param({"_21": 2300}, 1937, id="three weeks later"),
    ],
)
def test_targets_change_by_at_most_150_a_week(
    run, data_dir, cut, given, earlier, expected
):
    given(**earlier)

    assert shown(run("targets"), "Calories") == [expected]
    assert shown(run("targets"), "Calories") == [expected]
    with Store(data_dir) as store:
        *_, latest = store.targets().values()
    assert latest == expected


@pytest.mark.parametrize(
    ("rate", "ended", "kept"),
    [
        pytest.param("0.6", 0, True, id="already losing at the rate"),
        pytest.param("0.9", 0, False, id="losing more slowly than the rate"),
        pytest.param("0.6", 35, False, id="last weighed five weeks ago"),
    ],
)
def test_a_cut_that_is_working_keeps_its_calories(run, save, rate, ended, kept):
    """TDEE rose 400 kcal four weeks ago, and the estimate hasn't caught up.

    Eating 2000 against 2700 loses 0.64 kg a week, 0.75% of about 85 kg.
    """
    kg = 90.0
    for ago in range(90, -1, -1):
        on = date.today() - timedelta(days=ago + ended)
        save(WeighIn(date=on, weight_kg=kg), Food(date=on, kcal=2000))
        kg -= ((2700 if ago <= 28 else 2300) - 2000) / 7700
    run("profile", "--phase", "cutting", "--rate", rate, "--calorie-floor", "1500")

    (kcal,) = shown(run("targets"), "Calories")
    assert (kcal == 2000) == kept
    assert kcal <= 2000


def test_without_the_floor_the_weekly_cap_still_applies(run, cut, given):
    given(_7=2300)
    run("profile", "--calorie-floor", "2200")
    result = run("targets")

    assert shown(result, "Calories") == [2200]
    assert "2150" in result.output
    assert "1937" not in result.output
