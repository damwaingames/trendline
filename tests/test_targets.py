import re
from dataclasses import replace
from datetime import date, timedelta
from itertools import pairwise
from statistics import fmean

import pytest
from factories import (
    JAN,
    accept,
    days_ago,
    dieter,
    follow_targets,
    log_loss,
    log_readings,
    person,
    reading,
    save_week,
    steady_loss,
    week_of_targets,
)

from trendline.entries import BodyFat, Food, WeighIn
from trendline.model import estimates, lean_mass
from trendline.profile import Profile
from trendline.records import Records
from trendline.store import Store
from trendline.summary import EATS_MORE_UNLOGGED
from trendline.week import eats_more_unlogged, plan_week, week_at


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
    lean = lean_mass(
        Profile(),
        steady_loss(),
        [reading(*given) for given in readings],
        JAN + timedelta(days=100),
    )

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


@pytest.mark.parametrize(
    ("body_fat", "lean_loss"),
    [
        pytest.param("75", "25", id="adds up to 100%"),
        pytest.param("76", "25", id="over 100%"),
        pytest.param("70", "30", id="adds up to 100% but not in floats"),
        pytest.param("70-80", "15-25", id="only part of the range"),
        pytest.param("20", "70", id="gaining or losing never changes it"),
    ],
)
def test_a_body_fat_goal_that_is_never_reached_has_no_weight(
    run, cut, body_fat, lean_loss
):
    run("profile", "--goal-body-fat", body_fat, "--lean-loss", lean_loss)
    result = run("targets")

    assert "Goal:" not in result.output
    assert "lean share" in result.output


def test_a_body_fat_goal_can_be_reached_by_gaining_mostly_lean_weight(run, cut):
    run("profile", "--goal-body-fat", "20", "--lean-loss", "95")
    # 56 kg of fat-free mass and 95% of the 53.33 kg gained is 80% of 133.33 kg.
    assert shown(run("targets"), "Goal")[0] == 133.3


def test_calorie_floor_wins_and_shows_the_rate_it_allows(run, cut):
    run("profile", "--calorie-floor", "2100")
    result = run("targets")

    assert shown(result, "Calories") == [2100]
    # 276.75 kcal a day under TDEE is 0.25 kg a week, or 0.31% of 80 kg.
    assert shown(result, "Expected") == [0.31, 0.25]


@pytest.fixture
def given(data_dir):
    """Save targets as if they were worked out some days ago."""

    def given(phase="cutting", **kcal_by_day):
        with Store(data_dir) as store:
            for ago, kcal in kcal_by_day.items():
                save_week(
                    store, date.today() - timedelta(days=int(ago[1:])), kcal, phase
                )

    return given


