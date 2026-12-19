import sqlite3
from datetime import date

from trendline.entries import Food
from trendline.store import MIGRATIONS, Store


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
