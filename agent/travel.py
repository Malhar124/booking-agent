"""Live flight and hotel search, and links that hand the booking to the site that sells it.

BookingDesk books no flight or hotel. Flights come from the Travelpayouts Aviasales Data API:
prices that Aviasales users found in the last 48 hours, so cached, not live. When it has no
price for a trip, HasData's Google Flights API answers (15 credits a search). Hotels come from
HasData's Google Hotels API (10 credits a search). With no key, or when a call fails, the answer
is the same search on Aviasales or Booking.com, with no options.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, TypeVar
from urllib.parse import urlencode, urlsplit

import httpx
import structlog
from pydantic import BaseModel, Field, ValidationError

from agent.dates import to_count, to_date

log = structlog.get_logger()
M = TypeVar("M", bound=BaseModel)
Answer = tuple[dict[str, Any], str]  # the body, or {} and why there is none

# Search path /search/{from}{DDMM}{to}[{DDMM}]{adults}: from the docs' `link` example, and
# checked in a browser on 2026-12-15 (NYC0503CHI1 = New York to Chicago, 5 March, 1 adult).
AVIASALES = "https://www.aviasales.com"
# https://support.travelpayouts.com/hc/en-us/articles/203956163-Aviasales-Data-API
PRICES = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
# shortcut: the next two are not documented; they answered without a token in December 2026.
# Upgrade: a city-to-airport table in the repo if either stops answering.
PLACES = "https://autocomplete.travelpayouts.com/places2"
AIRLINES = "https://api.travelpayouts.com/data/en/airlines.json"
# https://docs.hasdata.com/apis/google-travel/hotels
HOTELS = "https://api.hasdata.com/scrape/google/hotels"
# https://docs.hasdata.com/apis/google-travel/flights
GOOGLE_FLIGHTS = "https://api.hasdata.com/scrape/google/flights"
CABINS = {"Premium Economy": "premiumEconomy", "Business": "business", "First Class": "first"}
# shortcut: Booking.com documents no search link. Checked in a browser on 2026-12-15: it read
# the place, both dates and the rooms. Upgrade: Booking.com's affiliate links, once approved.
BOOKING = "https://www.booking.com/searchresults.html"
SHOWN = 3
KEEP_S, KEPT = 30 * 60, 50  # how long, and how many, paid answers are used again
LIVE = ("SearchHotel", "SearchOnewayFlight", "SearchRoundtripFlights")
# Slots a live search needs that SGD does not require: HasData needs both dates of a stay.
NEEDS = {"SearchHotel": ["check_in_date", "number_of_days"]}
CREDITS = {HOTELS: 10, GOOGLE_FLIGHTS: 15}  # what HasData takes for a search
HASDATA_ERRORS = {  # https://docs.hasdata.com/api-codes
    401: "refused the key",
    403: "has no credits left this month",
}


@dataclass
class Found:
    options: list[dict[str, str]] = field(default_factory=list)  # each has "link" and "site"
    note: str = ""  # why there are no options, for the user
    site: str = ""  # the site that `link` searches
    link: str = ""  # the same search on that site


class Ticket(BaseModel):
    airline: str
    price: float
    departure_at: datetime
    return_at: datetime | None = None
    transfers: int = 0
    return_transfers: int | None = None
    origin_airport: str | None = None  # of the way out; the way back can use others
    destination_airport: str | None = None
    link: str


class Place(BaseModel):
    code: str = Field(pattern=r"^[A-Z]{3}$")
    city_code: str
    weight: int


class LegEnd(BaseModel):
    id: str = Field(pattern=r"^[A-Z]{3}$")
    time: str = Field(pattern=r"^\d{4}-\d\d-\d\d \d{1,2}:\d\d$")  # "2027-01-15 7:00"


class Leg(BaseModel):
    airline: str = Field(min_length=1)
    start: LegEnd = Field(alias="departureAirport")
    end: LegEnd = Field(alias="arrivalAirport")


class Itinerary(BaseModel):
    # Of all travellers; of both ways for a round trip.
    price: float = Field(gt=0, allow_inf_nan=False)
    flights: list[Leg] = Field(min_length=1)  # the way out only


class Rate(BaseModel):
    lowest: str | None = None


class Property(BaseModel):
    name: str = Field(min_length=1)
    type: str = ""  # "hotel" or "vacation rental"
    link: str | None = None
    rate: Rate | None = Field(None, alias="ratePerNight")
    rating: float | None = Field(None, alias="overallRating")
    reviews: int | None = None


def safe_link(url: str, host: str | None = None) -> str | None:
    """The URL if it is an https link (to `host`, when given), else None."""
    parts = urlsplit(url)
    ok = parts.scheme == "https" and bool(parts.hostname) and host in (None, parts.hostname)
    return url if ok else None


def _flown_by(airline: str, name: str) -> bool:
    """True if `name` is the airline the user asked for, or if they asked for none. The sources
    write "Delta Airlines" as "Delta" or "Delta Air Lines"."""
    return re.sub(r" (airlines|airways)$", "", airline.lower()) in name.lower()


def _ddmm(iso: str) -> str:
    """A date in an Aviasales search path: 2027-03-05 -> 0503."""
    return iso[8:10] + iso[5:7]


def _valid(model: type[M], items: Any) -> list[M]:
    """The items that fit the model: one bad item from a third party drops only itself."""
    out = []
    for item in items if isinstance(items, list) else []:
        try:
            out.append(model.model_validate(item))
        except ValidationError:
            continue
    return out


async def no_limit(credits: int) -> bool:
    return True


class Travel:
    def __init__(
        self,
        travelpayouts_token: str = "",
        hasdata_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        today: Callable[[], date] = date.today,
        timeout_s: float = 60,  # shortcut: HasData advises 300 s; a chat cannot wait that long
        clock: Callable[[], float] = time.time,  # not monotonic: that stops while a Mac sleeps
        spend: Callable[[int], Awaitable[bool]] = no_limit,  # False: no credits left for today
    ) -> None:
        self.token, self.key, self.transport = travelpayouts_token, hasdata_key, transport
        self.today, self.timeout_s, self.clock, self.spend = today, timeout_s, clock, spend
        self.paid: dict[str, tuple[float, asyncio.Task[Answer]]] = {}  # search -> start, answer
        self.codes: dict[str, str] = {}  # city -> IATA code
        self.airlines: dict[str, str] | None = None  # IATA code -> name

    async def search(self, intent: str, args: dict[str, str]) -> Found:
        async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
            try:
                if intent == "SearchHotel":
                    return await self._hotels(args)
                return await self._flights(http, args, intent == "SearchRoundtripFlights")
            except (httpx.HTTPError, ValueError) as e:  # the airport lookup
                log.warning("travel_failed", intent=intent, error=type(e).__name__)
                return Found(note="The airport lookup did not answer. Please try again.")

    async def _flights(
        self, http: httpx.AsyncClient, args: dict[str, str], round_trip: bool
    ) -> Found:
        today = self.today()
        depart = to_date(args.get("departure_date", ""), today)
        back = to_date(args.get("return_date", ""), today) if round_trip else None
        if not depart or (round_trip and not back):
            return Found(note="I could not read the date. Please say it like March 5th.")
        if back and back < depart:
            return Found(note="The return date is before the departure date.")
        codes = {}
        for slot in ("origin_city", "destination_city"):
            code = await self._iata(http, args[slot])
            if code is None:
                return Found(note=f"I do not know an airport in {args[slot]}.")
            codes[slot] = code
        origin, dest = codes["origin_city"], codes["destination_city"]
        people = to_count(args.get("passengers", "")) or 1
        path = f"/search/{origin}{_ddmm(depart)}{dest}{_ddmm(back) if back else ''}{people}"
        base = Found(site="Aviasales", link=AVIASALES + path)
        airline = args.get("airlines", "dontcare").strip()
        airline = "" if airline == "dontcare" else airline
        found = await self._aviasales(http, base, airline, origin, dest, depart, back)
        if found.options or not self.key:
            return found
        params = {
            "departureId": await self._airports(http, args["origin_city"], origin),
            "arrivalId": await self._airports(http, args["destination_city"], dest),
            "outboundDate": depart,
            "type": "roundTrip" if back else "oneWay",
            "travelClass": CABINS.get(args.get("seating_class", ""), "economy"),
            "adults": str(people),
        } | ({"returnDate": back} if back else {})
        options, link, why = await self._google(params, airline)
        if not options:
            first = f"{found.note} " if self.token else ""
            return replace(found, note=f"{first}The live price service {why}.")
        return Found(options, site="Google Flights", link=link)

    async def _aviasales(
        self,
        http: httpx.AsyncClient,
        base: Found,
        airline: str,
        origin: str,
        dest: str,
        depart: str,
        back: str | None,
    ) -> Found:
        if not self.token:
            return replace(base, note="Live flight prices are off.")
        params = {"origin": origin, "destination": dest, "departure_at": depart}
        params |= {"one_way": str(not back).lower(), "currency": "usd", "sorting": "price"}
        params |= {"limit": "30"} | ({"return_at": back} if back else {})
        try:
            r = await http.get(PRICES, params=params, headers={"X-Access-Token": self.token})
            if r.status_code == 401:
                return replace(base, note="The flight price service refused the token.")
            r.raise_for_status()
            body = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("flights_failed", error=type(e).__name__)
            return replace(base, note="The flight price service did not answer.")
        body = body if isinstance(body, dict) else {}
        names, currency = await self._airline_names(http), str(body.get("currency", "")).upper()
        options = []
        for t in _valid(Ticket, body.get("data")):
            name = names.get(t.airline, t.airline)
            link = safe_link(AVIASALES + t.link, "www.aviasales.com")
            if not _flown_by(airline, name) or not link:
                continue
            option = {"airlines": name, "outbound_departure_time": f"{t.departure_at:%H:%M}"}
            if t.origin_airport and t.destination_airport:
                option["origin_airport"] = t.origin_airport
                option["destination_airport"] = t.destination_airport
            if t.return_at:
                option["inbound_departure_time"] = f"{t.return_at:%H:%M}"
                if t.return_transfers is not None:
                    option["return_stops"] = str(t.return_transfers)
            option |= {"number_stops": str(t.transfers), "price": f"{round(t.price):,} {currency}"}
            options.append(
                {k: v.strip() for k, v in option.items()} | {"link": link, "site": "Aviasales"}
            )
        if not options:
            whose = f"{airline} " if airline else ""
            return replace(base, note=f"Aviasales has no recent {whose}price for this trip.")
        return replace(base, options=options[:SHOWN])

    async def _google(
        self, trip: dict[str, str], airline: str
    ) -> tuple[list[dict[str, str]], str, str]:
        """The options, the same search on Google Flights, and why there are no options."""
        params = trip | {"currency": "USD", "gl": "us", "hl": "en", "sortBy": "price"}
        body, why = await self._hasdata(GOOGLE_FLIGHTS, params)
        meta = body.get("requestMetadata")
        url = str(meta.get("url", "")) if isinstance(meta, dict) else ""
        link = safe_link(url, "www.google.com")
        if not link:  # nothing to open, so nothing to offer
            return [], "", why or "did not answer"
        found = _valid(Itinerary, body.get("bestFlights"))
        found += _valid(Itinerary, body.get("otherFlights"))
        options = []
        for t in sorted(found, key=lambda t: t.price):
            name = ", ".join(dict.fromkeys(x.airline for x in t.flights))
            if not _flown_by(airline, name):
                continue
            start, end = t.flights[0].start, t.flights[-1].end
            option = {
                "airlines": name,
                "origin_airport": start.id,
                "destination_airport": end.id,
                "outbound_departure_time": start.time[11:].zfill(5),
                "number_stops": str(len(t.flights) - 1),
                "price": f"{round(t.price):,} USD" + (" in total" if trip["adults"] != "1" else ""),
            }
            if "returnDate" in trip:
                # shortcut: the return flights need a second search (15 more credits).
                option["return_flight"] = "choose it on Google Flights"
            options.append(option | {"link": link, "site": "Google Flights"})
        return options[:SHOWN], link, "found no flight"

    async def _hasdata(self, url: str, params: dict[str, str]) -> Answer:
        """The answer, or {} and why there is none. A search costs credits. So an answer is used
        again for 30 minutes, the same search at the same time waits for the first one, and a
        search goes on when its user leaves."""
        search, now = f"{url}?{urlencode(sorted(params.items()))}".lower(), self.clock()
        self.paid = {k: v for k, v in self.paid.items() if now - v[0] < KEEP_S}
        if search not in self.paid:
            if len(self.paid) >= KEPT:
                del self.paid[next(iter(self.paid))]  # the oldest
            self.paid[search] = now, asyncio.create_task(self._pay(search, url, params))
        return await asyncio.shield(self.paid[search][1])

    async def _pay(self, search: str, url: str, params: dict[str, str]) -> Answer:
        why = "did not answer"
        try:
            # Counted before the call, also if it fails: a late answer can cost credits too.
            if not await self.spend(CREDITS[url]):
                why = "has no searches left for today"
                log.warning("paid_search_refused", url=url)
                return {}, why
            log.info("paid_search", url=url)
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
                r = await http.get(url, params=params, headers={"x-api-key": self.key})
            if r.status_code in HASDATA_ERRORS:
                why = HASDATA_ERRORS[r.status_code]
            r.raise_for_status()
            body = r.json()
            meta = body.get("requestMetadata") if isinstance(body, dict) else {"status": "no body"}
            if isinstance(meta, dict) and meta.get("status", "ok") != "ok":
                raise ValueError("no answer in the body")
            why = ""
        except (httpx.HTTPError, ValueError) as e:
            log.warning("hasdata_failed", url=url, error=type(e).__name__)
            return {}, why
        finally:
            if why:  # a failure is not kept: the next search tries again
                self.paid.pop(search, None)
        return body, why

    async def _airports(self, http: httpx.AsyncClient, city: str, code: str) -> str:
        """The airports of a city, "JFK,EWR,LGA": Google Flights takes no city code ("NYC")."""
        try:
            r = await http.get(PLACES, params={"term": city, "locale": "en", "types[]": "airport"})
            r.raise_for_status()
            places = _valid(Place, r.json())
        except (httpx.HTTPError, ValueError):
            places = []  # for many cities the city code is also the airport code
        # Weight 1 is an airport with no airline flights, such as Van Nuys (VNY).
        return ",".join(p.code for p in places if p.city_code == code and p.weight > 1) or code

    async def _iata(self, http: httpx.AsyncClient, city: str) -> str | None:
        key = city.strip().lower()
        if key not in self.codes:
            r = await http.get(PLACES, params={"term": city, "locale": "en", "types[]": "city"})
            r.raise_for_status()
            body = r.json()
            first = body[0] if isinstance(body, list) and body and isinstance(body[0], dict) else {}
            code = first.get("code")
            if not (isinstance(code, str) and re.fullmatch(r"[A-Z]{3}", code)):
                return None
            if len(self.codes) > 1000:  # the keys are user input: keep the table bounded
                self.codes.clear()
            self.codes[key] = code
        return self.codes[key]

    async def _airline_names(self, http: httpx.AsyncClient) -> dict[str, str]:
        if self.airlines is None:
            try:
                r = await http.get(AIRLINES)
                r.raise_for_status()
                rows = r.json()
                self.airlines = {
                    a["code"]: a["name"]
                    for a in (rows if isinstance(rows, list) else [])
                    if isinstance(a, dict)
                    and isinstance(a.get("code"), str)
                    and isinstance(a.get("name"), str)
                }
            except (httpx.HTTPError, ValueError) as e:
                log.warning("airlines_failed", error=type(e).__name__)
                return {}  # the IATA code is shown instead; the next search tries again
        return self.airlines

    async def _hotels(self, args: dict[str, str]) -> Found:
        checkin = to_date(args.get("check_in_date", ""), self.today())
        nights = to_count(args.get("number_of_days", ""))
        if not checkin or not nights:
            return Found(
                note="Please give the check-in date, like March 10th, and the number of nights."
            )
        checkout = (date.fromisoformat(checkin) + timedelta(days=nights)).isoformat()
        place, rooms = args["destination"], to_count(args.get("number_of_rooms", "")) or 1

        def booking(ss: str) -> str:
            query = {"ss": ss, "checkin": checkin, "checkout": checkout, "no_rooms": rooms}
            return f"{BOOKING}?{urlencode(query)}"

        base = Found(site="Booking.com", link=booking(place))
        if not self.key:
            return replace(base, note="Live hotel prices are off.")
        params = {
            "q": place,
            "checkInDate": checkin,
            "checkOutDate": checkout,
            "gl": "us",
            "hl": "en",
        }
        if args.get("star_rating", "").isdigit():
            params["hotelClass"] = args["star_rating"]
        if args.get("has_wifi") == "True":
            params["amenity[]"] = "hotelFreeWifi"
        body, why = await self._hasdata(HOTELS, params)
        if why:
            return replace(base, note=f"The hotel price service {why}.")
        properties = _valid(Property, body.get("properties"))
        options = []
        for p in [p for p in properties if p.type != "vacation rental"][:SHOWN]:
            link = safe_link(p.link or "")
            host = urlsplit(link).hostname if link else None
            option = {"hotel_name": p.name}
            if p.rate and p.rate.lowest:
                option["price_per_night"] = p.rate.lowest
            if p.rating:
                option["rating"] = f"{round(p.rating, 1):g} of 5" + (
                    f", {p.reviews:,} reviews" if p.reviews else ""
                )
            option["link"] = link or booking(f"{p.name}, {place}")
            option["site"] = host.removeprefix("www.") if host else "Booking.com"
            options.append(option)
        if not options:
            return replace(base, note="The hotel price service found no hotel for this stay.")
        return replace(base, options=options)
