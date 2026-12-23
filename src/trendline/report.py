"""The weekly report on the left of home."""

import datetime as dt
from operator import itemgetter
from textwrap import wrap

from trendline.describe import SOURCES, date_of, ends, wanted
from trendline.entries import MAX_KCAL
from trendline.model import macros
from trendline.profile import FOR_A_GUESS
from trendline.records import Records
from trendline.targets import (
    MOST_CHANGE,
    Break,
    Week,
    macro_weight,
    week_of,
)
from trendline.week import (
    BreakDue,
    BreakPlanned,
    OnBreak,
    ThisWeek,
    break_news,
    eats_more_unlogged,
    guess_too_far,
    weight_basis,
)

Section = list[str]

LIMITS = {
    "cap": f"Held to {MOST_CHANGE} a week",
    "results": "Recent loss meets target",
    "too fast": "Recent loss is too fast",
    "floor": "This is your floor",
}
EASED = {
    "cap": "The rest of an earlier change",
    "results": "No longer set by recent loss",
    "too fast": "No longer set by recent loss",
    "floor": "No longer at your floor",
}


def why(old: Week, new: Week, breaks: list[Break]) -> list[str]:
    """Each thing that makes a week's targets different from the ones before."""

    def resting(day: dt.date) -> bool:
        return any(rest.first <= day <= rest.last for rest in breaks)

    found = []
    if old.phase != new.phase:
        if resting(new.since):
            found.append("Your break started")
        elif resting(old.since):
            found.append("Your break ended")
        else:
            found.append(f"Phase is now {new.phase}")
    if old.rate and new.rate and old.rate != new.rate:
        found.append(f"Rate is now {new.rate:g}%")
    if old.floor != new.floor:
        floor = f"{new.floor:g}" if new.floor else "off"
        found.append(f"Floor is now {floor}")
    extras = {day.date.weekday(): day.extra for day in old.ahead}
    if any(day.extra != extras.get(day.date.weekday(), day.extra) for day in new.ahead):
        found.append("Day types changed")
    tdee = round(new.now.tdee - old.now.tdee)
    if tdee and old.phase == new.phase and old.kcal != new.kcal:
        moved = "rose" if tdee > 0 else "fell"
        found.append(f"TDEE estimate {moved} by {abs(tdee)}")
    if new.limit:
        found.append(LIMITS[new.limit])
    elif old.limit and old.phase == new.phase:
        found.append(EASED[old.limit])
    if not found and old.kcal != new.kcal:
        found.append("From your latest data")
    return found


def needed(found: ThisWeek) -> list[str]:
    """What to do before there can be new targets."""

    def settings(names: list[str]) -> str:
        *most, last = (name.removesuffix("_cm").replace("_", " ") for name in names)
        return f"Set your {f'{", ".join(most)} and {last}' if most else last}."

    match found.needs:
        case "settings":
            return [settings(found.missing), "s to open settings"]
        case "limits":
            keys = "s to open settings, 4 for day types"
            return [*(f"{line}." for line in found.over), keys]
        case "weight":
            return ["Log a weight.", "l to log a day"]
        case "tdee":
            names = [name for name in FOR_A_GUESS if not getattr(found.profile, name)]
            if not names:
                return ["Log some food.", "l to log a day"]
            return [settings(names), "Or log some food.", "s to open settings"]
    return []


def this_weeks_targets(found: ThisWeek) -> Section:
    old, new = found.saved, found.offer
    week = found.week
    if needs := needed(found):
        return ["THIS WEEK", *([f"{week.kcal} kcal a day"] if week else []), *needs]
    if week is None:
        return []
    change = f"{old.kcal} → " if old and new and old.kcal != new.kcal else ""
    lines = [f"{change}{week.kcal} kcal a day"]
    if found.before:
        if not new:
            more = week.kcal - found.before.kcal
            than = f"{abs(more)} {'more' if more > 0 else 'less'} than before"
            lines.append(than if more else "Same as before")
        lines += why(found.before, week, found.records.breaks)
    if new:
        lines.append("a to accept")
    return ["THIS WEEK", *lines]


def span(ends_: tuple[float, float]) -> str:
    return ends(round(ends_[0]), round(ends_[1]))


def food(found: ThisWeek) -> Section:
    """Macros, and the calories and carbs of each kind of day when they differ."""
    week = found.week
    if week is None:
        return []
    lean, aims = weight_basis(found, week)
    per_kg = macro_weight(lean, aims)
    lines = []
    if per_kg:
        grams = macros(found.profile, week.kcal, per_kg)
        lines = [
            f"Protein  {span(grams.protein)} g",
            f"Fat      {grams.fat:.0f} g or more",
        ]
        if not week.varies:
            lines.append(f"Carbs    {span(grams.carbs)} g")
        basis = SOURCES[lean.reading.method] if lean else "goal weight"
        lines.append(f"From your {basis}")
    else:
        lines = [f"For macros, set a goal weight or log {wanted(found.profile)}."]
    if week.varies:
        lines.append(f"{'':9} kcal" + ("   carbs" if per_kg else ""))
        kinds = {day.type: day.kcal for day in week.ahead}
        for name, kcal in sorted(kinds.items(), key=itemgetter(1), reverse=True):
            line = f"{name[:9] or 'other':9} {kcal:4}"
            if per_kg:
                line += f" {span(macros(found.profile, kcal, per_kg).carbs):>7}"
            lines.append(line)
    return lines


