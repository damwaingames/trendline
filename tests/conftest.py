import asyncio
from datetime import date

import pytest
from factories import person
from typer.testing import CliRunner

from trendline.app import TrendlineApp
from trendline.cli import app
from trendline.entries import Food, WeighIn
from trendline.profile import Profile
from trendline.store import Store


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """Every test gets its own folder, so none can touch the real one."""
    path = tmp_path / "trendline"
    monkeypatch.setenv("TRENDLINE_DATA_DIR", str(path))
    return path


@pytest.fixture
def run(data_dir):
    def run(*args, answers=""):
        return CliRunner().invoke(app, [str(arg) for arg in args], input=answers)

    return run


@pytest.fixture
def saved(data_dir):
    def saved(entry):
        with Store(data_dir) as store:
            return store.find(entry)

    return saved


@pytest.fixture
def drive(data_dir):
    """Open the app on an 80 x 24 terminal and follow some steps."""

    def drive(steps):
        async def session():
            with Store(data_dir) as store:
                async with TrendlineApp(store).run_test(size=(80, 24)) as pilot:
                    await steps(pilot)

        asyncio.run(session())

    return drive


@pytest.fixture
def settled(data_dir):
    """Someone who has already set up."""
    with Store(data_dir) as store:
        store.save_profile(Profile(scale="Bathroom"))


@pytest.fixture
def skips_weekends(data_dir):
    """Someone who eats much more on weekends. Returns the days they didn't log."""
    weights, calories = person(1, tdee=2500, days=176, weekends=2000)
    later = date.today() - max(weights)
    with Store(data_dir) as store:
        store.save_profile(Profile(scale="Bathroom", phase="maintenance"))
        store.save(*(WeighIn(date=on + later, weight_kg=weights[on]) for on in weights))
        store.save(*(Food(date=on + later, kcal=calories[on]) for on in calories))
    return [on + later for on in weights if on not in calories]
