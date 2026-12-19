import re
from datetime import date, timedelta

import pytest

from trendline.app import WIDGETS
from trendline.entries import Food, WeighIn
from trendline.profile import WEEKDAYS, Profile
from trendline.store import Store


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


def test_each_day_is_marked_with_the_target_it_had(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save_target(days_ago(10), 2400, "cutting")
        store.save_target(days_ago(3), 2000, "cutting")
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
        store.save_target(days_ago(6), 2000, "cutting")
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
        store.save_target(days_ago(11), 2000, "cutting")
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
