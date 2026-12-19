import re
from datetime import date, timedelta

import pytest
from factories import log_loss, old_target

from trendline.app import WIDGETS
from trendline.entries import Food, WeighIn
from trendline.profile import WEEKDAYS, Profile
from trendline.store import Store
from trendline.week import this_week


def days_ago(days):
    return date.today() - timedelta(days=days)


def tile(pilot, name):
    """What one of home's widgets shows, line by line."""
    return pilot.app.screen.query_one(f"#{name}").render().plain.splitlines()


def test_weight_draws_the_trend_with_scale_readings_as_dots(
    drive, settled, data_dir, run
):
    with Store(data_dir) as store:
        kg = {0: 80, 1: 81, 3: 80, 6: 81, 7: 80}
        store.save(*(WeighIn(date=days_ago(n), weight_kg=kg[n]) for n in kg))

    async def steps(pilot):
        shown = "".join(tile(pilot, "weight"))
        assert run("trend").output.split(": ")[1].split("\n")[0] in shown
        assert shown.count("•") == 4
        assert any(0x2800 < ord(character) <= 0x28FF for character in shown)
        assert "in 7 days" in shown
        letters = [f"{days_ago(n):%a}"[0] for n in range(6, -1, -1)]
        assert tile(pilot, "weight")[-2].strip("│┃ ").split() == letters

    drive(steps)


def marked(shown):
    """How many rows up the target is for each day, read from between the bars."""
    graph = [line[2:-2] for line in shown[2:-2]]
    up = {}
    for n, row in enumerate(reversed(graph)):
        for column in range(1, 14, 2):
            if row[column] in "▁─":
                up[column] = n + (row[column] == "─") / 2
    return [up.get(column) for column in range(1, 14, 2)]


@pytest.fixture
def cutting(run):
    """1937 kcal a day, and 56 kg of fat-free mass: the same person as the targets."""
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway", "--calorie-floor", "1500")
    run("profile", "--phase", "cutting", "--rate", "0.5")
    run("log", "weight", "80")
    run("log", "dexa", "30%")


def report(pilot):
    return pilot.app.screen.query_one("#report Label").render().plain


def saved_kcal(data_dir):
    with Store(data_dir) as store:
        return [target.kcal for target in store.targets().values()]


def test_new_targets_wait_until_they_are_accepted(drive, cutting, data_dir):
    with Store(data_dir) as store:
        old_target(store, days_ago(7), 2000, "cutting")

    async def steps(pilot):
        assert "2000 → 1937" in report(pilot)
        assert saved_kcal(data_dir) == [2000]
        await pilot.press("a")
        assert "→" not in report(pilot)
        assert "1937" in report(pilot)
        assert saved_kcal(data_dir) == [2000, 1937]
        assert "1937" in tile(pilot, "kcal")[1]

        with Store(data_dir) as store:
            store.save(WeighIn(date=days_ago(0), weight_kg=75))
        await pilot.press("5", "1")
        assert "a to accept" not in report(pilot)
        await pilot.press("a")

    drive(steps)
    assert saved_kcal(data_dir) == [2000, 1937]


def test_each_day_is_marked_with_the_target_it_had(drive, settled, data_dir):
    with Store(data_dir) as store:
        old_target(store, days_ago(10), 2400, "cutting")
        old_target(store, days_ago(3), 2000, "cutting")
        store.save(*(Food(date=days_ago(n), kcal=1500) for n in range(1, 8)))

    async def steps(pilot):
        shown = tile(pilot, "kcal")
        assert "1500" in shown[0]
        assert "2000" in shown[1]
        old, *_, new = up = marked(shown)
        assert up == [old] * 4 + [new] * 3
        assert old > new > 0
        assert len({len(line) for line in shown}) == 1

    drive(steps)


def test_macros_have_the_targets_the_profile_gives(drive, data_dir):
    with Store(data_dir) as store:
        goal = Profile(goal_weight_kg=60, protein=(1.5, 2), fat_floor=0.5)
        store.save_profile(goal)
        old_target(store, days_ago(6), 2000, "cutting")
        store.save(WeighIn(date=days_ago(1), weight_kg=80))
        store.save(Food(date=days_ago(1), protein_g=100, fat_g=50, carbs_g=300))
        store.save(Food(date=days_ago(2), protein_g=120, fibre_g=25))

    async def steps(pilot):
        assert "110" in tile(pilot, "protein_g")[0]
        assert "90-120" in tile(pilot, "protein_g")[1]
        assert "30" in tile(pilot, "fat_g")[1]
        # 2000 kcal, less 270 of fat and 360 to 480 of protein.
        assert "312-342" in tile(pilot, "carbs_g")[1]
        assert "25" in tile(pilot, "fibre_g")[0]
        assert "target" not in "".join(tile(pilot, "fibre_g"))

    drive(steps)


