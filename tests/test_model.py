import re
from datetime import date, timedelta
from statistics import fmean

import pytest
from factories import dieter, person

from trendline.entries import Food, WeighIn
from trendline.model import estimates
from trendline.store import Store


def tdee_shown(result):
    line = next(line for line in result.output.splitlines() if "TDEE" in line)
    return [int(number) for number in re.findall(r"-?\d+", line)]


def test_trend_finds_the_tdee_behind_steady_weight_loss(run, data_dir):
    with Store(data_dir) as store:
        for day in range(60):
            on = date(2026, 1, 1) + timedelta(days=day)
            lost = day * (2500 - 2000) / 7700
            store.save(WeighIn(date=on, weight_kg=90 - lost), Food(date=on, kcal=2000))
    result = run("trend")

    assert result.exit_code == 0, result.output
    _, low, high = tdee_shown(result)
    assert low <= 2500 <= high


@pytest.mark.parametrize(
    "case",
    [
        pytest.param({"missed": 0.15}, id="missed days"),
        pytest.param({"swing": 2}, id="water arriving"),
        pytest.param({"swing": -2}, id="water leaving"),
        pytest.param({"rest": True}, id="two-week break"),
        pytest.param({"falls": 2.5}, id="TDEE falling during a cut"),
        pytest.param({"food_from": 60}, id="weighed long before logging food"),
        pytest.param(
            {"food_from": 60, "under": 1000}, id="losing fast before logging food"
        ),
    ],
)
def test_range_contains_the_true_tdee(case):
    hits = 0
    for seed in range(20):
        low, high = estimates(*person(seed, tdee=2500, **case))[-1].tdee_range
        hits += low <= 2500 <= high
        assert high - low < 800
    assert hits >= 17


def test_tdee_keeps_up_with_a_climb_through_a_cut():
    people = [person(seed, tdee=3100, falls=-3, days=200) for seed in range(20)]
    late = [3100 - estimates(*days)[-1].tdee for days in people]

    assert fmean(late) < 95


@pytest.mark.parametrize("water", [0, 3])
def test_water_on_a_diet_is_learned_and_not_blamed_on_tdee(water):
    people = [estimates(*dieter(seed, eats=800, water=water)) for seed in range(20)]
    # From the fifth week of the diet to eight weeks after it.
    for day in zip(*(history[84:] for history in people), strict=True):
        assert fmean(then.tdee for then in day) == pytest.approx(2500, abs=150)


def test_starting_on_a_cut_without_a_first_guess_does_not_overstate_tdee():
    # Without one, there's nothing to say that they've just started eating less.
    people = [
        estimates(*dieter(seed, eats=1900, water=1.5, before=0)) for seed in range(20)
    ]
    assert fmean(history[35].tdee for history in people) < 2600


def test_food_logged_before_the_first_weigh_in_shows_the_water_has_already_gone():
    late = []
    for seed in range(20):
        weights, calories = dieter(seed, eats=1900, water=1.5, before=0)
        for day in sorted(weights)[:28]:
            del weights[day]
        late.append(estimates(weights, calories, guess=2500)[21].tdee)
    assert fmean(late) == pytest.approx(2500, abs=40)


def test_the_trend_starts_at_the_first_weigh_in_when_food_was_logged_before_it():
    day = date(2026, 1, 31)
    calories = {day - timedelta(days=ago): 1500.0 for ago in range(1, 29)}

    (first,) = estimates({day: 120}, calories, guess=2800)

    assert first.weight_kg == pytest.approx(120)


def test_tdee_stays_put_while_nothing_is_logged():
    weights, calories = person(1, tdee=2500, falls=-3, days=200)
    for day in sorted(weights)[100:190]:
        del weights[day], calories[day]

    history = estimates(weights, calories, guess=2500)

    assert history[189].tdee == pytest.approx(history[108].tdee)


def test_food_from_long_before_the_first_weigh_in_changes_nothing():
    weights, calories = person(1, tdee=2500)
    expected = estimates(weights, calories, guess=2500)
    calories[min(weights) - timedelta(days=365)] = 2100

    assert estimates(weights, calories, guess=2500) == expected


def test_eating_more_on_days_without_food_logged_is_not_blamed_on_tdee():
    people = [person(seed, tdee=2500, weekends=1000, days=240) for seed in range(20)]
    late = [estimates(*days)[-1].tdee for days in people]
    # Without allowing for it, that's about 2200.
    assert fmean(late) == pytest.approx(2500, abs=240)


def test_logging_food_three_days_a_week_still_gives_a_fair_tdee():
    misses = []
    for seed in range(20):
        weights, calories = person(seed, tdee=2500, days=240)
        for day in list(calories):
            if day.weekday() not in (0, 2, 4):
                del calories[day]
        misses.append(abs(estimates(weights, calories)[-1].tdee - 2500))
    assert fmean(misses) < 80


