from datetime import date, datetime
from pathlib import Path

import pytest
from factories import body_metrics, day, macrofactor, workbook

from trendline.entries import BodyFat, Food, Measurements, WeighIn
from trendline.store import Store

KINDS = (WeighIn, BodyFat, Food, Measurements)


def everything(folder):
    with Store(folder) as store:
        return [entry for kind in KINDS for entry in store.all(kind)]


def calories(folder):
    return [entry.kcal for entry in everything(folder) if isinstance(entry, Food)]


def test_macrofactor_import_asks_where_body_fat_came_from(run, data_dir, tmp_path):
    path = macrofactor(
        tmp_path / "export.xlsx",
        weights=[
            [day(1), 90.0, 30.0],
            [day(2), 89.5, None],
            [day(3), 89.0, 31.0],
            [day(5), 88.0, 25.0],
        ],
        food=[[day(1), 2400.0, 70.0, 250.0, 180.0]],
    )
    answers = "scale\nOld scale\n2026-01-04\neye\n\n"
    result = run("import", path, answers=answers)

    assert result.exit_code == 0, result.output
    old = {"method": "scale", "device": "Old scale"}
    assert everything(data_dir) == [
        WeighIn(date=date(2026, 1, 1), weight_kg=90),
        WeighIn(date=date(2026, 1, 2), weight_kg=89.5),
        WeighIn(date=date(2026, 1, 3), weight_kg=89),
        WeighIn(date=date(2026, 1, 5), weight_kg=88),
        BodyFat(date=date(2026, 1, 1), low=30, high=30, **old),
        BodyFat(date=date(2026, 1, 3), low=31, high=31, **old),
        BodyFat(date=date(2026, 1, 5), low=25, high=25, method="eye"),
        Food(
            date=date(2026, 1, 1),
            kcal=2400,
            protein_g=180,
            fat_g=70,
            carbs_g=250,
            fibre_g=30,
        ),
    ]


def test_importing_a_newer_export_only_asks_about_what_changed(run, data_dir, tmp_path):
    weights = [[day(1), 90.0, 30.0]]
    first = macrofactor(tmp_path / "1.xlsx", weights, [[day(1), 2400.0, 1, 2, 3]])
    run("import", first, answers="scale\nMine\n\n")
    again = run("import", first)
    assert again.exit_code == 0, again.output

    newer = macrofactor(
        tmp_path / "2.xlsx",
        weights,
        [[day(1), 2000.0, 1, 2, 3], [day(2), 2100.0, 1, 2, 3]],
    )
    kept = run("import", newer, answers="keep\n")
    assert kept.exit_code == 0, kept.output
    assert calories(data_dir) == [2400, 2100]

    run("import", newer, answers="replace\n")
    assert calories(data_dir) == [2000, 2100]


def test_import_fills_blanks_without_asking(run, data_dir, tmp_path):
    run("log", "food", "2400", "--date", "2026-01-01")
    path = macrofactor(tmp_path / "a.xlsx", [], [[day(1), 2400.0, 70, 250, 180]])
    result = run("import", path)

    assert result.exit_code == 0, result.output
    (food,) = everything(data_dir)
    assert (food.kcal, food.protein_g, food.fibre_g) == (2400, 180, 30)


def test_keeping_a_correction_still_fills_the_blanks_beside_it(run, data_dir, tmp_path):
    run("log", "food", "2500", "--date", "2026-01-01")
    path = macrofactor(tmp_path / "a.xlsx", [], [[day(1), 2400.0, 70, 250, 180]])
    run("import", path, answers="keep\n")

    (food,) = everything(data_dir)
    assert (food.kcal, food.protein_g, food.fibre_g) == (2500, 180, 30)


def test_sheets_that_disagree_about_a_day_are_rejected(run, data_dir, tmp_path):
    path = workbook(
        tmp_path / "both.xlsx",
        {
            "Scale Weight": [["Date", "Weight (kg)"], [day(1), 90.0]],
            "Measurements": [["Date", "Weight (kg)"], [day(1), 91.0]],
        },
    )
    result = run("import", path)

    assert result.exit_code == 1
    assert everything(data_dir) == []


def test_tracker_import_takes_only_measurements(run, data_dir, tmp_path):
    path = workbook(
        tmp_path / "tracker.xlsx",
        {
            "Weight": [["Date", "Scale Weight (kg)", "BMI"], [day(1), 90.0, 30.0]],
            "Measurements": [
                ["Date", "Waist (in)", "Left Upper Arm (in)", "Waist-to-Hip Ratio"],
                [day(1), 40.0, 15.0, 0.8],
                [None, None, None, None],
            ],
            "Reference": [["Setting", "Value"], ["Height (cm)", 170]],
        },
    )
    result = run("import", path)

    assert result.exit_code == 0, result.output
    (entry,) = everything(data_dir)
    assert entry.waist_cm == pytest.approx(101.6)
    assert entry.left_upper_arm_cm == pytest.approx(38.1)