def test_arrows_and_the_mouse_move_between_widgets(drive, settled):
    async def steps(pilot):
        def selected():
            return pilot.app.focused.id

        assert selected() == "weight"
        for key, name in (
            ("down", "tdee"),
            ("right", "kcal"),
            ("down", "carbs_g"),
            ("right", "fibre_g"),
            ("down", "fibre_g"),
            ("right", "fibre_g"),
            ("left", "carbs_g"),
            ("up", "kcal"),
            ("up", "weight"),
            ("up", "weight"),
        ):
            await pilot.press(key)
            assert selected() == name
        await pilot.click("#fat_g")
        assert selected() == "fat_g"
        await pilot.press("enter")
        assert pilot.app.current_mode == "charts"

    drive(steps)


def test_a_day_with_extra_calories_has_a_higher_target(drive, data_dir):
    boxing = WEEKDAYS[days_ago(3).weekday()]
    with Store(data_dir) as store:
        store.save_profile(
            Profile(day_types={"boxing": 1400}, usual_week={boxing: "boxing"})
        )
        old_target(store, days_ago(11), 2000, "cutting")
        store.save(*(Food(date=days_ago(n), kcal=1500) for n in range(1, 8)))

    async def steps(pilot):
        up = marked(tile(pilot, "kcal"))
        assert up.index(max(up)) == 4
        assert len({*up[:4], *up[5:]}) == 1

    drive(steps)


@pytest.mark.parametrize(("days", "guess"), [(4, True), (60, False)])
def test_tdee_says_when_it_is_mostly_a_guess(
    drive, settled, data_dir, run, days, guess
):
    with Store(data_dir) as store:
        for n in range(1, days):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
            store.save(Food(date=days_ago(n), kcal=2500))
    tdee, span = re.findall(r"TDEE: (\d+) kcal \((.*)\)", run("trend").output)[0]

    async def steps(pilot):
        shown = tile(pilot, "tdee")
        assert tdee in shown[0]
        assert ("guess" in shown[1]) is guess
        assert (span in shown[1]) is not guess

    drive(steps)


@pytest.mark.parametrize(
    "weighed",
    [
        pytest.param([], id="nothing logged"),
        pytest.param([0], id="one weight and no settings"),
        pytest.param([40, 41], id="last weighed long ago"),
    ],
)
def test_with_little_data_every_widget_keeps_its_place_and_says_something(
    drive, settled, data_dir, weighed
):
    with Store(data_dir) as store:
        store.save(*(WeighIn(date=days_ago(n), weight_kg=80) for n in weighed))

    async def steps(pilot):
        for name in WIDGETS:
            title, *body, _ = shown = tile(pilot, name)
            assert title.strip("┏━┓┌─┐ ")
            assert any(line.strip("┃│ ") for line in body[1:])
            assert len({len(line) for line in shown}) == 1
            assert len(shown) == pilot.app.screen.query_one(f"#{name}").size.height
        assert not re.search(r"\d", tile(pilot, "tdee")[0])

    drive(steps)


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        pytest.param(["profile", "--rate", "1"], "Rate", id="rate"),
        pytest.param(["profile", "--phase", "bulking"], "Phase", id="phase"),
        pytest.param(["profile", "--calorie-floor", "2000"], "Floor", id="floor"),
        pytest.param(["days", "set", "boxing", "300", "mon"], "Day", id="day type"),
        pytest.param(["breaks", "add", days_ago(0)], "break started", id="break"),
    ],
)
def test_a_change_midweek_offers_new_targets_and_says_why(
    drive, cutting, run, command, reason
):
    run("targets")
    assert run(*command).exit_code == 0

    async def steps(pilot):
        assert "a to accept" in report(pilot)
        assert reason in report(pilot)
        await pilot.press("a")
        assert "a to accept" not in report(pilot)

    drive(steps)


def test_the_report_shows_macros_and_each_kind_of_day(drive, cutting, run):
    async def steps(pilot):
        assert re.search(r"Protein +101 g", report(pilot))
        assert re.search(r"Fat +34 g", report(pilot))
        assert re.search(r"Carbs +308 g", report(pilot))
        run("days", "set", "boxing", "300", "mon", "wed", "fri")
        await pilot.press("5", "1")
        # 7 x 1937 less 900 leaves 1808 for each day before the extras.
        assert re.search(r"boxing +2108 +351", report(pilot))
        assert re.search(r"other +1808 +276", report(pilot))

    drive(steps)


def test_the_report_compares_the_actual_rate_with_the_target(drive, cutting, data_dir):
    # 0.4 kg a week, at about 80 kg.
    with Store(data_dir) as store:
        weights = {n: 80 + n * 0.4 / 7 for n in range(1, 60)}
        store.save(
            *(WeighIn(date=days_ago(n), weight_kg=kg) for n, kg in weights.items())
        )

    async def steps(pilot):
        shown = report(pilot).partition("RATE")[2]
        ((actual, target),) = re.findall(
            r"Losing ([\d.]+)% a week\nTarget ([\d.]+)%", shown
        )
        assert float(actual) == pytest.approx(0.5, abs=0.05)
        assert target == "0.5"

    drive(steps)


