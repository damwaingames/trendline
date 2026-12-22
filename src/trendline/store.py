import datetime as dt
import sqlite3
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Self

from pydantic import TypeAdapter

from trendline.entries import (
    KINDS,
    SAVED,
    BodyFat,
    Entry,
    Food,
    Measurements,
    WeighIn,
)
from trendline.profile import Profile
from trendline.records import Records
from trendline.targets import Break, Week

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
    "CREATE TABLE break (first TEXT PRIMARY KEY, last TEXT NOT NULL) STRICT;",
    "ALTER TABLE target ADD COLUMN phase TEXT;",
    "CREATE TABLE changed_day (date TEXT PRIMARY KEY, type TEXT NOT NULL) STRICT;",
    "ALTER TABLE target ADD COLUMN plan TEXT;",
    """
    CREATE TABLE new_target (week TEXT PRIMARY KEY, plan TEXT NOT NULL) STRICT;
    INSERT INTO new_target SELECT week, plan FROM target WHERE plan IS NOT NULL;
    DROP TABLE target;
    ALTER TABLE new_target RENAME TO target;
    """,
    """
    ALTER TABLE measurements ADD COLUMN left_forearm_cm REAL;
    ALTER TABLE measurements ADD COLUMN right_forearm_cm REAL;
    ALTER TABLE measurements ADD COLUMN left_wrist_cm REAL;
    ALTER TABLE measurements ADD COLUMN right_wrist_cm REAL;
    ALTER TABLE measurements ADD COLUMN left_ankle_cm REAL;
    ALTER TABLE measurements ADD COLUMN right_ankle_cm REAL;
    """,
]


class NewerData(Exception):
    pass


@cache
def _plans() -> TypeAdapter[Week]:
    return TypeAdapter(Week)


def _entry[E: Entry](kind: type[E], row: sqlite3.Row) -> E:
    return kind.model_validate(dict(row), context=SAVED)


def _same(entry: Entry) -> str:
    return " AND ".join(f"{key} = :{key}" for key in entry.keys)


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

    def read(self) -> Records:
        return Records(
            profile=self.profile(),
            weigh_ins=self.all(WeighIn),
            body_fat=self.all(BodyFat),
            food=self.all(Food),
            measurements=self.all(Measurements),
            given=self.targets(),
            changed=self.changed_days(),
            breaks=self.breaks(),
        )

    def profile(self) -> Profile:
        row = self._db.execute("SELECT settings FROM profile").fetchone()
        return Profile.model_validate_json(row["settings"]) if row else Profile()

    def is_new(self) -> bool:
        """Nobody has saved any settings yet."""
        return self._db.execute("SELECT 1 FROM profile").fetchone() is None

    def save_profile(self, profile: Profile) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO profile VALUES (1, ?)",
                [profile.model_dump_json()],
            )

    def on(self, day: dt.date) -> list[Entry]:
        return [
            _entry(kind, row)
            for kind in KINDS
            for row in self._db.execute(
                f"SELECT * FROM {kind.table} WHERE date = ?", [str(day)]
            )
        ]

    def find[E: Entry](self, like: E) -> E | None:
        """The saved entry with the same date, and the same source for body fat."""
        row = self._db.execute(
            f"SELECT * FROM {like.table} WHERE {_same(like)}",
            like.model_dump(mode="json"),
        ).fetchone()
        return _entry(type(like), row) if row else None

    def all[E: Entry](self, kind: type[E]) -> list[E]:
        rows = self._db.execute(f"SELECT * FROM {kind.table} ORDER BY date")
        return [_entry(kind, row) for row in rows]

    def targets(self) -> dict[dt.date, Week]:
        """What was given for each week, by the week's first day."""
        rows = self._db.execute("SELECT week, plan FROM target ORDER BY week")
        return {
            dt.date.fromisoformat(week): _plans().validate_json(plan)
            for week, plan in rows
        }

    def save_target(self, week: Week) -> None:
        """Save a week. Any that start during it go, so it lasts all seven days."""
        plan = _plans().dump_json(week).decode()
        with self._db:
            self._db.execute(
                "DELETE FROM target WHERE week BETWEEN ? AND ?",
                [str(day) for day in (week.start, week.start + dt.timedelta(days=6))],
            )
            self._db.execute(
                "INSERT INTO target (week, plan) VALUES (?, ?)",
                [week.start.isoformat(), plan],
            )

    def breaks(self) -> list[Break]:
        rows = self._db.execute("SELECT first, last FROM break ORDER BY first")
        return [Break(*map(dt.date.fromisoformat, row)) for row in rows]

    def save_break(self, rest: Break, old: dt.date | None = None) -> None:
        """Save a break, in place of the one that starts on `old` if there is one."""
        with self._db:
            self._db.execute(
                "DELETE FROM break WHERE first = ?", [str(old or rest.first)]
            )
            self._db.execute(
                "INSERT INTO break VALUES (?, ?)",
                [day.isoformat() for day in rest],
            )

    def remove_break(self, first: dt.date) -> bool:
        with self._db:
            gone = self._db.execute(
                "DELETE FROM break WHERE first = ?", [first.isoformat()]
            )
        return gone.rowcount > 0

    def rename_scale(self, old: str, new: str) -> None:
        """Change a scale's name on its readings, and in settings if it's there."""
        profile = self.profile()
        with self._db:
            self._db.execute(
                "UPDATE body_fat SET device = ? WHERE method = 'scale' AND device = ?",
                [new, old],
            )
            if profile.scale == old:
                self.save_profile(profile.model_copy(update={"scale": new}))

    def changed_days(self) -> dict[dt.date, str]:
        """Dates whose type isn't the usual one for that weekday."""
        rows = self._db.execute("SELECT date, type FROM changed_day ORDER BY date")
        return {dt.date.fromisoformat(day): name for day, name in rows}

    def change_day(self, day: dt.date, name: str | None) -> None:
        """Give one date a type, or put it back to the usual one."""
        with self._db:
            self._db.execute("DELETE FROM changed_day WHERE date = ?", [str(day)])
            if name is not None:
                self._db.execute(
                    "INSERT INTO changed_day VALUES (?, ?)", [str(day), name]
                )

    def remove_day_type(self, name: str, profile: Profile) -> None:
        """Put dates with this type back to the usual one, and save the new settings."""
        with self._db:
            self._db.execute("DELETE FROM changed_day WHERE type = ?", [name])
            self.save_profile(profile)

    def save(self, *entries: Entry, removing: Iterable[Entry] = ()) -> None:
        """Make all of the changes or none. Saving overwrites any match."""
        with self._db:
            for entry in removing:
                self._db.execute(
                    f"DELETE FROM {entry.table} WHERE {_same(entry)}",
                    entry.model_dump(mode="json"),
                )
            for entry in entries:
                row = entry.model_dump(mode="json")
                self._db.execute(
                    f"INSERT OR REPLACE INTO {entry.table} ({', '.join(row)}) "
                    f"VALUES ({', '.join(f':{name}' for name in row)})",
                    row,
                )
