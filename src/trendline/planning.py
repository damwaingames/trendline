"""Changing settings, day types, breaks and scales, for the commands and the app."""

import datetime as dt
from dataclasses import replace

from trendline.entries import MAX_KCAL, BodyFat, not_over, not_too_old
from trendline.profile import FOR_A_GUESS, WEEKDAYS, Profile
from trendline.settings import change_settings
from trendline.store import Store
from trendline.targets import Break
lazy from trendline.week import guess_too_far


def save_settings(store: Store, old: Profile, typed: dict[str, str]) -> None:
    """Save what's typed for some of the settings, or say what's wrong with it."""
    profile = change_settings(old, typed)
    if typed.keys() & {*FOR_A_GUESS} and guess_too_far(
        replace(store.read(), profile=profile)
    ):
        raise ValueError(
            "Height, age and activity: together, these make a first guess at your TDEE "
            f"that's over {MAX_KCAL:,} kcal either way"
        )
    store.save_profile(profile)


def weekday(text: str) -> str:
    """The short form of Mon, tues or Monday. Anything else is left to be rejected."""
    typed = text.strip().lower()
    names = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    found = (name[:3] for name in names if len(typed) >= 3 and name.startswith(typed))
    return next(found, typed)


def spelled(profile: Profile, name: str) -> str:
    """The name as it was first typed, so Boxing and boxing are one type."""
    if name in profile.day_types:
        return name
    same = (known for known in profile.day_types if known.lower() == name.lower())
    return next(same, name)


def without_type(profile: Profile, name: str) -> dict[str, str]:
    return {day: kind for day, kind in profile.usual_week.items() if kind != name}


def weekdays_of(profile: Profile, name: str) -> list[str]:
    return [day for day in WEEKDAYS if profile.usual_week.get(day) == name]


def known_type(profile: Profile, name: str) -> str:
    name = spelled(profile, name)
    if name not in profile.day_types:
        known = ", ".join(profile.day_types) or "none yet"
        raise ValueError(f"no day type called {name!r}. You have: {known}")
    return name


def set_type(store: Store, name: str, extra: float, weekdays: list[str]) -> str:
    """Replace what a day type had. A weekday it takes leaves its old type."""
    old = store.profile()
    name = spelled(old, name.strip())
    if not name:
        raise ValueError("Give it a name.")
    not_over(f"Extra calories for {name}", extra, MAX_KCAL)
    changes = {
        "day_types": old.day_types | {name: extra},
        "usual_week": without_type(old, name) | dict.fromkeys(weekdays, name),
    }
    store.save_profile(Profile.model_validate(old.model_dump() | changes))
    return name


def remove_type(store: Store, name: str) -> str:
    """It goes from the usual week and from any dates that were changed to it."""
    profile = store.profile()
    name = known_type(profile, name)
    changes = {
        "day_types": {k: v for k, v in profile.day_types.items() if k != name},
        "usual_week": without_type(profile, name),
    }
    store.remove_day_type(name, profile.model_copy(update=changes))
    return name


def set_break(
    store: Store, first: dt.date, last: dt.date | None, old: dt.date | None
) -> Break:
    """Save a break, two weeks long without a last day. `old` is the one it replaces."""
    rest = Break(not_too_old(first), last or first + dt.timedelta(days=13))
    if rest.last < first:
        raise ValueError(f"that ends before it starts, on {first}")
    for other in store.breaks():
        if other.first != old and other.first <= rest.last and first <= other.last:
            raise ValueError(
                f"that overlaps the break from {other.first} to {other.last}"
            )
    store.save_break(rest, old)
    return rest


def scale_names(store: Store) -> list[str]:
    """Every scale with a reading, and the one in settings if it has a name."""
    current = store.profile().scale
    used = {fat.device for fat in store.all(BodyFat) if fat.method == "scale"}
    return sorted(used | ({current} if current else set()))


def rename_scale(store: Store, old: str, new: str) -> str:
    """This keeps the scale's history together, unlike a new name in settings."""
    new, names = new.strip(), scale_names(store)
    if old not in names:
        same = [name for name in names if name.lower() == old.lower()]
        if len(same) != 1:
            known = ", ".join(map(repr, names)) or "none yet"
            raise ValueError(f"no scale called {old!r}. You have: {known}")
        (old,) = same
    if not new:
        raise ValueError("Give it a name.")
    for name in names:
        if name != old and name.lower() == new.lower():
            raise ValueError(
                f"Another scale is already called {name}. Sharing a name would mix "
                "their readings."
            )
    store.rename_scale(old, new)
    return new
