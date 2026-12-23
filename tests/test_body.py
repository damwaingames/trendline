from datetime import timedelta

import pytest
from factories import (
    JAN,
    days_ago,
    in_cm,
    in_inches,
    reading,
    scale_reading,
    steady_loss,
)
from textual.widgets import DataTable

from trendline.body import compare_scales, scale_lines
from trendline.entries import BodyFat, Measurements, WeighIn
from trendline.profile import Profile
from trendline.store import Store


def table(pilot):
    """Each row's cells, by its name."""
    found = pilot.app.screen.query_one(DataTable)
    rows = [[str(cell) for cell in found.get_row_at(n)] for n in range(found.row_count)]
    return {name: cells for name, *cells in rows}


def test_ratios_are_worked_out_and_a_row_opens_its_chart(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(height_cm=160))
        for n, waist, hip in ((60, 96, 120), (30, 88, 110), (2, 84, 112)):
            store.save(Measurements(date=days_ago(n), waist_cm=waist, hip_cm=hip))
        store.save(Measurements(date=days_ago(1), waist_cm=80))
        store.save(WeighIn(date=days_ago(0), weight_kg=64))

    async def steps(pilot):
        await pilot.press("3")
        rows = table(pilot)
        assert rows["BMI"][:3] == ["25.0", "", ""]
        assert rows["Waist to hip"][:3] == ["0.75", "-0.05", "-0.05"]
        assert rows["Waist to height"][:3] == ["0.50", "-0.03", "-0.10"]
        assert rows["Waist"][:3] == ["80.0 cm", "-4.0", "-16.0"]
        await pilot.press("down", "enter")
        assert pilot.app.current_mode == "charts"
        shown = pilot.app.screen.query_one("#chart").render().plain
        assert "0.75" in shown
        assert shown.split("\n", 2)[2].count("•") == 3

    drive(steps)


def test_each_garment_is_shown_once_its_size_system_is_chosen(run, drive, data_dir):
    with Store(data_dir) as store:
        for n, chest in ((30, 42), (3, 38)):
            lengths = in_inches(chest=chest, waist=31, hip=41, underbust=34)
            store.save(lengths.model_copy(update={"date": days_ago(n)}))
    result = run("profile", "--dress-size", "UK")
    assert result.exit_code == 0, result.output

    async def look(pilot):
        await pilot.press("3")
        rows = table(pilot)
        assert rows["Dress size (UK)"][:3] == ["14", "from 18", "from 18"]
        assert not [name for name in rows if "Bra" in name]

    drive(look)


def test_size_systems_can_be_typed_in_any_case(run, drive, data_dir):
    with Store(data_dir) as store:
        store.save(in_inches(chest=37, waist=30, hip=40))
    result = run("profile", "--dress-size", "us")
    assert result.exit_code == 0, result.output

    async def look(pilot):
        await pilot.press("3")
        assert table(pilot)["Dress size (US)"][0] == "8"

    drive(look)


OFF_EITHER_END = [
    in_cm(underbust=60, chest=70, waist=58, hip=80),
    in_cm(underbust=80, chest=100, waist=140, hip=100),
    in_cm(underbust=110, chest=100, waist=75, hip=100),
]
WIDEST = [
    in_inches(underbust=30, chest=chest, waist=33, hip=40, neck=15)
    for chest in (37, 36, 50)
]


@pytest.mark.parametrize(
    ("profile", "readings", "row", "cells"),
    [
        pytest.param(
            Profile(dress_size="DE/NL", bra_size="AU/NZ"),
            OFF_EITHER_END,
            "Dress size (DE/NL)",
            ["44", "", ""],
            id="earlier readings off the chart",
        ),
        pytest.param(
            Profile(dress_size="DE/NL", bra_size="AU/NZ"),
            OFF_EITHER_END,
            "Bra size (AU/NZ)",
            ["no size", "from 14D", ""],
            id="latest reading off the chart",
        ),
        pytest.param(
            Profile(
                dress_size="DE/NL",
                bra_size="US",
                trouser_size="in",
                shirt_size="in",
                jacket_size="UK/US",
            ),
            WIDEST,
            "Bra size (US)",
            ["no size", "from 30DDD/F", "from 30DDDD/G"],
            id="every garment on",
        ),
    ],
)
def test_sizes_are_worded_on_body_at_80_columns(
    drive, data_dir, profile, readings, row, cells
):
    with Store(data_dir) as store:
        store.save_profile(profile)
        for n, taken in enumerate(readings):
            store.save(taken.model_copy(update={"date": days_ago(30 - 10 * n)}))

    async def look(pilot):
        await pilot.press("3")
        await pilot.pause()
        assert table(pilot)[row][:3] == cells
        assert pilot.app.screen.query_one(DataTable).virtual_size.width <= 80

    drive(look)


