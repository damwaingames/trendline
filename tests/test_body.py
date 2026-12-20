from datetime import timedelta
from typing import get_args

import pytest
from factories import JAN, days_ago, in_inches, reading, scale_reading, steady_loss
from textual.widgets import DataTable

from trendline.body import compare_scales, scale_lines
from trendline.entries import BodyFat, Measurements, WeighIn
from trendline.profile import Profile
from trendline.sizes import BRA_SIZES, DRESS_SIZES, BraSystem, DressSystem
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


@pytest.mark.parametrize(
    ("chest", "waist", "hip", "size"),
    [
        pytest.param(36, 31, 39, "14", id="waist is largest"),
        pytest.param(42, 31, 39, "18", id="chest is largest"),
        pytest.param(36, 29, 47.25, "20", id="hip is right on a size"),
        pytest.param(37.4, 30.4, 40.4, "12", id="just under the next size"),
        pytest.param(30, 24, 34, "6", id="smallest"),
        pytest.param(36, 29, None, None, id="one missing"),
    ],
)
def test_dress_size_is_the_largest_of_chest_waist_and_hip(chest, waist, hip, size):
    taken = {"chest": chest, "waist": waist, "hip": hip}
    known = {name: inches for name, inches in taken.items() if inches}
    assert DRESS_SIZES["UK"](in_inches(**known)) == size


@pytest.mark.parametrize(
    ("underbust", "chest", "size"),
    [
        pytest.param(34.8, 39.9, "34DD", id="both between sizes"),
        pytest.param(35, 37.5, "36C", id="halfway goes up"),
        pytest.param(26.8, 32.3, "26E", id="halfway in tenths of an inch"),
        pytest.param(40, 39, "40AA", id="chest is smaller"),
        pytest.param(30, 50, "30J", id="past the largest cup"),
        pytest.param(34, None, None, id="one missing"),
    ],
)
def test_bra_size_is_the_underbust_and_how_much_more_the_chest_is(
    underbust, chest, size
):
    taken = {"underbust": underbust, "chest": chest}
    known = {name: inches for name, inches in taken.items() if inches}
    assert BRA_SIZES["UK"](in_inches(**known)) == size


@pytest.mark.parametrize(
    ("systems", "charts"),
    [
        pytest.param(DressSystem, DRESS_SIZES, id="dress"),
        pytest.param(BraSystem, BRA_SIZES, id="bra"),
    ],
)
def test_every_size_system_has_its_own_chart(systems, charts):
    assert set(get_args(systems)) <= set(charts)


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
