"""What `trendline targets` prints: a week's targets, explained in full."""

from trendline.describe import ends, source, wanted
from trendline.model import KCAL_PER_KG, macros
from trendline.profile import KG_PER, Profile, WeightUnit
from trendline.targets import (
    BREAK_OVERDUE,
    MOST_CHANGE,
    Goal,
    LeanMass,
    Week,
    macro_weight,
)
from trendline.week import (
    BreakDue,
    BreakPlanned,
    OnBreak,
    ThisWeek,
    break_news,
    eats_more_unlogged,
    weight_basis,
)

MOSTLY_GUESS = "This is still mostly a guess. Logging your food on more days will help."
EATS_MORE_UNLOGGED = (
    "On days you don't log, you seem to eat more or move less. Logging them would make "
    "your TDEE more accurate. Rough figures are fine if they aren't usually too low."
)
NEEDS_WEIGHT = "Log a weight first, with trendline log weight."
NEEDS_TDEE = (
    "For a TDEE, log some calories. For a starting guess, use trendline "
    "profile to set your height, age, activity and formula."
)


def needed(found: ThisWeek) -> str:
    """What to do before there can be targets, or nothing if they're ready."""
    match found.needs:
        case "settings":
            options = ", ".join(f"--{name.replace('_', '-')}" for name in found.missing)
            return f"Set these first with trendline profile: {options}"
        case "limits":
            return "\n".join(
                [
                    "Change this first, with trendline profile or trendline days set:",
                    *found.over,
                ]
            )
        case "weight":
            return NEEDS_WEIGHT
        case "tdee":
            return NEEDS_TDEE
    return ""


def span(low: float, high: float, places: int = 0) -> str:
    """A range such as 78 to 112, or one number when both ends look the same."""
    ends = [f"{end:.{places}f}" for end in (low, high)]
    return " to ".join(dict.fromkeys(ends))


def calories(week: Week, unit: WeightUnit) -> list[str]:
    now = week.now
    low, high = now.tdee_range
    lines = [
        (
            f"Week from {week.start}, on a TDEE of {now.tdee:.0f} kcal "
            f"({low:.0f} to {high:.0f}), last weighed {now.date}"
        )
    ]
    if now.mostly_guess:
        lines.append(MOSTLY_GUESS)
    average = " on average" if week.varies else ""
    lines.append(f"Calories: {week.kcal} kcal a day{average}")
    match week.limit:
        case "results":
            lines.append(
                "Over the last 4 weeks you lost weight close to your target rate, or "
                "faster, on this much, so it stays. Without that, this would be "
                f"{week.without} kcal."
            )
            return lines
        case "too fast":
            lines.append(
                "Over the last 4 weeks you lost weight much faster than your target "
                f"rate, so this is higher. Without that, this would be {week.without} "
                f"kcal. It goes up by at most {MOST_CHANGE} kcal a week."
            )
            return lines
        case "floor":
            lines.append(
                "That's the least that keeps every day at your floor. Without it, this "
                f"would be {week.without} kcal."
            )
        case "cap":
            lines.append(
                f"Targets change by at most {MOST_CHANGE} kcal a week. Without that, "
                f"this would be {week.without} kcal."
            )
    change = (week.kcal - now.tdee) * 7 / KCAL_PER_KG
    if abs(change) < 0.005:
        lines.append("Expected: no change in weight")
    else:
        lines.append(
            f"Expected: {'lose' if change < 0 else 'gain'} "
            f"{abs(change) / now.weight_kg:.2%} "
            f"({abs(change) / KG_PER[unit]:.2f} {unit}) a week"
        )
    return lines


def daily_macros(profile: Profile, week: Week, per_kg: float) -> list[str]:
    grams = macros(profile, week.kcal, per_kg)
    lines = [f"Protein: {span(*grams.protein)} g", f"Fat: at least {grams.fat:.0f} g"]
    if not week.varies:
        lines.append(f"Carbs: {span(*grams.carbs)} g")
    if any(0 in macros(profile, day.kcal, per_kg).carbs for day in week.ahead):
        lines.append("On some days, your protein and fat alone use up the calories.")
    return lines


