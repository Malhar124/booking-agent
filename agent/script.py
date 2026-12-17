"""Plan a trip with a fixed script: no model decides a step.

It scans the free prices for the cheapest day, then finds a hotel for the rest of the budget. It is
the baseline that the planning agent must beat, and the fallback when the planner does not answer.
One run costs at most 45 credits: one paid flight search (15) and three hotel searches (30).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil

from agent.dates import say_date
from agent.money import money
from agent.plan import amount
from agent.travel import AVIASALES, BEFORE_TAXES, Check, Fare, Found, Scan, Travel, name_wish
from agent.trip import Trip, TripField, missing
from agent.words import split_wish

QUESTIONS: dict[TripField, str] = {
    "origin": "Which city do you leave from?",
    "destination": "Which city do you want to go to?",
    "date": "Which day, or which month, do you want to leave?",
    "nights": "How many nights do you stay?",
}
Option = dict[str, str]


@dataclass
class Plan:
    """What the user gets. `ask`: a question comes first, and there is no plan yet."""

    text: str
    ask: TripField | None = None
    flight: Option | None = None
    hotel: Option | None = None
    day: str = ""  # the day to leave and to check in
    nights: int = 0
    total: int | None = None  # for all people, with the hotel before its taxes
    checks: list[Check] = field(default_factory=list)


def rupees(n: float) -> str:
    return money(n, "INR")


def _after(day: str, nights: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=nights)).isoformat()


def _say(day: str) -> str:
    return say_date(date.fromisoformat(day))


class Script:
    """One run for one trip."""

    def __init__(self, travel: Travel, trip: Trip) -> None:
        self.travel, self.trip = travel, trip
        self.people = int(trip.people.value) if trip.people else 1
        self.nights = int(trip.nights.value) if trip.nights else 0
        self.rooms = ceil(self.people / 2)  # shortcut: two people share a room
        self.budget = int(trip.budget_inr.value) if trip.budget_inr else None
        self.wants_flight = trip.flight is not None or trip.hotel is None
        self.checks: list[Check] = []
        self.notes: list[str] = []  # why a search gave nothing
        self.asked = False  # whether the one flight search that can cost credits has run
        self.one_day = Found()  # its last answer that has options

    async def run(self) -> Plan:
        if ask := missing(self.trip):
            return Plan(QUESTIONS[ask], ask)
        assert self.trip.date_from
        day, flight, hotel = str(self.trip.date_from.value), None, None
        if self.wants_flight:
            day, flight = await self._flight()
        fare = (amount(flight, self.people) or 0) if flight else 0
        if self.trip.hotel:
            hotel = await self._hotel(day, fare)
        stay = (amount(hotel) or 0) * self.rooms * self.nights if hotel else 0
        if flight and stay and self.budget and fare + stay > self.budget:
            # The free prices are not all prices: one paid search can find a cheaper flight.
            if cheaper := await self._one_day(day, self.budget - stay, self._must("max_stops")):
                flight, fare = cheaper, amount(cheaper, self.people) or 0
        total = fare + stay if flight and stay else None
        if flight:
            self._check_flight(flight)
        if self.budget and total is not None:
            wish = f"a total of at most {rupees(self.budget)}{BEFORE_TAXES}"
            self._add(wish, total <= self.budget)
        text = self._text(day, flight, hotel, total)
        return Plan(text, None, flight, hotel, day, self.nights, total, self.checks)

    def _must(self, name: str) -> int | None:
        return int(self.trip.must[name].value) if name in self.trip.must else None

    def _avoid(self) -> tuple[str, ...]:
        names = self.trip.avoid.get("airlines")
        return tuple(str(names.value).split(", ")) if names else ()

    def _add(self, wish: str, met: bool) -> None:
        self.checks.append(Check(wish=wish, result="met" if met else "not met"))

    # --- The flight -------------------------------------------------------------------------

    async def _flight(self) -> tuple[str, Option | None]:
        """The cheapest day to leave and its flight. When no flight is within a limit, the
        nearest one, and the checks say so."""
        stops, limit = self._must("max_stops"), self._must("max_fare")
        day, option = await self._cheapest_day(stops)
        if option is None or (limit and (amount(option, self.people) or 0) > limit):
            option = await self._one_day(day, limit, stops) or option
        if option is None and limit:
            option = await self._one_day(day, None, stops)
        if option is None and stops is not None:
            day, option = await self._cheapest_day(None)
            option = option or await self._one_day(day, None, None)
        return day, option

    def _check_flight(self, option: Option) -> None:
        if (stops := self._must("max_stops")) is not None:
            most = max(int(option["number_stops"]), int(option.get("return_stops", 0)))
            self._add(name_wish("number_stops", str(stops), "INR"), most <= stops)
        if limit := self._must("max_fare"):
            wish = name_wish("max_price", str(limit), "INR")
            self._add(wish, (amount(option, self.people) or 0) <= limit)
        for name in self._avoid():
            self._add(f"not {name}", name not in option["airlines"].split(" / "))
        if option in self.one_day.options:
            self.checks += [Check(wish=w, result="not checked") for w in self.one_day.unchecked]

    async def _cheapest_day(self, stops: int | None) -> tuple[str, Option | None]:
        """The lowest free price of all days that the user accepts: one way, or the sum of two
        single tickets. With no price, the first day of them."""
        trip = self.trip
        assert trip.origin and trip.destination and trip.date_from and trip.date_to
        start, last = str(trip.date_from.value), str(trip.date_to.value)
        n = (date.fromisoformat(last) - date.fromisoformat(start)).days + 1
        window = [_after(start, k) for k in range(n)]
        origin, dest = str(trip.origin.value), str(trip.destination.value)
        outs, route = await self._scan(origin, dest, window, stops)
        homes = dict[str, Fare]()
        if self.nights:
            backs = [_after(d, self.nights) for d in window]
            homes, _ = await self._scan(dest, origin, backs, stops)
        found = []
        for day in window:
            out, home = outs.get(day), homes.get(_after(day, self.nights))
            if out and (home or not self.nights):
                found.append((out.price + (home.price if home else 0), day, out, home))
        if not found:  # the day with the lowest price of one way is the best day to ask for
            return min(outs, key=lambda d: outs[d].price, default=window[0]), None
        _, day, out, home = min(found, key=lambda f: f[:2])
        return day, self._option(route, day, out, home)

    async def _scan(
        self, origin: str, dest: str, days: list[str], stops: int | None
    ) -> tuple[dict[str, Fare], tuple[str, str]]:
        fares, scan = dict[str, Fare](), Scan()
        for month in dict.fromkeys(d[:7] for d in days):
            scan = await self.travel.scan_dates(origin, dest, month, stops, self._avoid())
            fares |= scan.fares
            if scan.note and scan.note not in self.notes:
                self.notes.append(scan.note)
        return {d: f for d, f in fares.items() if d in days}, scan.route

    def _option(self, route: tuple[str, str], day: str, out: Fare, home: Fare | None) -> Option:
        """The flight of one day, with the link to the same search on Aviasales."""
        back = _after(day, self.nights) if home else ""
        dates = [d[8:10] + d[5:7] if d else "" for d in (day, back)]
        option = {
            "airlines": out.airline,
            "outbound_departure_time": out.time,
            "origin_airport": out.ends[0],
            "destination_airport": out.ends[1],
            "departure_date": _say(day),
            "number_stops": str(out.stops),
        }
        price = out.price
        if home:
            price += home.price
            option |= {"return_date": _say(back), "inbound_departure_time": home.time}
            option["return_stops"] = str(home.stops)
            if home.airline != out.airline:
                option["airlines"] += f" / {home.airline}"
        option["price"] = rupees(price) + (" for 1 adult" if self.people > 1 else "")
        path = f"/search/{route[0]}{dates[0]}{route[1]}{dates[1]}{self.people}"
        return option | {"link": AVIASALES + path, "site": "Aviasales"}

    async def _one_day(self, day: str, limit: int | None, stops: int | None) -> Option | None:
        """The search for one day. It costs 15 credits when the free source has no price, so only
        the first search can pay. Later ones use its answer again."""
        assert self.trip.origin and self.trip.destination
        if limit is not None and limit <= 0:
            return None
        args = {
            "origin_city": str(self.trip.origin.value),
            "destination_city": str(self.trip.destination.value),
            "departure_date": day,
            "passengers": str(self.people),
        }
        if self.nights:
            args["return_date"] = _after(day, self.nights)
        if stops is not None:
            args["number_stops"] = str(stops)
        if limit is not None:
            args["max_price"] = str(limit)
        kind = "SearchRoundtripFlights" if self.nights else "SearchOnewayFlight"
        avoid = {"airlines": list(self._avoid())}
        found = await self.travel.search(kind, args, avoid, free=self.asked)
        self.asked = True
        if not found.options:
            self.notes.append(found.note)
            return None
        self.one_day = found
        return found.options[0]

    # --- The hotel --------------------------------------------------------------------------

    async def _hotel(self, day: str, fare: int) -> Option | None:
        """The first hotel within the limits. With none, the cheapest one over the price limit,
        then one with other stars."""
        assert self.trip.destination
        limit = self._must("max_night")
        if self.budget:
            left = max(self.budget - fare, 0) // (self.nights * self.rooms)
            limit = min(left, limit) if limit else left
        args = {
            "destination": str(self.trip.destination.value),
            "check_in_date": day,
            "number_of_days": str(self.nights),
        }
        if self.rooms > 1:
            args["number_of_rooms"] = str(self.rooms)
        must = self.trip.must
        if "stars" in must:
            args["star_rating"] = str(must["stars"].value)
        if "min_rating" in must:
            args["min_rating"] = str(must["min_rating"].value)
        if "wifi" in must:
            args["has_wifi"] = "True"
        if self.trip.prefer:
            args["wish"] = "; ".join(str(f.value) for f in self.trip.prefer)
        tries = [args | {"max_price": str(limit)}] if limit else []
        tries.append(args)
        if "stars" in must:
            tries.append({k: v for k, v in args.items() if k != "star_rating"})
        found, used = Found(), args
        for used in tries:
            over = limit is not None and "max_price" not in used
            found = await self.travel.search("SearchHotel", used, cheapest=over)
            if found.options or not found.answered:  # it found one, or the source failed
                break
        if not found.options:
            self.notes.append(found.note)
            return None
        self._check_hotel(found, used)
        return found.options[0]

    def _check_hotel(self, found: Found, used: Option) -> None:
        option, must = found.options[0], self.trip.must
        price = amount(option)
        if "stars" in must:
            wish = name_wish("star_rating", str(must["stars"].value), "INR")
            self._add(wish, "star_rating" in used)
        if "min_rating" in must:
            self._add(f"rated {must['min_rating'].value:g} or better", True)
        if "wifi" in must:
            self._add("Wi-Fi", True)
        if (limit := self._must("max_night")) and price is not None:
            wish = name_wish("max_price", str(limit), "INR") + " a night"
            self._add(wish + BEFORE_TAXES, price <= limit)
        for wish in split_wish(used.get("wish", "")):
            self._add(wish, True)
        open_ = [w for w in found.unchecked if not w.startswith("a price for")]  # the rooms
        self.checks = [c for c in self.checks if c.wish not in open_]
        self.checks += [Check(wish=w, result="not checked") for w in open_]

    # --- The answer -------------------------------------------------------------------------

    def _text(
        self, day: str, flight: Option | None, hotel: Option | None, total: int | None
    ) -> str:
        lines = []
        missed = [c.wish for c in self.checks if c.result == "not met"]
        if missed:
            lines.append(f"No plan that I found has {' and '.join(missed)}. This is the nearest:")
        if flight:
            back = f", back on {_say(_after(day, self.nights))}" if self.nights else ""
            both = self.nights and flight not in self.one_day.options  # the sum of two free prices
            single = " (two single tickets)" if both else ""
            lines.append(
                f"Flight on {_say(day)}{back}: {flight['airlines']}{single}, "
                f"{rupees(amount(flight, self.people) or 0)}"
                + (f" for {self.people} people." if self.people > 1 else ".")
            )
        if hotel:
            rooms = f", {self.rooms} rooms" if self.rooms > 1 else ""
            price = hotel.get("price_per_night", "no price")
            lines.append(
                f"Hotel from {_say(day)}, {self.nights} nights{rooms}: {hotel['hotel_name']}, "
                f"{price}, for a night."
            )
        if total is not None:
            lines.append(f"In total: {rupees(total)}{BEFORE_TAXES} of the hotel.")
            if self.budget and total > self.budget:
                lines.append(f"That is {rupees(total - self.budget)} more than your budget.")
        if open_ := [c.wish for c in self.checks if c.result == "not checked"]:
            lines.append(f"I could not check: {', '.join(open_)}.")
        if (self.wants_flight and not flight) or (self.trip.hotel and not hotel):
            lines += list(dict.fromkeys(self.notes))
        return "\n".join(lines)
