"""The one trip that the flight and the hotel share, and how a message of the user fills it.

Rules read the message: the local model left most optional fields empty when one schema held the
whole trip (ADR-017). shortcut: English words, the cities of agent/cities.py and the airlines of
India only. Upgrade: `update_trip`, which the planner calls with the words of the user.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from itertools import chain
from typing import Literal

from pydantic import BaseModel, Field

from agent.cities import (
    AIRPORT_OF,
    CITY,
    FROM_NEW,
    GO_TO_NEW,
    SPELLED,
    STAY_IN_NEW,
    TO_NEW,
    cities_in,
    ends_in,
    known_city,
    left_out,
    legs,
    new_name,
    plain,
    said_cities,
    ways_through,
)
from agent.dates import (
    A_DAY,
    BACK_ON,
    COUNTED,
    COUNTS,
    DAYS_SAID,
    GOES_BACK,
    OF_DAY,
    ONLY_NUMBER,
    ORDINAL,
    each_day,
    how_many,
    is_day,
    month_days,
    starts_on,
    to_count,
    trip_days,
    with_month,
)
from agent.money import money, without
from agent.short import near_city, spell_out, typo_next_to
from agent.words import (
    CLAUSES,
    FOR_EACH,
    NONSTOP,
    ONE_STOP,
    TOTAL,
    WISH_TOO,
    denied,
    free_wishes,
    left_over,
    price_limits,
    split_wish,
    stops_said,
)

AIRLINES = ("IndiGo", "Air India Express", "Air India", "Akasa Air", "SpiceJet", "Star Air")
CABINS = ("Economy", "Premium Economy", "Business", "First Class")
TripField = Literal["origin", "destination", "date", "nights"]  # what the agent can ask for
Value = str | int | float | bool


# How many rupees a better plan can cost: a flight with one stop less, for each traveller; a hotel
# rated one point higher, and one with a wish that the source confirms, for each room and night.
# shortcut: guesses, not measured. The user changes them on the page.
COSTS = {"stop": 1000, "rating": 1000, "wish": 3000}
MAX_COST = 20_000


class Fact(BaseModel):
    value: Value
    source: Literal["user", "result", "edit", "default"]
    quote: str | None = None  # the user's words, or the result ID
    each: int | None = None  # the amount for one person, when the user gives a limit in this way


class Trip(BaseModel):
    flight: Fact | None = None  # whether the user wants one
    hotel: Fact | None = None
    origin: Fact | None = None
    destination: Fact | None = None
    date_from: Fact | None = None  # the first day to leave that the user accepts
    date_to: Fact | None = None  # the last one
    nights: Fact | None = None  # None: one way
    people: Fact | None = None
    budget_inr: Fact | None = None  # the total for all people
    # the keys of NUMBERS that are not fields here, cabin, wifi, leave_after, leave_before
    must: dict[str, Fact] = Field(default_factory=dict)
    avoid: dict[str, Fact] = Field(default_factory=dict)  # "airlines"
    prefer: list[Fact] = Field(default_factory=list)  # "near the beach"
    costs: dict[str, Fact] = Field(default_factory=dict)  # the keys of COSTS

    @property
    def wants_flight(self) -> bool:
        return self.flight is not None or self.hotel is None

    @property
    def travellers(self) -> int:
        return int(self.people.value) if self.people else 1

    @property
    def rooms(self) -> int:
        return (self.travellers + 1) // 2  # shortcut: two people share a room

    @property
    def children(self) -> bool:
        """Whether the user said that children travel. The prices do not know it."""
        said = (self.people.quote or "") if self.people else ""
        return re.search(rf"\b{KIDS}", said.lower()) is not None

    def cost(self, name: str) -> int:
        """What a lack is worth to the user, in rupees."""
        return int(self.costs[name].value) if name in self.costs else COSTS[name]

    def same_as(self, other: Trip) -> bool:
        """Whether both want the same. The words of the user can differ: "5th Jan", "5 january"."""

        def wants(trip: Trip) -> object:
            words = ("quote", "source")
            return trip.children, json.loads(
                trip.model_dump_json(),
                object_hook=lambda d: {k: v for k, v in d.items() if k not in words},
            )

        return wants(self) == wants(other)

    @property
    def avoided(self) -> tuple[str, ...]:
        names = self.avoid.get("airlines")
        return tuple(str(names.value).split(", ")) if names else ()


class Refused(ValueError):
    """A change that the trip does not take. The text says why, for the user and the planner."""


# The fields that are numbers: the lowest and the highest value.
NUMBERS: dict[str, tuple[int, int]] = {
    "nights": (1, 30),
    "people": (1, 9),
    "budget_inr": (500, 10_000_000),  # for all people
    "max_fare": (500, 10_000_000),  # for all people, both ways
    "max_night": (200, 1_000_000),
    "max_stops": (0, 3),
    "stars": (1, 5),
    "min_rating": (1, 5),
}
NAMES = {  # of the fields above, for the user
    "nights": "the nights",
    "people": "the travellers",
    "budget_inr": "the budget",
    "max_fare": "the flight price",
    "max_night": "the hotel price",
    "max_stops": "the stops",
    "stars": "the stars",
    "min_rating": "the guest rating",
}
TIMES = ("leave_after", "leave_before")  # of the way out, HH:MM
FIELDS = (
    *("origin", "destination", "date_from", "date_to", "flight", "hotel", *NUMBERS, *TIMES),
    *(f"cost_{name}" for name in COSTS),
    *("cabin", "wifi", "airlines", "prefer"),  # "airlines": those that the user does not want
)
DAYS_AHEAD = 330  # airlines sell no later flight


# What the app says when it cannot use an answer or a part of a message
NO_DAY = "I could not read the day. Write it like 14 January."
NO_NIGHTS = "I could not read the nights. Write them like 3 nights."
NO_CITY_SAID = "I could not find a city in that answer. Give a city in India that has an airport."
TWO_CITIES = "I plan one trip between two cities."
NO_TRAINS = (
    "I plan flights and hotels, and no trains or buses. IRCTC sells train tickets. "
    "For a flight, write: a flight."
)
NO_PLACE = "I cannot suggest a place. Name a city, like Goa or Jaipur."
NO_SCRIPT = "I read English letters only. Write it like: Delhi se Goa, 10 January, 3 din, 2 log."
FOR_A_NIGHT = "Give the hotel price for one night."


def _unknown(city: str) -> str:
    name = f"I do not know a city with the name {city[:40]}."
    if near := near_city(city):
        return f"{name} Did you mean {near}? Then write {near}."
    return f"{name} Give a city in India that has an airport."


_N = rf"(\d{{1,3}}|{'|'.join(COUNTS)})"
KIDS = (
    rf"(?:{_N}|an?) (?:(?:small|young|little) )?(?:child(?:ren)?|kids?|toddlers?)\b(?![- ]friendly)"
)
# An infant has no seat, and no source gives the price for one.
INFANT = (
    rf"(?:\b(?:with|and) )?\b(?:(?:an?|{_N}|our|my) )?(?:infants?|bab(?:y|ies)|newborns?)\b"
    r"(?![- ](?:\w+ )?(?:cots?|cribs?|beds?|food|friendly))"
)
INFANT_WISH = "the price for an infant"
PEOPLE = (
    rf"\b{_N} (?:\w+ )?(?:people|persons?|(?P<adults>adults?)|passengers?|travell?ers?|pax|log)\b",
    rf"\b{_N} (?:tickets?|seats?|guests?)\b",
    rf"\b{_N} of us\b",
    rf"\b(?P<all>family|group) of {_N}\b",
    rf"\bwe are {_N}\b",
    rf"\bfor (\d{{1,2}}|{'|'.join(COUNTS)})"
    r"(?=\s*(?:$|[.,;!?]|from|in|on|and(?! \d)|with|under)\b|$|[.,;!?])",
)
ONE_MORE = "my (?:wife|husband|partner|friend)"
TWO = rf"\b(?:(?:me|i)(?: and|,) {ONE_MORE}|{ONE_MORE}(?:,? (?:and )?{KIDS})?,? and (?:i|me))\b"
HOTEL = r"\b(?:hotels?|resorts?|hostels?|accommodation|stay|rooms?)\b"
FLIGHT = r"\b(?:fly|flights?|flying|one[- ]way)\b"
TRAIN = (
    r"\b(?:trains?|bus(?:es)?|railways?|vande bharat|rajdhani|shatabdi)\b"
    r"(?! (?:stations?|stops?|stands?|terminals?|depots?|lines?|tracks?))"
)
NO_TRAIN = r"(?:\b(?:no|not|without|avoid|instead of|rather than|than)\b|n't)[^.,;!?]*$"
WHERE_TO = (
    r"\bwhere (?:should|can|could|shall|do|to)\b[^.?!]*\b(?:go|travel|visit)\b"
    r"|\b(?:suggest|recommend)\b[^.?!]*\b(?:places?|destinations?|cit(?:y|ies)|trips?|somewhere)\b"
    r"|\b(?:best|which|what) (?:places?|destinations?|cit(?:y|ies))\b"
)
OTHER_SCRIPT = r"[\u0370-\u1dff\u2e80-\ud7ff]"  # Greek to Khmer, and East Asia: no Latin letters


def _not_wanted(noun: str) -> str:
    """ "Cancel the hotel", but not "no hotel near the highway": that is a wish for another one."""
    ends = (
        r"(?= (?:please|now|any ?more|at all|bookings?|part|search|today|yet|also|just|only|and"
        rf"|then|for (?:now|me|us|this trip|the trip))\b| (?:in|to|from) {CITY}|[^\w\n]*$)"
    )
    return (
        r"(?:(?<!n't )(?<!not )\b(?:cancel|remove|drop|skip|forget|delete|leave out|never ?mind)"
        r"|\bwithout|(?<!there )(?<!is )(?<!are )(?<!why )(?<!have )(?<!has )(?<!was )\bno"
        r"|\bno need (?:for|of)|(?:n't|\bnot) (?:really )?(?:need|want|require|book)"
        rf"|\balready (?:have|booked|got|reserved)) (?:(?:the|a|an|any|my|our) )?{noun}{ends}"
        rf"|\b{noun} (?:(?:is |are )?(?:not |already |nahi|nahin|mat\b|hata)|(?:is|are)n't )"
        r"(?: ?(?:needed|required|necessary|booked|done|reserved|chahiye))?"
    )


# For each part: the words that take it away, "only the other part", and the words that ask for it
# also after a no ("cancel the hotel, find a cheaper hotel").
_ONLY = r"\b(?:(?:only|just) (?:(?:the|a|an) )?{0}|{0} only)(?: please| now)?[^\w\n]*$"
_HOTELS, _FLIGHTS = "(?:hotels?|accommodation|stay|rooms?)", "(?:flights?|air tickets?)"
PARTS = {
    "hotel": (
        _not_wanted(_HOTELS),
        _ONLY.format(_FLIGHTS),
        r"(?<!the )(?<!this )(?<!my )\b(?:hotels?|resorts?|hostels?|accommodation)\b",
        HOTEL,
    ),
    "flight": (
        _not_wanted(_FLIGHTS) + r"|(?:n't|\bnot) (?:want|need|have) to fly[^\w\n]*$",
        _ONLY.format(_HOTELS),
        r"(?<!the )(?<!this )(?<!my )\bflights?\b",
        FLIGHT,
    ),
}


def _wanted(part: str, said: str) -> bool | None:
    """Whether a message asks for a part (True) or takes it away (False). None: it does neither."""
    no, only_other, again, words = PARTS[part]
    text = "\n".join(clause.strip() for clause in re.split(CLAUSES, said))
    rest, denied_ = re.subn(no, " ", text, flags=re.M)
    if denied_:
        return re.search(again, rest) is not None
    if re.search(only_other, text, re.M):
        return False
    return True if re.search(words, said) else None


ROUND = r"\b(?:round[- ]?trip|return|and back|come back)\b"
STARS = r"\b([1-5])[- ]?stars?\b"
RATING = r"\brat(?:ed|ing)(?: of| above| over| at least)* (\d(?:\.\d)?)\b"
RATED = r"\brat(?:ed|ing)(?: of| above| over| at least)* \d(?:\.\d+)?(?: ?(?:/|out of|of) ?\d+)?"
WIFI = r"\bwi-?fi\b|\binternet\b"
# The names that words.denied knows for the limits that a user can take back.
LIMITS = {
    "max_price": ("max_fare", "max_night"),
    "number_stops": ("max_stops",),
    "star_rating": ("stars",),
    "has_wifi": ("wifi",),
}
CABIN = r"\b(premium economy|(?:economy|business|first)(?=[- ]class\b))"
CHEAPEST = r"\b(?:cheapest|as cheap(?:ly)? as|lowest (?:price|rate|fare|cost))\b"
CLOCK = r"\b(after|before|by) (\d{1,2})(?:[:.](\d\d))? ?([ap])\.?m\b"
PART = (
    rf"\b(?:(?:(?:in|on) the )?(?P<of>{OF_DAY}) (?:of|on) (?:the )?(?P<of_day>{A_DAY})"
    rf"|(?P<on>{A_DAY})(?:,(?! {OF_DAY} (?:flight|departure)))? (?:(?:in the|at) )?"
    rf"(?P<part>{OF_DAY})(?P<or> or (?:in the )?{OF_DAY})?"
    rf"|(?P<flight>{OF_DAY}) (?:flights?|departure)|(?:in the|at) (?P<alone>{OF_DAY})"
    r"|(?P<tonight>tonight))\b"
)
# "I do not want to leave before 10 am", "no morning flights": the user wants the other times.
NOT_THEN = (
    r"(?:(?:n't|\bdont|\bnot|\bnever|\bavoid|\bno|\bcannot)"
    r"(?: (?:want|like|wish|prefer|be|able|to|a|an|any|the|have|take|book|flights?"
    r"|leav(?:e|es|ing)|depart(?:s|ing)?|fly(?:ing)?|go(?:ing)?|in|at|on|that"
    r"|arriv(?:e|es|ing)|land(?:ing)?|reach(?:ing)?|com(?:e|ing)|return(?:ing)?|back|there))*) $"
)
# What a time in a message is for: the last of these words before it says it.
WHEN = re.compile(
    r"\b(?:(?P<back>(?:(?:come|coming|fly|flying|get|getting|on the way) )?back\b(?! to)"
    r"|(?:the|my|our) return|return(?:s|ing)?(?! (?:trip|tickets?|flights?|journey)\b)"
    r"|(?:come|coming) home)"
    r"|(?P<arrive>arriv(?:e|es|ing|al)|reach(?:es|ing)?|land(?:s|ing)?|(?:be|get) there"
    r"|check(?:ing)?[- ]?in)"
    r"|(?P<leave>leav(?:e|es|ing)|depart(?:s|ing|ure)?|fly(?:ing)?|flights?|take ?off"
    r"|go(?:ing)?))\b"
)
WAY_BACK = r"\s*(on the way back|for the (?:return|way back)|on the return)\b"
PARTS_OF_DAY = {
    "morning": {"leave_before": "12:00"},
    "afternoon": {"leave_after": "12:00", "leave_before": "17:00"},
    "evening": {"leave_after": "17:00"},
    "night": {"leave_after": "20:00"},
}
SLOTS = {
    "slots": [
        {"name": "airlines", "is_categorical": True, "possible_values": list(AIRLINES)},
        *({"name": k, "is_categorical": False, "possible_values": []} for k in LIMITS),
    ]
}


# What the rules read. The words that stay are not understood (`_unread`).
READ = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        *(WISH_TOO.pattern, *PEOPLE, TWO, KIDS, INFANT, STARS, RATED, WIFI, CABIN, CHEAPEST),
        *(CLOCK, PART, TRAIN, WHERE_TO, NONSTOP, ONE_STOP, TOTAL),
        *(
            rf"\bgood {OF_DAY}\b",
            r"\bchange(?: \w+){0,2} to\b",
            r"\bor (?:better|above|higher|more)\b",
            rf"(?<!\w){FOR_EACH}",
            "|".join(AIRLINES),
        ),
        *(*DAYS_SAID, BACK_ON.pattern, rf"(?<!\w){CITY}"),
    )
]


# "2-3 nights", "4 or 5 people": the rules use one of the two numbers
RANGE = re.compile(
    rf"(?<![\w/.-])\d{{1,2}} ?(?:[-/\u2013]|or|to) ?\d{{1,2}} ?(?:{COUNTED}|stops?)\b", re.I
)


def _unread(message: str, refused: list[str], amounts: set[int], days: bool) -> list[str]:
    """The phrases that no rule reads, in quotes: a plan must say that it does not use them. A
    refusal already names its own words. `amounts`, `days`: the prices that were read, and whether
    a day was: "18-" of "18-21 jan" and "the 18th" say it."""
    ranges = RANGE.findall(message)
    message = without(each_day(RANGE.sub(";", message)), amounts)
    for pattern in [*READ, ORDINAL] if days else READ:
        message = pattern.sub(";", message)
    named = set(re.findall(r"\w+", " ".join(refused).lower()))
    phrases = (
        left_over(part) for part in re.split(r'(?:[\n;!?()"]|(?<!\d)[.,:]|[.,:](?!\d))+', message)
    )
    return [
        f'"{p[:98]}"' for p in chain(ranges, phrases) if p and not named & set(p.lower().split())
    ]


def _people(said: str) -> tuple[int, str] | None:
    """The travellers, and the words that say it: all of them when children are in the message.
    Children come on top of "2 adults", but they are in "a family of 4"."""
    kids = re.search(rf"\b{KIDS}", said)
    more = how_many(kids[1] or "a") if kids else 0
    for pattern in PEOPLE:
        if m := re.search(pattern, said):
            groups = m.groupdict()
            n = how_many(next(g for g in m.groups() if g and g not in groups.values()))
            on_top = re.match(rf"\s*(?:and|plus|&|\+)\s*{KIDS}", said[m.end() :])
            if groups.get("adults") or (on_top and not groups.get("all")):
                n += more
            return n, said if kids else m[0]
    if m := re.search(TWO, said):
        return 2 + more, said if kids else m[0]
    return None


def _times(
    said: str, today: date, leave: str = "", flies: bool = True
) -> tuple[dict[str, str], list[str]]:
    """When the flight can leave ("Monday morning", "after 6 pm"), and the times that no source
    checks, in the words of the user: of the arrival, of the way back, of a hotel and of another
    day than the day to leave."""
    out, open_ = dict[str, str](), list[str]()
    parts = dict[str, str]()  # "monday morning": "morning"

    def unwanted(m: re.Match[str]) -> bool:
        return re.search(NOT_THEN, said[: m.start()]) is not None

    def leaves(m: re.Match[str], limits: dict[str, str]) -> None:
        if not unwanted(m):
            out.update(limits)
        elif len(limits) == 1:  # "not in the afternoon" is before or after it: no limit says that
            [(name, at)] = limits.items()
            out["leave_before" if name == "leave_after" else "leave_after"] = at
        else:
            open_.append(f"not {m[0]}")

    def about(m: re.Match[str], ends: str) -> tuple[str, str, int]:
        """What the time is for, the words that say it, and how far before it they are."""
        if back := re.match(WAY_BACK, said[m.end() :]):
            return "back", back[1], 0
        before = re.split(ends, said[: m.start()])[-1]
        last = max(WHEN.finditer(before), key=lambda w: w.start(), default=None)
        return (last.lastgroup or "", last[0], len(before) - last.end()) if last else ("", "", 0)

    for m in re.finditer(PART, said):
        what, words, far = about(m, r"[.,;!?\n]")
        part = m["of"] or m["part"] or m["flight"] or m["alone"] or "evening"  # "tonight"
        day = m["of_day"] or m["on"] or m["tonight"]
        if what == "back" or (what == "arrive" and not m["flight"]):
            open_.append("not " * unwanted(m) + f"{words} {m[0]}")
        elif day and (not flies or m["or"] or (leave and not is_day(day, leave, today))):
            open_.append("not " * unwanted(m) + m[0])
        elif not m["alone"] or unwanted(m) or (what == "leave" and far <= 30):
            leaves(m, PARTS_OF_DAY[part])
            if not unwanted(m):
                parts[m[0]] = part
    if len(set(parts.values())) > 1:  # "Monday morning or Monday evening"
        open_ += parts
        out.clear()
    for m in re.finditer(CLOCK, said):
        what, words, _ = about(m, r"[.;!?\n]")
        if what in ("back", "arrive") or (not what and m[1] == "by"):
            open_.append("not " * unwanted(m) + f"{words} {m[0]}".strip())
            continue
        hour = int(m[2]) % 12 + (12 if m[4] == "p" else 0)
        name = "leave_after" if m[1] == "after" else "leave_before"
        leaves(m, {name: f"{hour:02}:{m[3] or '00'}"})
    return out, open_


def read(message: str, trip: Trip, today: date, asked: TripField | None = None) -> Trip:
    """The trip after a message, for a caller that does not show what the trip refused."""
    return understand(message, trip, today, asked)[0]


def understand(
    message: str, trip: Trip, today: date, asked: TripField | None = None
) -> tuple[Trip, list[str]]:
    """The trip after a message, and why it did not take a part of it: each value has the limits
    that it has on the page (`_valid`). `asked`: the field that the last question was about, so that
    "Delhi" or "3" is its answer."""
    if re.search(OTHER_SCRIPT, message):  # the rules see none of these words
        return trip, [NO_SCRIPT]
    message = re.sub(r"[^\S\n]+", " ", message)  # with many spaces, the patterns are slow
    message = spell_out(message, today)
    before, trip = trip, trip.model_copy(deep=True)
    said, refused = message.lower().replace("\u2019", "'"), list[str]()

    def fact(value: str | int | float | bool, quote: str = message) -> Fact:
        return Fact(value=value, source="user", quote=quote if quote in message else message)

    def place(city: str) -> Fact:
        return fact(SPELLED.get(plain(city), city), city)

    def match(pattern: str) -> re.Match[str] | None:
        return re.search(pattern, said)

    def valid(name: str, value: Value) -> Value | None:
        """The value, or None and a reason."""
        try:
            return _valid(name, value, today)
        except Refused as e:
            what = f" for {NAMES[name]}." if name in NAMES else "."
            refused.append(str(e).removesuffix(".") + what)
            return None

    def limit(name: str, value: Value, quote: str = message, each: int | None = None) -> None:
        if (v := valid(name, value)) is not None:
            trip.must[name] = fact(v, quote)
            trip.must[name].each = each

    # --- Where
    ends, ways = said_cities(message), legs(message)
    others = [c for c in cities_in(message) if c not in ends.values()]
    if len(ends_in(message)) > 2:
        refused.append(TWO_CITIES)
        others = []
    elif len(ways) > 1:  # there and back
        ends, others = dict(zip(("origin_city", "destination_city"), ways[0], strict=True)), []
    origin, dest = ends.get("origin_city"), ends.get("destination_city")
    if not dest and not refused and (new := new_name(TO_NEW, message)):
        refused.append(_unknown(new[0]))
        origin, trip.destination, others = origin or new[1], None, []
    known = [*ends.values(), *others]
    if len(known) == 1 and not origin and not asked and not refused:  # "delhi gao", "deli to goa"
        if (typo := typo_next_to(known[0], message)) and not (dest and typo[1]):
            refused.append(_unknown(typo[0]))
            origin, dest = (known[0], None) if typo[1] else (None, known[0])
            others = []
    if origin:
        trip.origin = place(origin)
    if dest:
        trip.destination = place(dest)
    if asked == "origin" and others and not origin:
        trip.origin = place(others[0])
    elif others and not dest and (trip.destination is None or asked == "destination"):
        trip.destination = place(others[0])
    elif not dest and not refused:
        new = new_name(GO_TO_NEW, message)
        if new := new or (None if trip.destination else new_name(STAY_IN_NEW, message)):
            refused.append(_unknown(new[0]))
        elif not trip.destination and match(WHERE_TO):
            refused.append(NO_PLACE)
    cities = [str(f.value) for f in (trip.origin, trip.destination) if f]
    if not refused and (out := left_out(message, *cities)):
        refused.append(f"{TWO_CITIES} I left out {' and '.join(dict.fromkeys(out))}.")

    # --- What
    hotel, flight = _wanted("hotel", said), _wanted("flight", said)
    train = match(TRAIN) if not match(FLIGHT) else None
    if train and not re.search(NO_TRAIN, said[: train.start()]):
        refused.append(NO_TRAINS)
        origin = None  # no flight for the city that it names
    if hotel and (m := match(HOTEL)):
        trip.hotel = fact(True, m[0])
    if flight or (flight is None and (origin or asked == "origin")):
        trip.flight = fact(True, m[0] if (m := match(FLIGHT)) else message)
    if hotel is False and trip.flight:  # the last part of a trip stays
        trip.hotel = None
    if flight is False and trip.hotel:
        trip.flight = None
    if trip.wants_flight and not trip.origin and not refused:
        if new := new_name(FROM_NEW, message):
            refused.append(_unknown(new[0]))

    if pair := _one_airport(trip):
        refused.append(f"{pair} I can look for a hotel in {cities[-1]}.")
        trip.origin = trip.flight = None
        trip.hotel = trip.hotel or fact(True)

    # --- When, and for whom
    one_day = trip.date_from and trip.date_to and trip.date_from.value == trip.date_to.value
    leave = str(trip.date_from.value) if trip.date_from and one_day else ""
    count, when = to_count(message) if asked == "nights" else None, said
    if asked == "nights" and leave and not count:
        if len(said.split()) < 5 and not WHEN.search(said):
            when = f"back on {said}"  # "How many nights?" "Till the 21st"
    first, last, nights = trip_days(when, today, leave)
    by_day = not first and (asked == "date" or (not trip.date_from and starts_on(when)))
    if by_day:  # "the 18th"
        first, last, nights = trip_days(with_month(said, today), today)
    way_back = nights == 0
    nights = nights or count
    if first and first == last and not nights and "" < leave < first:
        if re.search(GOES_BACK, when):  # "back on 18 January": the day to leave stays
            nights = (date.fromisoformat(first) - date.fromisoformat(leave)).days
            first = last = leave
    if first and last:
        now, end = today.isoformat(), (today + timedelta(days=DAYS_AHEAD)).isoformat()
        if first < now <= last or first <= end < last:  # a part of these days is possible
            first, last = max(first, now), min(last, end)
        if valid("date_from", first) and valid("date_to", last):
            trip.date_from, trip.date_to = fact(first), fact(last)
    elif month_days(message):
        refused.append(NO_DAY)
    if nights:
        if (n := valid("nights", nights)) is not None:
            trip.nights = fact(n)
    elif (way_back or match(ROUND) or len(ways) > 1) and not trip.nights:
        trip.nights = fact(0)  # a way back on an unknown day: `missing` asks for the nights
    if (people := _people(said)) and (n := valid("people", people[0])) is not None:
        trip.people = fact(n, people[1])

    # --- The limits
    if (stops := stops_said(message)) is not None:
        trip.must["max_stops"] = fact(int(stops))
    if m := match(STARS):
        limit("stars", int(m[1]), m[0])
    if m := match(RATING):
        limit("min_rating", float(m[1]), m[0])
    if m := match(CABIN):
        trip.must["cabin"] = fact(next(c for c in CABINS if c.lower().startswith(m[1])), m[0])
    day = str(trip.date_from.value) if trip.date_from else ""
    times, open_times = _times(when, today, day, trip.wants_flight)
    if times:  # "make it an evening flight": the morning is no limit now
        both = {k: str(trip.must[k].value) for k in TIMES if k in trip.must} | times
        if both.get(TIMES[0], "") >= both.get(TIMES[1], "24:00"):
            for key in TIMES:
                trip.must.pop(key, None)
    for key, at in times.items():
        trip.must[key] = fact(at)
    prices = price_limits(message, "INR")
    # "Hotel under 5000" is for one night when the flight or the trip has a limit of its own.
    apart = len(prices) > 1 or trip.budget_inr or "max_fare" in trip.must
    for amount, quote, part, for_one in prices:
        each = amount if for_one else None
        if part == "hotel total" and apart:
            refused.append(FOR_A_NIGHT)
        elif part == "night" or (part == "hotel" and apart):
            limit("max_night", amount, quote, each)
        elif part != "flight" and trip.hotel and not trip.flight:
            limit("max_night", amount, quote, each)
        elif part == "flight" or not trip.hotel:
            limit("max_fare", amount, quote, each)
        elif (total := valid("budget_inr", amount)) is not None:
            trip.budget_inr = fact(total, quote)
            trip.budget_inr.each = each

    _for_all(trip)

    if m := match(CHEAPEST):  # then only the price counts
        trip.costs = {name: fact(0, m[0]) for name in COSTS}

    # --- The wishes, and what the user takes back
    kept = "; ".join(str(f.value) for f in trip.prefer)
    no = denied(SLOTS, {}, message, {"wish": kept})
    if (m := match(WIFI)) and "has_wifi" not in no.cleared:
        trip.must["wifi"] = fact(True, m[0])
    for name in no.cleared & LIMITS.keys():
        for key in LIMITS[name]:
            trip.must.pop(key, None)
        if name == "max_price":
            trip.budget_inr = None
    names = no.avoid.get("airlines", [])  # "Air India" is in "Air India Express"
    names = [n for n in names if not any(n != other and n in other for other in names)]
    if names:
        trip.avoid["airlines"] = fact(", ".join(names))
    kept_now = split_wish(no.wish)
    trip.prefer = [f for f in trip.prefer if f.value in kept_now]
    rest, infants = re.subn(INFANT, " ", message, flags=re.I)
    infant = [INFANT_WISH] if infants else []
    for wish in [*free_wishes(rest), *open_times, *ways_through(said), *infant]:
        held = (
            re.match("leav|depart", _bare(wish)) and _times(_bare(wish), today)[0]
        )  # a limit has it
        if not held and wish.lower() not in [str(f.value).lower() for f in trip.prefer]:
            now = _bare(wish)  # "not near the beach" takes the place of "near the beach"
            trip.prefer = [f for f in trip.prefer if _bare(str(f.value)) != now]
            trip.prefer.append(fact(wish, wish))

    same = trip.model_copy(update={"flight": before.flight}) == before
    if not same or (missing(trip) and not asked):  # no search for small talk about a plan
        amounts = {amount for amount, *_ in prices}
        rest = re.sub(rf"\b{trip.rooms} rooms?\b", ";", message, flags=re.I)  # the plan has them
        if count or (by_day and ONLY_NUMBER.fullmatch(said)):
            rest = ""
        for words in _unread(rest, refused, amounts, by_day):
            if len(trip.prefer) < 10 and words not in [f.value for f in trip.prefer]:
                trip.prefer.append(fact(words, words.strip('"')))
    if asked and same and not refused:  # the answer says nothing that the rules know
        if asked == "date":
            refused.append(NO_DAY)
        elif asked == "nights":
            refused.append(NO_NIGHTS)
        else:
            name = message if re.fullmatch(r"\w[\w.'-]*(?: \w[\w.'-]*){0,2}\W?", message) else ""
            name = name if left_over(name) else ""  # "yes" is no name
            refused.append(_unknown(name.rstrip("?!.")) if name else NO_CITY_SAID)
    return trip, list(dict.fromkeys(refused))


def _bare(wish: str) -> str:
    return wish.lower().removeprefix("not ")


def _one_airport(trip: Trip) -> str | None:
    """Why there is no flight between two places that use one airport: Mumbai and Alibaug."""
    if not (trip.wants_flight and trip.origin and trip.destination):
        return None
    ends = [str(trip.origin.value), str(trip.destination.value)]
    codes = {(known_city(end) or (end,))[0] for end in ends}
    if ends[0] == ends[1] or len(codes) > 1:
        return None
    return f"{ends[0]} and {ends[1]} use the same airport, so there is no flight."


def _for_all(trip: Trip) -> None:
    """A limit "per person" counts for all people, also when their number changes later. The limit
    of a hotel is for one room."""
    limits = {"budget_inr": trip.budget_inr} | {k: trip.must.get(k) for k in LIMITS["max_price"]}
    for name, fact in limits.items():
        if fact and fact.each:
            rooms = trip.rooms if name == "max_night" else 1
            fact.value = min(fact.each * trip.travellers // rooms, NUMBERS[name][1])


def _day(value: object, today: date) -> str:
    try:
        day = date.fromisoformat(value if isinstance(value, str) else "")
    except ValueError:
        raise Refused("Give a date like 2027-01-14.") from None
    if day < today:
        raise Refused("That day is in the past.")
    if day > today + timedelta(days=DAYS_AHEAD):
        raise Refused(f"Choose a day in the next {DAYS_AHEAD} days: airlines sell no later flight.")
    return day.isoformat()


def _valid(name: str, value: object, today: date) -> Value:
    """The value in the form that the trip keeps, or the reason why it cannot have it."""
    if name in ("origin", "destination"):
        if not (city := known_city(str(value))):
            raise Refused(_unknown(str(value)))
        town = plain(str(value))
        return SPELLED[town] if town in AIRPORT_OF else city[1]
    if name in ("date_from", "date_to"):
        return _day(value, today)
    if name in NUMBERS:
        low, high = NUMBERS[name]
        n = value if isinstance(value, int | float) and not isinstance(value, bool) else low - 1
        if not low <= n <= high or (name != "min_rating" and n != int(n)):
            raise Refused(f"Give a number from {low} to {money(high, 'INR')[1:]}.")
        return float(n) if name == "min_rating" else int(n)
    if name in TIMES:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
            raise Refused("Give a time like 17:30.")
        return str(value)
    if name == "cabin":
        for cabin in CABINS:
            if cabin.lower().removesuffix(" class") == str(value).lower().removesuffix(" class"):
                return cabin
        raise Refused(f"Choose one of {', '.join(CABINS)}.")
    if value is not True:
        raise Refused("Give true, or nothing to remove it.")
    return True


def change(
    trip: Trip,
    name: str,
    value: object,
    today: date,
    source: Literal["user", "edit"] = "edit",
    quote: str | None = None,
) -> Trip:
    """The trip with one other value. None removes it. `airlines` and `prefer` are lists."""
    if name not in FIELDS:
        raise Refused(f"The trip has no field {name[:40]}.")
    trip = trip.model_copy(deep=True)

    def fact(value: Value) -> Fact:
        return Fact(value=value, source=source, quote=quote)

    if name in ("airlines", "prefer"):
        items = [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []
        if value is not None and not isinstance(value, list):
            raise Refused("Give a list.")
        if name == "prefer":
            if len(items) > 10 or any(len(v) > 100 for v in items):
                raise Refused("Give at most 10 wishes of at most 100 characters.")
            trip.prefer = [fact(v) for v in dict.fromkeys(items)]
            return trip
        names = {a.lower(): a for a in AIRLINES}
        if unknown := [v for v in items if v.lower() not in names]:
            raise Refused(f"I do not know {unknown[0][:40]}. I know {', '.join(AIRLINES)}.")
        known = dict.fromkeys(names[v.lower()] for v in items)  # each name once
        trip.avoid = {"airlines": fact(", ".join(known))} if known else {}
        return trip
    if (cost := name.removeprefix("cost_")) in COSTS and name != cost:
        if value is None:
            trip.costs.pop(cost, None)
            return trip
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= MAX_COST:
            raise Refused(f"Give a number from 0 to {MAX_COST:,}.")
        trip.costs[cost] = fact(value)
        return trip
    if name in Trip.model_fields:
        if value is None:
            setattr(trip, name, None)
            if name in ("date_from", "date_to"):
                trip.date_from = trip.date_to = None
            _for_all(trip)
            return trip
        first, last = trip.date_from, trip.date_to
        setattr(trip, name, fact(_valid(name, value, today)))
        _for_all(trip)
        if trip.origin and trip.destination and trip.origin.value == trip.destination.value:
            raise Refused("The trip starts and ends in the same city.")
        if pair := _one_airport(trip):
            raise Refused(pair)
        if name == "date_from" and trip.date_from:
            one_day = not last or (first and first.value == last.value)
            if one_day or (last and str(last.value) < str(trip.date_from.value)):
                trip.date_to = trip.date_from
        if name == "date_to" and trip.date_to:
            if not first or str(first.value) > str(trip.date_to.value):
                trip.date_from = trip.date_to
        return trip
    if value is None:
        trip.must.pop(name, None)
    else:
        trip.must[name] = fact(_valid(name, value, today))
    return trip


def cheaper(trip: Trip, price: int, quote: str) -> Trip:
    """The trip with a limit just below the price of its last plan: "is there a cheaper one?"."""
    trip = trip.model_copy(deep=True)
    fact = Fact(value=price - 1, source="user", quote=quote)
    if not trip.hotel:
        trip.must["max_fare"] = fact
    elif not trip.wants_flight:
        trip.must["max_night"] = fact
    else:
        trip.budget_inr = fact
    return trip


def missing(trip: Trip) -> TripField | None:
    """The first field that a search needs and the trip does not have."""
    if not trip.destination:
        return "destination"
    if trip.wants_flight:
        if not trip.origin:
            return "origin"
        if trip.origin.value == trip.destination.value:
            return "destination"
    if not trip.date_from:
        return "date"
    if trip.nights is None and trip.hotel or trip.nights and not trip.nights.value:
        return "nights"
    return None