def test_trousers_shirts_and_jackets_are_shown_once_chosen(run, drive, data_dir):
    with Store(data_dir) as store:
        store.save(in_inches(waist=33, neck=15.2, chest=40))
    result = run(
        "profile", "--trouser-size", "in", "--shirt-size", "cm", "--jacket-size", "EU"
    )
    assert result.exit_code == 0, result.output

    async def look(pilot):
        await pilot.press("3")
        rows = table(pilot)
        assert rows["Trouser size (in)"][0] == "32"
        assert rows["Shirt size (cm)"][0] == "39"
        assert rows["Jacket size (EU)"][0] == "50"

    drive(look)


def test_bra_sizes_are_turned_on_in_settings(drive, settled, data_dir):
    with Store(data_dir) as store:
        for n, chest in ((30, 42), (3, 38)):
            lengths = in_inches(chest=chest, waist=31, hip=41, underbust=34)
            store.save(lengths.model_copy(update={"date": days_ago(n)}))

    async def turn_on(pilot):
        await pilot.press("s")
        pilot.app.screen.query_one("#bra_size").value = "UK"
        await pilot.press("ctrl+s")
        await pilot.press("3")
        rows = table(pilot)
        assert rows["Bra size (UK)"][0] == "34D"
        assert not [name for name in rows if "Dress" in name]

    drive(turn_on)


def test_a_scale_that_never_moves_barely_moved():
    readings = [reading(0, "dexa", 40, 40), *(scale_reading(n, 40) for n in range(101))]
    (found,) = compare_scales(
        Profile(lean_loss=(20, 20)), steady_loss(), readings, readings[0]
    )
    # 60 kg of lean mass at 100 kg, then 58 at 90. Each end is an average of 7 days.
    assert found.scale == (40, 40, 0)
    assert found.estimate == pytest.approx((39.9, 35.7, -4.2), abs=0.1)
    assert found.verdict == "barely"


def test_the_estimate_works_back_from_a_dexa_after_the_scales_readings():
    readings = [
        *(scale_reading(n, 40) for n in range(101)),
        reading(100, "dexa", 40, 40),
    ]
    (found,) = compare_scales(
        Profile(lean_loss=(20, 20)), steady_loss(), readings, readings[-1]
    )
    # 54 kg of lean mass at 90 kg, so it was 56 at 100.
    assert found.estimate == pytest.approx((43.9, 40.1, -3.8), abs=0.1)


def test_a_scale_renamed_after_a_reset_starts_a_new_section():
    old = [scale_reading(n, 45 - 0.042 * n, "Gym") for n in range(50)]
    new = [scale_reading(n, 33 + (n - 50) * 0.03, "Gym, reset") for n in range(50, 101)]
    readings = [reading(0, "dexa", 40, 40), *old, *new]
    found = compare_scales(
        Profile(lean_loss=(20, 20)), steady_loss(), readings, readings[0]
    )
    assert [(one.device, one.verdict) for one in found] == [
        ("Gym, reset", "opposite"),
        ("Gym", "same"),
    ]


def test_each_dexa_is_compared_with_the_scale_around_that_date():
    readings = [
        *(scale_reading(n, 33) for n in range(10, 60, 5)),
        reading(0, "dexa", 41, 41),
        reading(32, "dexa", 35, 35),
        reading(40, "eye", 30, 34),
    ]
    (found,) = compare_scales(Profile(), steady_loss(), readings, readings[-1])
    assert found.dexas == [(JAN + timedelta(days=32), -2)]


def report(pilot):
    return str(pilot.app.screen.query_one("#scales Label").render())


