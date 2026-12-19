"""Changing day types and breaks, for the commands and the app."""

import datetime as dt

from trendline.profile import WEEKDAYS, Profile
from trendline.store import Store
from trendline.targets import Break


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
    name = spelled(old, name)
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
    for day, used in store.changed_days().items():
        if used == name:
            store.change_day(day, None)
    store.save_profile(profile.model_copy(update=changes))
    return name


def set_break(
    store: Store, first: dt.date, last: dt.date | None, old: dt.date | None
) -> Break:
    """Save a break, two weeks long without a last day. `old` is the one it replaces."""
    rest = Break(first, last or first + dt.timedelta(days=13))
    if rest.last < first:
        raise ValueError(f"that ends before it starts, on {first}")
    for other in store.breaks():
        if other.first != old and other.first <= rest.last and first <= other.last:
            raise ValueError(
                f"that overlaps the break from {other.first} to {other.last}"
            )
    store.save_break(rest, old)
    return rest
