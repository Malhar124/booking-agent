"""What a planner can do in one run: compare days, search, and propose a plan.

The fixed script (agent/script.py) and the model (agent/loop.py) use the same tools. They have the
same limits, and they can propose only offers that a source gave in this run.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any, TypeVar

from agent import india
from agent.cities import AIRPORT_OF, plain
from agent.solver import solve
from agent.travel import (
    AVIASALES,
    CREDITS,
    GOOGLE_FLIGHTS,
    HOTELS,
    Fare,
    Found,
    Offer,
    Scan,
    Sellers,
    Travel,
    stamp,
)
from agent.trip import Trip
from agent.verify import Link, Plan, after, rupees, say

Event = dict[str, Any]
T = TypeVar("T")
CHILDREN = "The prices count each child as an adult. The real price for a child can be different."
RUN_CREDITS = 45  # one flight search and three hotel searches


class Stopped(Exception):
    """The user stopped the run."""


def ignore(event: Event) -> None:
    pass


def weekday(day: str) -> str:
    return f"{date.fromisoformat(day):%A}"


class Tools:
    """One run for one trip."""

    def __init__(
        self,
        travel: Travel,
        trip: Trip,
        emit: Callable[[Event], None] = ignore,  # gets each step when it starts and when it ends
        stop: asyncio.Event | None = None,
    ) -> None:
        self.travel, self.trip, self.emit = travel, trip, emit
        self.stop = stop or asyncio.Event()
        self.offers: dict[str, Offer] = {}  # its ID -> the offer
        self.notes: list[str] = []  # why a search gave nothing
        self.links: dict[str, Link] = {}  # "flight", "hotel" -> the same search on the site
        self.limits: set[int] = set()  # the prices that the searches had as limit
        self.left = RUN_CREDITS
        self.no_hotels = False  # the hotel source does not answer
        self.best_day = ""  # the day to search, when no day has a price for both ways
        self.months: dict[tuple[str, ...], Scan] = {}  # the free prices that this run has read
        self.steps = 0
        self.sources: dict[str, bool] = {}  # each source asked -> whether it answered
        self._silent = ""  # why the source of this step gave no answer

    # --- What the trip says -----------------------------------------------------------------

    @property
    def nights(self) -> int:
        return int(self.trip.nights.value) if self.trip.nights else 0

    @property
    def window(self) -> list[str]:
        """Each day on which the user accepts to leave."""
        assert self.trip.date_from and self.trip.date_to
        first, last = str(self.trip.date_from.value), str(self.trip.date_to.value)
        n = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
        return [after(first, k) for k in range(n)]

    def must(self, name: str) -> int | None:
        return int(self.trip.must[name].value) if name in self.trip.must else None

    # --- The steps --------------------------------------------------------------------------

    async def _step(self, tool: str, doing: str, work: Awaitable[T], told: Callable[[T], str]) -> T:
        """Run one search, and say it before and after. Stop does not wait for the source: a paid
        answer that comes later is kept for the next run (Travel)."""
        if self.stop.is_set():
            asyncio.ensure_future(work).cancel()
            raise Stopped
        self.steps += 1
        self._silent = ""
        step = {"type": "step", "n": self.steps, "tool": tool}
        self.emit(step | {"done": False, "text": doing})
        task, stop = asyncio.ensure_future(work), asyncio.ensure_future(self.stop.wait())
        try:
            await asyncio.wait({task, stop}, return_when=asyncio.FIRST_COMPLETED)
            if not task.done():
                self.emit(step | {"done": True, "text": "Stopped."})
                raise Stopped
            found = task.result()
        finally:
            task.cancel()
            stop.cancel()
        self.emit(step | {"done": True, "text": told(found)})
        return found

    def _keep(self, offers: list[Offer], letter: str) -> list[str]:
        """The IDs of these offers. The same offer has one ID in a run."""
        ids = []
        for offer in offers:
            old = next((i for i, o in self.offers.items() if o.option == offer.option), None)
            ids.append(old or f"{letter}{sum(i[0] == letter for i in self.offers) + 1}")
            self.offers[ids[-1]] = offer
        return ids

    def _early(self, flights: list[Offer]) -> None:
        """Show a first flight while the search for a hotel runs."""
        if flights and self.trip.hotel:
            self.emit({"type": "option", "offer": flights[0].model_dump()})

    def _lost(self, kind: str, found: Found) -> None:
        self._note(found.note)
        self._silent = "" if found.answered else found.note
        if found.link:
            self.links.setdefault(kind, Link(site=found.site, url=found.link))

    def _asked(self, sources: dict[str, bool]) -> None:
        """A source counts as checked when one of its answers was good."""
        for name, answered in sources.items():
            self.sources[name] = answered or self.sources.get(name, False)

    def _note(self, note: str) -> None:
        if note and note not in self.notes:
            self.notes.append(note)

    # --- Flights ----------------------------------------------------------------------------

    async def scan(self, nights: int | None = None, max_stops: int | None = None) -> list[Offer]:
        """The free prices of the days that the user accepts, the cheapest first: one way, or the
        sum of two single tickets."""
        nights = self.nights if nights is None else nights
        window = self.window
        ends = say(window[0]) + (f" to {say(window[-1])}" if len(window) > 1 else "")

        def told(offers: list[Offer]) -> str:
            if not offers:
                return self._silent or "No recent price for these days."
            best = f"{say(offers[0].day)}, {rupees(offers[0].price or 0)}"
            if len(window) == 1:
                return f"Found a recent price for {best}."
            priced = len({o.day for o in offers})
            return f"Compared {len(window)} days, {priced} with a price. The cheapest: {best}."

        work = self._scan(window, nights, max_stops)
        return await self._step("scan_dates", f"Comparing flight prices, {ends}", work, told)

    async def _scan(self, window: list[str], nights: int, max_stops: int | None) -> list[Offer]:
        trip = self.trip
        assert trip.origin and trip.destination
        self.best_day = self.best_day or window[0]
        if trip.must.get("cabin") and trip.must["cabin"].value != "Economy":
            return []  # the free prices are for the cheapest cabin
        stops = self.must("max_stops") if max_stops is None else max_stops
        origin, dest = str(trip.origin.value), str(trip.destination.value)
        outs, route = await self._fares(origin, dest, window, stops, self._leaves())
        homes = dict[str, list[Fare]]()
        if nights:
            backs = [after(d, nights) for d in window]
            homes, _ = await self._fares(dest, origin, backs, stops)
        offers = []
        for day in window:
            for out in outs.get(day, []):
                for home in homes.get(after(day, nights), []) if nights else [None]:
                    offers.append(self._two_tickets(route, day, nights, out, home))
        if outs and not offers:  # the lowest price of one way is the best day to ask for
            self.best_day = min(outs, key=lambda d: outs[d][0].price)
        offers.sort(key=lambda o: (o.price or 0, o.day))
        self._keep(offers, "f")
        self._early(offers)
        return offers

    def _leaves(self) -> tuple[str, str]:
        first, last = (self.trip.must.get(k) for k in ("leave_after", "leave_before"))
        return str(first.value) if first else "00:00", str(last.value) if last else "24:00"

    async def _fares(
        self,
        origin: str,
        dest: str,
        days: list[str],
        stops: int | None,
        leaves: tuple[str, str] = ("00:00", "24:00"),
    ) -> tuple[dict[str, list[Fare]], tuple[str, str]]:
        fares, scan, avoid = dict[str, list[Fare]](), Scan(), self.trip.avoided
        for month in dict.fromkeys(d[:7] for d in days):
            key = (origin, dest, month, str(stops), *leaves, *avoid)
            if key not in self.months:
                self.months[key] = await self.travel.scan_dates(
                    origin, dest, month, stops, avoid, leaves
                )
            scan = self.months[key]
            fares |= scan.days
            self._note(scan.note)
            self._asked(scan.sources)
            self._silent = scan.note or self._silent
        return {d: f for d, f in fares.items() if d in days}, scan.route

    def _two_tickets(
        self, route: tuple[str, str], day: str, nights: int, out: Fare, home: Fare | None
    ) -> Offer:
        """The flight of one day, with the link to the same search on Aviasales."""
        people = self.trip.travellers
        back = after(day, nights) if home else ""
        dates = [d[8:10] + d[5:7] if d else "" for d in (day, back)]
        option = {
            "airlines": out.airline,
            "outbound_departure_time": out.time,
            "origin_airport": out.ends[0],
            "destination_airport": out.ends[1],
            "departure_date": say(day),
            "number_stops": str(out.stops),
        }
        fares = [out, home] if home else [out]
        price, stops, minutes, airlines = out.price, out.stops, out.minutes, [out.airline]
        if home:
            price, stops = price + home.price, max(stops, home.stops)
            minutes = minutes + home.minutes if minutes and home.minutes else None
            option |= {"return_date": say(back), "inbound_departure_time": home.time}
            option |= {"return_stops": str(home.stops), "tickets": "two single tickets"}
            if home.airline != out.airline:
                option["airlines"] += f" / {home.airline}"
                airlines.append(home.airline)
        option["price"] = rupees(price) + (" for 1 adult" if people > 1 else "")
        path = f"/search/{route[0]}{dates[0]}{route[1]}{dates[1]}{people}"
        return Offer(
            kind="flight",
            option=option | {"link": AVIASALES + path, "site": "Aviasales"},
            price=round(price) * people,
            day=day,
            nights=nights if home else 0,
            airlines=airlines,
            stops=stops,
            time=out.time,
            minutes=minutes,
            source="Aviasales",
            seller=" / ".join(dict.fromkeys(f.seller for f in fares if f.seller)),
            found=min((f.found for f in fares if f.found), default=""),
            people=people,
            **stamp(min(f.at for f in fares)),
            open=[f"seats for {people} travellers"] if people > 1 else [],
        )

    async def flights(
        self,
        day: str,
        nights: int | None = None,
        max_stops: int | None = None,
        max_fare: int | None = None,
        free: bool = False,
    ) -> list[Offer]:
        """The flights of one day, the cheapest first. It costs 15 credits when the free source has
        no price. `free`: use only the free source and the paid answers that are kept."""
        trip, nights = self.trip, self.nights if nights is None else nights
        assert trip.origin and trip.destination
        args = {
            "origin_city": str(trip.origin.value),
            "destination_city": str(trip.destination.value),
            "departure_date": day,
            "passengers": str(trip.travellers),
        }
        if nights:
            args["return_date"] = after(day, nights)
        stops = self.must("max_stops") if max_stops is None else max_stops
        if stops is not None:
            args["number_stops"] = str(stops)
        if max_fare is not None:
            args["max_price"] = str(max_fare)
            self.limits.add(max_fare)
        if "cabin" in trip.must:
            args["seating_class"] = str(trip.must["cabin"].value)
        kind = "SearchRoundtripFlights" if nights else "SearchOnewayFlight"
        avoid = {"airlines": list(trip.avoided)}
        free = free or self.left < CREDITS[GOOGLE_FLIGHTS]

        async def work() -> list[Offer]:
            found = await self.travel.search(kind, args, avoid, free=free)
            self.left -= found.credits
            self._asked(found.sources)
            first, last = self._leaves()
            offers = [o for o in found.offers if first <= o.time <= last] or found.offers
            if not offers:
                self._lost("flight", found)
            self._keep(offers, "f")
            self._early(offers)
            return offers

        def told(offers: list[Offer]) -> str:
            if not offers:
                return self._silent or f"No flight found for {say(day)}."
            n = len(offers)
            lowest = rupees(min(o.price or 0 for o in offers))
            return f"Found {n} flight{'s' if n > 1 else ''} on {say(day)}, from {lowest}."

        return await self._step("search_flights", f"Searching flights on {say(day)}", work(), told)

    async def live(self, flight: Offer) -> tuple[list[Offer], str]:
        """All flights of the day of `flight` with their price now, and why there are none. 15
        credits. The limits of the user are not used, so that the flight is found when its price
        went over them: the solver checks them."""
        args = {
            **self._cities(),
            "departure_date": flight.day,
            "passengers": str(self.trip.travellers),
        }
        if flight.nights:
            args["return_date"] = after(flight.day, flight.nights)
        if flight.cabin:
            args["seating_class"] = flight.cabin
        kind = "SearchRoundtripFlights" if flight.nights else "SearchOnewayFlight"

        async def work() -> Found:
            found = await self.travel.search(kind, args, live=True)
            self.left -= found.credits
            self._asked(found.sources)
            self._keep(found.offers, "f")
            return found

        def told(found: Found) -> str:
            n = len(found.offers)
            return f"Google Flights shows {n} flight{'' if n == 1 else 's'}." if n else found.note

        doing = f"Checking live prices on {say(flight.day)}"
        found = await self._step("live_price", doing, work(), told)
        return found.offers, found.note

    async def sellers(self, flight: Offer) -> Sellers:
        async def work() -> Sellers:
            found, spent = await self.travel.sellers(self._cities(), flight)
            self.left -= spent
            return found

        doing = "Asking Google Flights who sells this flight"
        return await self._step("sellers", doing, work(), lambda found: found.note)

    def _cities(self) -> dict[str, str]:
        assert self.trip.origin and self.trip.destination
        return {
            "origin_city": str(self.trip.origin.value),
            "destination_city": str(self.trip.destination.value),
        }

    # --- Hotels -----------------------------------------------------------------------------

    async def hotels(
        self,
        day: str,
        nights: int | None = None,
        max_price: int | None = None,
        wide: bool = False,
    ) -> list[Offer]:
        """Hotels for a stay. 10 credits. `max_price` is for one room and one night. `wide`: with no
        limit of the user, the cheapest first, to say what would fit."""
        trip, must = self.trip, self.trip.must
        assert trip.destination
        if self.no_hotels:
            return []
        if self.left < CREDITS[HOTELS]:
            self._note("This run has no paid searches left.")
            return []
        city, nights = str(trip.destination.value), nights or self.nights
        args = {"destination": city, "check_in_date": day, "number_of_days": str(nights)}
        if trip.rooms > 1:
            args["number_of_rooms"] = str(trip.rooms)
        if (stars := self.must("stars")) and not wide:
            args["star_rating"] = str(stars)
        if "min_rating" in must and not wide:
            args["min_rating"] = str(must["min_rating"].value)
        if "wifi" in must and not wide:
            args["has_wifi"] = "True"
        if max_price is not None:
            args["max_price"] = str(max_price)
            self.limits.add(max_price)

        async def work() -> list[Offer]:
            found = await self.travel.search("SearchHotel", args, cheapest=wide)
            self.left -= found.credits
            self._asked(found.sources)
            if not found.offers:
                self._lost("hotel", found)
                self.no_hotels = not found.answered  # the source failed: do not ask it again
            self._keep(found.offers, "h")
            return found.offers

        def told(offers: list[Offer]) -> str:
            under = f" under {rupees(max_price)} a night" if max_price is not None else ""
            if not offers:
                return self._silent or f"No hotel found in {city}{under}."
            prices = [o.price for o in offers if o.price]
            lowest = f", from {rupees(min(prices))} a night" if prices else ""
            return f"Found {len(offers)} hotel{'s' if len(offers) > 1 else ''} in {city}{lowest}."

        stay = f"{nights} night{'s' if nights > 1 else ''} from {say(day)}"
        return await self._step(
            "search_hotels", f"Searching hotels in {city}, {stay}", work(), told
        )

    # --- The plan ---------------------------------------------------------------------------

    def plan(self, flights: list[Offer], hotels: list[Offer]) -> Plan:
        """The best plan of these offers, with the others and the trade-offs."""
        got = solve(self.trip, flights, hotels, self.notes, self.links)
        for plan in (got.best, *got.others):
            plan.limits = sorted(self.limits)
            self.name_sources(plan)
            part = plan.flight or plan.hotel
            plan.tips = self._airports() + (self._tips(part.day) if part else [])
        got.best.others, got.best.trades, got.best.ways = got.others, got.trades, got.ways
        return got.best

    def name_sources(self, plan: Plan) -> None:
        """Where the app looked, and where it did not. Two sources are not the whole market."""
        sites = ["airline sites"] if self.trip.wants_flight else []
        sites += ["hotel sites"] if self.trip.hotel else []
        plan.checked = [name for name, answered in self.sources.items() if answered]
        silent = [name for name, answered in self.sources.items() if not answered]
        plan.unchecked = [*silent, *sites, "the MakeMyTrip site"]

    def _airports(self) -> list[str]:
        """Where the flight goes for a town with no airport."""
        ends = [str(f.value) for f in (self.trip.origin, self.trip.destination) if f]
        if not self.trip.wants_flight:
            return []
        return [
            f"The flight for {end} goes to {AIRPORT_OF[plain(end)][1]}."
            for end in ends
            if plain(end) in AIRPORT_OF
        ]

    def _tips(self, day: str) -> list[str]:
        """What a traveller in India wants to know about the days, and that code can prove."""
        trip, tips = self.trip, list[str]()
        if trip.children:
            tips.append(CHILDREN)
        for at in [after(day, n) for n in range(self.nights + 1)]:
            if name := india.holiday(at):
                tips.append(f"{say(at)} is a holiday: {name}.")
        if trip.date_from and trip.date_to and trip.date_from.value != trip.date_to.value:
            first, last = str(trip.date_from.value), str(trip.date_to.value)
            tips += filter(None, [india.leave_tip(first, last, self.nights)])
        ends = [str(f.value) for f in (trip.origin, trip.destination) if f]
        if trip.wants_flight and all(india.is_in_india(c) for c in ends):
            tips.append(india.train_tip(day, self.travel.today()))
        return tips
