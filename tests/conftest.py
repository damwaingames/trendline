import pytest
from typer.testing import CliRunner

from trendline.cli import app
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