def test_the_report_counts_weeks_since_the_last_break(drive, cutting, run):
    run("breaks", "add", days_ago(64 + 13))
    run("breaks", "add", days_ago(-20), "--until", days_ago(-33))
    first, last = days_ago(-20), days_ago(-33)

    async def steps(pilot):
        shown = report(pilot).partition("BREAK")[2]
        assert "9 weeks" in shown
        assert f"{first.day} " in shown
        assert f"{last.day} {last:%b}" in shown

    drive(steps)


def test_the_report_counts_days_missing_in_the_last_week(drive, cutting, data_dir):
    with Store(data_dir) as store:
        store.save(*(Food(date=days_ago(n), kcal=2000) for n in (1, 2, 4, 5, 7, 8)))
        store.save(*(WeighIn(date=days_ago(n), weight_kg=80) for n in range(2, 10)))

    async def steps(pilot):
        shown = report(pilot).partition("MISSING")[2].lower()
        assert "food 2" in shown
        assert "weight 1" in shown

    drive(steps)


def test_the_report_names_a_missing_setting_and_opens_settings(drive, run):
    run("log", "weight", "80")
    run("profile", "--phase", "cutting", "--rate", "0.5")

    async def steps(pilot):
        assert "calorie floor" in report(pilot)
        assert "rate" not in report(pilot).partition("RATE")[0]
        await pilot.press("s")
        assert pilot.app.screen.query_one("#calorie_floor")

    drive(steps)


def test_a_planned_break_ending_midweek_offers_new_targets(
    drive, cutting, run, data_dir
):
    run("breaks", "add", days_ago(14))
    with Store(data_dir) as store:
        old_target(store, days_ago(3), 2377, "maintenance")

    async def steps(pilot):
        assert "2377 → 1937" in report(pilot)
        assert "break ended" in report(pilot)

    drive(steps)


def test_a_new_week_says_how_the_tdee_moved_and_when_the_change_is_held_back(
    drive, cutting, data_dir
):
    def live(store, days, kg_a_day):
        for ago in days:
            kg = 80 + (days[0] - ago) * kg_a_day
            store.save(WeighIn(date=days_ago(ago), weight_kg=kg))
            store.save(Food(date=days_ago(ago), kcal=2000))

    with Store(data_dir) as store:
        live(store, range(60, 7, -1), 0)
        accept(store, days_ago(7))
        live(store, range(7, 0, -1), 0.4)

    async def steps(pilot):
        for key in ("1", "a"):
            await pilot.press(key)
            assert "TDEE estimate fell" in report(pilot)
            assert "150" in report(pilot)

    drive(steps)


def test_a_report_too_long_for_the_window_scrolls_from_the_keyboard(drive, cutting):
    async def steps(pilot):
        await pilot.resize_terminal(80, 12)
        panel = pilot.app.screen.query_one("#report")
        assert panel.scroll_offset.y == 0
        await pilot.press("pagedown")
        assert panel.scroll_offset.y == panel.max_scroll_y > 0

    drive(steps)


def accept(store, day):
    """Take the targets that were on offer on a day."""
    week = this_week(store, day).offer
    assert week
    store.save_target(week)


def test_changing_only_the_rate_says_nothing_about_day_types(
    drive, cutting, run, data_dir
):
    with Store(data_dir) as store:
        accept(store, days_ago(3))
    run("profile", "--rate", "0.4")

    async def steps(pilot):
        for key in ("1", "a"):
            await pilot.press(key)
            assert "Day types" not in report(pilot)

    drive(steps)


def test_days_that_are_left_show_their_own_calories(drive, cutting, run, data_dir):
    run("days", "set", "boxing", "700", WEEKDAYS[days_ago(2).weekday()])
    with Store(data_dir) as store:
        accept(store, days_ago(3))
    run("profile", "--rate", "0.4")

    async def steps(pilot):
        # 0.4% of 80 kg is 352 kcal a day under 2377, and boxing took 100 of it.
        assert "2025" in report(pilot)
        assert re.search(r"other +1925", report(pilot))

    drive(steps)


def test_changing_phase_and_rate_gives_only_those_reasons(
    drive, cutting, run, data_dir
):
    with Store(data_dir) as store:
        old_target(store, days_ago(10), 2300, "cutting")
        accept(store, days_ago(3))
    run("profile", "--phase", "bulking", "--rate", "0.2")

    async def steps(pilot):
        reasons = report(pilot).partition("kcal a day\n")[2].partition("a to accept")[0]
        assert "Phase" in reasons
        assert "Rate" in reasons
        assert len(reasons.splitlines()) == 2

    drive(steps)


def test_losing_much_too_fast_raises_calories_and_says_why(drive, cutting, data_dir):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        old_target(store, days_ago(7), 2000, "cutting")

    async def steps(pilot):
        assert "2000 → 21" in report(pilot)
        assert "too fast" in report(pilot)

    drive(steps)
