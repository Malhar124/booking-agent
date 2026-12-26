"""Plan a trip with a fixed script: no model decides a step.

It compares the free prices for the cheapest day, then finds a hotel for the rest of the budget. It
is the baseline that the planning agent must beat, and its fallback when the model does not answer.
One run costs at most 45 credits: one paid flight search (15) and three hotel searches (30).
"""

from __future__ import annotations

from statistics import median

from agent import india
from agent.tools import Stopped, Tools
from agent.travel import Offer
from agent.trip import Trip, TripField, missing
from agent.verify import Plan, total, verify

QUESTIONS: dict[TripField, str] = {
    "origin": "Which city do you leave from?",
    "destination": "Which city do you want to go to?",
    "date": "Which day, or which month, do you want to leave?",
    "nights": "How many nights do you stay?",
}
ANY_STOPS = 3


def best_hotel(trip: Trip, offers: list[Offer], limited: bool) -> Offer | None:
    """The best rated hotel of those that meet the most wishes. With no price limit, only the
    cheaper half counts: the user did not ask for luxury."""
    if not limited and (prices := [o.price for o in offers if o.price]):
        offers = [o for o in offers if o.price and o.price <= median(prices)]

    def rank(offer: Offer) -> tuple[int, float, int]:
        met = sum(c.result == "met" for c in verify(trip, None, offer))
        return met, offer.rating or 0, -(offer.price or 10**9)

    return max(offers, key=rank, default=None)


class Script:
    """One run for one trip."""

    def __init__(self, tools: Tools) -> None:
        self.tools, self.trip = tools, tools.trip
        self.searched = False  # whether the one flight search that can cost credits has run
        self.flight: Offer | None = None
        self.hotel: Offer | None = None

    async def run(self) -> Plan:
        if ask := missing(self.trip):
            return Plan(text=QUESTIONS[ask], ask=ask)
        try:
            await self._search()
        except Stopped:
            pass  # the plan has what is there
        return self.tools.plan(self.flight, self.hotel)

    async def _search(self) -> None:
        t, trip = self.tools, self.trip
        day = t.window[0]
        if trip.wants_flight:
            await self._flight()
            day = self.flight.day if self.flight else t.best_day
        if not trip.hotel:
            return
        fare = (self.flight.price or 0) if self.flight else 0
        await self._hotel(day, fare)
        if trip.budget_inr and self.flight and self.hotel and self.hotel.price:
            stay = (total(trip, self.flight, self.hotel) or 0) - fare
            left = int(trip.budget_inr.value) - stay
            if fare > left:  # not all prices are free: a paid search can find a lower one
                self.flight = await self._one_day(day, left) or self.flight

    async def _flight(self) -> None:
        """The cheapest day and its flight. When no flight is within a limit, the nearest one, and
        the checks say so."""
        t, limit = self.tools, self.tools.must("max_fare")
        if not limit and not self.trip.hotel and self.trip.budget_inr:
            limit = int(self.trip.budget_inr.value)
        self.flight = next(iter(await t.scan()), None)
        day = self.flight.day if self.flight else t.best_day
        if not self.flight or (limit and (self.flight.price or 0) > limit):
            self.flight = await self._one_day(day, limit) or self.flight
        if not self.flight and limit:
            self.flight = await self._one_day(day, None)
        if not self.flight and "max_stops" in self.trip.must:
            self.flight = next(iter(await t.scan(max_stops=ANY_STOPS)), None)
            self.flight = self.flight or await self._one_day(t.best_day, None, ANY_STOPS)

    async def _one_day(
        self, day: str, limit: int | None, max_stops: int | None = None
    ) -> Offer | None:
        """The search for one day. Only the first one can cost credits, and the others use it."""
        if limit is not None and limit <= 0:
            return None
        free, self.searched = self.searched, True
        offers = await self.tools.flights(day, max_stops=max_stops, max_fare=limit, free=free)
        return next(iter(offers), None)

    async def _hotel(self, day: str, fare: int) -> None:
        """The best hotel within the limits. With none, the cheapest one over the price limit, then
        one of another class."""
        t, trip = self.tools, self.trip
        limit = t.must("max_night")
        if trip.budget_inr:
            left = max(int(trip.budget_inr.value) - fare, 0) // (t.nights * trip.rooms)
            if trip.destination and india.is_in_india(str(trip.destination.value)):
                left = india.before_tax(left, day)  # the source filters on the price before tax
            limit = min(left, limit) if limit else left
        if limit:
            self.hotel = best_hotel(trip, await t.hotels(day, max_price=limit), limited=True)
        if not self.hotel:
            offers = await t.hotels(day, cheapest=limit is not None)
            self.hotel = offers[0] if offers and limit is not None else None
            self.hotel = self.hotel or best_hotel(trip, offers, limited=False)
        if not self.hotel and "stars" in trip.must:
            offers = await t.hotels(day, stars=0, cheapest=limit is not None)
            self.hotel = next(iter(offers), None)
