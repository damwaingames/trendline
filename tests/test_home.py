import re
from itertools import pairwise

import pytest
from factories import accept, days_ago, log_loss, log_readings, save_week
from textual.widgets import Input
from textual.widgets._footer import FooterKey

from trendline.entries import BodyFat, Food, Measurements, WeighIn
from trendline.home import Tile
from trendline.profile import WEEKDAYS, WIDGETS, Profile
from trendline.store import Store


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


def test_a_weigh_in_set_aside_shows_apart_from_the_others(drive, settled, data_dir):
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        store.save(WeighIn(date=days_ago(2), weight_kg=89.2))

    async def steps(pilot):
        shown = "".join(tile(pilot, "weight"))
        assert shown.count("•") == 6
        assert shown.count("↑") == 1

    drive(steps)


def marked(shown):
    """How many rows up the target is for each day, read from between the bars."""
    graph = [line[2:-2] for line in shown[2:-2]]
    up = {}
    for n, row in enumerate(reversed(graph)):
        for column in range(1, 14, 2):
            if row[column] in "▁━":
                up[column] = n + (row[column] == "━") / 2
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
        save_week(store, days_ago(7), 2000, "cutting")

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
        save_week(store, days_ago(10), 2400, "cutting")
        save_week(store, days_ago(3), 2000, "cutting")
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
        save_week(store, days_ago(6), 2000, "cutting")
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
        save_week(store, days_ago(11), 2000, "cutting")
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


@pytest.mark.parametrize(
    ("first", "covers"),
    [
        pytest.param(60, "4 weeks", id="more than 4 weeks"),
        pytest.param(28, "4 weeks", id="exactly 4 weeks"),
        pytest.param(27, "27 days", id="a day short"),
        pytest.param(1, "1 day", id="one day"),
    ],
)
def test_the_report_says_how_long_the_rate_covers(
    drive, settled, data_dir, first, covers
):
    with Store(data_dir) as store:
        store.save(*(WeighIn(date=days_ago(n), weight_kg=80) for n in (0, first)))

    async def steps(pilot):
        heading = report(pilot).partition("RATE")[2].splitlines()[0]
        assert heading.lower().endswith(f" {covers}")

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
        save_week(store, days_ago(3), 2377, "maintenance")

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
        save_week(store, days_ago(10), 2300, "cutting")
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
        log_loss(store, end=days_ago(0), lost=0.09)
        save_week(store, days_ago(7), 2000, "cutting")

    async def steps(pilot):
        assert "2000 → 21" in report(pilot)
        assert "too fast" in report(pilot)

    drive(steps)


def test_fibre_is_marked_only_once_it_has_a_target(drive, settled, run, data_dir):
    with Store(data_dir) as store:
        store.save(Food(date=days_ago(2), fibre_g=20))

    async def steps(pilot):
        assert marked(tile(pilot, "fibre_g")) == [None] * 7
        await pilot.press("s")
        pilot.app.screen.query_one("#fibre", Input).value = "30"
        await pilot.press("ctrl+s")
        assert "30" in tile(pilot, "fibre_g")[1]
        assert None not in marked(tile(pilot, "fibre_g"))

        assert run("profile", "--fibre", "none").exit_code == 0
        await pilot.press("5", "1")
        assert marked(tile(pilot, "fibre_g")) == [None] * 7

    drive(steps)


def widgets(pilot):
    return [tile.id for tile in pilot.app.screen.query(Tile)]


def test_chosen_widgets_keep_their_order_after_a_restart(drive, settled):
    async def choose(pilot):
        await pilot.press("e", "down", "space", "down", "u", "u", "ctrl+s")
        assert widgets(pilot)[:3] == ["kcal", "weight", "protein_g"]
        assert pilot.app.focused.id == "kcal"
        assert tile(pilot, "kcal")[0].startswith("┏")
        large, small = (pilot.app.screen.query_one(f"#{n}") for n in ("kcal", "weight"))
        assert large.size.width > 2 * small.size.width

    async def restarted(pilot):
        assert widgets(pilot)[:3] == ["kcal", "weight", "protein_g"]
        assert "tdee" not in widgets(pilot)

    drive(choose)
    drive(restarted)


def show(data_dir, *names):
    with Store(data_dir) as store:
        profile = store.profile().model_copy(update={"widgets": names})
        store.save_profile(profile)


