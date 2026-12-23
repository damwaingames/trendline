import tomllib
from datetime import timedelta
from random import Random
from statistics import fmean

import pytest
from factories import person

from trendline.entries import BodyFat, Food, Measurements, WeighIn
from trendline.feedback import NOW, measure
from trendline.model import estimates
from trendline.profile import Profile
from trendline.store import Store


@pytest.fixture
def shared(run, tmp_path):
    """What the file has in it, for someone with these weigh-ins and calories."""

    def shared(name, weights, calories, *others, profile=None):
        folder, path = tmp_path / name, tmp_path / f"{name}.toml"
        with Store(folder) as store:
            store.save_profile(profile or Profile())
            store.save(*(WeighIn(date=on, weight_kg=weights[on]) for on in weights))
            store.save(*(Food(date=on, kcal=calories[on]) for on in calories))
            store.save(*others)
        result = run("--data-dir", folder, "feedback", path)
        assert result.exit_code == 0, result.output
        return path.read_text()

    return shared


def test_added_up_scores_show_that_scales_are_noisier_than_expected(shared):
    total = {}
    for seed in range(4):
        weights, calories = person(seed, 2500, days=200)
        chance = Random(seed)
        noisy = {on: kg + chance.gauss(0, 1) for on, kg in weights.items()}
        found = tomllib.loads(shared(f"person{seed}", noisy, calories))
        for name, (next_weigh_in, out, direction) in found["scores"].items():
            assert out > abs(direction)
            total[name] = total.get(name, 0) + next_weigh_in

    assert max(total, key=total.__getitem__) == "noise_sd 0.7"


def test_the_settings_in_the_file_are_the_ones_trendline_uses():
    """A new version of trendline-core could change them."""
    weights, calories = person(1, 2500, days=60)
    calories = {on: kcal for on, kcal in calories.items() if on.weekday() < 5}
    assert estimates(weights, calories, **NOW) == estimates(weights, calories)


def test_nothing_private_is_in_the_file(shared):
    """It's the same for someone 55 kg heavier who eats and burns 900 kcal more."""
    weights, calories = person(1, 2500, days=200)
    text = shared("person", weights, calories)
    found = tomllib.loads(text)
    later = timedelta(days=100)
    first = min(weights) + later

    names = {"version", "weeks", "weigh_ins", "days_of_food", "settings", "scores"}
    assert set(found) == names
    assert text == shared(
        "other",
        {on + later: kg + 55 for on, kg in weights.items()},
        {on + later: kcal + 900 for on, kcal in calories.items()},
        BodyFat(date=first, method="scale", device="Bathroom", low=31, high=31),
        Measurements(date=first, waist_cm=91),
        profile=Profile(
            goal_weight_kg=77,
            phase="cutting",
            rate=0.6,
            height_cm=181,
            age=52,
            activity=1.7,
            formula="midway",
        ),
    )


@pytest.mark.parametrize(
    ("falls", "low", "high"),
    [
        pytest.param(-6, 0.5, 2, id="TDEE climbs, so they lose more than predicted"),
        pytest.param(0, -0.3, 0.3, id="TDEE is steady"),
        pytest.param(6, -2, -0.5, id="TDEE falls, so they lose less than predicted"),
    ],
)
def test_4_week_scores_show_which_way_tdee_is_moving(falls, low, high):
    found = [measure(*person(n, 2500, days=240, falls=falls))["now"] for n in range(4)]

    assert low < fmean(one.direction_kg for one in found) < high
    assert all(one.four_weeks_kg >= abs(one.direction_kg) for one in found)


@pytest.mark.parametrize(
    "wrong",
    [
        pytest.param(lambda n, kg: 9.1 if n == 120 else kg, id="a typo"),
        pytest.param(lambda n, kg: 9.1 if n in (120, 121) else kg, id="two in a row"),
        pytest.param(
            lambda n, kg: kg * 2.2 if 120 <= n < 127 else kg, id="a week in lb"
        ),
        pytest.param(lambda n, kg: kg + 8 if n >= 170 else kg, id="a new scale"),
    ],
)
def test_wrong_weigh_ins_hardly_change_the_scores(wrong):
    weights, calories = person(1, 2500, days=300)
    changed = {on: wrong(n, kg) for n, (on, kg) in enumerate(weights.items())}

    assert measure(changed, calories)["now"] == pytest.approx(
        measure(weights, calories)["now"], abs=0.6
    )


def test_years_of_logging_do_not_stand_out(shared):
    weights, calories = person(1, 2500, under=0, days=1500)
    shorter = {
        on: kg for on, kg in weights.items() if on < min(weights) + timedelta(days=900)
    }
    few = [
        tomllib.loads(shared(name, kg, calories))["weeks"]
        for name, kg in (("four years", weights), ("two and a half", shorter))
    ]

    assert few == ["104 or more"] * 2


def test_feedback_needs_enough_to_go_on(run, tmp_path):
    path = tmp_path / "feedback.toml"
    run("log", "weight", "80")
    run("log", "food", "2000")
    result = run("feedback", path)

    assert result.exit_code != 0
    assert isinstance(result.exception, SystemExit)
    assert not path.exists()


def test_feedback_asks_before_overwriting_a_file(shared, run, tmp_path):
    shared("person", *person(1, 2500, days=200))
    path = tmp_path / "feedback.toml"
    path.write_text("precious")
    folder = tmp_path / "person"
    result = run("--data-dir", folder, "feedback", path, answers="n\n")

    assert result.exit_code == 1
    assert path.read_text() == "precious"


def test_feedback_that_cannot_be_written_is_explained(shared, tmp_path, run):
    shared("person", *person(1, 2500, days=200))
    result = run(
        "--data-dir", tmp_path / "person", "feedback", tmp_path / "no" / "f.toml"
    )

    assert isinstance(result.exception, SystemExit), result.exception


def test_feedback_cannot_overwrite_the_database(shared, tmp_path, run):
    shared("person", *person(1, 2500, days=200))
    database = tmp_path / "person" / "trendline.db"
    before = database.read_bytes()
    run("--data-dir", tmp_path / "person", "feedback", database, answers="y\n")

    assert database.read_bytes() == before
