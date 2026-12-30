"""Read the text of a flight ticket, from its PDF or its email. Rules only: no model sees it, and
the text is not kept.

It gives only what the text says clearly, and the user checks each field before it is saved. An
empty field is better than a wrong one: a wrong day gives a wrong end of the free cancellation.

shortcut: English, at most one change of planes each way, and texts in the usual styles. The log
says which fields it did not find ("ticket_read"): add a style when a field is often missing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from itertools import islice, permutations
from typing import NamedTuple, TypeVar

from pydantic import BaseModel

from agent import india
from agent.cities import ABROAD, CITY, KNOWN, NAMES, plain
from agent.dates import INDIA, MONTH, MONTHS

T = TypeVar("T")
AIRLINES = {
    "6E": "IndiGo",
    "AI": "Air India",
    "IX": "Air India Express",
    "QP": "Akasa Air",
    "SG": "SpiceJet",
}
FLIGHT = re.compile(rf"(?<![A-Za-z0-9])({'|'.join(AIRLINES)})[\s-]{{0,3}}(\d{{2,4}})(?![\dA-Za-z])")
PORTALS = (
    "makemytrip|goibibo|cleartrip|easemytrip|yatra|ixigo|paytm|happyfares|irctc|flipkart|booking"
    r"\.com|expedia|trip\.com|agoda|akbar ?travels|via\.com|thomas cook|tripjack|riya"
)


class Ticket(BaseModel):
    """What a text says about one flight. None: it does not say it, or not clearly."""

    origin: str | None = None
    destination: str | None = None
    day: date | None = None
    time: str | None = None  # HH:MM
    back: date | None = None  # the day of the flight back
    airline: str | None = None
    flight: str | None = None
    price: int | None = None  # of all travellers
    people: int | None = None
    booked_on: date | None = None
    booked_at: str | None = None  # HH:MM
    # Only False comes from a text. That the airline itself sold it is for the user to say.
    direct: bool | None = None
    left: bool | None = None  # True: the day of the flight is over


# --- Cities -------------------------------------------------------------------------------------

AIRPORTS = {
    airport: NAMES[city].split(", ")[0]
    for city in NAMES
    if city not in ABROAD
    for airport in {city, *(india.airports(city) or [])}
}
CODE = rf"(?:{'|'.join(AIRPORTS)})"
TO = r"(?:\s*\([A-Z]{3}\))?\s*(?:\bto\b|-+>?|[\u2013\u2014\u2192\u279d>\u2708])\s*"
CITY_PAIR = re.compile(rf"\b{CITY}(?i:{TO}){CITY}", re.I)
CODE_PAIR = re.compile(rf"\b({CODE})(?i:{TO})({CODE})\b")
FROM = re.compile(rf"\b(?:from|origin|departure)\s*:\s*{CITY}", re.I)
INTO = re.compile(rf"\b(?:to|destination|arrival)\s*:\s*{CITY}", re.I)


CITY_AT = re.compile(rf"\b{CITY}", re.I)


def _line(text: str, start: int, end: int) -> str:
    """The line around these letters, up to 100 on each side."""
    before = text[max(0, start - 100) : start].rpartition("\n")[2]
    return before + text[start:end] + text[end : end + 100].partition("\n")[0]


def _name(said: str) -> str:
    return AIRPORTS.get(said) or KNOWN[plain(said)][1]


def _only(found: Iterable[T]) -> T | None:
    """The value, when all say the same one."""
    values = set(found)
    return values.pop() if len(values) == 1 else None


def _rows(text: str) -> list[tuple[str, str]]:
    """The two cities in each row with a flight number: "Delhi 07:05 6E 2341 Goa"."""
    pairs = []
    for m in islice(FLIGHT.finditer(text), 4):
        row = _line(text, m.start(), m.end())
        found = dict.fromkeys(_name(c[1]) for c in CITY_AT.finditer(row) if c[1][0].isupper())
        if len(found) == 2:
            a, b = found
            pairs.append((a, b))
    return pairs


class Route(NamedTuple):
    origin: str | None = None
    destination: str | None = None
    change: bool = False  # of planes, on the way
    both: bool = False  # the ticket also has the way back


def _route(text: str, flights: list[re.Match[str]]) -> Route:
    found = [(m.start(), _name(m[1]), _name(m[2])) for m in CITY_PAIR.finditer(text)]
    found += [(m.start(), _name(m[1]), _name(m[2])) for m in CODE_PAIR.finditer(text)]
    found = [f for f in found if f[1] != f[2]]
    if found:
        # All of them, else those near a flight: the small print can have an example of a route.
        near = [f for f in found if any(abs(f[0] - m.start()) <= 400 for m in flights)]
        return _way([f[1:] for f in found]) or _way([f[1:] for f in near]) or Route()
    a, b = (_only(_name(m[1]) for m in p.finditer(text)) for p in (FROM, INTO))
    codes = list(dict.fromkeys(_name(c) for c in re.findall(rf"\b{CODE}\b", text)))
    if not (a and b) and len(codes) == 2:
        a, b = codes
    return _way([(a, b)] if a and b and a != b else _rows(text)) or Route()


def _way(pairs: list[tuple[str, str]]) -> Route | None:
    """The first and the last city, when all pairs are one way, with its way back."""
    said = set(pairs)
    if len({frozenset(p) for p in said}) == 1:
        return Route(*pairs[0], both=len(said) == 2)
    if len(said) > 6:  # A to B, B to C and A to C, both ways. A bad text can have thousands
        return None
    # A change of planes: A to B, B to C, and nothing that these two do not explain.
    for (a, b), (c, d) in permutations(said, 2):
        back = {(d, c), (b, a)}
        both = back <= said
        if (
            a == pairs[0][0]
            and b == c
            and said <= {(a, b), (c, d), (a, d)} | (back | {(d, a)} if both else set())
        ):
            return Route(a, d, change=True, both=both)
    return None


# --- Days and times -----------------------------------------------------------------------------

SHORT = r"(?:['\u2019]\s?|(?<=[a-z])|-)?"  # "Jan '27", "JAN27", "Jan-27"
DATE = re.compile(
    r"\b(?P<y1>20\d\d)-(?P<m1>\d\d)-(?P<d1>\d\d)\b"
    r"|(?<![\d/.-])(?P<d2>\d{1,2})(?P<sep>[/.-])(?P<m2>\d{1,2})(?P=sep)(?P<y2>20\d\d|\d\d)(?![\d/])"
    rf"|\b(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?[\s-]*(?P<m3>{MONTH})(?![a-z])[.,]?"
    rf"(?:[\s,-]*(?P<y3>20\d\d)\b|\s?(?:['\u2019]|-)?(?P<s3>\d\d)(?![\d:]))?"
    rf"|\b(?P<m4>{MONTH})\s+(?P<d4>\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?:,?\s*(?P<y4>20\d\d)\b)?",
    re.I,
)
TIME = re.compile(
    r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?!\d)(?:\s*([ap])\.?m\b)?", re.I
)
BOOKED = re.compile(
    r"\b(?:book(?:ed|ing)(?: \w+)? on|book(?:ed|ing)(?: date| time)?:|booking date|date of booking"
    r"|(?:issued?|invoice|transaction)(?: date| on)|date of issue)[^\d]{0,30}$",
    re.I,
)
BOOKED_TITLE = re.compile(
    r"\b(?:date of (?:booking|issue)|book(?:ed|ing) (?:on|date)|issued? (?:on|date))\b", re.I
)
# "Booking Date reflects in UTC": the 48 hours count from the Indian time
UTC_BOOKING = re.compile(r"\bbooking (?:date|time)[^.\n]{0,40}\b(?:utc|gmt|greenwich)", re.I)
LEAVES = re.compile(
    r"\b(?:depart\w*|leaves|travel date|date of (?:travel|journey)|onward)[^\d]{0,30}$", re.I
)
NOT_LEAVING = re.compile(
    r"\b(?:board|report|gate|check|clos|arriv|web|duration|until)[^\d]{0,25}$", re.I
)
# The time of the print, on each page that a browser prints: "01/02/27, 9:15 PM"
HEADER = re.compile(r"\s*\d{1,2}/\d{1,2}/\d{2,4}, \d{1,2}:\d\d(?: ?[AP]M)?", re.I)
SENT = re.compile(r"^\W*(?:date|sent)\s*:[^\d\n]{0,20}$", re.I | re.M)  # of the email itself
# "for flights on or after 1 Jan", "valid until 31 Mar": the small print
RULES = re.compile(
    r"\b(?:after|before|until|till|valid(?: on)?|effect(?:ive)?(?: from)?)\W{0,5}$", re.I
)
RETURN = re.compile(r"\b(?:return|round.?trip|two.?way)\b", re.I)


WAY_BACK = re.compile(r"\breturn\b[^\d\n]{0,20}$", re.I)
# The titles of a table that have a time below them
TITLES = re.compile(
    r"\b(?:(dep(?:art\w*)?)|arr(?:iv\w*)?|board\w*|check.?in|report\w*|duration|gate clos\w*)\b",
    re.I,
)


class Said(NamedTuple):
    day: date
    start: int
    end: int
    before: str  # the words before it
    booked: bool  # those words, or the title in the line above, are about the booking


def _dates(text: str, today: date, since: date | None = None) -> list[Said]:
    """Each date within a year of today. One with no year is the next one after `since`, the day of
    the booking, or the last one when the words before it are about the booking."""
    out = []
    for m in DATE.finditer(text):
        month = next(v for k in ("m1", "m2", "m3", "m4") if (v := m[k]))
        day = int(next(v for k in ("d1", "d2", "d3", "d4") if (v := m[k])))
        year = next((int(v) % 100 + 2000 for k in ("y1", "y2", "y3", "s3", "y4") if (v := m[k])), 0)
        if month == "may":  # "you may 10 minutes before"
            continue
        before = text[max(0, m.start() - 60) : m.start()]
        near = [today.year - 1, today.year, today.year + 1]
        above = text[max(0, m.start() - 160) : m.start()].split("\n")[-2:-1]
        title = bool(above and BOOKED_TITLE.search(above[0]) and not DATE.search(above[0]))
        booked = title or bool(BOOKED.search(before))
        if booked:
            near.reverse()
        found = []
        for y in [year] if year else near:
            try:
                found.append(date(y, MONTHS.get(month.lower()) or int(month), day))
            except ValueError:
                continue
        if booked and not year:
            found = [d for d in found if d <= today]
        elif not year:
            found = [d for d in found if d >= (since or today)]
        if found and abs((found[0] - today).days) <= 366:
            out.append(Said(found[0], m.start(), m.end(), before, booked))
    return out


def _clock(m: re.Match[str]) -> str:
    hour = int(m[1])
    if m[3] and hour <= 12:
        hour = hour % 12 + 12 * (m[3].lower() == "p")
    return f"{hour:02}:{m[2]}"


def _day_and_back(
    text: str, route: Route, dates: list[Said], near: list[Said], flights: int
) -> tuple[date | None, date | None]:
    """From the dates near a flight number, else from those with "departure" before them, else from
    all."""
    for some in (near, [d for d in dates if LEAVES.search(d.before)], dates):
        days = sorted({d.day for d in some})
        if len(days) == 1:
            backs = {d.day for d in dates if WAY_BACK.search(d.before) and d.day > days[0]}
            return days[0], _only(backs) if flights != 1 else None
        if len(days) != 2:
            continue
        # It lands after midnight, or the second plane leaves after it.
        one_way = not route.both and (flights == 1 or route.change)
        if one_way and days[1] - days[0] == timedelta(days=1):
            return days[0], None
        if route.both or (flights != 1 and not route.change and RETURN.search(text)):
            return days[0], days[1]
    return None, None


def _titled_time(text: str) -> str | None:
    """The time below "Departure", in a table with as many times in a row as titles for them."""
    rows = text.split("\n")
    for title, row in zip(rows, rows[1:], strict=False):
        kinds = [bool(m[1]) for m in TITLES.finditer(title[:200])]
        times = [_clock(m) for m in TIME.finditer(row[:200])]
        if len(kinds) == len(times) > 1 and kinds.count(True) == 1 and not TIME.search(title[:200]):
            return times[kinds.index(True)]
    return None


def _minutes(clock: str | None) -> int:
    return int(clock[:2]) * 60 + int(clock[3:]) if clock else 0


def _flights(text: str) -> list[re.Match[str]]:
    """The flight numbers. An example in the small print has no time: "the status for 6E-333 for
    11th February"."""
    all_ = list(islice(FLIGHT.finditer(text), 10))
    timed = [f for f in all_ if TIME.search(text[max(0, f.start() - 200) : f.end() + 200])]
    return timed or all_


