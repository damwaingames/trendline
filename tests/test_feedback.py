import tomllib
from datetime import timedelta
from random import Random

import pytest
from factories import person

from trendline.entries import BodyFat, Food, Measurements, WeighIn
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
        for name, (next_weigh_in, *_) in found["scores"].items():
            total[name] = total.get(name, 0) + next_weigh_in

    assert max(total, key=total.__getitem__) == "noise_sd_higher"


def test_nothing_private_is_in_the_file(shared):
    """Only these names, and nothing that depends on dates or what else they've logged."""
    weights, calories = person(1, 2500, days=200)
    text = shared("person", weights, calories)
    found = tomllib.loads(text)

    assert set(found) == {"version", "weeks", "weigh_ins", "days_of_food", "scores"}
    assert all(len(row) == 3 for row in found["scores"].values())

    later = timedelta(days=100)
    first = min(weights) + later
    assert text == shared(
        "later",
        {on + later: kg for on, kg in weights.items()},
        {on + later: kcal for on, kcal in calories.items()},
        BodyFat(date=first, method="scale", device="Bathroom", low=31, high=31),
        Measurements(date=first, waist_cm=91),
        profile=Profile(goal_weight_kg=77, phase="cutting", rate=0.6),
    )


def test_a_mistyped_weigh_in_hardly_changes_the_scores(shared):
    weights, calories = person(1, 2500, days=200)
    typo = weights | {min(weights) + timedelta(days=120): 9.1}
    right, wrong = (
        tomllib.loads(shared(name, kg, calories))["scores"]["now"]
        for name, kg in (("right", weights), ("typo", typo))
    )

    assert wrong == pytest.approx(right, abs=0.05)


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
    result = run("--data-dir", tmp_path / "person", "feedback", tmp_path / "no" / "f")

    assert isinstance(result.exception, SystemExit), result.exception
