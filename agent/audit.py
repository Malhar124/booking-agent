"""Does a reply say only what is known? Code reads the finished text, whoever wrote it.

Three checks: each amount, date, time and number is a fact or was calculated from facts; each name
is in the facts or in the words of the user; and each wish that is not met or not checked is stated.
shortcut: English text, and numbers in digits: "three nights" is not read. A true amount in the
wrong place, the price of the hotel for the flight, is not found: a model that writes text needs
that check first. A name is a word with a capital that is not in WORDS, so a new template can need
a new word there: it is refused until then.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from agent.cities import known_city
from agent.dates import MONTHS, WEEKDAYS, month_days
from agent.money import digits
from agent.travel import Offer
from agent.trip import Trip
from agent.verify import Plan, after, hotel_tax, total

SITES = ("Aviasales", "Google Flights", "Google Hotels", "Booking.com", "IRCTC")
# Words that can have a capital and are no name.
WORDS = {*MONTHS, *WEEKDAYS} | set(
    "a an and at back because but cannot class did economy business premium first flight flights "
    "found for from hotel hotels i if in it its live no nothing on only one please plan price that "
    "the there they this to total we wi-fi with you your adult nonstop not another each all".split()
)
NO = re.compile(r"\b(?:no|not|nothing|cannot|without)\b|n't", re.I)
MONEY = re.compile(
    r"(?:₹|\brs\.?|\binr\b)\s*(?P<a>\d[\d,]*(?:\.\d+)?)"
    r"|(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?:₹|rupees?\b|rs\b|inr\b|/-)",
    re.I,
)
TIME = re.compile(r"\b(\d{1,2}):(\d\d)\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
NAME = re.compile(r"\b[A-Z][\w'’-]*")


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


class Known:
    """The values that a reply about this plan may have."""

    def __init__(self, trip: Trip, plan: Plan) -> None:
        self.money: set[float] = {float(n) for n in plan.limits}
        self.counts: set[float] = {float(trip.travellers), float(trip.rooms)}
        self.days: set[tuple[int, int]] = set()
        self.times: set[str] = set()
        self.names: set[str] = {*SITES, *(link.site for link in plan.links)}
        self._trip(trip)
        for offer in (plan.flight, plan.hotel):
            if offer:
                self._offer(offer)
        # Calculated again: a wrong total in the plan is not a fact.
        cost = total(trip, plan.flight, plan.hotel)
        tax = hotel_tax(trip, plan.hotel)
        self.money |= {float(n) for n in (tax, cost) if n is not None}
        if cost is not None and trip.budget_inr:
            self.money.add(float(cost - int(trip.budget_inr.value)))

    def _day(self, iso: str) -> None:
        self.days.add((int(iso[5:7]), int(iso[8:10])))

    def _name(self, name: str) -> None:
        self.names.add(name)
        if known := known_city(name):
            self.names.add(known[1])

    def _trip(self, trip: Trip) -> None:
        for key, fact in {**dict(trip), **trip.must}.items():
            value = getattr(fact, "value", None)
            if value is None or isinstance(value, bool):
                continue
            if key in ("budget_inr", "max_fare", "max_night"):
                self.money.add(float(value))
            elif key in ("date_from", "date_to"):
                self._day(str(value))
            elif key in ("leave_after", "leave_before"):
                self.times.add(str(value))
            elif isinstance(value, int | float):
                self.counts.add(float(value))
            else:
                self._name(str(value))
        for name in trip.avoided:
            self._name(name)
        for wish in trip.prefer:  # in the words of the user, with its names and numbers
            self.names.add(str(wish.value))

    def _offer(self, offer: Offer) -> None:
        option = offer.option
        self.counts |= {float(n) for n in (offer.nights, offer.stops, offer.stars) if n is not None}
        for key in ("price", "price_per_night"):
            self.money |= _numbers(option.get(key, "").split(" for ")[0])
        if offer.price is not None:
            self.money.add(float(offer.price))
        for key in ("rating", "number_stops", "return_stops"):
            self.counts |= _numbers(option.get(key, ""))
        for key in ("outbound_departure_time", "inbound_departure_time"):
            self.times.add(option.get(key, ""))
        self._day(offer.day)
        self._day(after(offer.day, offer.nights))
        for key in ("hotel_name", "site", "origin_airport", "destination_airport"):
            self.names.add(option.get(key, ""))
        self.names |= {*offer.airlines, *option.get("airlines", "").split(" / "), offer.seller}


def _facts(text: str, known: Known) -> Iterator[str]:
    """What the text says and no fact proves."""
    rest = text
    # The longest name first: "Goa" is also in "Goa Beach Resort", and a name can have a number.
    for name in sorted(filter(None, known.names), key=len, reverse=True):
        rest = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "·", rest, flags=re.I)
    for name in NAME.findall(rest):
        if name.lower() not in WORDS:
            yield f"the name {name}"
    rest = digits(rest.lower())
    for m in MONEY.finditer(rest):
        if float((m["a"] or m["b"]).replace(",", "")) not in known.money:
            yield f"the amount {m[0].strip()}"
    rest = MONEY.sub("·", rest)
    for day, said in month_days(rest).items():
        if day not in known.days:
            yield f"the date {said}"
        rest = rest.replace(said, "·")
    for m in TIME.finditer(rest):
        if f"{int(m[1]):02}:{m[2]}" not in known.times:
            yield f"the time {m[0]}"
    for n in sorted(_numbers(TIME.sub("·", rest)) - known.counts):
        yield f"the number {n:g}"


def _wishes(text: str, plan: Plan) -> Iterator[str]:
    sentences = re.split(r"(?<=[.?!])\s|\n", text)
    for c in plan.checks:
        if c.result == "met":
            continue
        wish = c.wish.removeprefix("a ") if c.wish in ("a flight", "a hotel") else c.wish
        said = [s for s in sentences if re.search(rf"(?<!\w){re.escape(wish)}(?!\w)", s, re.I)]
        if not any(NO.search(s) for s in said):
            yield f"it does not say that this is {c.result}: {c.wish}"
        elif wish == c.wish and not all(NO.search(s) for s in said):
            yield f"it says that this is met: {c.wish}"


def check(text: str, trip: Trip, plan: Plan) -> list[str]:
    """What is wrong with this reply about the plan. Empty: each claim has a source."""
    return [*_facts(text, Known(trip, plan)), *_wishes(text, plan)]