def _days(
    text: str, today: date, route: Route, flights: list[re.Match[str]]
) -> dict[str, date | str | None]:
    dates = _dates(text, today)
    since = _only(d.day for d in dates if d.day <= today and d.booked)
    dates = _dates(text, today, since)
    booked = [d for d in dates if d.day <= today and d.booked]
    sent = [d for d in dates if d.day <= today and SENT.search(d.before)]
    not_flown = {d.start for d in [*booked, *sent]}
    others = [d for d in dates if d.start not in not_flown and not RULES.search(d.before)]
    near = [d for d in others if any(abs(d.start - f.start()) <= 200 for f in flights)]
    near = [d for d in near if d.day >= today] or near  # a day of the past only when all are
    day, back = _day_and_back(text, route, others, near, len({f[0] for f in flights}))
    out: dict[str, date | str | None] = {"day": day, "back": back}
    out["booked_on"] = _only(d.day for d in booked)
    labelled, plain_ = list[str](), list[str]()
    for m in TIME.finditer(text):
        before = text[max(0, m.start() - 40) : m.start()]
        line = text[max(0, m.start() - 60) : m.start()].rpartition("\n")[2]
        # A time right after a date belongs to that date.
        of = next((d for d in dates if 0 <= m.start() - d.end <= 12), None)
        if of and of in booked:
            if "booked_at" not in out:
                out["booked_at"] = _clock(m)
                utc = re.match(r"\W{0,3}(?:utc|gmt)\b(?! ?\+)", text[m.end() : m.end() + 9], re.I)
                if out["booked_on"] and (utc or UTC_BOOKING.search(text)):
                    hour, minute = divmod(_minutes(_clock(m)), 60)
                    at = datetime(of.day.year, of.day.month, of.day.day, hour, minute, tzinfo=UTC)
                    at = at.astimezone(INDIA)
                    out["booked_on"], out["booked_at"] = at.date(), f"{at:%H:%M}"
        elif of and of in sent:
            continue
        elif (of and of.day != day) or NOT_LEAVING.search(DATE.sub("", line)):
            continue
        else:
            (labelled if LEAVES.search(before) else plain_).append(_clock(m))
    titled = _titled_time(text)
    times = [titled] if titled else labelled + plain_
    if len(times) > 2 and times[0] not in times[1:3]:
        flown = (_minutes(times[2]) - _minutes(times[1])) % (24 * 60)
        times = times[1:] if _minutes(times[0]) == flown else times  # the first is the duration
    out["time"] = times[0] if times and (day or labelled) else None
    if not out["booked_on"]:
        out["booked_at"] = None
    return out


