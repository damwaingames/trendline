import pytest
from factories import log_readings
from textual.widgets import OptionList

from trendline.entries import BodyFat
from trendline.profile import Profile
from trendline.store import Store


def devices(data_dir):
    """How many readings each scale has, then the one in settings."""
    with Store(data_dir) as store:
        found = [fat.device for fat in store.all(BodyFat) if fat.method == "scale"]
        return {name: found.count(name) for name in found}, store.profile().scale


def test_renaming_the_current_scale_changes_its_readings_and_settings(run, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(scale="Gym"))
        log_readings(store, "Gym", 35, 34, 33)
        log_readings(store, "Old", 40, 41)

    assert run("scales", "rename", "gym", "Bathroom").exit_code == 0
    assert devices(data_dir) == ({"Bathroom": 3, "Old": 2}, "Bathroom")


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        pytest.param("Gym", "old", "Old", id="taken, ignoring capitals"),
        pytest.param("Gym", "Current", "Current", id="taken in settings, not used yet"),
        pytest.param("Gmy", "New", "'Gym', 'Old'", id="no such scale"),
        pytest.param("Gym", " ", "name", id="blank"),
    ],
)
def test_a_rename_that_is_refused_changes_nothing(run, data_dir, old, new, named):
    with Store(data_dir) as store:
        store.save_profile(Profile(scale="Current"))
        log_readings(store, "Gym", 35)
        log_readings(store, "Old", 40)

    result = run("scales", "rename", old, new)
    assert result.exit_code != 0
    assert named in result.output
    assert devices(data_dir) == ({"Gym": 1, "Old": 1}, "Current")


def test_a_scale_is_picked_and_renamed_on_body(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(scale="Gym"))
        log_readings(store, "Gym", 35)
        log_readings(store, "", 40, 41)

    async def steps(pilot):
        await pilot.press("3", "r", "enter")
        name = pilot.app.screen.query_one("#name")
        name.value = "gym"
        await pilot.press("enter")
        assert "Gym" in pilot.app.screen.query_one("#problem").render().plain
        await pilot.click("#name")
        name.value = "Old [bathroom]"
        await pilot.press("enter")
        assert pilot.app.screen.name == "body"
        await pilot.press("r")
        listed = pilot.app.screen.query_one(OptionList)
        assert [option.prompt for option in listed.options] == ["Gym", "Old [bathroom]"]

    drive(steps)
    assert devices(data_dir) == ({"Gym": 1, "Old [bathroom]": 2}, "Gym")