def test_one_big_meal_barely_moves_the_trend():
    moved = []
    for seed in range(20):
        weights, calories = person(seed, tdee=2500)
        before = estimates(weights, calories)
        meal = sorted(weights)[60]
        calories[meal] += 2500
        for number, day in enumerate(sorted(weights)[61:]):
            # Water that drains away again over a few days.
            weights[day] += 2500 / 7700 + 0.75 * 0.8**number
        after = estimates(weights, calories)
        moved.append(after[61].weight_kg - before[61].weight_kg)
    # A third of a kilo of it is lasting.
    assert fmean(moved) < 0.6


def test_trend_weight_keeps_up_when_no_food_is_logged():
    start = date(2026, 1, 1)
    weights = {start + timedelta(days=day): 90 - day / 10 for day in range(90)}

    assert estimates(weights, {})[-1].weight_kg == pytest.approx(81.1, abs=1)


def test_trend_weight_stays_close_to_weigh_ins_when_losing_faster_than_expected():
    weights, calories = person(1, tdee=2500, falls=-8)
    gaps = []
    for day in estimates(weights, calories)[-31:-3]:
        around = [weights[day.date + timedelta(days=n)] for n in range(-3, 4)]
        gaps.append(day.weight_kg - fmean(around))

    assert abs(fmean(gaps)) < 0.2


def test_a_new_user_starts_from_the_formula(run):
    run("profile", "--height", "170cm", "--age", "40", "--activity", "1.5")
    run("profile", "--formula", "midway")
    run("log", "weight", "80")
    result = run("trend")

    assert result.exit_code == 0, result.output
    assert tdee_shown(result)[0] == 2377


def test_trend_with_too_little_to_go_on_says_what_to_do(run):
    nothing = run("trend")
    assert nothing.exit_code == 1, nothing.output

    run("log", "weight", "80")
    weight_only = run("trend")
    assert weight_only.exit_code == 0, weight_only.output
    assert "80" in weight_only.output
    assert tdee_shown(weight_only) == []

    run("log", "food", "1500")
    tdee, low, high = tdee_shown(run("trend"))
    assert 0 <= low < tdee < high


def test_scale_body_fat_changes_nothing(run):
    run("log", "all", "80", "2000", "--date", "2026-01-01")
    run("log", "all", "79.5", "2000", "--date", "2026-01-02")
    before = run("trend")
    run("log", "weight", "79.5", "35%", "--date", "2026-01-02", answers="y\n")

    assert before.exit_code == 0, before.output
    assert run("trend").output == before.output


def test_one_wild_weigh_in_barely_moves_the_trend_or_tdee():
    weights, calories = person(1, tdee=2500)
    before = estimates(weights, calories)[-1]
    typo = max(weights) - timedelta(days=10)
    weights[typo] += 9

    after = estimates(weights, calories)[-1]
    assert after.weight_kg == pytest.approx(before.weight_kg, abs=0.1)
    assert after.tdee == pytest.approx(before.tdee, abs=20)


def test_a_lasting_step_is_followed_within_a_few_days():
    weights, calories = person(1, tdee=2500)
    before = estimates(weights, calories)[-1]
    for day in sorted(weights)[-4:]:
        weights[day] += 6

    after = estimates(weights, calories)[-1]
    assert after.weight_kg == pytest.approx(before.weight_kg + 6, abs=0.5)
    assert after.tdee == pytest.approx(before.tdee, abs=100)


def test_eating_more_while_nothing_is_logged_is_not_blamed_on_tdee():
    weights, calories = person(1, tdee=2500)
    before = estimates(weights, calories)[-1]
    back = max(weights) + timedelta(days=29)
    # Four weeks of eating 1000 kcal over TDEE.
    gained = 28 * 1000 / 7700
    for n in range(7):
        weights[back + timedelta(days=n)] = before.weight_kg + gained
        calories[back + timedelta(days=n)] = 2500

    after = estimates(weights, calories)[-1]
    assert after.weight_kg == pytest.approx(before.weight_kg + gained, abs=0.5)
    assert after.tdee == pytest.approx(before.tdee, abs=150)


def test_a_wild_weigh_in_is_still_set_aside_after_weeks_without_food():
    caught = 0
    for seed in range(20):
        weights, calories = person(seed, tdee=2500)
        last = max(weights)
        calories = {
            day: kcal for day, kcal in calories.items() if (last - day).days > 28
        }
        weights[last] += 7
        caught += estimates(weights, calories)[-1].set_aside
    assert caught >= 16
