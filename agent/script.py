"""Plan a trip with a fixed script: no model decides a step.

It collects the free flight prices of all days that the user accepts, and the hotels for up to three
of these days. Then agent/solver.py chooses the plan. It is the baseline that a planning agent must
beat, and its fallback when the model does not answer. One run costs at most 45 credits: one paid
flight search (15) and three hotel searches (30).
"""

from __future__ import annotations

from agent import india
from agent.solver import fewer_nights, pairs, shortlist
from agent.tools import Stopped, Tools
from agent.travel import Offer
from agent.trip import TripField, missing
from agent.verify import Plan, rupees, say

QUESTIONS: dict[TripField, str] = {
    "origin": "Which city do you leave from?",
    "destination": "Which city do you want to go to?",
    "date": "Which day, or which month, do you want to leave?",
    "nights": "How many nights do you stay?",
}
ANY_STOPS = 3
FEWER = 3  # how many nights less the app tries, when nothing fits the budget


class Script:
    """One run for one trip."""

    def __init__(self, tools: Tools) -> None:
        self.tools, self.trip = tools, tools.trip
        self.searched = False  # whether the one flight search that can cost credits has run
        self.flights: list[Offer] = []
        self.hotels: list[Offer] = []
        self.shorter = ""  # what fewer nights cost, when nothing fits the budget

    async def run(self) -> Plan:
        if ask := missing(self.trip):
            return Plan(text=QUESTIONS[ask], ask=ask)
        try:
            await self._search()
        except Stopped:
            pass  # the plan has what is there
        plan = self.tools.plan(self.flights, self.hotels)
        plan.ways += [self.shorter] if self.shorter else []
        return plan

    async def _search(self) -> None:
        t, trip = self.tools, self.trip
        if trip.wants_flight:
            await self._find_flights()
        if not trip.hotel:
            return
        days = sorted(shortlist(trip, self.flights), key=self._fare)
        for day in days or [t.best_day or t.window[0]]:
            if not await self._find_hotels(day):
                break  # the next days have a dearer flight, so less is left for a hotel
        if self._fits() or not (self.flights and self.hotels and trip.budget_inr):
            return
        # Not all prices are free: a paid search can find a lower one.
        self.flights += await self._one_day(self.flights[0].day, None)
        if not self._fits():
            await self._fewer_nights()

    def _fare(self, day: str) -> int:
        """The lowest flight price of a day."""
        return min((f.price or 0 for f in self.flights if f.day == day), default=0)

    def _fits(self) -> bool:
        return any(not p.broken for p in pairs(self.trip, self.flights, self.hotels))

    async def _find_flights(self) -> None:
        """All free prices. When none is within the limits, also one paid search, and then flights
        with more stops: the checks say so."""
        t = self.tools
        self.flights = await t.scan()
        if not self.flights or not any(
            not p.broken
            for p in pairs(self.trip.model_copy(update={"hotel": None}), self.flights, [])
        ):
            day = self.flights[0].day if self.flights else t.best_day
            self.flights += await self._one_day(day, None)
        if not self.flights and "max_stops" in self.trip.must:
            self.flights = await t.scan(max_stops=ANY_STOPS)
            self.flights = self.flights or await self._one_day(t.best_day, ANY_STOPS)

    async def _one_day(self, day: str, max_stops: int | None) -> list[Offer]:
        """The search for one day. Only the first one can cost credits, and the others use it."""
        free, self.searched = self.searched, True
        return await self.tools.flights(day, max_stops=max_stops, free=free)

    async def _find_hotels(self, day: str) -> bool:
        """The hotels of one day within the limits. With none, the cheapest ones with no limit, and
        False."""
        t, trip = self.tools, self.trip
        limit = t.must("max_night")
        if trip.budget_inr:
            left = max(int(trip.budget_inr.value) - self._fare(day), 0) // (t.nights * trip.rooms)
            if trip.destination and india.is_in_india(str(trip.destination.value)):
                left = india.before_tax(left, day)  # the source filters on the price before tax
            limit = min(left, limit) if limit is not None else left
        found = [] if limit == 0 else await t.hotels(day, max_price=limit)
        self.hotels += found
        if not found and not self.hotels:
            wide = await t.hotels(day, wide=True)
            # The source did not name them for the wanted class, so "not checked" says too little.
            known = [h for h in wide if h.stars is not None or "stars" not in trip.must]
            self.hotels += known or wide
        return bool(found)

    async def _fewer_nights(self) -> None:
        """The free prices for a shorter trip, one night less at a time."""
        t = self.tools
        for nights in range(t.nights - 1, max(t.nights - 1 - FEWER, 0), -1):
            flights = await t.scan(nights)
            if text := fewer_nights(self.trip, flights, self.hotels, nights):
                self.shorter = text
                return


async def check_live(
    tools: Tools, plan: Plan, chosen: Offer, pool: list[Offer]
) -> tuple[Plan, list[Offer]]:
    """Ask for the price of `chosen` now, then compare all offers of the last run again: the plan,
    and the offers with the live prices in place of the old ones."""
    found, why = await tools.live(chosen)
    people = f" for {chosen.people} people" if chosen.people > 1 else ""
    ways = ", both ways" if chosen.nights else ""
    name = f"{chosen.option['airlines'].split(' / ')[0]} at {chosen.time} on {say(chosen.day)}"
    old = rupees(chosen.price or 0)
    if not found:
        plan = plan.model_copy(update={"news": f"{why} The price is still the old one."})
        tools.name_sources(plan)
        return plan, pool

    def same(o: Offer) -> bool:
        return o.kind == "flight" and (o.day, o.nights, o.time) == key and _same(o, chosen)

    key = chosen.day, chosen.nights, chosen.time
    now = min((o for o in found if same(o)), key=lambda o: o.price or 0, default=None)
    if now:
        told = f"{name} costs {rupees(now.price or 0)} now{people}{ways}"
        told += ", with a return flight that you choose there" if chosen.nights else ""
        news = f"{told}. The price before was {old}."
        pool = [o for o in pool if not same(o)]
    else:
        lowest = rupees(min(o.price or 0 for o in found))
        news = f"Google Flights does not show {name}. Its lowest price that day is "
        news += f"{lowest}{people}{ways}."
    # An older live answer for these days is replaced.
    days = chosen.day, chosen.nights
    pool = [o for o in pool if o.source != "Google Flights" or (o.day, o.nights) != days] + found
    flights = [o for o in pool if o.kind == "flight"]
    new = tools.plan(flights, [o for o in pool if o.kind == "hotel"])
    new.news = news
    return new, pool


def _same(a: Offer, b: Offer) -> bool:
    """The first airline is the same. One source can write a longer name than the other."""
    x, y = (o.airlines[0].lower().removesuffix(" airlines") if o.airlines else "" for o in (a, b))
    return x == y