def test_macrofactor_body_metrics_go_to_the_matching_measurements(
    run, data_dir, tmp_path
):
    columns = {
        "Bust": ("chest_cm", 41),
        "Chest": ("underbust_cm", 35),
        "Hips": ("hip_cm", 42),
        "Neck": ("neck_cm", 14),
        "Shoulders": ("shoulders_cm", 45),
        "Waist": ("waist_cm", 33),
        "Left Ankle": ("left_ankle_cm", 9),
        "Right Ankle": ("right_ankle_cm", 9.5),
        "Left Bicep": ("left_upper_arm_cm", 12),
        "Right Bicep": ("right_upper_arm_cm", 12.5),
        "Left Calf": ("left_calf_cm", 15),
        "Right Calf": ("right_calf_cm", 15.5),
        "Left Forearm": ("left_forearm_cm", 10),
        "Right Forearm": ("right_forearm_cm", 10.5),
        "Left Thigh": ("left_thigh_cm", 23),
        "Right Thigh": ("right_thigh_cm", 23.5),
        "Left Wrist": ("left_wrist_cm", 6),
        "Right Wrist": ("right_wrist_cm", 6.5),
    }
    inches = {title: amount for title, (_, amount) in columns.items()}
    path = body_metrics(tmp_path / "export.xlsx", (day(1), inches))
    result = run("import", path)

    assert result.exit_code == 0, result.output
    (entry,) = everything(data_dir)
    saved = entry.model_dump(exclude_none=True, exclude={"date"})
    assert saved == pytest.approx(
        {name: amount * 2.54 for name, amount in columns.values()}
    )


def test_body_metrics_chest_is_the_chest_when_bust_is_never_filled_in(
    run, data_dir, tmp_path
):
    path = body_metrics(
        tmp_path / "export.xlsx", (day(1), {"Chest": 40}), (day(2), {"Chest": 41})
    )
    result = run("import", path)

    assert result.exit_code == 0, result.output
    entries = everything(data_dir)
    assert [entry.chest_cm for entry in entries] == pytest.approx([101.6, 104.14])
    assert [entry.underbust_cm for entry in entries] == [None, None]


@pytest.mark.parametrize(
    ("answer", "added"),
    [
        pytest.param("y", [(1, "eye", 27), (3, "eye", 26)], id="yes"),
        pytest.param("n", [], id="no"),
    ],
)
def test_visual_body_fat_is_added_as_estimates_only_if_wanted(
    run, data_dir, tmp_path, answer, added
):
    fat = "Visual Body Fat Assessment"
    path = body_metrics(
        tmp_path / "export.xlsx",
        (day(1), {fat: 27, "Waist": 33}),
        (day(3), {fat: 26}),
        **{
            "Scale Weight": [
                ["Date", "Weight (kg)", "Fat Percent"],
                [day(1), 90.0, 30.0],
                [day(2), 89.5, 31.0],
            ]
        },
    )
    result = run("import", path, answers=f"scale\nMine\n\n{answer}\n")

    assert result.exit_code == 0, result.output
    with Store(data_dir) as store:
        found = [(fat.date.day, fat.method, fat.low) for fat in store.all(BodyFat)]
        (measured,) = store.all(Measurements)
    assert sorted(found) == sorted([*added, (1, "scale", 30), (2, "scale", 31)])
    assert measured.waist_cm == pytest.approx(33 * 2.54)


def test_a_visual_estimate_equal_to_a_saved_scale_reading_is_added(
    run, data_dir, tmp_path
):
    scale = BodyFat(
        date=date(2026, 1, 1), method="scale", device="Mine", low=27, high=27
    )
    with Store(data_dir) as store:
        store.save(scale)
    path = body_metrics(
        tmp_path / "export.xlsx", (day(1), {"Visual Body Fat Assessment": 27})
    )
    run("import", path, answers="y\n")
    again = run("import", path)

    assert again.exit_code == 0, again.output
    eye = BodyFat(date=date(2026, 1, 1), method="eye", low=27, high=27)
    assert everything(data_dir) == [eye, scale]


def test_export_then_import_gives_the_same_entries(run, data_dir, tmp_path):
    on = date(2026, 1, 1)
    with Store(data_dir) as store:
        store.save(
            WeighIn(date=on, weight_kg=200 * 0.45359237),
            BodyFat(date=on, method="scale", device='A "smart", one', low=30, high=30),
            BodyFat(date=on, method="eye", low=24.5, high=28),
            Food(date=on, kcal=2400, protein_g=180, fibre_g=35),
            Food(date=date(2026, 1, 2), kcal=0),
            Measurements(date=date(2026, 1, 3), waist_cm=40.1 * 2.54),
        )
    path, other = tmp_path / "out.csv", tmp_path / "other"
    run("export", path)
    result = run("--data-dir", other, "import", path)

    assert result.exit_code == 0, result.output
    assert everything(other) == everything(data_dir)
    assert len(everything(other)) == 6


