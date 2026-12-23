import re
from itertools import pairwise

import pytest
from factories import days_ago, save_week
from textual.widgets import Input

from trendline.charts import BAND, Chart
from trendline.entries import Food, Measurements, WeighIn
from trendline.home import Tile
from trendline.profile import Profile
from trendline.store import Store
from trendline.targets import Break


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


def test_food_logged_from_a_chart_shows_on_it(drive, settled, data_dir):
    with Store(data_dir) as store:
        store.save(Food(date=days_ago(2), kcal=2000))

    async def steps(pilot):
        await pilot.press("down", "right", "enter")
        assert "2000 kcal" in chart(pilot)
        await pilot.press("l")
        pilot.app.screen.query_one("#kcal", Input).value = "3000"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "2500 kcal" in chart(pilot)

    drive(steps)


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
        save_week(store, days_ago(20), 2000, "cutting")
        for n in range(1, 20):
            store.save(WeighIn(date=days_ago(n), weight_kg=80))
            store.save(Food(date=days_ago(n), kcal=2000))

    async def steps(pilot):
        await pilot.press("2")
        for mark, expected in (("•", 80), ("▁", 2000)):
            value, row = axis_value(pilot, mark)
            assert value == pytest.approx(expected, abs=row)
            await pilot.press("right", "right")

    drive(steps)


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
        save_week(store, days_ago(10), 2000, "cutting")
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
        save_week(store, days_ago(800), 2000, "cutting")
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


def test_every_day_is_a_bar_from_zero_with_a_line_only_where_it_had_a_target(
    drive, settled, data_dir
):
    with Store(data_dir) as store:
        save_week(store, days_ago(7), 2000, "cutting")
        for n in range(1, 29):
            if n != 4:
                store.save(Food(date=days_ago(n), kcal=1500))

    async def steps(pilot):
        await pilot.press("down", "right", "enter", "w", "w", "w", "w")
        rows = [row[6:] for row in chart(pilot).splitlines()[2:-1]]
        days = [n for n, text in enumerate(rows[-1]) if text == "█"]
        apart = days[1] - days[0]
        gaps = [after - before for before, after in pairwise(days)]
        assert gaps == [apart] * 23 + [2 * apart] + [apart] * 2
        assert {text for row in rows for text in row} <= set(" ▁▂▃▄▅▆▇█━")
        lined = {
            column
            for row in rows
            for column, text in enumerate(row)
            if text in "▁━" and column in (*days, days[-4] + apart)
        }
        assert lined == {days[-1] - n * apart for n in range(7)}

    drive(steps)


def test_moving_the_mouse_over_a_graph_does_not_draw_it_again(
    drive, settled, data_dir, monkeypatch
):
    """Drawing one is slow enough that keys would have to wait for the mouse."""
    with Store(data_dir) as store:
        store.save(*(WeighIn(date=days_ago(n), weight_kg=80 + n) for n in range(60)))

    def draw(self):
        pytest.fail("It was drawn again")

    async def move_over(pilot, kind):
        await pilot.pause()
        with monkeypatch.context() as patch:
            patch.setattr(kind, "render", draw)
            for x in (10, 20, 30):
                await pilot.hover(kind, offset=(x, 5))
            await pilot.pause()

    async def steps(pilot):
        await move_over(pilot, Tile)
        await pilot.press("enter")
        await move_over(pilot, Chart)

    drive(steps)