def test_body_fat_is_the_apps_estimate_and_ignores_the_scale(drive, settled, data_dir):
    show(data_dir, "weight", "body_fat")
    with Store(data_dir) as store:
        for n in range(10):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
        log_readings(store, "Bathroom", *[45] * 10)
        store.save(BodyFat(date=days_ago(4), method="eye", low=28, high=32))

    async def steps(pilot):
        shown = tile(pilot, "body_fat")
        assert "30%" in shown[0] or "30.0%" in shown[0]
        assert "28 to 32" in shown[1]
        # Nothing to draw until the day of the estimate, the third of the seven.
        graph = [line[2:-2] for line in shown[2:-2]]
        assert {row[:4].strip() for row in graph} == {""}
        assert any(row[4:].strip() for row in graph)

    drive(steps)


def test_a_measurement_shows_its_last_seven_values(drive, settled, data_dir):
    show(data_dir, "weight", "left_upper_arm_cm", "waist_cm")
    with Store(data_dir) as store:
        for n in range(9):
            day, cm = days_ago(30 * n), 90.5 + n
            store.save(Measurements(date=day, waist_cm=cm, left_upper_arm_cm=112.5))

    async def steps(pilot):
        shown = tile(pilot, "waist_cm")
        assert "90.5" in shown[0]
        assert "-1" in shown[1]
        first, last = days_ago(180), days_ago(0)
        dates = shown[-2].strip("│ ")
        assert dates.startswith(f"{first.day} {first:%b}")
        assert dates.endswith(f"{last.day} {last:%b}")
        assert sum(line.count("•") for line in shown) == 7
        arm = tile(pilot, "left_upper_arm_cm")
        assert "112.5" in arm[0]
        assert arm[1].split()[-2] == "0"
        assert {len(line) for line in (*shown, *arm)} == {18}

    drive(steps)


def test_w_switches_between_7_14_and_28_days(drive, settled, data_dir):
    with Store(data_dir) as store:
        for n in range(1, 29):
            store.save(Food(date=days_ago(n), kcal=1000 if n <= 7 else 3000))

    async def steps(pilot):
        for days, average in ((7, 1000), (14, 2000), (28, 2500), (7, 1000)):
            shown = tile(pilot, "kcal")
            assert str(average) in shown[0]
            assert (
                f"last {days} days"
                in pilot.app.screen.query_one("#hint").render().plain
            )
            assert {len(line) for line in shown} == {18}
            await pilot.press("w")

    drive(steps)


def test_every_widget_can_be_reached_and_keeps_its_shape(drive, settled, data_dir, run):
    names = ["waist_cm", "weight", "tdee", "kcal", "body_fat", "left_upper_arm_cm"]
    names += ["underbust_cm", "shoulders_cm"]
    show(data_dir, *names)
    run("profile", "--weight-unit", "lb")
    with Store(data_dir) as store:
        for n in range(40):
            day = days_ago(n)
            lengths = {name: 112.5 for name in names if name.endswith("_cm")}
            store.save(WeighIn(date=day, weight_kg=170 + n / 4))
            store.save(Food(date=day, kcal=2500))
            store.save(Measurements(date=day, **lengths))
        store.save(BodyFat(date=days_ago(30), method="dexa", low=30, high=34))

    async def steps(pilot):
        panel = pilot.app.screen.query_one("#tiles")
        await pilot.press("right", "right", "right", "down", "down")
        for name in reversed(names):
            assert pilot.app.focused.id == name
            assert panel.region.contains_region(pilot.app.focused.region)
            await pilot.press("left")
        for _ in range(3):
            for name in names:
                assert len({len(line) for line in tile(pilot, name)}) == 1
                assert len(tile(pilot, name)) >= 7
            await pilot.press("w")

    drive(steps)


def test_every_key_shows_in_the_footer_at_80_columns(drive, cutting):
    async def steps(pilot):
        assert "a to accept" in report(pilot)
        keys = [*pilot.app.screen.query(FooterKey)]
        assert {"a", "e", "w", "l", "s", "q"} <= {key.key for key in keys}
        edges = sorted((key.region.x, key.region.right) for key in keys)
        assert all(right <= x for (_, right), (x, _) in pairwise([*edges, (80, 80)]))

    drive(steps)


@pytest.mark.parametrize("earlier", [True, False])
def test_body_fat_uses_a_dexa_from_after_the_last_weigh_in(
    drive, settled, data_dir, earlier
):
    show(data_dir, "weight", "body_fat")
    with Store(data_dir) as store:
        store.save(*(WeighIn(date=days_ago(n), weight_kg=80) for n in range(1, 10)))
        store.save(BodyFat(date=days_ago(0), method="dexa", low=28, high=28))
        if earlier:
            store.save(BodyFat(date=days_ago(9), method="eye", low=34, high=38))

    async def steps(pilot):
        assert "28.0%" in tile(pilot, "body_fat")[0]

    drive(steps)


