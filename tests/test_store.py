import sqlite3
from datetime import date, timedelta

from factories import days_ago, log_loss, week_of_targets
from pydantic import TypeAdapter
from textual.widgets import Input, Label

from trendline.entries import Food, Measurements
from trendline.store import MIGRATIONS, Store
from trendline.targets import Week


def test_food_saved_before_fibre_survives_the_update(run, data_dir):
    data_dir.mkdir()
    old = sqlite3.connect(data_dir / "trendline.db")
    old.executescript(f"{MIGRATIONS[0]} PRAGMA user_version = 1;")
    old.execute("INSERT INTO food VALUES ('2026-01-01', 2400, 180, 70, 250)")
    old.commit()
    old.close()

    run("log", "food", "2400", "35fi", "--date", "2026-01-01", answers="y\n")

    with Store(data_dir) as store:
        assert store.all(Food) == [
            Food(
                date=date(2026, 1, 1),
                kcal=2400,
                protein_g=180,
                fat_g=70,
                carbs_g=250,
                fibre_g=35,
            )
        ]


def test_measurements_saved_before_ankles_survive_the_update(run, data_dir):
    names = ["waist", "hip", "abdomen", "neck", "shoulders", "chest", "underbust"]
    names += [f"{side}_upper_arm" for side in ("left", "right")]
    names += [f"{side}_thigh" for side in ("left", "right")]
    names += [f"{side}_calf" for side in ("left", "right")]
    lengths = {f"{name}_cm": 40.25 + n for n, name in enumerate(names)}
    data_dir.mkdir()
    old = sqlite3.connect(data_dir / "trendline.db")
    old.executescript(f"{''.join(MIGRATIONS[:8])} PRAGMA user_version = 8;")
    old.execute(
        f"INSERT INTO measurements (date, {', '.join(lengths)}) "
        f"VALUES ('2026-01-01'{', ?' * len(lengths)})",
        [*lengths.values()],
    )
    old.commit()
    old.close()

    answers = "y\n" + "\n" * 17 + "23\n24\n"
    run("log", "measurements", "--date", "2026-01-01", answers=answers)

    with Store(data_dir) as store:
        assert store.all(Measurements) == [
            Measurements(
                date=date(2026, 1, 1), **lengths, left_ankle_cm=23, right_ankle_cm=24
            )
        ]


def test_only_weeks_with_a_plan_survive_the_update(data_dir):
    start = date(2026, 1, 8)
    week = week_of_targets(start, 2100, "cutting")
    plan = TypeAdapter(Week).dump_json(week).decode()
    data_dir.mkdir()
    old = sqlite3.connect(data_dir / "trendline.db")
    old.executescript(f"{''.join(MIGRATIONS[:7])} PRAGMA user_version = 7;")
    old.executemany(
        "INSERT INTO target VALUES (?, ?, ?, ?)",
        [("2026-01-01", 2200, "cutting", None), (str(start), 2100, "cutting", plan)],
    )
    old.commit()
    old.close()

    with Store(data_dir) as store:
        assert store.targets() == {start: week}


def test_a_day_type_stays_whole_if_removing_it_fails(run, data_dir):
    run("days", "set", "boxing", "300", "mon")
    run("days", "change", "2026-01-01", "boxing")
    db = sqlite3.connect(data_dir / "trendline.db")
    db.execute(
        "CREATE TRIGGER full BEFORE INSERT ON profile "
        "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
    )
    db.close()

    assert run("days", "remove", "boxing").exit_code != 0

    with Store(data_dir) as store:
        assert store.profile().day_types == {"boxing": 300}
        assert store.changed_days() == {date(2026, 1, 1): "boxing"}


def test_an_entry_from_tomorrow_can_still_be_read_and_removed(
    run, drive, settled, data_dir
):
    """As after flying west over the date line, or logging with the clock wrong."""
    tomorrow = date.today() + timedelta(days=1)
    with Store(data_dir) as store:
        log_loss(store, end=days_ago(0))
    saved = sqlite3.connect(data_dir / "trendline.db")
    saved.execute("INSERT INTO weigh_in VALUES (?, 80)", [str(tomorrow)])
    saved.commit()
    saved.close()

    assert run("trend").exit_code == 0

    async def steps(pilot):
        for page in "12345":
            await pilot.press(page)
            await pilot.pause()
        await pilot.press("up")
        for key, name in (("enter", "weight"), ("m", "waist")):
            await pilot.press(key)
            await pilot.pause()
            dialog = pilot.app.screen
            assert str(tomorrow) in {box.value for box in dialog.query(Input)}
            dialog.query_one(f"#{name}", Input).value = "79"
            await pilot.press("ctrl+s")
            await pilot.pause()
            problem = str(dialog.query_one("#problem", Label).render())
            assert "in the future" in problem
            await pilot.press("escape")
            await pilot.pause()

    drive(steps)

    assert run("log", "remove", tomorrow, answers="1\n").exit_code == 0
    with Store(data_dir) as store:
        assert tomorrow not in store.read().weights
