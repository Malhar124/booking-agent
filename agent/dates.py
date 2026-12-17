"""Dates, times and counts as users say them ("March 5th", "7 pm", "three").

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
HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
COUNTS = HOURS[:10]
UNIT = r"\s+(?:nights?|days?|rooms?|people|persons?|adults?|passengers?|tickets?)$"
# ASCII letters only: with re.I, "i" also matches the Turkish "\u0130", which MONTHS does not have
MONTH = rf"(?a:{'|'.join(sorted(MONTHS, key=len, reverse=True))})"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
YEAR = r"(?:,?\s+(\d{4}))?"
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
MONTH_FIRST = re.compile(rf"\b({MONTH})\.?\s+{DAY}\b{YEAR}", re.I)
DAY_FIRST = re.compile(rf"\b{DAY}\s+(?:of\s+)?({MONTH})\b{YEAR}", re.I)
# "7 pm", "19:30", "evening 4:45", "half past 11 in the morning"
CLOCK = re.compile(
    r"(?:\b(?P<before>morning|afternoon|evening|night)\s+)?"
    r"(?:\b(?P<part>half past|quarter past|quarter to)\s+)?"
    rf"\b(?P<hour>\d{{1,2}}|{'|'.join(HOURS)})(?::(?P<minute>\d\d))?(?!\d)(?:\s*o.?clock\b)?"
    r"(?:\s*(?:in the )?(?P<after>a\.?m|p\.?m|morning|afternoon|evening|(?:at|in the) night)\b)?"
)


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
    if m := ISO.fullmatch(s):
        return _safe(int(m[1]), int(m[2]), int(m[3]))
    if m := MONTH_FIRST.search(s) or DAY_FIRST.search(s):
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


def say_date(day: date) -> str:
    """A date as the user says it and as `to_date` reads it: "March 6th"."""
    end = {1: "st", 2: "nd", 3: "rd"}.get(day.day % 10 if day.day not in (11, 12, 13) else 0, "th")
    return f"{calendar.month_name[day.month]} {day.day}{end}"


def month_days(said: str) -> dict[tuple[int, int], str]:
    """Each (month, day) in a text, with the words that say it: (1, 12) -> "January 12th"."""
    days = {(int(m[2]), int(m[3])): m[0] for m in ISO.finditer(said)}
    days |= {(MONTHS[m[2].lower()], int(m[1])): m[0] for m in DAY_FIRST.finditer(said)}
    return days | {(MONTHS[m[1].lower()], int(m[2])): m[0] for m in MONTH_FIRST.finditer(said)}


def _each_day(said: str) -> str:
    """ "14 to 17 January" and "January 14 to 17" with the month at both days."""
    to = r"\s*(?:to|and|until|till|-|\u2013)\s*"
    said = re.sub(rf"\b{DAY}(?={to}{DAY}\s+(?:of\s+)?({MONTH})\b)", r"\1 \3 ", said, flags=re.I)
    end = rf"({to}){DAY}\b(?!\s*(?:{MONTH})\b)"
    return re.sub(rf"\b({MONTH})\s+{DAY}{end}", r"\1 \2\3\1 \4", said, flags=re.I)


PARTS = {  # of a month: the first and the last day
    r"first week|early|beginning": (1, 7),
    r"second week": (8, 14),
    r"third week": (15, 21),
    r"first half": (1, 15),
    r"second half": (16, 31),
    r"mid|middle": (11, 20),
    r"late|end": (21, 31),
}
# A month with no day. "May" is also a verb, so it needs a word before it.
IN_MONTH = re.compile(
    rf"(?:\b(?P<part>{'|'.join(PARTS)}|last week)(?: of | in |-| )|\b(?P<cue>in|during|of) |\b)"
    rf"(?P<month>{MONTH})\b(?!\s+\d)",
    re.I,
)
SOON = rf"\b(?:day after tomorrow|tomorrow|today|tonight|(?:this )?(?:{'|'.join(WEEKDAYS)}))\b"
NIGHTS = re.compile(rf"\b(\d{{1,2}}|{'|'.join(COUNTS)})[- ](?:nights?|days?)\b")
# "21st january 2 nights" has one day, not two
COUNTED = "nights?|days?|stars?|pax|people|persons?|adults?|of us"
NO_DAY = rf"\b(?:\d{{1,2}}|{'|'.join(COUNTS)})[- ]?(?:{COUNTED})\b"
A_CHOICE = r"\b(?:between|any ?time|sometime|any day|flexible)\b"


def trip_days(said: str, today: date) -> tuple[str | None, str | None, int | None]:
    """The first and the last day to leave, and the nights: ("2027-01-01", "2027-01-31", 3) for "3
    nights in January". Two days are the start and the end of the trip, except when the text gives
    other nights or a choice ("any time from 10 to 20 January"): then they are days to leave on."""
    said = said.lower()
    m = NIGHTS.search(said)
    nights = to_count(m[1]) if m else 7 if re.search(r"\b(?:a|one) week\b", said) else None
    said = _each_day(re.sub(NO_DAY, ";", said))
    days = sorted(d for day in month_days(said).values() if (d := to_date(day, today)))
    if not days and (soon := re.search(SOON, said)):
        days = [d for d in [to_date(soon[0], today)] if d]
    if days:
        first, last = days[0], days[-1]
        apart = (date.fromisoformat(last) - date.fromisoformat(first)).days
        if nights not in (None, apart) or re.search(A_CHOICE, said):
            return first, last, nights
        return first, first, nights or apart or None
    m = IN_MONTH.search(said)
    if not m or (m["month"] == "may" and not (m["part"] or m["cue"])):
        return None, None, nights
    month = MONTHS[m["month"]]
    year = today.year + (month < today.month)
    end = calendar.monthrange(year, month)[1]
    part = m["part"] or ""
    a, b = next((v for k, v in PARTS.items() if part and re.fullmatch(k, part)), (1, end))
    if part == "last week":
        a = end - 6
    start = max(date(year, month, a), today)
    return start.isoformat(), date(year, month, min(b, end)).isoformat(), nights


def to_count(said: str) -> int | None:
    """A count from 1 to 99, from digits or a number word up to ten, or None. "3 nights" is 3.

    No booking site takes 100 nights, rooms or passengers; a bound also keeps dates in range.
    """
    s = re.sub(UNIT, "", said.lower().strip())
    n = int(s) if s.isdecimal() else COUNTS.index(s) + 1 if s in COUNTS else 0
    return n if 0 < n < 100 else None


def clock_times(said: str) -> set[str]:
    """The clock times in a text, as HH:MM. "At 7" is none: it can be morning or evening."""
    times = set()
    for m in CLOCK.finditer(said.lower()):
        half = (m["after"] or m["before"] or "").replace(".", "")
        if not (half or m["part"] or m["minute"]):
            continue  # a plain number, such as "2 people"
        hour = int(m["hour"]) if m["hour"].isdigit() else HOURS.index(m["hour"]) + 1
        minute = int(m["minute"] or 0)
        if hour > 23 or minute > 59:
            continue
        total = hour * 60 + minute
        total += {"half past": 30, "quarter past": 15, "quarter to": -15}.get(m["part"] or "", 0)
        if half and hour <= 12:
            total %= 720
            late = half in ("pm", "afternoon", "evening") or (
                half.endswith("night") and total >= 360
            )
            total += 720 * late
        times.add(f"{total // 60 % 24:02}:{total % 60:02}")
    return times