def test_the_scale_report_compares_once_there_is_a_dexa(drive, settled, data_dir):
    with Store(data_dir) as store:
        for n in range(0, 60, 2):
            store.save(WeighIn(date=days_ago(n), weight_kg=80 + n / 10))
            store.save(
                BodyFat(date=days_ago(n), method="scale", device="Gym", low=38, high=38)
            )

    async def without(pilot):
        await pilot.press("3")
        assert "DEXA" in report(pilot)
        assert "Gym" not in report(pilot)

    async def compared(pilot):
        await pilot.press("3")
        assert "Gym" in report(pilot)
        assert "Estimate" in report(pilot)

    drive(without)
    with Store(data_dir) as store:
        store.save(BodyFat(date=days_ago(58), method="dexa", low=38, high=38))
    drive(compared)


def hue(cell):
    """Green, red, or nothing for a cell in the table's usual colour."""
    if not cell.style:
        return ""
    red, green, _ = cell.style.color.get_truecolor()
    return "green" if green > red else "red"


@pytest.mark.parametrize(
    ("phase", "down", "up"),
    [
        pytest.param("cutting", "green", "red", id="cutting"),
        pytest.param("bulking", "red", "green", id="bulking"),
        pytest.param("maintenance", "", "", id="maintenance"),
        pytest.param(None, "", "", id="not set"),
    ],
)
def test_changes_are_coloured_by_phase(drive, data_dir, phase, down, up):
    with Store(data_dir) as store:
        store.save_profile(Profile(phase=phase))
        for n, waist, hip in ((30, 90, 100), (1, 88, 101)):
            store.save(
                Measurements(
                    date=days_ago(n), waist_cm=waist, hip_cm=hip, neck_cm=35 + n / 1000
                )
            )

    async def steps(pilot):
        await pilot.press("3")
        listed = pilot.app.screen.query_one(DataTable)
        falls, rises = (listed.get_row(name)[2:4] for name in ("waist_cm", "hip_cm"))
        assert [str(cell) for cell in (*falls, *rises)] == ["-2.0"] * 2 + ["+1.0"] * 2
        assert [hue(cell) for cell in (*falls, *rises)] == [down] * 2 + [up] * 2
        same = listed.get_row("neck_cm")[2]
        assert (str(same), hue(same)) == ("0", "")

    drive(steps)


def test_changes_follow_a_new_theme(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(phase="cutting"))
        for n in (30, 1):
            store.save(Measurements(date=days_ago(n), waist_cm=80 + n))

    async def steps(pilot):
        await pilot.press("3")
        listed = pilot.app.screen.query_one(DataTable)
        dark = listed.get_row("waist_cm")[2].style
        pilot.app.theme = "textual-light"
        await pilot.pause()
        assert listed.get_row("waist_cm")[2].style != dark

    drive(steps)


@pytest.mark.parametrize(
    ("last", "verdict"),
    [
        pytest.param(35.5, "opposite", id="up by just enough"),
        pytest.param(35.4, "barely", id="hardly up"),
        pytest.param(33, "less", id="down by less"),
        pytest.param(31, "same", id="down by about as much"),
        pytest.param(28, "more", id="down by more"),
    ],
)
def test_the_scale_is_compared_with_an_estimate_that_fell_by_4(last, verdict):
    readings = [
        reading(0, "dexa", 40, 40),
        *(scale_reading(n, 35 if n < 50 else last) for n in range(101)),
    ]
    (found,) = compare_scales(Profile(), steady_loss(), readings, readings[0])
    assert found.verdict == verdict


def test_the_scale_reports_change_matches_the_figures_beside_it():
    readings = [
        reading(0, "dexa", 40, 40),
        *(scale_reading(n, 35.04 if n < 50 else 31.46) for n in range(101)),
    ]
    (found,) = compare_scales(Profile(), steady_loss(), readings, readings[0])
    for line in scale_lines(found)[2:4]:
        start, now, change = map(float, line.split()[1:])
        assert change == pytest.approx(now - start)
    assert scale_lines(found)[2].split()[1:] == ["35.0", "31.5", "-3.5"]


def test_under_two_weeks_is_too_soon_to_compare():
    readings = [reading(0, "dexa", 40, 40), *(scale_reading(n, 35) for n in range(14))]
    (found,) = compare_scales(Profile(), steady_loss(), readings, readings[0])
    assert not any("Estimate" in line for line in scale_lines(found))