def macro_basis(found: ThisWeek, lean: LeanMass | None, aims: list[Goal]) -> list[str]:
    """What the macros are worked out from, or what they need."""
    profile = found.profile
    if lean:
        unit = profile.weight_unit
        kg, read = KG_PER[unit], lean.reading
        when = f"on {read.date}"
        if read.method == "scale":
            when = f"averaged over the 7 days to {read.date}"
        amount, ends = f"{lean.kg / kg:.1f}", span(lean.low / kg, lean.high / kg, 1)
        about = f"{amount} {unit}" + (f" ({ends})" if ends != amount else "")
        lines = [f"Fat-free mass: {about}, from the {source(read)} {when}"]
        if read.date < found.history[0].date:
            lines.append(
                "That's from before your first weigh-in, so it assumes you weighed the "
                "same then. If you didn't, log your weight from that date."
            )
        return lines
    if aims:
        return [
            (
                "Protein and fat are for your goal weight. To use your fat-free mass "
                f"instead, log {wanted(profile)}."
            )
        ]
    return [f"For protein, fat and carbs, set a goal weight, or log {wanted(profile)}."]


def each_day(profile: Profile, week: Week, per_kg: float | None) -> list[str]:
    lines = []
    for day in week.ahead:
        line = f"{day.date:%a %d %b}: {day.kcal} kcal"
        if per_kg:
            line += f", {span(*macros(profile, day.kcal, per_kg).carbs)} g carbs"
        lines.append(line + (f" ({day.type})" if day.type else ""))
    return lines


def breaks(found: ThisWeek) -> list[str]:
    match break_news(found):
        case OnBreak(last):
            line = f"Break: until {last}. Ask for targets again when it's over."
        case BreakPlanned(first, last):
            line = (
                f"Break planned: {first} to {last}. Ask for targets again "
                "when it starts."
            )
        case BreakDue(weeks, overdue=True):
            line = (
                f"Break overdue: you've been cutting for {weeks} weeks. Take two weeks "
                "at your TDEE now, with trendline breaks add."
            )
        case BreakDue(weeks):
            line = (
                f"Break due: you've been cutting for {weeks} weeks. Plan two weeks at "
                f"your TDEE before week {BREAK_OVERDUE}, with trendline breaks add."
            )
        case _:
            return []
    return [line]


def goal_weights(
    profile: Profile, lean: LeanMass | None, aims: list[Goal]
) -> list[str]:
    unit = profile.weight_unit
    kg = KG_PER[unit]
    names = {
        "weight": "weight",
        "bmi": f"BMI {profile.goal_bmi or 0:g}",
        "body fat": f"{ends(*profile.goal_body_fat or (0, 0))}% body fat",
    }
    lines = [
        f"{'Milestone' if goal.milestone else 'Goal'}: "
        f"{span(goal.low / kg, goal.high / kg, 1)} {unit} ({names[goal.kind]})"
        for goal in aims
    ]
    if profile.goal_bmi and not profile.height_cm:
        lines.append("To see your goal BMI as a weight, set your height.")
    if profile.goal_body_fat and not lean:
        lines.append(f"To see your goal body fat as a weight, log {wanted(profile)}.")
    elif profile.goal_body_fat and not any(goal.kind == "body fat" for goal in aims):
        lines.append(
            "Your goal body fat can't be worked out as a weight with a lean share of "
            f"{ends(*profile.lean_loss)}%."
        )
    return lines


def summary(found: ThisWeek, week: Week) -> str:
    profile = found.profile
    lean, aims = weight_basis(found, week)
    per_kg = macro_weight(lean, aims)
    lines = [
        *calories(week, profile.weight_unit),
        *([EATS_MORE_UNLOGGED] if eats_more_unlogged(found) else []),
        *(daily_macros(profile, week, per_kg) if per_kg else []),
        *macro_basis(found, lean, aims),
        *(each_day(profile, week, per_kg) if week.varies else []),
        *breaks(found),
        *goal_weights(profile, lean, aims),
    ]
    return "\n".join(lines)
