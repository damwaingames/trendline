import pytest

from trendline.store import Store


def test_changing_a_setting_keeps_the_others_and_none_clears_a_goal(run, data_dir):
    run("profile", "--height", "170cm", "--goal-bmi", "25", "--goal-body-fat", "20-25")
    result = run("profile", "--rate", "0.5", "--goal-bmi", "none")

    assert result.exit_code == 0, result.output
    with Store(data_dir) as store:
        profile = store.profile()
    assert (profile.height_cm, profile.rate, profile.goal_bmi) == (170, 0.5, None)
    assert profile.goal_body_fat == (20, 25)


def shown(result):
    assert result.exit_code == 0, result.output
    return dict(line.split(": ", 1) for line in result.output.splitlines())


def test_settings_show_in_the_units_you_chose(run):
    in_kg = shown(run("profile", "--goal-weight", "150lb"))
    in_lb = shown(run("profile", "--weight-unit", "lb"))

    assert (in_kg["Goal weight"], in_lb["Goal weight"]) == ("68.04kg", "150lb")
    assert in_kg["Protein"] == "1.8"


def test_none_clears_a_choice(run):
    run("profile", "--phase", "cutting")

    assert shown(run("profile", "--phase", "none"))["Phase"] == "not set"


def test_a_rejected_value_says_which_setting_it_was_for(run):
    result = run("profile", "--rate", "0.5", "--age", "forty")

    assert result.exit_code != 0
    assert "Age" in result.output


@pytest.mark.parametrize(
    ("saved", "sizes"),
    [
        pytest.param('{"age": 40, "sizes": true}', ("UK", "UK"), id="on"),
        pytest.param('{"age": 40, "sizes": false}', ("off", "off"), id="off"),
        pytest.param('{"age": 40}', ("off", "off"), id="never set"),
    ],
)
def test_sizes_saved_as_one_setting_load_as_one_for_each_garment(
    run, data_dir, saved, sizes
):
    with Store(data_dir) as store, store._db:
        store._db.execute("INSERT INTO profile VALUES (1, ?)", [saved])

    settings = shown(run("profile"))

    assert (settings["Dress sizes"], settings["Bra sizes"]) == sizes
    assert settings["Age"] == "40"
