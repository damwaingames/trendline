import re
from datetime import date, timedelta

import pytest
from factories import old_target

from trendline.charts import BAND, from_target
from trendline.entries import Food, Measurements, WeighIn
from trendline.profile import Profile
from trendline.store import Store
from trendline.targets import Break


def days_ago(days):
    return date.today() - timedelta(days=days)


def chart(pilot):
    return pilot.app.screen.query_one("#chart").render().plain


def test_a_widget_opens_its_chart_then_keys_change_the_stat_and_time(
    drive, settled, data_dir
):
    with Store(data_dir) as store:
        for n in (0, 20, 60, 150, 300, 500):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
        store.save(Food(date=days_ago(2), kcal=2000))

    async def steps(pilot):
        def readings():
            return chart(pilot).split("\n", 2)[2].count("•")

        await pilot.press("down", "right", "enter")
        assert "Calories" in chart(pilot)
        await pilot.press("right")
        assert "Protein" in chart(pilot)
        await pilot.press("left", "left")
        assert "TDEE" in chart(pilot)
        await pilot.press("left")
        assert "Weight" in chart(pilot)
        shown = [readings()]
        for _ in range(5):
            await pilot.press("w")
            shown.append(readings())
        assert shown == [3, 4, 5, 6, 2, 3]

    drive(steps)


QUADRANTS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"


def lengths(rows, days):
    """How many rows each day's bar covers: above the target, or below if negative."""
    (line,) = {n for n, row in enumerate(rows) for text, _ in row if text in "━╸╺"}
    halves = 2 if days > len(rows[0]) else 1
    found = [0.0] * len(rows[0]) * halves
    for n, row in enumerate(rows):
        for column, (text, style) in enumerate(row):
            if n == line or text == " ":
                continue
            side = 1 if n < line else -1
            if halves == 2:
                dots = QUADRANTS.index(text)
                for half in (0, 1):
                    filled = bool(dots & 1 << half) + bool(dots & 4 << half)
                    found[2 * column + half] += side * filled / 2
            else:
                part = (ord(text) - 0x2580) / 8
                found[column] += side * (1 - part if "reverse" in style else part)
    return found


