"""The one trip that the flight and the hotel share, and how a message of the user fills it.

Rules read the message: the local model left most optional fields empty when one schema held the
whole trip (ADR-017). shortcut: English words, the cities of agent/cities.py and the airlines of
India only. Upgrade: `update_trip`, which the planner calls with the words of the user.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from agent.cities import cities_in, known_city, said_cities
from agent.dates import COUNTS, to_count, to_date, trip_days
from agent.money import money
from agent.words import denied, free_wishes, price_limits, split_wish, stops_said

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

    def cost(self, name: str) -> int:
        """What a lack is worth to the user, in rupees."""
        return int(self.costs[name].value) if name in self.costs else COSTS[name]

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
TIMES = ("leave_after", "leave_before")  # of the way out, HH:MM
FIELDS = (
    *("origin", "destination", "date_from", "date_to", "flight", "hotel", *NUMBERS, *TIMES),
    *(f"cost_{name}" for name in COSTS),
    *("cabin", "wifi", "airlines", "prefer"),  # "airlines": those that the user does not want
)
DAYS_AHEAD = 330  # airlines sell no later flight


_N = rf"(\d{{1,2}}|{'|'.join(COUNTS)})"
PEOPLE = (
    rf"\b{_N} (?:\w+ )?(?:people|persons?|adults?|passengers?|travell?ers?|pax)\b",
    rf"\b{_N} (?:tickets?|seats?|guests?)\b",
    rf"\b{_N} of us\b",
    rf"\b(?:family|group) of {_N}\b",
    rf"\bwe are {_N}\b",
    rf"\bfor {_N}(?=\s*(?:$|[.,;!?]|from|in|on|and|with|under)\b|$|[.,;!?])",
)
ONE_MORE = "my (?:wife|husband|partner|friend)"
TWO = rf"\b(?:(?:me|i) and {ONE_MORE}|{ONE_MORE} and i)\b"
CHILDREN = rf"\b{_N} (?:child(?:ren)?|kids?)\b"
HOTEL = r"\b(?:hotels?|resorts?|hostels?|accommodation|stay|rooms?)\b"
FLIGHT = r"\b(?:fly|flights?|flying|one[- ]way)\b"
ROUND = r"\b(?:round[- ]?trip|return|and back|come back)\b"
STARS = r"\b([1-5])[- ]?stars?\b"
RATING = r"\brat(?:ed|ing)(?: of| above| over| at least)* (\d(?:\.\d)?)\b"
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
CLOCK = r"\b(after|before) (\d{1,2})(?:[:.](\d\d))? ?([ap])\.?m\b"
PART = (
    r"\b(morning|afternoon|evening|night) (?:flights?|departure)\b"
    r"|\b(?:fly|leave|depart|flights?)\b[^.;,]{0,30}\bin the (morning|afternoon|evening)\b"
)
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


def _people(said: str) -> tuple[int, str] | None:
    for pattern in PEOPLE:
        if (m := re.search(pattern, said)) and (n := to_count(m[1])):
            kids = re.search(CHILDREN, said)
            return n + (to_count(kids[1]) or 0 if kids else 0), m[0]
    if m := re.search(TWO, said):
        return 2, m[0]
    return None


def _times(said: str) -> dict[str, str]:
    """When the flight can leave: "a morning flight", "after 6 pm"."""
    out: dict[str, str] = {}
    if m := re.search(PART, said):
        out |= PARTS_OF_DAY[m[1] or m[2]]
    for m in re.finditer(CLOCK, said):
        hour = int(m[2]) % 12 + (12 if m[4] == "p" else 0)
        out[f"leave_{m[1]}"] = f"{hour:02}:{m[3] or '00'}"
    return out


def read(message: str, trip: Trip, today: date, asked: TripField | None = None) -> Trip:
    """The trip after a message. `asked`: the field that the last question was about, so that
    "Delhi" or "3" is its answer."""
    trip, said = trip.model_copy(deep=True), message.lower().replace("’", "'")

    def fact(value: str | int | float | bool, quote: str = message) -> Fact:
        return Fact(value=value, source="user", quote=quote if quote in message else message)

    def match(pattern: str) -> re.Match[str] | None:
        return re.search(pattern, said)

    ends, others = said_cities(message), cities_in(message)
    if origin := ends.get("origin_city"):
        trip.origin = fact(origin, origin)
    if dest := ends.get("destination_city"):
        trip.destination = fact(dest, dest)
    others = [c for c in others if c not in ends.values()]
    if asked == "origin" and others and not origin:
        trip.origin = fact(others[0], others[0])
    elif others and not dest and (trip.destination is None or asked == "destination"):
        trip.destination = fact(others[0], others[0])

    if m := match(HOTEL):
        trip.hotel = fact(True, m[0])
    if (m := match(FLIGHT)) or origin or asked == "origin":
        trip.flight = fact(True, m[0] if m else message)

    first, last, nights = trip_days(message, today)
    if asked == "date" and not first:
        first = last = to_date(message, today)
    if asked == "nights" and not nights:
        nights = to_count(message)
    if first and last:
        trip.date_from, trip.date_to = fact(first), fact(last)
    if nights:
        trip.nights = fact(nights)
    elif match(ROUND) and not trip.nights:
        trip.nights = fact(0)  # a way back on an unknown day: `missing` asks for the nights
    if people := _people(said):
        trip.people = fact(*people)

    if (stops := stops_said(message)) is not None:
        trip.must["max_stops"] = fact(int(stops))
    if m := match(STARS):
        trip.must["stars"] = fact(int(m[1]), m[0])
    if m := match(RATING):
        trip.must["min_rating"] = fact(float(m[1]), m[0])
    if m := match(CABIN):
        trip.must["cabin"] = fact(next(c for c in CABINS if c.lower().startswith(m[1])), m[0])
    for key, at in _times(said).items():
        trip.must[key] = fact(at)
    for amount, quote, a_night in price_limits(message, "INR"):
        if a_night or (trip.hotel and not trip.flight):
            trip.must["max_night"] = fact(amount, quote)
        elif trip.hotel:
            trip.budget_inr = fact(amount, quote)
        else:
            trip.must["max_fare"] = fact(amount, quote)

    if m := match(CHEAPEST):  # then only the price counts
        trip.costs = {name: fact(0, m[0]) for name in COSTS}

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
    trip.prefer += [fact(w, w) for w in free_wishes(message) if w not in kept_now]
    return trip


def _day(value: object, today: date) -> str:
    try:
        day = date.fromisoformat(value if isinstance(value, str) else "")
    except ValueError:
        raise Refused("Give a date like 2027-01-14.") from None
    if day < today:
        raise Refused("That day is in the past.")
    if day > today + timedelta(days=DAYS_AHEAD):
        raise Refused("Choose a day that is less than a year from now.")
    return day.isoformat()


def _valid(name: str, value: object, today: date) -> Value:
    """The value in the form that the trip keeps, or the reason why it cannot have it."""
    if name in ("origin", "destination"):
        if not (city := known_city(str(value))):
            raise Refused(f"I do not know a city with the name {str(value)[:40]}.")
        return city[1]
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
        trip.avoid = {"airlines": fact(", ".join(names[v.lower()] for v in items))} if items else {}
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
            return trip
        first, last = trip.date_from, trip.date_to
        setattr(trip, name, fact(_valid(name, value, today)))
        if trip.origin and trip.destination and trip.origin.value == trip.destination.value:
            raise Refused("The trip starts and ends in the same city.")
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
