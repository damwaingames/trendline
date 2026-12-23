"""What trendline-core can't take: refused when it's typed, but still safe if it's saved."""

from dataclasses import replace

import pytest
from factories import days_ago, log_loss, person, save_week, week_of_targets
from textual.widgets import DataTable, Input, Label

from trendline.describe import ASIDE
from trendline.entries import Food, WeighIn
from trendline.profile import Profile
from trendline.store import Store


def report(pilot):
    return " ".join(str(pilot.app.screen.query_one("#report Label").render()).split())


def everything(data_dir):
    with Store(data_dir) as store:
        return store.read()


def test_a_day_over_a_million_kcal_cannot_be_logged(run, data_dir):
    assert run("log", "food", "1000000", answers="y\n").exit_code == 0
    before = everything(data_dir)

    result = run("log", "food", "1000001", answers="y\ny\n")

    assert result.exit_code != 0
    assert "1,000,000" in result.output
    assert everything(data_dir) == before


def test_the_app_explains_a_day_over_a_million_kcal(drive, settled, data_dir):
    async def steps(pilot):
        await pilot.press("l")
        await pilot.pause()
        dialog = pilot.app.screen
        dialog.query_one("#kcal", Input).value = "2000000"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert pilot.app.screen is dialog
        assert "1,000,000" in str(dialog.query_one("#problem", Label).render())

    drive(steps)
    assert not everything(data_dir).food


def test_importing_a_day_over_a_million_kcal_says_which_row(run, data_dir, tmp_path):
    path = tmp_path / "history.csv"
    path.write_text("date,kcal\n2026-01-01,2000\n2026-01-02,1000001\n")

    result = run("import", path)

    assert result.exit_code != 0
    assert "row 3" in result.output
    assert "1,000,000" in result.output
    assert not everything(data_dir).food


@pytest.mark.parametrize(
    ("command", "most", "over"),
    [
        pytest.param(("profile", "--rate"), 100, 100.5, id="rate"),
        pytest.param(("profile", "--calorie-floor"), 1000000, 1000001, id="floor"),
        pytest.param(("days", "set", "Boxing"), 1000000, 1000001, id="day type"),
        # At 80 kg and 170 cm, this is a first guess of 1,584.5 kcal for each 1.
        pytest.param(("profile", "--activity"), 631, 632, id="activity"),
    ],
)
def test_a_setting_over_its_limit_cannot_be_saved(run, data_dir, command, most, over):
    run("log", "weight", "80")
    run("profile", "--height", "170cm", "--age", "40", "--formula", "midway")
    assert run(*command, most).exit_code == 0
    before = everything(data_dir)

    result = run(*command, over)

    assert result.exit_code != 0
    assert f"{most:,}" in result.output or "1,000,000" in result.output
    assert everything(data_dir) == before


def test_a_saved_day_over_a_million_kcal_is_left_out_and_mentioned(
    run, drive, data_dir
):
    weights, calories = person(1, tdee=2500, days=60)
    later = days_ago(0) - max(weights)
    typo = days_ago(5)
    profile = Profile(phase="cutting", rate=0.5, calorie_floor=1500)
    with Store(data_dir) as store:
        store.save_profile(profile)
        store.save(*(WeighIn(date=on + later, weight_kg=weights[on]) for on in weights))
        store.save(*(Food(date=on + later, kcal=calories[on]) for on in calories))
        store.save(removing=[Food(date=typo)])
    without = run("trend").output
    averages = []

    async def average(pilot):
        averages.append(pilot.app.screen.query_one("#kcal").render().plain)

    drive(average)
    with Store(data_dir) as store:
        store.save(Food(date=typo, kcal=24_000_000))
    before = everything(data_dir)

    result = run("trend")

    assert result.exit_code == 0, result.output
    assert result.output.startswith(without)
    assert "1,000,000" in result.output

    async def steps(pilot):
        assert "1,000,000" in report(pilot)
        await average(pilot)
        assert averages[0] == averages[1]
        for page in "2345":
            await pilot.press(page)
            await pilot.pause()
        listed = pilot.app.screen.query_one(DataTable)
        marked = [row for row in map(listed.get_row, listed.rows) if ASIDE in str(row)]
        assert [str(typo) in day for day, *_ in marked] == [True]

    drive(steps)
    assert everything(data_dir) == before


@pytest.mark.parametrize(
    ("setting", "given", "shown", "fix"),
    [
        pytest.param({"rate": 150}, 9, "150", ("profile", "--rate", 0.5), id="rate"),
        pytest.param(
            {"calorie_floor": 2_000_000},
            9,
            "2,000,000",
            ("profile", "--calorie-floor", 1500),
            id="floor",
        ),
        pytest.param(
            {"day_types": {"Gym": 2_000_000}, "usual_week": {"mon": "Gym"}},
            9,
            "2,000,000",
            ("days", "set", "gym", 200, "mon"),
            id="day type",
        ),
        pytest.param(
            {"day_types": {"Gym": 2_000_000}},
            3,
            "2,000,000",
            ("days", "set", "gym", 200),
            id="day type only on a day that has gone this week",
        ),
    ],
)
def test_a_saved_setting_over_its_limit_says_so_until_it_is_changed(
    run, drive, data_dir, setting, given, shown, fix
):
    usual = Profile(phase="cutting", rate=0.5, calorie_floor=1500)
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        store.save_profile(usual)
        save_week(store, days_ago(given), 2000, "cutting")
        store.change_day(days_ago(2), "Gym")
        store.save_profile(usual.model_copy(update=setting))
    before = everything(data_dir)

    result = run("targets")

    assert isinstance(result.exception, SystemExit)
    assert shown in result.output

    async def steps(pilot):
        assert shown in report(pilot)
        for page in "2345":
            await pilot.press(page)
            await pilot.pause()

    drive(steps)
    assert everything(data_dir) == before

    assert run(*fix).exit_code == 0
    assert run("targets").exit_code == 0


@pytest.mark.parametrize("ago", [3, 9], ids=["this week", "last week"])
def test_a_saved_week_over_a_billion_kcal_crashes_nothing(run, drive, data_dir, ago):
    """From a calorie floor saved before there was a limit."""
    usual = Profile(phase="cutting", rate=0.5, calorie_floor=1500)
    week = week_of_targets(days_ago(ago), 2000, "cutting", usual)
    kcal = 2_000_000_000
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        store.save_profile(usual)
        store.save_target(
            replace(
                week, kcal=kcal, days=[day._replace(kcal=kcal) for day in week.days]
            )
        )
    before = everything(data_dir)

    async def steps(pilot):
        for page in "23451":
            await pilot.press(page)
            await pilot.pause()

    drive(steps)
    assert everything(data_dir) == before

    result = run("targets")
    assert result.exit_code == 0, result.output
    assert everything(data_dir).given.items() > before.given.items()


def test_a_first_guess_that_is_too_far_out_is_not_used(run, drive, data_dir):
    """Activity has no limit of its own."""
    with Store(data_dir) as store:
        store.save(WeighIn(date=days_ago(0), weight_kg=80))
        store.save_profile(
            Profile(
                phase="maintenance",
                height_cm=170,
                age=40,
                formula="midway",
                activity=5000,
            )
        )
    before = everything(data_dir)

    for command in ("trend", "targets"):
        result = run(command)
        assert result.exception is None or isinstance(result.exception, SystemExit)
        assert "activity" in result.output
        assert "1,000,000" in result.output

    async def steps(pilot):
        assert "activity" in report(pilot)

    drive(steps)
    assert everything(data_dir) == before
