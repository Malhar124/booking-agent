"""The rules of India that change a price or a date: hotel tax, holidays, train booking, airports.
The numbers are in agent/data/india, with their sources, so a new rate needs no code."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from agent.cities import ABROAD, known_city
from agent.dates import say_date

DATA = Path(__file__).parent / "data" / "india"
DAY = timedelta(days=1)
TRAIN_DAYS = 60  # most trains, without the day of the journey, since 2024-11-01


def _load(name: str) -> Any:
    return json.loads((DATA / name).read_text())


RATES: list[dict[str, Any]] = sorted(_load("gst.json")["rates"], key=lambda r: str(r["from"]))
AIRPORTS: dict[str, list[str]] = _load("airports.json")["airports"]
HOLIDAYS: dict[date, str] = {}
for _file in sorted(DATA.glob("holidays-*.json")):
    for _h in _load(_file.name)["holidays"]:
        _day = date.fromisoformat(_h["day"])
        _name = _h["name"] + (" (depends on the moon)" if _h.get("moon") else "")
        HOLIDAYS[_day] = f"{HOLIDAYS[_day]} and {_name}" if _day in HOLIDAYS else _name


def is_in_india(city: str) -> bool:
    known = known_city(city)
    return known is not None and known[0] not in ABROAD


def airports(code: str) -> list[str] | None:
    """All airports of a city of India. None: a city abroad."""
    return None if code in ABROAD else AIRPORTS.get(code, [code])


# --- Hotel tax ----------------------------------------------------------------------------------


def _bands(day: str) -> list[dict[str, Any]]:
    rate = next((r for r in reversed(RATES) if r["from"] <= day), None)
    return rate["bands"] if rate else []


def _percent(price: int, percent: int) -> int:
    return (price * percent + 50) // 100  # to the nearest rupee


def room_tax(price: int, day: str) -> int | None:
    """The GST on one room for one night, from its price before tax. None: no rate for that day."""
    for band in _bands(day):
        if band["up_to"] is None or price <= band["up_to"]:
            return _percent(price, band["percent"])
    return None


def before_tax(most: int, day: str) -> int:
    """The highest price before tax that costs at most `most` with its tax."""
    for band in reversed(_bands(day)):
        price: int = min(most * 100 // (100 + band["percent"]) + 1, band["up_to"] or most)
        while price + _percent(price, band["percent"]) > most:
            price -= 1
        if room_tax(price, day) == _percent(price, band["percent"]):
            return price
    return most


# --- Holidays -----------------------------------------------------------------------------------


@dataclass
class Break:
    holiday: date
    first: date
    last: date
    leave: list[date]  # the working days to take off

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


def holiday(day: str) -> str | None:
    return HOLIDAYS.get(date.fromisoformat(day))


def _off(day: date) -> bool:
    return day.weekday() >= 5 or day in HOLIDAYS


def long_weekend(day: date) -> Break | None:
    """The days off around a holiday, with the least leave and then the most days. None: the
    holiday is on a weekend."""
    if day.weekday() >= 5:
        return None
    options = []
    for step in (-DAY, DAY):
        leave, at = [], day + step
        while not _off(at):
            leave.append(at)
            at += step
        first, last = min(day, at), max(day, at)
        while _off(first - DAY):
            first -= DAY
        while _off(last + DAY):
            last += DAY
        options.append(Break(day, first, last, sorted(leave)))
    return min(options, key=lambda b: (len(b.leave), -b.days))


def leave_tip(first: str, last: str, nights: int) -> str | None:
    """The long weekend that needs the least leave, for a trip that can start on many days."""
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    breaks = [b for day in sorted(HOLIDAYS) if (b := long_weekend(day))]
    fit = [b for b in breaks if start <= b.first <= end and b.days > nights]
    if not fit:
        return None
    best = min(fit, key=lambda b: (len(b.leave), -b.days))
    leave = " and ".join(f"{d:%A}" for d in best.leave)
    get = f"Take {leave} off and get" if leave else "With no leave you get"
    name = HOLIDAYS[best.holiday]
    return f"{name} is {best.holiday:%A} {say_date(best.holiday)}. {get} {best.days} days."


# --- Trains -------------------------------------------------------------------------------------


def train_opens(journey: str) -> date:
    return date.fromisoformat(journey) - TRAIN_DAYS * DAY


def train_tip(journey: str, today: date) -> str:
    """No source gives train prices, so the line says that, and when IRCTC opens."""
    opens = train_opens(journey)
    when = (
        f"opened on {say_date(opens)}" if opens < today else f"opens on {say_date(opens)} at 08:00"
    )
    return f"Train: not checked. See IRCTC. Booking {when}."