def test_csv_takes_other_units_and_asks_about_body_fat(run, data_dir, tmp_path):
    path = tmp_path / "mine.csv"
    text = "date,weight_lb,body_fat,waist_in,\n2026-01-01,200,24-28,40,\n"
    path.write_text(text, encoding="utf-8-sig")
    result = run("import", path, answers="dexa\n\n")

    assert result.exit_code == 0, result.output
    weight, fat, waist = everything(data_dir)
    assert weight.weight_kg == pytest.approx(90.718, abs=0.001)
    assert (fat.method, fat.low, fat.high) == ("dexa", 24, 28)
    assert waist.waist_cm == pytest.approx(101.6)


def test_export_asks_before_overwriting_a_file(run, tmp_path):
    path = tmp_path / "out.csv"
    path.write_text("precious")
    result = run("export", path, answers="n\n")

    assert result.exit_code == 1
    assert path.read_text() == "precious"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("missing/out.csv", id="folder doesn't exist"),
        pytest.param("out.xlsx", id="a name import couldn't read"),
    ],
)
def test_export_that_cannot_work_is_explained(run, tmp_path, name):
    result = run("export", tmp_path / name)

    assert isinstance(result.exception, SystemExit), result.exception
    assert not (tmp_path / name).exists()


def test_naming_the_same_source_twice_in_a_day_saves_nothing(run, data_dir, tmp_path):
    path = tmp_path / "a.csv"
    path.write_text(
        "date,body_fat,body_fat_method,body_fat_device\n"
        "2026-01-01,30,scale,Mine\n"
        "2026-01-01,25,,\n"
    )
    result = run("import", path, answers="scale\nMine\n\n")

    assert result.exit_code == 1
    assert everything(data_dir) == []


def test_a_year_typed_as_a_whole_date_in_excel_is_refused(run, data_dir, tmp_path):
    # 2026 in a date cell is day 2026 since the start of 1900.
    excel = datetime(1905, 7, 18)
    weights = [[day(1), 90.0, None], [excel, 90.0, None]]
    path = macrofactor(tmp_path / "a.xlsx", weights, food=[])

    assert run("import", path).exit_code == 1
    assert everything(data_dir) == []


GOOD = "date,weight_kg\n2026-01-01,90\n"


@pytest.mark.parametrize(
    ("name", "text"),
    [
        pytest.param("a.csv", "date,wieght_kg\n2026-01-02,90\n", id="misspelt column"),
        pytest.param("a.csv", GOOD + "03/01/2026,90\n", id="ambiguous date"),
        pytest.param("a.csv", GOOD + "2026-1-5,90\n", id="short date"),
        pytest.param("a.csv", GOOD + "2999-01-01,90\n", id="future"),
        pytest.param("a.csv", GOOD + "0226-01-31,90\n", id="mistyped year"),
        pytest.param("a.csv", GOOD + ",91\n", id="date missing"),
        pytest.param("a.csv", GOOD + "2026-01-02,9O\n", id="typo in a number"),
        pytest.param("a.csv", GOOD + "2026-01-01,91\n", id="same day twice"),
        pytest.param("a.csv", GOOD + "2026-01-02,-5\n", id="impossible value"),
        pytest.param("a.csv", GOOD + "2026-01-02,90,5\n", id="extra value"),
        pytest.param("a.csv", "date,\n2026-01-01,90\n", id="column with no name"),
        pytest.param("a.csv", "weight_kg\n90\n", id="no date column"),
        pytest.param("a.xlsx", GOOD, id="not really a spreadsheet"),
        pytest.param("a.txt", GOOD, id="other file type"),
    ],
)
def test_a_bad_file_is_explained_and_nothing_is_saved(
    run, data_dir, tmp_path, name, text
):
    path = tmp_path / name
    path.write_text(text)
    result = run("import", path)

    assert isinstance(result.exception, SystemExit), result.exception
    assert name in result.output
    assert everything(data_dir) == []


def test_the_csv_in_the_readme_can_be_imported(run, data_dir):
    readme = Path(__file__).parents[1] / "README.md"
    template = readme.read_text().partition("```csv\n")[2].partition("```")[0]
    path = data_dir.parent / "template.csv"
    path.write_text(template)

    result = run("import", path)

    assert result.exit_code == 0, result.output
    assert {type(entry) for entry in everything(data_dir)} == set(KINDS)
