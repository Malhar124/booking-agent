"""Read a flight ticket, or its email, that the user pastes. Rules only: no model sees it, and the
text is not kept.

It gives only what the text says clearly, and the user checks each field before it is saved. An
empty field is better than a wrong one: a wrong day gives a wrong end of the free cancellation.

shortcut: English, one flight each way, and texts in the usual styles. The log says which fields it
found ("ticket_read"): add a style when a field is often missing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import NamedTuple, TypeVar

from pydantic import BaseModel

from agent import india
from agent.cities import ABROAD, CITY, KNOWN, NAMES, plain
from agent.dates import MONTH, MONTHS

T = TypeVar("T")
AIRLINES = {
    "6E": "IndiGo",
    "AI": "Air India",
    "IX": "Air India Express",
    "QP": "Akasa Air",
    "SG": "SpiceJet",
}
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


def _name(said: str) -> str:
    return AIRPORTS.get(said) or KNOWN[plain(said)][1]


def _only(found: Iterable[T]) -> T | None:
    """The value, when all say the same one."""
    values = set(found)
    return values.pop() if len(values) == 1 else None


def _route(text: str) -> tuple[str, str] | None:
    pairs = [(_name(m[1]), _name(m[2])) for p in (CITY_PAIR, CODE_PAIR) for m in p.finditer(text)]
    pairs = [(a, b) for a, b in pairs if a != b]
    if not pairs:
        a, b = (_only(_name(m[1]) for m in p.finditer(text)) for p in (FROM, INTO))
        codes = list(dict.fromkeys(_name(c) for c in re.findall(rf"\b{CODE}\b", text)))
        if not (a and b) and len(codes) == 2:
            a, b = codes
        pairs = [(a, b)] if a and b and a != b else []
    # The way back is the same pair. Any other one is a change of planes: not one flight.
    return pairs[0] if len({frozenset(p) for p in pairs}) == 1 else None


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
LEAVES = re.compile(
    r"\b(?:depart\w*|leaves|travel date|date of (?:travel|journey)|onward)[^\d]{0,30}$", re.I
)
NOT_LEAVING = re.compile(
    r"\b(?:board|report|gate|check|clos|arriv|web|duration|until)[^\d]{0,25}$", re.I
)
SENT = re.compile(r"^\W*(?:date|sent)\s*:[^\d\n]{0,20}$", re.I | re.M)  # of the email itself
RETURN = re.compile(r"\b(?:return|round.?trip|two.?way)\b", re.I)


class Said(NamedTuple):
    day: date
    start: int
    end: int
    before: str  # the words before it


def _dates(text: str, today: date) -> list[Said]:
    """Each date within a year of today. One with no year is the next one, or the last one when the
    words before it are about the booking."""
    out = []
    for m in DATE.finditer(text):
        month = next(v for k in ("m1", "m2", "m3", "m4") if (v := m[k]))
        day = int(next(v for k in ("d1", "d2", "d3", "d4") if (v := m[k])))
        year = next((int(v) % 100 + 2000 for k in ("y1", "y2", "y3", "s3", "y4") if (v := m[k])), 0)
        if month == "may":  # "you may 10 minutes before"
            continue
        before = text[max(0, m.start() - 60) : m.start()]
        near = [today.year - 1, today.year, today.year + 1]
        if BOOKED.search(before):
            near.reverse()
        found = []
        for y in [year] if year else near:
            try:
                found.append(date(y, MONTHS.get(month.lower()) or int(month), day))
            except ValueError:
                continue
        if BOOKED.search(before) and not year:
            found = [d for d in found if d <= today]
        elif not year:
            found = [d for d in found if d >= today]
        if found and abs((found[0] - today).days) <= 366:
            out.append(Said(found[0], m.start(), m.end(), before))
    return out


def _clock(m: re.Match[str]) -> str:
    hour = int(m[1])
    if m[3] and hour <= 12:
        hour = hour % 12 + 12 * (m[3].lower() == "p")
    return f"{hour:02}:{m[2]}"


def _days(text: str, today: date) -> dict[str, date | str | None]:
    dates = _dates(text, today)
    booked = [d for d in dates if d.day <= today and BOOKED.search(d.before)]
    sent = [d for d in dates if d.day <= today and SENT.search(d.before)]
    others = [d for d in dates if d not in [*booked, *sent] and d.day >= today]
    days = sorted({d.day for d in others})
    day, back = None, None
    if len(days) == 2 and RETURN.search(text):
        day, back = days
    else:
        day = _only(days) or _only(d.day for d in others if LEAVES.search(d.before))
    out: dict[str, date | str | None] = {"day": day, "back": back}
    out["booked_on"] = _only(d.day for d in booked)
    labelled, plain_ = list[str](), list[str]()
    for m in TIME.finditer(text):
        before = text[max(0, m.start() - 40) : m.start()]
        line = text[max(0, m.start() - 60) : m.start()].rpartition("\n")[2]
        # A time right after a date belongs to that date.
        of = next((d for d in dates if 0 <= m.start() - d.end <= 12), None)
        if of and of in booked:
            out.setdefault("booked_at", _clock(m))
        elif of and of in sent:
            continue
        elif (of and of.day != day) or NOT_LEAVING.search(DATE.sub("", line)):
            continue
        else:
            (labelled if LEAVES.search(before) else plain_).append(_clock(m))
    out["time"] = next(iter(labelled + plain_), None) if day or labelled else None
    if not out["booked_on"]:
        out["booked_at"] = None
    return out


# --- The airline, the price and the travellers ----------------------------------------------------

FLIGHT = re.compile(rf"(?<![A-Za-z0-9])({'|'.join(AIRLINES)})[\s-]{{0,3}}(\d{{2,4}})(?![\dA-Za-z])")
SUM = r"(?<![\d,])(\d[\d,]{0,12})(?![\d,])"  # with an end: a long row of digits took 24 s
RUPEES = rf"(?:(?:₹|\brs\b\.?|\binr\b)\W{{0,4}}{SUM}|{SUM}(?:\.\d\d)? ?(?:inr|rs)\b)"
PRICES = [
    re.compile(rf"\b(?:{label})\b[^\d₹]{{0,40}}?{RUPEES}", re.I)
    for label in (
        "grand total",
        "(?:total )?(?:amount )?paid|total amount",
        "total(?: fare| price)?",
    )
]
PEOPLE = re.compile(r"\b([1-9]) ?(?:x )?(adult|child|passenger|travell?er|pax)", re.I)


def _rupees(m: re.Match[str]) -> int:
    return int((m[1] or m[2]).replace(",", ""))


def _price(text: str) -> int | None:
    for pattern in [*PRICES, re.compile(RUPEES, re.I)]:
        if found := {_rupees(m) for m in pattern.finditer(text)}:
            return _only(found)
    return None


def _people(text: str) -> int | None:
    kinds: dict[str, set[int]] = {}
    for m in PEOPLE.finditer(text):
        kinds.setdefault(m[2].lower()[:5], set()).add(int(m[1]))
    if any(len(n) > 1 for n in kinds.values()):
        return None
    if adults := kinds.get("adult"):
        return sum(adults) + sum(kinds.get("child", ()))
    return _only(n for ns in kinds.values() for n in ns)


def read(text: str, today: date) -> Ticket:
    text = re.sub(r"[^\S\n]+", " ", text)  # also the hard spaces of an email
    route = _route(text)
    number = FLIGHT.search(text)
    names = sorted(AIRLINES.values(), key=len, reverse=True)
    named = _only(m.lower() for m in re.findall(rf"\b(?:{'|'.join(names)})\b", text, re.I))
    return Ticket(
        origin=route and route[0],
        destination=route and route[1],
        airline=AIRLINES[number[1]]
        if number
        else next((n for n in names if n.lower() == named), None),
        flight=f"{number[1]} {number[2]}" if number else None,
        price=_price(text),
        people=_people(text),
        direct=False if re.search(rf"\b(?:{PORTALS})\b", text, re.I) else None,
        **_days(text, today),
    )