@pytest.mark.parametrize(
    ("earlier", "expected"),
    [
        pytest.param({"_7": 2300}, 2150, id="down"),
        pytest.param({"_7": 1600}, 1750, id="up"),
        pytest.param({"_10": 2300, "_3": 2150}, 2150, id="again in the same week"),
        pytest.param({"_3": 2300}, 2300, id="first week"),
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
    assert (latest.kcal, latest.phase) == (expected, "cutting")


@pytest.mark.parametrize(
    ("rate", "ended", "kept"),
    [
        pytest.param("0.65", 0, True, id="already losing at the rate"),
        pytest.param("0.75", 0, True, id="just under the rate"),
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


@pytest.mark.parametrize(
    ("last_week", "commands", "expected"),
    [
        pytest.param(
            ("cutting", 1937),
            [("profile", "--phase", "maintenance")],
            2377,
            id="cutting to maintenance",
        ),
        pytest.param(
            ("cutting", 1937),
            [("breaks", "add", days_ago(0))],
            2377,
            id="break starting",
        ),
        pytest.param(
            ("maintenance", 2377),
            [("breaks", "add", days_ago(14))],
            1937,
            id="break ended yesterday",
        ),
        pytest.param(
            ("maintenance", 2000),
            [("breaks", "add", days_ago(13))],
            2150,
            id="last day of a break",
        ),
    ],
)
def test_the_cap_lifts_when_the_phase_changes(
    run, cut, given, last_week, commands, expected
):
    phase, kcal = last_week
    given(phase, _7=kcal)
    for command in commands:
        assert run(*command).exit_code == 0

    assert shown(run("targets"), "Calories") == [expected]
    assert shown(run("targets"), "Calories") == [expected]


@pytest.mark.parametrize(
    ("commands", "label", "weeks"),
    [
        pytest.param([days_ago(83 + 14)], None, None, id="a day short of 12 weeks"),
        pytest.param([days_ago(84 + 14)], "Break due", 12, id="12 weeks"),
        pytest.param([days_ago(111 + 14)], "Break due", 15, id="a day short of 16"),
        pytest.param([days_ago(112 + 14)], "Break overdue", 16, id="16 weeks"),
        pytest.param([days_ago(200), days_ago(40)], None, None, id="latest counts"),
        pytest.param(
            [days_ago(112 + 14), days_ago(-5)], "Break planned", None, id="one planned"
        ),
    ],
)
def test_breaks_are_suggested_by_weeks_since_the_last(run, cut, commands, label, weeks):
    for start in commands:
        run("breaks", "add", start)
    result = run("targets")

    about_breaks = [line for line in result.output.splitlines() if "Break" in line]
    assert len(about_breaks) == (label is not None)
    if label:
        assert about_breaks[0].startswith(label)
    if weeks:
        assert shown(result, label)[0] == weeks


@pytest.mark.parametrize(
    "weeks",
    [
        pytest.param({"_21": 2377}, id="lately"),
        pytest.param({"_140": 2377}, id="long before asking again"),
        pytest.param({"_3": 2377}, id="earlier this week"),
    ],
)
def test_weeks_of_maintenance_are_not_counted_as_cutting(run, cut, given, weeks, save):
    save(WeighIn(date=days_ago(150), weight_kg=80))
    given("maintenance", **weeks)

    assert "Break" not in run("targets").output
    assert "Break" not in run("targets").output


def test_weeks_are_counted_from_a_break_not_from_asking_again(run, cut, given):
    run("breaks", "add", days_ago(84 + 14))
    given("maintenance", _90=2377)

    assert shown(run("targets"), "Break due")[0] == 12


@pytest.mark.parametrize(
    "weekdays",
    [
        pytest.param(["mon", "wed", "fri"], id="spaces"),
        pytest.param(["Monday,Wed,fri"], id="commas and full names"),
    ],
)
def test_weekdays_can_be_typed_naturally(run, cut, weekdays):
    run("days", "set", "boxing", "300", *weekdays)
    result = run("targets")

    assert [shown(result, day)[1] for day in ("Mon", "Wed", "Fri")] == [2108] * 3
    assert run("days", "set", "boxing", "300", "mon-fri").exit_code != 0


def test_breaks_can_be_changed_and_removed(run):
    run("breaks", "add", "2026-01-01")
    run("breaks", "add", "2026-01-01", "--until", "2026-01-10")
    overlapping = run("breaks", "add", "2026-01-10")
    backwards = run("breaks", "add", "2026-03-10", "--until", "2026-03-01")
    mistyped = run("breaks", "add", "0226-03-10")
    shown_once = run("breaks", "list").output

    assert overlapping.exit_code != 0
    assert backwards.exit_code != 0
    assert mistyped.exit_code != 0
    assert "2026-01-10" in shown_once
    assert "2026-01-14" not in shown_once
    assert "2026-03" not in shown_once
    assert "0226" not in shown_once

    assert run("breaks", "remove", "2026-01-01").exit_code == 0
    assert "2026" not in run("breaks", "list").output
    assert run("breaks", "remove", "2026-01-01").exit_code != 0


@pytest.fixture
def boxing(run, cut):
    """300 kcal extra on three days of the week, so 900 a week."""
    run("days", "set", "boxing", "300", "mon", "wed", "fri")


def test_higher_days_keep_the_weekly_total(run, boxing):
    result = run("targets")

    # 7 x 1937 less 900 leaves 1808 for each day before the extras.
    assert shown(result, "Calories") == [1937]
    assert shown(result, "Protein") == [101]
    assert shown(result, "Mon")[-2:] == [2108, 351]
    assert shown(result, "Tue")[-2:] == [1808, 276]


def test_extras_never_push_other_days_below_the_floor(run, boxing):
    run("profile", "--calorie-floor", "1875")
    result = run("targets")

    # 7 x 1875 plus 900 for the week, 2004 a day on average.
    assert shown(result, "Tue")[1] == 1875
    assert shown(result, "Mon")[1] == 2175
    assert shown(result, "Calories") == [2004]
    # 372.75 kcal a day under TDEE is 0.34 kg a week, or 0.42% of 80 kg.
    assert shown(result, "Expected") == [0.42, 0.34]


def test_one_date_can_change_without_changing_the_usual_week(run, boxing):
    run("days", "set", "rest", "0")
    this_week = [date.today() + timedelta(days=n) for n in range(7)]
    monday = next(day for day in this_week if day.weekday() == 0)
    assert run("days", "change", monday, "rest").exit_code == 0
    result = run("targets")

    # 600 kcal of extras left: 1937 - 600 / 7 = 1851.
    assert shown(result, "Mon")[1] == 1851
    assert shown(result, "Wed")[1] == 2151

    run("days", "change", monday)
    assert shown(run("targets"), "Mon")[1] == 2108


def test_day_types_can_be_moved_and_removed(run, boxing):
    run("days", "set", "running", "100", "Monday")
    assert "mon" in run("days", "list").output.split("running")[1]
    assert "mon" not in run("days", "list").output.split("running")[0]
    assert run("days", "change", date.today(), "swimming").exit_code != 0
    assert run("days", "set", "rest", "0", "someday").exit_code != 0
    assert run("days", "set", " ", "300").exit_code != 0

    run("days", "change", date.today(), "boxing")
    assert run("days", "remove", "boxing").exit_code == 0
    assert run("days", "remove", "boxing").exit_code != 0
    run("days", "remove", "running")
    assert shown(run("targets"), "Carbs") == [308]
    assert "boxing" not in run("days", "list").output


def test_higher_days_show_without_anything_to_work_macros_out_from(run, start):
    run("profile", "--phase", "maintenance")
    run("days", "set", "boxing", "300", "mon", "wed", "fri")

    assert shown(run("targets"), "Mon")[1] == 2548


def test_the_floor_is_for_the_lowest_day_when_every_day_has_extras(run, boxing):
    run("days", "set", "walking", "100", "tue", "thu", "sat", "sun")
    run("profile", "--calorie-floor", "1875")
    result = run("targets")

    assert shown(result, "Tue")[1] == 1875
    assert shown(result, "Mon")[1] == 2075


@pytest.mark.parametrize(
    ("reading", "lean_kg"),
    [
        pytest.param(["dexa", "30%"], [56], id="DEXA"),
        pytest.param(["estimate", "25-35%"], [56, 52, 60], id="estimated range"),
    ],
)
def test_a_logged_reading_sets_the_macros(run, start, reading, lean_kg):
    run("profile", "--phase", "maintenance")
    assert run("log", *reading).exit_code == 0

    # The date it's from comes after.
    numbers = shown(run("targets"), "Fat-free mass")
    assert numbers[: len(lean_kg) + 1] == [*lean_kg, date.today().year]


@pytest.mark.parametrize(
    ("spell", "back", "weeks"),
    [
        pytest.param({"_91": 2377}, {"_90": 1937}, 16, id="a day"),
        pytest.param({"_91": 2377}, {"_85": 1937}, 16, id="six days"),
        pytest.param({"_91": 2377}, {"_84": 1937}, 12, id="a week"),
        pytest.param({"_98": 2377, "_91": 2377}, {"_88": 1937}, 12, id="ten days"),
    ],
)
def test_only_a_week_of_maintenance_restarts_the_count(
    run, cut, given, spell, back, weeks
):
    run("breaks", "add", days_ago(112 + 14))
    given("cutting", _105=1937)
    given("maintenance", **spell)
    given("cutting", **back)

    assert shown(run("targets"), "Break")[0] == weeks


def test_day_type_names_ignore_capitals(run, boxing):
    run("days", "set", "Boxing", "600", "mon")
    assert run("days", "list").output.lower().count("boxing") == 1

    # 1937 - 600 / 7 = 1851 before the extra.
    assert shown(run("targets"), "Mon")[1] == 2451
    assert run("days", "change", date.today(), "BOXING").exit_code == 0
    assert shown(run("targets"), f"{date.today():%a}")[1] > 2300
    assert run("days", "remove", "BoxinG").exit_code == 0
    assert shown(run("targets"), "Carbs") == [308]


@pytest.mark.parametrize("later", [None, -1], ids=["only week", "another tomorrow"])
def test_changing_the_rate_midweek_redoes_the_week_from_its_start(
    run, cut, data_dir, later
):
    """The days that have gone keep the calories and the type they had."""
    start = days_ago(3)
    run("days", "set", "boxing", "300", f"{days_ago(2):%a}")
    with Store(data_dir) as store:
        accept(store, start)
        if later:
            save_week(store, days_ago(later), 1900, "cutting")
        old = store.targets()[start]
    run("days", "set", "boxing", "300", f"{days_ago(1):%a}")
    run("profile", "--rate", "0.4")

    # 0.4% of 80 kg is 352 kcal a day under 2376.75.
    assert shown(run("targets"), "Calories") == [2025]

    with Store(data_dir) as store:
        weeks = store.targets()
    # It lasts all seven days, so it replaces one that starts tomorrow.
    assert list(weeks) == [start]
    new = weeks[start]
    assert (new.since, new.rate) == (date.today(), 0.4)
    assert [day.type for day in old.days[:3]] == ["", "boxing", ""]
    assert new.days[:3] == old.days[:3]
    assert new.days[3:] != old.days[3:]


def test_new_weigh_ins_and_food_leave_the_weeks_targets_alone(run, cut, save):
    save(
        *(WeighIn(date=days_ago(n), weight_kg=80 + n / 10) for n in range(1, 30)),
        *(Food(date=days_ago(n), kcal=2000) for n in range(2, 30)),
    )
    before = run("targets")
    save(WeighIn(date=days_ago(0), weight_kg=75), Food(date=days_ago(1), kcal=4000))

    assert before.exit_code == 0, before.output
    assert run("targets").output == before.output


@pytest.mark.parametrize(
    ("weighed", "break_days", "method"),
    [
        pytest.param(0, None, "dexa", id="cutting"),
        pytest.param(1, (3, -4), "dexa", id="on a break, weighed the day before"),
        pytest.param(0, None, "scale", id="with only a scale"),
    ],
)
def test_a_past_week_matches_running_it_then(
    run, tmp_path, monkeypatch, weighed, break_days, method
):
    def ask(ago, *options):
        path = tmp_path / str(ago)
        monkeypatch.setenv("TRENDLINE_DATA_DIR", str(path))
        run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
        run("profile", "--formula", "midway", "--calorie-floor", "1500")
        run("profile", "--phase", "cutting", "--rate", "0.5")
        with Store(path) as store:
            log_loss(store, end=days_ago(ago), weighed=weighed)
            save_week(store, days_ago(ago + 7), 2600, "cutting")
            read = days_ago(ago + (20 if method == "dexa" else 3))
            fat = BodyFat(date=read, method=method, low=30, high=30)
            store.save(fat)
            for n in range(ago):
                store.save(WeighIn(date=days_ago(n), weight_kg=95))
                store.save(fat.model_copy(update={"date": days_ago(n), "low": 20}))
            for n in range(1, ago + 1):
                store.save(Food(date=days_ago(n), kcal=4500))
        if break_days:
            first, last = (days_ago(ago + n) for n in break_days)
            run("breaks", "add", first, "--until", last)
        result = run("targets", *options)
        assert "Fat-free mass" in result.output, result.output
        return re.sub(
            r"\d{4}-\d\d-\d\d",
            lambda day: f"{(date.fromisoformat(day[0]) - days_ago(ago)).days:+} days",
            result.output,
        )

    assert ask(10, "--from", days_ago(10)) == ask(0)


def test_a_past_week_names_the_days_it_is_missing(run, cut, data_dir):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(10), weighed=2)
        (eaten,) = [f for f in store.all(Food) if f.date == days_ago(25)]
        store.save(removing=[eaten])

    result = run("targets", "--from", days_ago(10))

    assert result.exit_code != 0
    named = set(re.findall(r"\d{4}-\d\d-\d\d", result.output))
    assert named == {str(days_ago(n)) for n in (10, 11, 25)}
    with Store(data_dir) as store:
        assert not store.targets()


def test_a_week_cannot_start_in_the_future(run, cut, data_dir):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(-1), weighed=1)

    assert run("targets", "--from", days_ago(-1)).exit_code != 0
    with Store(data_dir) as store:
        assert not store.targets()


def test_a_past_week_asks_before_replacing_the_weeks_it_overlaps(run, cut, data_dir):
    def kcal():
        with Store(data_dir) as store:
            return {day: target.kcal for day, target in store.targets().items()}

    ended, before, after = days_ago(8), days_ago(5), days_ago(1)
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        save_week(store, ended, 2700, "cutting")
        save_week(store, before, 3000, "cutting")
        save_week(store, after, 2900, "cutting")

    result = run("targets", "--from", days_ago(3), answers="n\n")
    assert all(number in result.output for number in ("3000", "2900", "2850"))
    assert "2700" not in result.output
    assert kcal() == {ended: 2700, before: 3000, after: 2900}

    # At most 150 below the week before. Its first days keep what they had.
    result = run("targets", "--from", days_ago(3), answers="y\n")
    assert result.exit_code == 0, result.output
    assert kcal() == {ended: 2700, before: 3000, days_ago(3): 2850}

    # The next week isn't due until seven days after that.
    assert str(days_ago(3)) in run("targets").output
    assert kcal() == {ended: 2700, before: 3000, days_ago(3): 2850}


@pytest.mark.parametrize(
    ("rate", "last", "expected", "reason"),
    [
        pytest.param(0.64, {}, 2136, "too fast", id="just over 120%"),
        pytest.param(0.65, {}, 2000, "results", id="just under 120%"),
        pytest.param(0.5, {}, 2150, "too fast", id="held to 150 over what was eaten"),
        pytest.param(0.5, {7: 2050}, 2200, "too fast", id="held to 150 over last week"),
        pytest.param(0.5, {14: 1950}, 2250, "too fast", id="150 for each of two weeks"),
        pytest.param(0.5, {13: 1950}, 2100, "too fast", id="a day short of two weeks"),
        pytest.param(0.5, {28: 1950}, 2275, "too fast", id="never more than it needs"),
        pytest.param(0.5, {7: 1800}, 2000, "results", id="never less than was eaten"),
        pytest.param(0.5, {7: 2500}, 2350, "cap", id="never less than the weekly cap"),
    ],
)
def test_a_cut_that_is_much_too_fast_gets_more_calories(rate, last, expected, reason):
    """Losing 0.7 kg a week at 90 kg, on 2000 kcal.

    Each 0.1 kg a week is 110 kcal a day. A rate of 0.5% is 0.45 kg a week, so 0.25 kg
    too fast, or 275 kcal a day. The TDEE estimate alone never gives more than 2005.
    """
    history = steady_loss()
    today = history[-1].date
    profile = Profile(phase="cutting", rate=rate, calorie_floor=1500)
    food = [Food(date=day.date, kcal=2000) for day in history]
    given = {
        (day := today - timedelta(days=ago)): week_of_targets(day, kcal, "cutting")
        for ago, kcal in last.items()
    }

    records = Records(profile, [], [], food, [], given, {}, [])
    week = plan_week(records, history, today, today)
    assert (week.kcal, week.limit) == (expected, reason)


def test_losing_water_in_a_new_cut_is_not_called_losing_too_fast():
    """They lose fat at the rate they asked for, and 1.5 kg of water, over 5 weeks."""
    profile = Profile(phase="cutting", rate=0.5, calorie_floor=1500)
    told = 0
    for seed in range(40):
        weights, calories = dieter(seed, eats=2000, water=1.5, before=0)
        today = JAN + timedelta(days=35)
        weights = {day: kg for day, kg in weights.items() if day <= today}
        food = [Food(date=day, kcal=calories[day]) for day in weights if day < today]
        records = Records(profile, [], [], food, [], {}, {}, [])
        history = estimates(weights, records.calories, guess=2500)
        told += plan_week(records, history, today, today).limit == "too fast"
    assert told < 16


def test_a_low_first_guess_does_not_raise_calories_too_far():
    """The app starts them too low, then raises them, so the model expects water back."""
    over = []
    for seed in range(12):
        under, asked = follow_targets(seed, rate=0.5, weeks=9, tdee=3300)
        over.append(fmean(asked[35:]) - fmean(under[35:]))
    assert fmean(over) < 190


def test_a_scale_sets_the_macros_without_a_dexa_or_estimate(run, start, data_dir):
    run("profile", "--phase", "maintenance", "--goal-weight", "70", "--scale", "Gym")
    with Store(data_dir) as store:
        # 34% on average over the last 7 days, leaving 52.8 of 80 kg.
        log_readings(store, "Gym", 35, 33, *[34] * 5, 10)
        log_readings(store, "Old", 20)

    assert shown(run("targets"), "Fat-free mass")[0] == 52.8
    assert run("profile", "--no-scale-body-fat").exit_code == 0
    # 1.8 g for each kg of goal weight.
    assert shown(run("targets"), "Protein") == [126]


def test_a_first_scale_reading_counts_for_a_week_already_given(run, data_dir):
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway", "--phase", "maintenance", "--scale", "Gym")
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        accept(store, days_ago(2))
        log_readings(store, "Gym", 30)

    assert shown(run("targets"), "Protein")


def test_following_the_targets_keeps_to_the_rate_as_tdee_climbs():
    ratios = []
    for seed in range(8):
        under, asked = follow_targets(seed, rate=0.5, weeks=30, climbs=3)
        ratios.append(fmean(under[-28:]) / fmean(asked[-28:]))
    assert 0.92 < fmean(ratios) < 1.08


def weeks_mentioned(weights, calories, first=70):
    """The weeks whose targets mention eating more on days not logged.

    New targets are given every week from the `first` day, up to day 196.
    """
    records = Records(
        Profile(phase="maintenance"),
        [WeighIn(date=on, weight_kg=kg) for on, kg in weights.items()],
        [],
        [Food(date=on, kcal=kcal) for on, kcal in calories.items()],
        [],
        {},
        {},
        [],
    )
    weeks = []
    for n in range(first, 197, 7):
        found = week_at(records, day := JAN + timedelta(days=n), until=day)
        week = plan_week(records, found.history, day, day)
        if eats_more_unlogged(replace(found, offer=week)):
            weeks.append(n // 7)
        records.given[day] = week
    return weeks


@pytest.mark.parametrize("first", [70, 175])
def test_eating_much_more_on_days_not_logged_comes_up_once_in_a_while(first):
    """Including for someone who imports months of entries before their first targets."""
    people = [person(seed, 2500, days=197, weekends=2000) for seed in range(8)]
    weeks = [weeks_mentioned(*each, first) for each in people]

    assert sum(map(bool, weeks)) >= 4
    assert all(later - week > 4 for found in weeks for week, later in pairwise(found))


def test_missing_days_but_eating_as_usual_rarely_comes_up():
    people = [person(seed, 2500, days=197, missed=0.25) for seed in range(8)]

    assert sum(bool(weeks_mentioned(*each)) for each in people) <= 3


def test_being_ill_and_not_logging_does_not_come_up():
    """Three times in 7 weeks, eating 1500 kcal a day more, or moving that much less."""
    for seed in range(8):
        weights, calories = person(seed, 2500, days=197)
        for first in (100, 121, 142):
            for n in range(first, 197):
                weights[JAN + timedelta(days=n)] += 1500 * min(n - first, 5) / 7700
            for n in range(first, first + 5):
                del calories[JAN + timedelta(days=n)]

        assert weeks_mentioned(weights, calories) == []


def test_it_does_not_come_up_for_someone_who_stops_logging_food():
    """They may be ill, even if they still weigh in."""
    for seed in range(8):
        weights, calories = person(seed, 2500, days=197, weekends=2000)
        stopped = JAN + timedelta(days=175)
        eaten = {on: kcal for on, kcal in calories.items() if on < stopped}

        assert weeks_mentioned(weights, eaten, first=182) == []


def test_targets_mentions_eating_more_on_days_not_logged(run, skips_weekends, data_dir):
    assert EATS_MORE_UNLOGGED in run("targets").output

    with Store(data_dir) as store:
        store.save(*(Food(date=on, kcal=3500) for on in skips_weekends))
    assert EATS_MORE_UNLOGGED not in run("targets").output


@pytest.mark.parametrize(
    ("start", "redone", "mentioned"),
    [
        pytest.param(3, 0, True, id="not at the start of the week, but now"),
        pytest.param(10, None, True, id="not at the start of last week"),
        pytest.param(10, 7, False, id="already did when last week was redone"),
    ],
)
def test_eating_more_unlogged_goes_by_the_day_targets_were_given(
    run, skips_weekends, data_dir, start, redone, mentioned
):
    """They log no food for the week before a target, so it isn't mentioned then.

    They log it again from that day on, but last weighed in the day before the latest of those.
    """
    gap = {days_ago(start + n) for n in range(1, 8)}
    with Store(data_dir) as store:
        store.save(
            removing=[
                *(food for food in store.all(Food) if food.date in gap),
                *(day for day in store.all(WeighIn) if day.date > days_ago(4)),
            ]
        )
        accept(store, days_ago(start))
        run("profile", "--calorie-floor", "1500")
        if redone:
            accept(store, days_ago(redone))

    assert (EATS_MORE_UNLOGGED in run("targets").output) == mentioned
