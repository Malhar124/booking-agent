"""What the agent tries next when a search finds nothing, and what one topic of a trip takes from
the others. Plain data in, plain data out: agent/core.py runs the steps."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from agent import sgd
from agent.dates import say_date, to_count, to_date

Args = dict[str, str]
STEPS = 4  # searches in one turn, the first one included
PAID_STEPS = 2  # a changed hotel search costs credits; a changed flight search is free
# The wishes that can leave a search empty, in the order in which the rules give them up.
FILTERS = {
    "max_price": "the price limit",
    "number_stops": "the limit on stops",
    "airlines": "the airline",
    "star_rating": "the stars",
    "has_wifi": "Wi-Fi",
    "price_range": "the price range",
    "has_live_music": "live music",
    "serves_alcohol": "the wish about alcohol",
}


@dataclass
class Try:
    """A changed search: without some wishes, with other values, or on the days near the date."""

    without: tuple[str, ...] = ()
    other_days: bool = False
    instead: Args = field(default_factory=dict)

    def apply(self, args: Args) -> Args:
        return {k: v for k, v in args.items() if k not in self.without} | self.instead

    @property
    def label(self) -> str:
        """What is different, for the user: "without the stars, on other days"."""
        names = " and ".join(FILTERS[k] for k in self.without)
        days = "on other days" if self.other_days else ""
        return ", ".join(p for p in (f"without {names}" if names else "", days) if p)


def tries(intent: str, args: Args) -> list[Try]:
    """The changed searches that keep the most wishes come first."""
    set_ = [k for k in FILTERS if args.get(k, sgd.DONTCARE) != sgd.DONTCARE]
    flight = "Flight" in intent
    out = [Try((k,)) for k in set_]
    if flight:
        out.append(Try(other_days=True))
    if len(set_) > 1:
        out.append(Try(tuple(set_)))
    if flight and set_:
        out.append(Try(tuple(set_), other_days=True))
    return out


def amount(option: Args, people: int = 1) -> int | None:
    """The price of an option in whole units of its currency: of a flight for all travellers, of
    a hotel for a night."""
    said = option.get("price") or option.get("price_per_night") or ""
    m = re.search(r"\d[\d,]*", said)
    if not m:
        return None
    return int(m[0].replace(",", "")) * (people if "for 1 adult" in said else 1)


def _nights(flight: Args) -> str:
    """The nights of a round trip."""
    today = date.today()
    ends = [to_date(flight.get(k, ""), today) for k in ("departure_date", "return_date")]
    if not (ends[0] and ends[1]):
        return ""
    nights = (date.fromisoformat(ends[1]) - date.fromisoformat(ends[0])).days
    return str(nights) if nights > 0 else ""


def _home(hotel: Args) -> str:
    """The day after the last night of a stay."""
    start = to_date(hotel.get("check_in_date", ""), date.today())
    nights = to_count(hotel.get("number_of_days", ""))
    if not (start and nights):
        return ""
    return say_date(date.fromisoformat(start) + timedelta(days=nights))


def borrow(
    domain: sgd.Domain,
    slots: dict[str, Args],
    budget: int | None = None,
    fare: int | None = None,
) -> Args:
    """What the user said about another part of the same trip and not about this one. It is read
    at each use and never stored, so a changed flight date also moves the hotel."""
    flight, hotel, food = (slots.get(d, {}) for d in ("flight", "hotel", "restaurant"))
    own = slots.get(domain, {})
    sources: dict[sgd.Domain, dict[str, list[str | None]]] = {
        "flight": {
            "destination_city": [hotel.get("destination"), food.get("city")],
            "departure_date": [hotel.get("check_in_date"), food.get("date")],
            "return_date": [_home(hotel)],
            "passengers": [food.get("party_size")],
        },
        "hotel": {
            "destination": [flight.get("destination_city"), food.get("city")],
            "check_in_date": [flight.get("departure_date"), food.get("date")],
            "number_of_days": [_nights(flight)],
        },
        "restaurant": {
            "city": [hotel.get("destination"), flight.get("destination_city")],
            "date": [hotel.get("check_in_date"), flight.get("departure_date")],
            "party_size": [flight.get("passengers")],
        },
    }
    out: Args = {}
    for slot, values in sources[domain].items():
        value = next((v for v in values if v and v != sgd.DONTCARE), None)
        if value and slot not in own:
            out[slot] = value
    if budget and "max_price" not in own:
        if domain == "flight":
            out["max_price"] = str(budget)
        nights = to_count((out | own).get("number_of_days", "")) if domain == "hotel" else None
        if nights and (left := (budget - (fare or 0)) // nights) > 0:
            out["max_price"] = str(left)
    return out
