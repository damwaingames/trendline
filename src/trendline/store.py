import datetime as dt
import sqlite3
from pathlib import Path
from typing import Self

from trendline.entries import Entry, Food, WeighIn
from trendline.profile import Profile

# Append only: a database remembers how many of these it has already run.
MIGRATIONS = [
    """
    CREATE TABLE profile (id INTEGER PRIMARY KEY CHECK (id = 1), settings TEXT NOT NULL) STRICT;
    CREATE TABLE weigh_in (date TEXT PRIMARY KEY, weight_kg REAL) STRICT;
    CREATE TABLE body_fat (
        date TEXT, method TEXT, device TEXT, low REAL, high REAL,
        PRIMARY KEY (date, method, device)
    ) STRICT;
    CREATE TABLE food (
        date TEXT PRIMARY KEY, kcal REAL, protein_g REAL, fat_g REAL, carbs_g REAL
    ) STRICT;
    CREATE TABLE measurements (
        date TEXT PRIMARY KEY,
        waist_cm REAL, hip_cm REAL, abdomen_cm REAL, neck_cm REAL, shoulders_cm REAL,
        chest_cm REAL, underbust_cm REAL, left_upper_arm_cm REAL, right_upper_arm_cm REAL,
        left_thigh_cm REAL, right_thigh_cm REAL, left_calf_cm REAL, right_calf_cm REAL
    ) STRICT;
    """,
    "ALTER TABLE food ADD COLUMN fibre_g REAL;",
    "CREATE TABLE target (week TEXT PRIMARY KEY, kcal INTEGER NOT NULL) STRICT;",
]


class NewerData(Exception):
    pass


class Store:
    def __init__(self, folder: Path) -> None:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._db = sqlite3.connect(folder / "trendline.db")
        self._db.row_factory = sqlite3.Row
        (version,) = self._db.execute("PRAGMA user_version").fetchone()
        if version > len(MIGRATIONS):
            self._db.close()
            raise NewerData(
                "This data was saved by a newer version of trendline. Update first."
            )
        for number, migration in enumerate(MIGRATIONS[version:], version + 1):
            self._db.executescript(
                f"BEGIN; {migration} PRAGMA user_version = {number}; COMMIT;"
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._db.close()

    def profile(self) -> Profile:
        row = self._db.execute("SELECT settings FROM profile").fetchone()
        return Profile.model_validate_json(row["settings"]) if row else Profile()

    def save_profile(self, profile: Profile) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO profile VALUES (1, ?)",
                [profile.model_dump_json()],
            )

    def find[E: Entry](self, like: E) -> E | None:
        """The saved entry with the same date, and the same source for body fat."""
        where = " AND ".join(f"{key} = :{key}" for key in like.keys)
        row = self._db.execute(
            f"SELECT * FROM {like.table} WHERE {where}", like.model_dump(mode="json")
        ).fetchone()
        return type(like).model_validate(dict(row)) if row else None

    def all[E: Entry](self, kind: type[E]) -> list[E]:
        rows = self._db.execute(f"SELECT * FROM {kind.table} ORDER BY date")
        return [kind.model_validate(dict(row)) for row in rows]

    def weights(self) -> dict[dt.date, float]:
        """Every weigh-in in kg, by date."""
        found = self.all(WeighIn)
        return {day.date: day.weight_kg for day in found if day.weight_kg is not None}

    def calories(self) -> dict[dt.date, float]:
        found = self.all(Food)
        return {day.date: day.kcal for day in found if day.kcal is not None}

    def targets(self) -> dict[dt.date, int]:
        """The daily calories given for each week, by the week's first day."""
        rows = self._db.execute("SELECT * FROM target ORDER BY week")
        return {dt.date.fromisoformat(row["week"]): row["kcal"] for row in rows}

    def save_target(self, week: dt.date, kcal: int) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO target VALUES (?, ?)", [week.isoformat(), kcal]
            )

    def save(self, *entries: Entry) -> None:
        """Save all of the entries or none, overwriting any they match."""
        with self._db:
            for entry in entries:
                row = entry.model_dump(mode="json")
                self._db.execute(
                    f"INSERT OR REPLACE INTO {entry.table} ({', '.join(row)}) "
                    f"VALUES ({', '.join(f':{name}' for name in row)})",
                    row,
                )
