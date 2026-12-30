"""Dates, times and counts as users say them ("March 5th", "7 pm", "three"). In numbers the day is
first, as in India: "10/02/2027" is 10 February.

shortcut: English words only, and a weekday means the next one ("next Monday" and "Monday"
are the same day). Upgrade: a date library when another language or format is needed.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone

INDIA = timezone(timedelta(hours=5, minutes=30))  # it has no summer time
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {
    m.lower(): i for i, m in enumerate(calendar.month_abbr) if m
}
MONTHS["sept"] = 9
WEEKDAYS = [d.lower() for d in calendar.day_name]
HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
COUNTS = HOURS
UNIT = r"\s+(?:nights?|days?|din|raat(?:en)?|rooms?|people|persons?|adults?|passengers?|tickets?)$"
# ASCII letters only: with re.I, "i" also matches the Turkish "\u0130", which MONTHS does not have
MONTH = rf"(?a:{'|'.join(sorted(MONTHS, key=len, reverse=True))})"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
YEAR = r"(?:[,\s-]+(20[1-9]\d)\b)?"  # "10 Jan 20000 budget" has no year
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
# "5 feb 3 pm" has one day: a month with a day before it takes no day after it
MONTH_FIRST = re.compile(rf"(?<!\d\s)(?<!(?:st|nd|rd|th)\s)\b({MONTH})\.?\s+{DAY}\b{YEAR}", re.I)
DAY_FIRST = re.compile(rf"\b{DAY}\s*-?\s*(?:of\s+)?({MONTH})\b{YEAR}", re.I)
IN_NUMBERS = re.compile(r"(?<![\d/.])(\d{1,2})([/.-])(\d{1,2})\2(20[1-9]\d|\d\d)(?![\d/])")
# "10/2" is a day at the start, after a word such as "on", before another one, or with a zero:
# "rated 4/5" and "24/7" are none.
NO_YEAR = re.compile(
    r"(?:(?:^|\b(?:on|from|to|until|till|by|leaving|starting)\s|[-\u2013])\s*"
    r"|(?<![\d/.])(?=0\d/|\d{1,2}/0|\d{1,2}/\d{1,2}\s*(?:to|until|till|-|\u2013)\s*\d{1,2}/))"
    r"(?!24/7)(\d{1,2})/(\d{1,2})(?![\d/])",
    re.I,
)
# A day with no month: "the 21st", or a number that is the whole answer
ORDINAL = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)\b(?!\s+(?:week|half|month|floor|class|birthday|anniversary|time))"
)
ONLY_NUMBER = re.compile(r"(?:on )?(?:the )?(\d{1,2})\W*")
# "7 pm", "19:30", "evening 4:45", "half past 11 in the morning"
CLOCK = re.compile(
    r"(?:\b(?P<before>morning|afternoon|evening|night)\s+)?"
    r"(?:\b(?P<part>half past|quarter past|quarter to)\s+)?"
    rf"\b(?P<hour>\d{{1,2}}|{'|'.join(HOURS)})(?::(?P<minute>\d\d))?(?!\d)(?:\s*o.?clock\b)?"
    r"(?:\s*(?:in the )?(?P<after>a\.?m|p\.?m|morning|afternoon|evening|(?:at|in the) night)\b)?"
)


def india_today() -> date:
    """The day of the users. A server can have another one: Vercel runs in UTC."""
    return datetime.now(INDIA).date()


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


def _next_date(month: int, day: int, today: date) -> date | None:
    days = (_safe(year, month, day) for year in (today.year, today.year + 1))
    return next((d for d in days if d and d >= today), None)


def _read(s: str, today: date) -> date | None:
    if m := ISO.fullmatch(s):
        return _safe(int(m[1]), int(m[2]), int(m[3]))
    if m := IN_NUMBERS.search(s):
        return _safe(2000 + int(m[4]) % 100, int(m[3]), int(m[1]))
    if m := MONTH_FIRST.search(s) or DAY_FIRST.search(s):
        month_first = m[1] in MONTHS
        month, day = (MONTHS[m[1]], int(m[2])) if month_first else (MONTHS[m[2]], int(m[1]))
        return _safe(int(m[3]), month, day) if m[3] else _next_date(month, day, today)
    if m := NO_YEAR.search(s):
        return _next_date(int(m[2]), int(m[1]), today)
    if m := ONLY_NUMBER.fullmatch(s) or ORDINAL.search(s):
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
    days |= {(int(m[3]), int(m[1])): m[0] for m in IN_NUMBERS.finditer(said) if int(m[3]) < 13}
    days |= {(int(m[2]), int(m[1])): f"{m[1]}/{m[2]}" for m in NO_YEAR.finditer(said)}
    days |= {(MONTHS[m[2].lower()], int(m[1])): m[0] for m in DAY_FIRST.finditer(said)}
    return days | {(MONTHS[m[1].lower()], int(m[2])): m[0] for m in MONTH_FIRST.finditer(said)}


def each_day(said: str) -> str:
    """ "14 to 17 January", "January 14 to 17" and "14 to 17/01" with the month at both days."""
    to = r"\s*(?:to|and|until|till|-|\u2013)\s*"
    ends = r"\d{1,2}(/\d{1,2}(?:/\d+)?|\.\d{1,2}\.\d+)\b"
    said = re.sub(rf"(?<![\d/.])(\d{{1,2}})(?={to}{ends})", r"\1\2", said)
    dm = rf"{DAY}\s*-?\s*(?:of\s+)?({MONTH})\b"
    said = re.sub(rf"\b{DAY}(?={to}{dm})", r"\1 \3 ", said, flags=re.I)
    end = rf"({to}){DAY}\b(?!\s*(?:{MONTH})\b)"
    alone = r"(?<!\d\s)(?<!(?:st|nd|rd|th)\s)"  # not "18 jan 6-9 pm"
    return re.sub(rf"{alone}\b({MONTH})\s+{DAY}{end}", r"\1 \2\3\1 \4", said, flags=re.I)


PARTS = {  # of a month: the first and the last day
    r"(?:first|1st) week|early|beginning": (1, 7),
    r"(?:second|2nd) week": (8, 14),
    r"(?:third|3rd) week": (15, 21),
    r"(?:first|1st) half": (1, 15),
    r"(?:second|2nd) half": (16, 31),
    r"mid|middle": (11, 20),
    r"late|end": (21, 31),
}
# A month with no day. "May" is also a verb, so it needs a word before it.
IN_MONTH = re.compile(
    rf"(?:\b(?P<part>{'|'.join(PARTS)}|last week)(?: of | in |-| )|\b(?P<cue>in|during|of) |\b)"
    rf"(?P<month>{MONTH})\b(?:[,\s-]+(?P<year>20[1-9]\d)\b)?(?!\s+\d{{1,2}}(?!\d))",
    re.I,
)
SOON = rf"\b(?:day after tomorrow|tomorrow|today|tonight|(?:this )?(?:{'|'.join(WEEKDAYS)}))\b"
SOME = rf"(\d{{1,3}}|an?|{'|'.join(COUNTS)})"
# "a week", but not "a night": that is a price for each night. "In the next 2 weeks" is no stay.
# "din" and "raat" are Hindi for day and night.
NIGHTS = re.compile(
    rf"(?<!next )(?<!within )\b(?:(?!an? ){SOME}[- ](?:nights?|days?|din|raat(?:en)?)"
    rf"|{SOME} weeks?)\b"
)
FROM_NOW = re.compile(
    rf"\b(?:in|after) {SOME} (day|week)s?\b|\b{SOME} (day|week)s? from (?:now|today)\b"
)
# "return after 4 days" is about the end of the trip; "a return trip in 4 days" is not
GOES_BACK = r"\b(?:return(?! (?:trip|tickets?|flights?|journey)\b)|back\b|come home\b)"
OF_DAY = "(?:morning|afternoon|evening|night)"
# A day with a part of it next to it: "Monday morning", "18 January, evening"
A_DAY = (
    rf"(?:{'|'.join(WEEKDAYS)}|tomorrow|today|{MONTH}\.? \d{{1,2}}(?:st|nd|rd|th)?(?:,? 20\d\d)?"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?(?: of)? ?{MONTH}(?:,? 20\d\d)?|\d{{1,2}}(?:st|nd|rd|th)"
    r"|\d{1,2}/\d{1,2}(?:/\d+)?)"
)
# "back in Delhi by": the words between "back" and its day
_TILL = r"\s*(?:to|until|till|-|\u2013)\s*"
_BACK = rf"{GOES_BACK}\w*(?: [\w']+){{0,4}}? "
# "back on the 21st", "returning Sunday", "Friday to Sunday": this day has no month, so it counts
# from the day to leave. In "return Friday to Sunday" it is the second one.
_ENDS = r"(?=\s*(?:$|[,;!?\n]|\.(?!\d)|(?:and|with|for|from|to|in)\b))"  # "on 21", not "on 2 beds"
BACK_ON = re.compile(
    rf"(?:{_BACK}|(?:(?<=day|row)|(?<=night)|(?<=morning|evening)|(?<=afternoon)|(?<=;))"
    rf"{_TILL}(?:the )?)"  # ";": a day with its month
    r"(?P<day>\d{1,2}(?:st|nd|rd|th)\b(?! (?:week|half|month|class|floor))"
    rf"|(?:(?<=\bon )|(?<=\bon the ))\d{{1,2}}{_ENDS}"
    rf"|(?:{'|'.join(WEEKDAYS)})\b)(?!(?: {OF_DAY})?{_TILL}(?:the )?(?:\d|{'|'.join(WEEKDAYS)}))"
)
# "21st january 2 nights" has one day, not two
COUNTED = "nights?|days?|din|raat(?:en)?|stars?|pax|people|persons?|adults?|log|of us"
NO_DAY = rf"\b(?:\d{{1,2}}|{'|'.join(COUNTS)})[- ]?(?:{COUNTED})\b"
# Each way to say a day or the nights, but not `BACK_ON`
DAYS_SAID = [
    p if isinstance(p, str) else p.pattern
    for p in (ISO, IN_NUMBERS, MONTH_FIRST, DAY_FIRST, NO_YEAR, IN_MONTH, FROM_NOW, NIGHTS, SOON)
]
A_CHOICE = r"\b(?:between|any ?time|sometime|any day|flexible)\b"


def with_month(said: str, today: date) -> str:
    """The first day of an answer such as "the 14th to the 17th" with its month."""
    m = ORDINAL.search(said) or ONLY_NUMBER.fullmatch(said)
    day = _next_month_day(int(m[1]), today) if m else None
    return said.replace(m[0], say_date(day).lower(), 1) if m and day else said


def starts_on(said: str) -> bool:
    """If a day with no month is the one to leave: "on the 14th and back on the 17th"."""
    day, back = ORDINAL.search(said), BACK_ON.search(said)
    return bool(day and not (back and back.start("day") == day.start()))


def is_day(said: str, day: str, today: date) -> bool:
    """If words such as "monday" or "the 21st" are this day (YYYY-MM-DD)."""
    first = trip_days(said, today)[0]
    return first == day if first else str(int(day[-2:])) in re.findall(r"\d+", said)


def how_many(said: str) -> int:
    """The number of a match of SOME."""
    if said.isdecimal():
        return int(said)
    return COUNTS.index(said) + 1 if said in COUNTS else 1


def _from_now(said: str, today: date) -> tuple[str | None, str]:
    """The day of "in 2 weeks" or "10 days from now", and the text without these words."""
    parts = re.split(r"([.,;!?\n]|\b(?:and|then)\b)", said)
    for i, part in enumerate(parts):
        if (m := FROM_NOW.search(part)) and not re.search(GOES_BACK, part):
            days = how_many(m[1] or m[3]) * (7 if "week" in (m[2], m[4]) else 1)
            parts[i] = part.replace(m[0], ";")
            return (today + timedelta(days=days)).isoformat(), "".join(parts)
    return None, said


def trip_days(said: str, today: date, leave: str = "") -> tuple[str | None, str | None, int | None]:
    """The first and the last day to leave, and the nights: ("2027-01-01", "2027-01-31", 3) for "3
    nights in January". Two days are the start and the end of the trip, except when the text gives
    other nights or a choice ("any time from 10 to 20 January"): then they are days to leave on.
    `leave`: the day to leave that the trip has, for "back on the 21st". 0 nights: there is a way
    back, on a day that nobody can calculate.
    A day can be past, or too far away: the trip refuses it."""

    def month_name(m: re.Match[str]) -> str:
        at = today.replace(day=1) + timedelta(days=31 if m[1] == "next" else 0)
        return f"{calendar.month_name[at.month].lower()} {at.year}"

    said = re.sub(r"\b(next|this) month\b", month_name, said.lower())
    from_now = None
    if not (month_days(said) or re.search(SOON, BACK_ON.sub(";", said))):
        from_now, said = _from_now(said, today)
    m = NIGHTS.search(said)
    nights = (how_many(m[1]) if m[1] else 7 * how_many(m[2])) if m else None
    said = each_day(re.sub(NO_DAY, ";", said))
    named = month_days(said).values()
    days = sorted(d for day in named if (d := to_date(day, today)))
    if named and not days:  # "31 April" is not the whole month
        return None, None, nights
    if len(days) == 1 and not leave:  # "back on 21 January", but not "Goa and back on 21 January"
        if re.search(rf"(?<!and ){_BACK}$", said[: said.find(next(iter(named)))]):
            return None, None, nights or 0
    rest = said
    for words in named:
        rest = rest.replace(words, ";")
    if back := BACK_ON.search(rest):
        rest = f"{rest[: back.start('day')]};{rest[back.end('day') :]}"
    if from_now:
        days = [from_now]
    elif not days and (soon := re.search(SOON, rest)):
        days = [d for d in [to_date(soon[0], today)] if d]
    if back and days and (nights is None or re.search(A_CHOICE, said)):
        days += [d for d in [to_date(back["day"], date.fromisoformat(days[0]))] if d]
    if days:
        first, last = days[0], days[-1]
        apart = (date.fromisoformat(last) - date.fromisoformat(first)).days
        if nights not in (None, apart) or re.search(A_CHOICE, said):
            return first, last, nights
        return first, first, nights or apart or (0 if back else None)
    months = IN_MONTH.finditer(said)
    m = next((m for m in months if m["month"] != "may" or m["part"] or m["cue"] or m["year"]), None)
    if back and nights is None:
        away = None if m or not leave else date.fromisoformat(leave)
        home = to_date(back["day"], away) if away else None
        nights = (date.fromisoformat(home) - away).days if away and home else 0
    if not m:
        return None, None, nights
    month, part = MONTHS[m["month"]], m["part"] or ""
    a, b = next((v for k, v in PARTS.items() if part and re.fullmatch(k, part)), (1, 31))
    for year in [int(m["year"])] if m["year"] else [today.year, today.year + 1]:
        end = calendar.monthrange(year, month)[1]
        start = date(year, month, end - 6 if part == "last week" else a)
        stop = date(year, month, min(b, end))
        if stop >= today:
            start = max(start, today)
            break
    return start.isoformat(), stop.isoformat(), nights


def to_count(said: str) -> int | None:
    """A count from 1 to 99, from digits or a number word up to twelve, or None. "3 nights" is 3.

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
