"""Dates and counts as users say them ("March 5th", "tomorrow", "three"), for search APIs.

shortcut: English words only, and a weekday means the next one ("next Monday" and "Monday"
are the same day). Upgrade: a date library when another language or format is needed.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {
    m.lower(): i for i, m in enumerate(calendar.month_abbr) if m
}
WEEKDAYS = [d.lower() for d in calendar.day_name]
COUNTS = "one two three four five six seven eight nine ten".split()
UNIT = r"\s+(?:nights?|days?|rooms?|people|persons?|adults?|passengers?|tickets?)$"
MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
YEAR = r"(?:,?\s+(\d{4}))?"


def _safe(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _next_month_day(day: int, today: date) -> date | None:
    """The next date with this day of the month, from today on."""
    for ahead in range(13):
        month0 = today.month - 1 + ahead
        d = _safe(today.year + month0 // 12, month0 % 12 + 1, day)
        if d and d >= today:
            return d
    return None


def _read(s: str, today: date) -> date | None:
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s):
        return _safe(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(rf"\b({MONTH})\.?\s+{DAY}\b{YEAR}", s) or re.search(
        rf"\b{DAY}\s+(?:of\s+)?({MONTH})\b{YEAR}", s
    )
    if m:
        month_first = m[1] in MONTHS
        month, day = (MONTHS[m[1]], int(m[2])) if month_first else (MONTHS[m[2]], int(m[1]))
        if m[3]:
            return _safe(int(m[3]), month, day)
        d = _safe(today.year, month, day)
        return d if d is None or d >= today else _safe(today.year + 1, month, day)
    if m := re.search(rf"\b{DAY}\b", s):
        return _next_month_day(int(m[1]), today)
    if "day after tomorrow" in s:
        return today + timedelta(days=2)
    if "tomorrow" in s:
        return today + timedelta(days=1)
    if re.search(r"\btoday\b|\btonight\b", s):
        return today
    if m := re.search(rf"\b(this\s+)?({'|'.join(WEEKDAYS)})\b", s):
        ahead = (WEEKDAYS.index(m[2]) - today.weekday()) % 7
        return today + timedelta(days=ahead if ahead or m[1] else 7)
    return None


def to_date(said: str, today: date) -> str | None:
    """The ISO date (YYYY-MM-DD) of a said date, or None. A date with no year is the next one."""
    d = _read(said.lower().strip(), today)
    return d.isoformat() if d else None


def to_count(said: str) -> int | None:
    """A count from 1 to 99, from digits or a number word up to ten, or None. "3 nights" is 3.

    No booking site takes 100 nights, rooms or passengers; a bound also keeps dates in range.
    """
    s = re.sub(UNIT, "", said.lower().strip())
    n = int(s) if s.isdecimal() else COUNTS.index(s) + 1 if s in COUNTS else 0
    return n if 0 < n < 100 else None