def overlaps(week: Week, given: dict[dt.date, Week]) -> list[str]:
    """What saving a past week does to the saved ones that share days with it."""
    last = week.start + dt.timedelta(days=6)
    found = [day for day in given if week.start <= day <= last]
    before = week_of(week.start - dt.timedelta(days=1), given)
    if before and (week.start - before).days < 7:
        found.insert(0, before)
    if not found:
        return []
    lines = ["This overlaps weeks you already have:"]
    for day in found:
        fate = f"ends early, before {week.start}" if day < week.start else "is replaced"
        lines.append(f"  from {day}: {given[day].kcal} kcal a day, {fate}")
    return lines


def past(found: ThisWeek, week: Week) -> str:
    """A past week's targets, and what saving them would replace."""
    lines = [f"Week from {week.start}: {week.kcal} kcal a day"]
    if week.limit:
        lines.append(LIMITS[week.limit])
    replaced = overlaps(week, found.records.given)
    return "\n".join([*lines, *food(found), "", *replaced, "Save it?"])


def not_used(records: Records) -> list[str]:
    """What's saved but too far out to use, and where to look."""
    lines = []
    if days := records.not_counted:
        dates = ", ".join(map(date_of, days[-3:]))
        more = f" and {len(days) - 3} more days" if len(days) > 3 else ""
        lines.append(
            f"The calories on {dates}{more} aren't counted, as they're over "
            f"{MAX_KCAL:,}."
        )
    if guess_too_far(records):
        lines.append(
            f"The first guess at your TDEE isn't used, as it's past {MAX_KCAL:,}. "
            "Check your height, age and activity."
        )
    return lines


def rate(found: ThisWeek) -> Section:
    """The trend over the last 4 weeks, or for as long as there is."""
    if not found.history:
        return []
    then, now = found.history[-29:][0], found.history[-1]
    days = (now.date - then.date).days
    heading = "RATE"
    if days:
        period = "4 WEEKS" if days == 28 else f"{days} DAY{'' if days == 1 else 'S'}"
        heading = f"RATE OVER LAST {period}"
        change = (now.weight_kg - then.weight_kg) / days * 7 / now.weight_kg
        size = f"{abs(change) * 100:.2f}"
        way = "Losing" if change < 0 else "Gaining"
        actual = "Steady" if size == "0.00" else f"{way} {size}% a week"
    else:
        actual = "Weigh in again to see it"
    lines = [heading, actual]
    if found.profile.phase == "maintenance":
        lines.append("Target steady")
    elif target := found.profile.rate:
        lines.append(f"Target {target:g}%")
    return lines


def rests(found: ThisWeek) -> Section:
    today, news = found.day, break_news(found)
    if isinstance(news, OnBreak):
        return ["BREAK", f"On one until {news.last.day} {news.last:%b}"]
    over = [rest.last for rest in found.records.breaks if rest.last < today]
    lines = []
    if over:
        weeks = (today - max(over)).days // 7
        lines.append(f"{weeks} week{'' if weeks == 1 else 's'} since the last")
    match news:
        case BreakPlanned(first, last):
            month = f" {first:%b}" if first.month != last.month else ""
            lines.append(f"Next {first.day}{month} to {last.day} {last:%b}")
        case BreakDue(weeks, overdue):
            how = "overdue" if overdue else "due"
            lines.append(f"One is {how}, after {weeks} weeks of cutting")
    return ["BREAK", *(lines or ["None so far"])]


def missing_days(records: Records, today: dt.date) -> Section:
    """Days with nothing logged out of the last 7, not counting today."""
    logged = {"food": records.calories, "weight": records.weights}
    began = min((day for days in logged.values() for day in days), default=today)
    week = [today - dt.timedelta(days=ago) for ago in range(1, 8)]
    counts = {
        name: sum(day >= began and day not in days for day in week)
        for name, days in logged.items()
    }
    found = ", ".join(f"{name} {count}" for name, count in counts.items() if count)
    return ["DAYS MISSING IN LAST 7", found.capitalize()] if found else []


def unlogged_days(found: ThisWeek) -> Section:
    if found.offer or not eats_more_unlogged(found):
        return []
    return [
        "DAYS YOU DON'T LOG",
        "You seem to eat more on them, or move less. Rough figures help if they aren't low.",
    ]


def read_report(found: ThisWeek) -> list[Section]:
    unused = not_used(found.records)
    sections = [
        this_weeks_targets(found),
        ["NOT USED", *unused] if unused else [],
        unlogged_days(found),
        food(found),
        rate(found),
        rests(found),
        missing_days(found.records, found.day),
    ]
    return [section for section in sections if section]


def fit(sections: list[Section], width: int, height: int) -> str:
    """The report as text, with gaps between the sections if there's room.

    If it's too tall even without them, a column is kept for the scrollbar.
    """

    def wrapped(width: int) -> list[str]:
        return [
            "\n".join(part for line in section for part in wrap(line, width))
            for section in sections
        ]

    for gap in ("\n\n", "\n"):
        text = gap.join(wrapped(width))
        if text.count("\n") < height:
            return text
    return "\n".join(wrapped(max(1, width - 1)))
