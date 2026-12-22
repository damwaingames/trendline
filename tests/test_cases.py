"""The cases that trendline-core has to match."""

import math
import subprocess
import sys
from pathlib import Path

import pytest

SAVED = Path(__file__).parent / "cases.txt"
SCRIPT = Path(__file__).parents[1] / "scripts" / "cases.py"


def read(path):
    """The notes at the top, then each case's inputs and outputs, still as text."""
    notes, *blocks = path.read_text().rstrip().split("\n\n")
    cases = {}
    for block in blocks:
        title, *lines = block.splitlines()
        _, function, who = title.split(" ")
        outputs = next(n for n, line in enumerate(lines) if line[:7] == "answer ") + 1
        cases[function, who] = lines[:outputs], lines[outputs:]
    return notes, cases


def numbers(lines):
    return {
        name: [float(value) for value in values]
        for name, *values in (line.split(" ") for line in lines)
    }


@pytest.fixture(scope="module")
def cases():
    """Each case's numbers by name, by its function and who it's about."""
    _, cases = read(SAVED)
    return {
        case: numbers(inputs + outputs) for case, (inputs, outputs) in cases.items()
    }


def test_saved_cases_are_up_to_date(tmp_path):
    """If this fails and the answers should have changed, run the script again."""
    path = tmp_path / "cases.txt"
    subprocess.run([sys.executable, SCRIPT, path], check=True)
    (notes, cases), (saved_notes, saved) = read(path), read(SAVED)
    assert notes == saved_notes
    assert list(cases) == list(saved)
    for case, (inputs, outputs) in cases.items():
        saved_inputs, saved_outputs = saved[case]
        assert inputs == saved_inputs, case
        # The tolerance that the notes give: 1e-9 * max(1, the answer's size).
        assert numbers(outputs) == {
            name: pytest.approx(values, rel=1e-9, abs=1e-9, nan_ok=True)
            for name, values in numbers(saved_outputs).items()
        }, case


def test_follow_finds_tdee(cases):
    case = cases["tl_follow", "skips-weekends"]
    assert math.isnan(case["guess"][0])
    assert len(case["tdee"]) == len(case["weight_kg"]) == 112
    assert case["tdee"][-1] == pytest.approx(2500, abs=150)


@pytest.mark.parametrize(
    ("function", "who", "inputs", "outputs"),
    [
        pytest.param(
            "tl_formula_tdee",
            "midway",
            {"weight_kg": [70], "height_cm": [170], "age": [40], "activity": [1.5]},
            # (10 * 70 + 6.25 * 170 - 5 * 40 - 78) * 1.5
            {"tdee": [2226.75]},
            id="formula",
        ),
        pytest.param(
            "tl_plan_week",
            "cap",
            {"phase": [1], "rate": [0.5], "given_kcal": [2300], "tdee": [2500]},
            # 0.5% of 90 kg a week is 495 kcal a day under 2500, and 150 is the cap.
            {"target": [2150], "limit": [1], "without": [2005], "days": [2150] * 7},
            id="plan",
        ),
        pytest.param(
            "tl_split",
            "one-hard-day",
            {"kcal": [2000], "extra": [700, 0, 0, 0, 0, 0, 0]},
            {"days": [2600] + [1900] * 6},
            id="split",
        ),
        pytest.param(
            "tl_macros",
            "usual",
            {"kcal": [2000], "per_kg": [50], "protein": [1.8, 2], "fat_floor": [0.6]},
            # Fat is 270 kcal, and protein is 360 or 400. Carbs get what's left.
            {"protein_g": [90, 100], "fat_g": [30], "carbs_g": [332.5, 342.5]},
            id="macros",
        ),
        pytest.param(
            "tl_lean_mass",
            "dexa",
            {"reading_low": [30], "trend_kg": [100, 95, 90], "lean_loss": [20, 25]},
            # 70 kg of lean mass, less 20% or 25% of the 10 kg lost since.
            {
                "lean_kg": [68, 67.5, 68, 67.5],
                "lean_share": [0.2, 0.25, 0.2, 0.25],
                "range_kg": [67.5, 68],
                "middle_kg": [67.75],
            },
            id="lean",
        ),
        pytest.param(
            "tl_goals",
            "every-goal",
            {
                "weight_kg": [90],
                "goal_weight_kg": [75],
                "goal_bmi": [22],
                "height_cm": [200],
                "goal_body_fat": [20, 20],
                "lean_kg": [68] * 4,
                "lean_share": [0.2] * 4,
            },
            # At 83.333 kg, 6.667 has gone, and 20% of that was lean. The 66.667 left
            # is 80%.
            {
                "low_kg": [75, 88, 83.33333333333],
                "high_kg": [75, 88, 83.33333333333],
                "milestone": [1, 1, 0],
            },
            id="goals",
        ),
        pytest.param(
            "tl_weeks_cutting",
            "after-a-break",
            {"first_weigh_in": [20358], "break_last": [20436], "today": [20458]},
            # The day after the break was 21 days ago.
            {"weeks": [3]},
            id="weeks-cutting",
        ),
        pytest.param(
            "tl_week_due",
            "a-week-later",
            {"saved_start": [20451], "today": [20458]},
            {"due": [1], "start": [20458]},
            id="week-due",
        ),
        pytest.param(
            "tl_eats_more_unlogged",
            "every-weekend",
            {"unlogged_kcal": [0, 0, 0, 0, 0, 400, 400] * 4, "start": [20458]},
            {"mention": [1]},
            id="eats-more",
        ),
    ],
)
def test_by_hand(cases, function, who, inputs, outputs):
    case = cases[function, who]
    assert {name: case[name] for name in inputs} == inputs
    assert {name: case[name] for name in outputs} == {
        name: pytest.approx(values) for name, values in outputs.items()
    }


def test_every_code_appears(cases):
    def seen(name):
        return {code for case in cases.values() for code in case.get(name, [])}

    assert seen("limit") == {0, 1, 2, 3, 4}
    assert seen("phase") == seen("formula") == {0, 1, 2, 3}
    assert seen("used_method") == {1, 2, 3}
    assert seen("set_aside") == seen("due") == seen("mention") == {0, 1}
    refusing = {name for (name, _), case in cases.items() if case["answer"] == [-1]}
    assert refusing == {function for function, _ in cases}