def test_a_widget_that_is_off_has_an_empty_box(drive, settled):
    def boxes(pilot):
        listed = pilot.app.screen.query_one("#widgets")
        return ["X" in listed.render_line(n).text.partition("▌")[0] for n in range(9)]

    async def steps(pilot):
        await pilot.press("e")
        assert boxes(pilot) == [True] * 7 + [False] * 2
        await pilot.press("space")
        assert boxes(pilot) == [False] + [True] * 6 + [False] * 2

    drive(steps)


def test_day_types_with_different_targets_have_their_own_lines(drive, data_dir):
    # 2300 kcal on boxing days and 2100 on the others, which is under half a row.
    boxing = [WEEKDAYS[days_ago(n).weekday()] for n in (6, 4, 2)]
    with Store(data_dir) as store:
        store.save_profile(
            Profile(
                phase="cutting",
                day_types={"boxing": 200},
                usual_week=dict.fromkeys(boxing, "boxing"),
            )
        )
        store.save(WeighIn(date=days_ago(0), weight_kg=80))
        store.save(*(Food(date=days_ago(n), kcal=2200) for n in range(1, 8)))
        save_week(store, days_ago(7), 2186, "cutting")

    async def steps(pilot):
        up = marked(tile(pilot, "kcal"))
        high, low = up[1], up[0]
        assert high > low
        assert up == [low, high, low, high, low, high, low]

    drive(steps)


def test_body_fat_comes_from_the_scale_until_theres_an_estimate(
    drive, settled, data_dir
):
    show(data_dir, "weight", "body_fat")
    with Store(data_dir) as store:
        for n in range(10):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
        log_readings(store, "Bathroom", *[42, 38] * 5)

    async def steps(pilot):
        shown = tile(pilot, "body_fat")
        # Four 42s and three 38s.
        assert "40.3%" in shown[0]
        assert "scale" in shown[1]
        profile = pilot.app.store.profile()
        pilot.app.store.save_profile(
            profile.model_copy(update={"scale_body_fat": False})
        )
        await pilot.press("2", "1")
        assert "%" not in tile(pilot, "body_fat")[0]

    drive(steps)


@pytest.mark.parametrize(
    ("command", "named"),
    [
        pytest.param(["log", "weight", "80", "34%"], "your scale", id="scale"),
        pytest.param(["log", "dexa", "30%"], "your DEXA", id="DEXA"),
        pytest.param(["log", "estimate", "28-32%"], "your estimate", id="estimate"),
        pytest.param(["profile", "--goal-weight", "70"], "goal weight", id="goal"),
    ],
)
def test_the_report_says_what_the_macros_come_from(drive, run, command, named):
    run("profile", "--phase", "maintenance", "--height", "170cm", "--age", "40")
    run("profile", "--activity", "1.5", "--formula", "midway")
    run("log", "weight", "80")
    run(*command, answers="y\n")

    async def steps(pilot):
        assert named in report(pilot)

    drive(steps)


@pytest.mark.parametrize("method", ["scale", "dexa"])
def test_past_macro_targets_use_the_readings_from_then(drive, run, data_dir, method):
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway", "--phase", "maintenance")
    run("profile", "--scale", "Bathroom")
    show(data_dir, "weight", "protein_g")
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
        for n in range(1, 8):
            store.save(Food(date=days_ago(n), kcal=2000, protein_g=100))
        if method == "scale":
            log_readings(store, "Bathroom", *[20] * 4, *[60] * 10)
        else:
            store.save(BodyFat(date=days_ago(14), method=method, low=60, high=60))
            store.save(BodyFat(date=days_ago(3), method=method, low=20, high=20))
        accept(store, days_ago(10))
        accept(store, days_ago(3))

    async def steps(pilot):
        # Less fat-free mass then, so a lower target.
        old, *_, new = marked(tile(pilot, "protein_g"))
        assert old < new

    drive(steps)


def test_home_mentions_eating_more_on_days_not_logged(drive, skips_weekends):
    async def steps(pilot):
        # Not until they're accepted, or it would stay for as long as they weren't.
        assert "DAYS YOU DON'T LOG" not in report(pilot)
        await pilot.press("a")
        assert "DAYS YOU DON'T LOG" in report(pilot)

    drive(steps)


def test_a_full_report_keeps_clear_of_its_scrollbar(drive, skips_weekends, data_dir):
    with Store(data_dir) as store:
        store.save_profile(
            Profile(scale="Bathroom", phase="cutting", rate=0.5, calorie_floor=1500)
        )

    async def steps(pilot):
        await pilot.resize_terminal(80, 16)
        panel = pilot.app.screen.query_one("#report")
        assert panel.max_scroll_y > 0
        longest = max(map(len, report(pilot).splitlines()))
        assert longest <= panel.scrollable_content_region.width

    drive(steps)
