"""Is a plan right? Code decides it: each wish of the trip against the facts of the two offers, and
the sum of the prices. The planner, a script or a model, has no say in it."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

from pydantic import BaseModel, Field

from agent import india
from agent.dates import say_date
from agent.money import money
from agent.travel import BEFORE_TAXES, Check, Offer, Sellers, name_wish, offers_wish
from agent.trip import Trip, TripField

BACK_STOPS = "the stops on the way back"  # Google Flights does not say them


class Link(BaseModel):
    site: str
    url: str


class Line(BaseModel):
    """One line of the calculation of the total."""

    text: str
    amount: int


class Plan(BaseModel):
    """What the user gets. `ask`: a question comes first, and there is no plan yet."""

    text: str  # all of it in words
    lead: str = ""  # the limits that this plan does not meet
    notes: list[str] = Field(default_factory=list)  # by how much, and why a part is missing
    links: list[Link] = Field(default_factory=list)  # the same search on a site, for such a part
    ask: TripField | None = None
    flight: Offer | None = None
    hotel: Offer | None = None
    total: int | None = None  # for all people, with `tax`
    # The hotel tax in `total` that code added: an estimate. None: the price may have it, or no rate
    # is known.
    tax: int | None = None
    lines: list[Line] = Field(default_factory=list)  # they add up to `total`
    label: str = ""  # "Best overall", "Cheapest"
    others: list[Plan] = Field(default_factory=list)  # at most two, each with its label
    trades: list[str] = Field(default_factory=list)  # what one change of the plan costs or saves
    ways: list[str] = Field(default_factory=list)  # when no plan fits: what would fit
    news: str = ""  # what the live price is, after the user asked for it
    sellers: Sellers | None = None  # after the user asked for them
    checked: list[str] = Field(default_factory=list)  # the sources that answered
    unchecked: list[str] = Field(default_factory=list)  # where the app did not look
    limits: list[int] = Field(default_factory=list)  # price limits of the searches, for the audit
    tips: list[str] = Field(default_factory=list)  # holidays and trains: not about the offers
    checks: list[Check] = Field(default_factory=list)

    @property
    def price(self) -> int | None:
        """What a cheaper plan must beat: the total, or the price of its only part (one night)."""
        if self.flight and self.hotel:
            return self.total
        part = self.flight or self.hotel
        return part.price if part else None

    @property
    def missed(self) -> list[str]:
        return [c.wish for c in self.checks if c.result == "not met"]


def rupees(n: float) -> str:
    return money(n, "INR")


def after(day: str, nights: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=nights)).isoformat()


def say(day: str) -> str:
    return say_date(date.fromisoformat(day))


def hotel_tax(trip: Trip, hotel: Offer | None) -> int | None:
    """The GST for all rooms and nights, when the source gives a price before taxes. None: nothing
    to add, or no rate is known."""
    if not hotel or not hotel.price or not _before_taxes(hotel):
        return None
    if not trip.destination or not india.is_in_india(str(trip.destination.value)):
        return None
    tax = india.room_tax(hotel.price, hotel.day)
    return None if tax is None else tax * trip.rooms * hotel.nights


def total(trip: Trip, flight: Offer | None, hotel: Offer | None) -> int | None:
    """The flights of all people, and the rooms for all nights with their tax, when the trip wants
    them. None: a part has no price."""
    fare = rooms = 0
    if trip.wants_flight:
        if not flight or not flight.price:
            return None
        fare = flight.price
    if trip.hotel:
        if not hotel or not hotel.price:
            return None
        rooms = hotel.price * trip.rooms * hotel.nights + (hotel_tax(trip, hotel) or 0)
    return fare + rooms


def lines_of(trip: Trip, flight: Offer | None, hotel: Offer | None) -> list[Line]:
    """How the total is calculated."""
    out = []
    if flight and flight.price:
        n = trip.travellers
        out.append(Line(text=f"Flight, {n} traveller{'s' * (n > 1)}", amount=flight.price))
    if hotel and hotel.price:
        n = trip.rooms
        rooms = f" x {n} rooms" if n > 1 else ""
        text = f"Hotel, {rupees(hotel.price)} x {hotel.nights} night{'s' * (hotel.nights > 1)}"
        out.append(Line(text=text + rooms, amount=hotel.price * n * hotel.nights))
    if tax := hotel_tax(trip, hotel):
        out.append(Line(text="Hotel tax, an estimate", amount=tax))
    return out


def verify(trip: Trip, flight: Offer | None, hotel: Offer | None) -> list[Check]:
    """Each wish once: met when the data proves it, not met when the data disproves it, and not
    checked when the source does not say."""
    out: dict[str, Check] = {}
    for check in [*_flight(trip, flight), *_hotel(trip, hotel), *_budget(trip, flight, hotel)]:
        out.setdefault(check.wish, check)
    return list(out.values())


def _is(wish: str, met: bool | None) -> Check:
    return Check(wish=wish, result="not checked" if met is None else "met" if met else "not met")


def _flight(trip: Trip, offer: Offer | None) -> Iterator[Check]:
    if not trip.wants_flight:
        return
    if not offer:
        yield _is("a flight", False)
        return
    must = trip.must
    if trip.date_from and trip.date_to:
        first, last = str(trip.date_from.value), str(trip.date_to.value)
        if not first <= offer.day <= last:
            days = f"on {say(first)}" if first == last else f"from {say(first)} to {say(last)}"
            yield _is(f"a flight {days}", False)
    if (nights := trip.nights and int(trip.nights.value)) and nights != offer.nights:
        yield _is(f"{nights} nights", False)
    if "max_stops" in must:
        stops = int(must["max_stops"].value)
        yield _is(name_wish("number_stops", str(stops), "INR"), offer.stops <= stops)
    if "cabin" in must:
        cabin = str(must["cabin"].value)
        wish = name_wish("seating_class", cabin, "INR")
        # The lowest price names no cabin, and it is for the cheapest one.
        yield _is(wish, None if wish in offer.open else cabin in ("Economy", offer.cabin))
    if "leave_after" in must:
        at = str(must["leave_after"].value)
        yield _is(f"a flight that leaves after {at}", offer.time >= at)
    if "leave_before" in must:
        at = str(must["leave_before"].value)
        yield _is(f"a flight that leaves before {at}", offer.time <= at)
    if "max_fare" in must and offer.price is not None:
        limit = int(must["max_fare"].value)
        yield _is(name_wish("max_price", str(limit), "INR"), offer.price <= limit)
    for name in trip.avoided:
        yield _is(f"not {name}", name not in offer.airlines)
    for wish in offer.open:
        if wish != BACK_STOPS or "max_stops" in must:
            yield _is(wish, None)
    if not trip.hotel:  # no source checks a free wish about a flight
        yield from (_is(str(f.value), None) for f in trip.prefer)


def _hotel(trip: Trip, offer: Offer | None) -> Iterator[Check]:
    if not trip.hotel:
        return
    if not offer:
        yield _is("a hotel", False)
        return
    must = trip.must
    if offer.price and not _before_taxes(offer):
        yield _is("the hotel tax in the price", None)  # the source does not say it
    if "stars" in must:
        stars = int(must["stars"].value)
        met = None if offer.stars is None else offer.stars >= stars
        yield _is(name_wish("star_rating", str(stars), "INR"), met)
    if "min_rating" in must:
        least = float(must["min_rating"].value)
        rated = None if offer.rating is None else offer.rating >= least
        yield _is(f"rated {least:g} or better", rated)
    if "wifi" in must:
        yield _is("Wi-Fi", offers_wish(offer.amenities, "wifi") or None)
    if "max_night" in must and offer.price is not None:
        limit = int(must["max_night"].value)
        wish = name_wish("max_price", str(limit), "INR") + " a night" + _net(offer)
        yield _is(wish, offer.price <= limit)
    for fact in trip.prefer:  # a list of amenities is not complete, so it cannot disprove a wish
        yield _is(str(fact.value), offers_wish(offer.amenities, str(fact.value)) or None)


def _before_taxes(hotel: Offer) -> bool:
    return hotel.option.get("price_per_night", "").endswith(BEFORE_TAXES)


def _net(hotel: Offer) -> str:
    return BEFORE_TAXES if _before_taxes(hotel) else ""


def _total_net(trip: Trip, hotel: Offer | None) -> str:
    """ " before taxes" when the total has no hotel tax."""
    return _net(hotel) if hotel and hotel_tax(trip, hotel) is None else ""


def _budget(trip: Trip, flight: Offer | None, hotel: Offer | None) -> Iterator[Check]:
    if trip.budget_inr and (flight or hotel):
        most, cost = int(trip.budget_inr.value), total(trip, flight, hotel)
        net = _total_net(trip, hotel)
        yield _is(f"a total of at most {rupees(most)}{net}", None if cost is None else cost <= most)


def make_plan(
    trip: Trip,
    flight: Offer | None,
    hotel: Offer | None,
    notes: list[str],
    links: dict[str, Link] | None = None,
) -> Plan:
    """The checked plan in words. `notes`: why a search gave nothing. `links`: the same search on
    the site, by "flight" and "hotel"."""
    plan = Plan(text="", flight=flight, hotel=hotel, checks=verify(trip, flight, hotel))
    cost = total(trip, flight, hotel)
    plan.tax = hotel_tax(trip, hotel)
    # For a flight alone, its price says it.
    plan.total = cost if hotel and (flight or not trip.wants_flight) else None
    plan.lines = lines_of(trip, flight, hotel) if plan.total is not None else []
    lost = {"flight": trip.wants_flight and not flight, "hotel": bool(trip.hotel) and not hotel}
    lines = []
    if flight or hotel:
        lead = [f"I found no {kind} with a price." for kind, is_lost in lost.items() if is_lost]
        if broken := [w for w in plan.missed if not lost.get(w.removeprefix("a "))]:
            lead.append(f"No plan that I found has {' and '.join(broken)}.")
        plan.lead = " ".join(lead)
        lines += lead
    if flight:
        back = f", back on {say(after(flight.day, flight.nights))}" if flight.nights else ""
        tickets = f" ({flight.option['tickets']})" if "tickets" in flight.option else ""
        people = f" for {trip.travellers} people" if trip.travellers > 1 else ""
        lines.append(
            f"Flight on {say(flight.day)}{back}: {flight.option['airlines']}{tickets}, "
            f"{rupees(flight.price or 0)}{people}."
        )
    if hotel:
        rooms = f", {trip.rooms} rooms" if trip.rooms > 1 else ""
        nights = f"{hotel.nights} night{'s' if hotel.nights > 1 else ''}"
        price = hotel.option.get("price_per_night", "no price")
        lines.append(
            f"Hotel from {say(hotel.day)}, {nights}{rooms}: {hotel.option['hotel_name']}, "
            f"{price}, for a night."
        )
    if plan.total is not None and hotel:
        net = f"{BEFORE_TAXES} of the hotel" if _total_net(trip, hotel) else ""
        net = f", with about {rupees(plan.tax)} hotel tax" if plan.tax is not None else net
        lines.append(f"In total: {rupees(plan.total)}{net}.")
    if trip.budget_inr and cost is not None and (over := cost - int(trip.budget_inr.value)) > 0:
        plan.notes.append(f"That is {rupees(over)} more than your budget.")
        lines += plan.notes
    if open_ := [c.wish for c in plan.checks if c.result == "not checked"]:
        lines.append(f"I could not check: {', '.join(open_)}.")
    if any(lost.values()):
        plan.notes += dict.fromkeys(notes)
        lines += dict.fromkeys(notes)
        plan.links = [link for kind, link in (links or {}).items() if lost[kind]]
    plan.text = "\n".join(lines) or "I found nothing for this trip."
    return plan
