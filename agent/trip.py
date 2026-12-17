"""The one trip that the flight and the hotel share, and how a message of the user fills it.

Rules read the message: the local model left most optional fields empty when one schema held the
whole trip (ADR-017). shortcut: English words, the cities of agent/cities.py and the airlines of
India only. Upgrade: `update_trip`, which the planner calls with the words of the user.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from agent.cities import cities_in, said_cities
from agent.dates import COUNTS, to_count, to_date, trip_days
from agent.words import denied, free_wishes, price_limits, split_wish, stops_said

AIRLINES = ("IndiGo", "Air India Express", "Air India", "Akasa Air", "SpiceJet", "Star Air")
TripField = Literal["origin", "destination", "date", "nights"]


class Fact(BaseModel):
    value: str | int | float | bool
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
    # max_stops, max_fare (all people), max_night, stars, min_rating, wifi
    must: dict[str, Fact] = Field(default_factory=dict)
    avoid: dict[str, Fact] = Field(default_factory=dict)  # "airlines"
    prefer: list[Fact] = Field(default_factory=list)  # "near the beach"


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
    for amount, quote, a_night in price_limits(message, "INR"):
        if a_night or (trip.hotel and not trip.flight):
            trip.must["max_night"] = fact(amount, quote)
        elif trip.hotel:
            trip.budget_inr = fact(amount, quote)
        else:
            trip.must["max_fare"] = fact(amount, quote)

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


def missing(trip: Trip) -> TripField | None:
    """The first field that a search needs and the trip does not have."""
    if not trip.destination:
        return "destination"
    if trip.flight or not trip.hotel:
        if not trip.origin:
            return "origin"
        if trip.origin.value == trip.destination.value:
            return "destination"
    if not trip.date_from:
        return "date"
    if trip.nights is None and trip.hotel or trip.nights and not trip.nights.value:
        return "nights"
    return None