@pytest.mark.parametrize(
    "width", [pytest.param(12, id="a column each"), pytest.param(3, id="two a column")]
)
def test_a_days_bar_is_as_long_as_it_was_over_or_under(width):
    values = [2400, 2200, 1900, 1800, None, 2000]
    rows, _, _ = from_target(values, [(2000,)] * 6, width, 19)
    assert len(rows) == 19
    found = lengths(rows, 6)
    each = [found[n * len(found) // 6] for n in range(6)]
    per = each[0] / 400
    assert per > 0
    expected = [per * ((value or 2000) - 2000) for value in values]
    assert each == pytest.approx(expected, abs=0.5)


def axis_value(pilot, mark):
    """What the side axis says for the row that has a mark."""
    rows = chart(pilot).splitlines()[2:-1]
    (marked,) = {n for n, row in enumerate(rows) if mark in row}
    ticks = [(n, float(row[:5])) for n, row in enumerate(rows) if row[:5].strip()]
    (top, high), (bottom, low) = ticks[0], ticks[-1]
    per = (high - low) / (bottom - top)
    return low + (bottom - marked) * per, per


def test_the_side_axis_matches_the_chart(drive, settled, data_dir):
    with Store(data_dir) as store:
        old_target(store, days_ago(20), 2000, "cutting")
        for n in range(1, 20):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
            store.save(Food(date=days_ago(n), kcal=2000 + 100 * (n % 5)))

    async def steps(pilot):
        await pilot.press("2")
        for mark, expected in (("•", 80), ("━", 2000)):
            value, row = axis_value(pilot, mark)
            assert value == pytest.approx(expected, abs=row)
            await pilot.press("right", "right")

    drive(steps)


def test_without_a_target_bars_start_at_zero():
    rows, _, _ = from_target([1000, None, 2000], [(), (), ()], 6, 9)
    filled = [sum(row[column][0] != " " for row in rows) for column in (0, 2, 4)]
    assert filled == [4, 0, 8]


def test_breaks_are_shaded_and_tdee_has_a_band(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save_break(Break(days_ago(19), days_ago(10)))
        for n in range(1, 60):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
            store.save(Food(date=days_ago(n), kcal=2000))

    def shaded(pilot):
        """The share of the chart's columns that are in a break."""
        rows = [row[6:] for row in chart(pilot).splitlines()[2:-1]]
        return (
            len({n for row in rows for n, text in enumerate(row) if text == "░"}) / 72
        )

    def banded(pilot):
        content = pilot.app.screen.query_one("#chart").render()
        return any(BAND in str(span.style) for span in content.spans)

    async def steps(pilot):
        await pilot.press("2")
        assert not banded(pilot)
        assert shaded(pilot) == pytest.approx(10 / 90, abs=0.03)
        await pilot.press("right")
        assert banded(pilot)
        await pilot.press("right")
        assert 0 < shaded(pilot) < 0.2
        await pilot.press("w", "w", "w", "w")
        assert 0.2 < shaded(pilot) < 0.4

    drive(steps)


def test_a_food_chart_sums_up_how_far_over_and_under(drive, settled, data_dir):
    with Store(data_dir) as store:
        old_target(store, days_ago(10), 2000, "cutting")
        eaten = {1: 2300, 2: 2100, 3: 1950, 4: 2000, 6: 2200}
        for n, kcal in eaten.items():
            store.save(Food(date=days_ago(n), kcal=kcal))

    async def steps(pilot):
        await pilot.press("down", "right", "enter")
        summary = chart(pilot).splitlines()[1]
        assert re.findall(r"\d+", summary) == ["200", "3", "50", "1"]

    drive(steps)


def test_measurements_are_placed_by_date(drive, data_dir):
    with Store(data_dir) as store:
        store.save_profile(Profile(widgets=("waist_cm",)))
        for n in (0, 45, 60, 85):
            store.save(Measurements(date=days_ago(n), waist_cm=90 + n / 10))

    async def steps(pilot):
        await pilot.press("2")
        places = sorted(
            n
            for row in chart(pilot).splitlines()[2:-1]
            for n in range(len(row))
            if row[n] == "•"
        )
        first, second, third, last = places
        assert (last - third) / (last - first) == pytest.approx(45 / 85, abs=0.03)
        assert (third - second) / (last - first) == pytest.approx(15 / 85, abs=0.03)

    drive(steps)


def test_everything_fits_and_the_trend_shows_over_a_long_time(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save_break(Break(days_ago(19), days_ago(10)))
        old_target(store, days_ago(800), 2000, "cutting")
        for n in range(1, 900):
            store.save(WeighIn(date=days_ago(n), weight_kg=80 + n / 100 + n % 5 / 2))
            store.save(Food(date=days_ago(n), kcal=2000 + 300 * (-1) ** n))

    async def steps(pilot):
        await pilot.press("2", "w", "w", "w")
        for stat in ("weight", "tdee", "kcal"):
            rows = chart(pilot).splitlines()
            size = pilot.app.screen.query_one("#chart").content_size
            assert len(rows) == size.height
            assert max(map(len, rows)) <= size.width
            if stat == "weight":
                trend = {
                    n
                    for row in rows[2:-1]
                    for n, text in enumerate(row[6:])
                    if 0x2800 < ord(text) <= 0x28FF
                }
                assert len(trend) > 65
            await pilot.press("right")

    drive(steps)


def test_a_day_at_the_edge_of_its_range_does_not_look_missed():
    targets = [(100, 125)] * 3
    logged, _, _ = from_target([100, 125, 160], targets, 9, 15)
    missed, _, _ = from_target([None, None, 160], targets, 9, 15)
    for day in (range(3), range(3, 6)):
        assert [[row[n] for n in day] for row in logged] != [
            [row[n] for n in day] for row in missed
        ]
