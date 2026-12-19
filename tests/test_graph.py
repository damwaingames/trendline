from datetime import date

import pytest

from trendline.graph import (
    DATA,
    TARGET,
    TARGET_ON_BAR,
    bar_scale,
    bars,
    centre,
    line_scale,
    lines,
    share_bars,
)
from trendline.stats import Bars, days_to


def drawn(rows):
    return ["".join(text for text, _ in row) for row in rows]


def bar_rows(values, targets, width, height):
    per = bar_scale(values, targets, height)
    return bars(values, targets, per, width, height)


def rows_used(rows):
    return [n for n, row in enumerate(drawn(rows)) if row.strip()]


def test_a_small_wobble_is_not_stretched_to_fill_the_graph():
    # 0.2 kg on a graph that covers 2 kg is a tenth of its height.
    assert (
        len(rows_used(lines([80, 80.2, 80], [], line_scale([80, 80.2], 2, 10), 21, 10)))
        <= 2
    )


def heights(rows):
    """How many rows tall each column's bar is, leaving out the marks."""
    tall = [0.0] * len(rows[0])
    for row in rows:
        for column, (text, style) in enumerate(row):
            if style == DATA:
                tall[column] += (ord(text) - 0x2580) / 8
            elif style == TARGET_ON_BAR:
                tall[column] += 1
    return tall


def test_bars_start_at_zero_with_gaps_for_missed_days():
    tall = heights(bar_rows([1000, None, 2000], [(), (), ()], 6, 4))
    assert tall[0::2] == [2, 0, 4]


def marks(rows):
    """How many rows up each column's targets are, lowest first."""
    up = {}
    for n, row in enumerate(reversed(rows)):
        for column, (text, style) in enumerate(row):
            if style in (TARGET, TARGET_ON_BAR):
                height = n + (text == "━") / 2
                up[column] = (*up.get(column, ()), height)
    return up


@pytest.mark.parametrize(
    "width", [pytest.param(12, id="apart"), pytest.param(4, id="touching")]
)
def test_a_bar_shows_above_its_target_only_when_it_is_over(width):
    rows = bar_rows([2010, 2000, 1990, None], [(2000,)] * 4, width, 3)
    tall, up = heights(rows), marks(rows)
    over, level, under, missed = (centre(width, 4, n) for n in range(4))
    ((target,),) = set(up.values())
    assert {over, level, under} <= up.keys()
    assert tall[over] > target
    assert tall[level] <= target
    assert tall[under] <= target
    assert missed in up


def test_the_last_bar_shows_the_target_it_is_over():
    rows = bar_rows([1700, 1700], [(2400,), (1600,)], 4, 3)
    assert marks(rows)[3][0] < heights(rows)[2]


def test_every_bar_is_an_odd_width_with_its_label_under_the_middle():
    for width in range(14, 61):
        tall = heights(bar_rows([1] * 7, [()] * 7, width, 3))
        drawn = [column for column, height in enumerate(tall) if height]
        found = [[drawn[0]]]
        for column in drawn[1:]:
            if column == found[-1][-1] + 1:
                found[-1].append(column)
            else:
                found.append([column])
        assert {len(bar) % 2 for bar in found} == {1}, width
        assert len({len(bar) for bar in found}) == 1, width
        middles = [bar[len(bar) // 2] for bar in found]
        assert middles == [centre(width, 7, n) for n in range(7)], width


def test_a_steep_line_has_no_gaps():
    rows = lines([2500, 2900] * 2, [], line_scale([2500, 2900], 300, 5), 4, 5)
    assert len(rows_used(rows)) == 5


def test_a_target_is_only_marked_on_its_own_day():
    targets = [(1500,)] * 14
    targets[4] = (2400,)
    up = marks(bar_rows([100] * 14, targets, 14, 4))
    assert [n for n, height in up.items() if height == max(up.values())] == [4]


@pytest.mark.parametrize(
    ("values", "targets", "expected"),
    [
        pytest.param(
            [2150, None, 1000, 2000, None, None],
            [(2000,), (2600,), (2000,), (2200,), (2000,), (2200,)],
            [(2150, (2000,)), (1500, (2100,)), (None, (2100,))],
            id="missed days",
        ),
        pytest.param(
            [2800, 2600, 2800, 1900, 1900, 1900],
            [(), (), (), (2000,), (2000,), (2000,)],
            [(2700, ()), (1900, (2000,)), (1900, (2000,))],
            id="days before the first target",
        ),
    ],
)
def test_a_shared_bar_only_compares_days_that_had_both(values, targets, expected):
    assert share_bars(values, targets, 3) == expected


@pytest.mark.parametrize(
    "most", [pytest.param(150, id="close together"), pytest.param(300, id="low down")]
)
def test_a_range_shows_which_side_of_each_end_a_bar_is_on(most):
    rows = bar_rows([most, 115, 100, 20], [(110, 120)] * 4, 4, 3)
    tall, up = heights(rows), marks(rows)
    sides = [[tall[n] > end for end in up[n]] for n in range(4)]
    assert sides == [[True, True], [True, False], [False, False], [False, False]]
    assert tall[2] > tall[3] > 0


@pytest.mark.parametrize(
    ("targets", "most", "places"),
    [
        pytest.param([2100, 2300], 7000, [1, 1.5], id="one huge day"),
        pytest.param(
            [2000, 2200, 2400, 2600, 2760], 0, [1, 1.5, 2, 2.5, 2.5], id="too few rows"
        ),
        pytest.param([2100, 2200, 2300], 0, [1.5, 2, 2], id="some under 5%"),
        pytest.param([2200, 2300], 0, [2, 2], id="under 5%"),
        pytest.param([0, 50], 0, [1, 2], id="no carbs"),
    ],
)
def test_small_graphs_keep_different_targets_apart(targets, most, places):
    # Each target has a day over it and a day under it, and the huge day is the last.
    values = [end + by for end in targets for by in (10, -10)] + [most]
    marks_for = [(end,) for end in targets for _ in range(2)] + [(targets[-1],)]
    days = days_to(date(2026, 1, 1), len(values))
    rows = Bars(days, values, marks_for, "kcal").draw(2 * len(values), 4)[:-1]
    tall, up = heights(rows), marks(rows)
    for n, place in enumerate(places):
        over, under = 4 * n, 4 * n + 2
        assert up[over] == up[under] == (place,)
        assert tall[over] > place >= tall[under]
