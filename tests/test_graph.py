from trendline.graph import DATA, MARK, bars, centre, lines


def drawn(rows):
    return ["".join(text for text, _ in row) for row in rows]


def rows_used(rows):
    return [n for n, row in enumerate(drawn(rows)) if row.strip()]


def test_a_small_wobble_is_not_stretched_to_fill_the_graph():
    # 0.2 kg on a graph that covers 2 kg is a tenth of its height.
    assert len(rows_used(lines([80, 80.2, 80], [], 2, 21, 10))) <= 2


def heights(rows):
    """How many rows tall each column's bar is, leaving out the marks."""
    tall = [0.0] * len(rows[0])
    for row in rows:
        for column, (text, style) in enumerate(row):
            if style == DATA:
                tall[column] += (ord(text) - 0x2580) / 8
    return tall


def test_bars_start_at_zero_with_gaps_for_missed_days():
    tall = heights(bars([1000, None, 2000], [(), (), ()], 6, 4))
    assert tall[0::2] == [2, 0, 4]


def marks(rows):
    """How many rows up each column's target is."""
    up = {}
    for n, row in enumerate(reversed(rows)):
        for column, (text, style) in enumerate(row):
            if style == MARK:
                up[column] = n + (text == "─") / 2
    return up


def test_a_bar_shows_above_its_target_only_when_it_is_over():
    rows = bars([2010, 2000, 1990, None], [(2000,)] * 4, 12, 3)
    tall, up = heights(rows), marks(rows)
    over, level, under, missed = (centre(12, 4, n) for n in range(4))
    (target,) = set(up.values())
    assert tall[over] > target
    assert tall[level] <= target
    assert tall[under] <= target
    assert missed in up


def test_the_last_bar_shows_the_target_it_is_over():
    rows = bars([1700, 1700], [(2400,), (1600,)], 4, 3)
    assert marks(rows)[3] < heights(rows)[2]


def test_every_bar_is_an_odd_width_with_its_label_under_the_middle():
    for width in range(14, 61):
        tall = heights(bars([1] * 7, [()] * 7, width, 3))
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