# --- The airline, the price and the travellers ----------------------------------------------------

SUM = r"(?<![\d,])(\d[\d,]{0,12})(?![\d,])"  # with an end: a long row of digits took 24 s
RUPEES = rf"(?:(?:₹|\brs\b\.?|\binr\b)\W{{0,4}}{SUM}|{SUM}(?:\.\d\d)? ?(?:inr|rs)\b)"
PRICES = [
    re.compile(rf"\b(?:{label})\b[^\d₹]{{0,40}}?{RUPEES}", re.I)
    for label in (
        "grand total|net payable|amount payable",
        "(?:total )?(?:amount )?paid|total amount",
        "total(?: fare| price)?",
    )
]
# "A charge of Rs. 300 applies": the small print, not the price
FEE = re.compile(
    r"\b(?:charges?|fees?|penalty|fine|up ?to|refund|cashback|save[ds]?)\b[^\n]{0,15}$", re.I
)
PEOPLE = re.compile(r"\b([1-9]) ?(?:x )?(adult|child|passenger|travell?er|pax)", re.I)
A_TRAVELLER = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mstr|Master|Dr)\.? ([A-Z][A-Za-z.' ]{1,60}?)[ ,(-]{1,4}(?:Adult|Child)\b"
)


def _rupees(m: re.Match[str]) -> int:
    return int((m[1] or m[2]).replace(",", ""))


def _price(text: str) -> int | None:
    for pattern in PRICES:
        if found := {_rupees(m) for m in pattern.finditer(text)}:
            return _only(found)
    sums = re.finditer(RUPEES, text, re.I)
    return _only(
        _rupees(m) for m in sums if not FEE.search(text[max(0, m.start() - 40) : m.start()])
    )


def _people(text: str) -> int | None:
    kinds: dict[str, set[int]] = {}
    for m in PEOPLE.finditer(text):
        kinds.setdefault(m[2].lower()[:5], set()).add(int(m[1]))
    if any(len(n) > 1 for n in kinds.values()):
        return None
    if adults := kinds.get("adult"):
        return sum(adults) + sum(kinds.get("child", ()))
    if kinds:
        return _only(n for ns in kinds.values() for n in ns)
    names = len({m[1] for m in A_TRAVELLER.finditer(text)})
    return names if 0 < names < 10 else None


def read(text: str, today: date) -> Ticket:
    text = re.sub(r"[^\S\n]+", " ", text)  # also the hard spaces of an email
    if printed := HEADER.match(text):
        text = text.replace(printed[0], "")
    flights = _flights(text)
    route = _route(text, flights)
    days = _days(text, today, route, flights)
    if route.change and not days["day"]:  # two trips, or not clear
        route = Route()
    number = next(iter(flights), None)
    names = sorted(AIRLINES.values(), key=len, reverse=True)
    named = _only(m.lower() for m in re.findall(rf"\b(?:{'|'.join(names)})\b", text, re.I))
    return Ticket(
        origin=route.origin,
        destination=route.destination,
        airline=AIRLINES[number[1]]
        if number
        else next((n for n in names if n.lower() == named), None),
        flight=f"{number[1]} {number[2]}" if number else None,
        price=_price(text),
        people=_people(text),
        direct=False if re.search(rf"\b(?:{PORTALS})\b", text, re.I) else None,
        left=True if isinstance(days["day"], date) and days["day"] < today else None,
        **days,
    )
