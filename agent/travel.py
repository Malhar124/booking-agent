"""Live flight and hotel search, and links that hand the booking to the site that sells it.

BookingDesk books no flight or hotel. Flights come from the Travelpayouts Aviasales Data API:
prices that Aviasales users found in the last 48 hours, so cached, not live. Hotels come from
the HasData Google Hotels API (10 credits a search). With no key, or when a call fails, the
answer is the same search on Aviasales or Booking.com, with no options.
"""

from __future__ import annotations

import re
from collections.abc import Callable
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
# shortcut: Booking.com documents no search link. Checked in a browser on 2026-12-15: it read
# the place, both dates and the rooms. Upgrade: Booking.com's affiliate links, once approved.
BOOKING = "https://www.booking.com/searchresults.html"
SHOWN = 3
LIVE = ("SearchHotel", "SearchOnewayFlight", "SearchRoundtripFlights")
# Slots a live search needs that SGD does not require: HasData needs both dates of a stay.
NEEDS = {"SearchHotel": ["check_in_date", "number_of_days"]}
HASDATA_ERRORS = {  # https://docs.hasdata.com/api-codes
    401: "The hotel price service refused the key.",
    403: "The hotel price service has no credits left this month.",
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


class Travel:
    def __init__(
        self,
        travelpayouts_token: str = "",
        hasdata_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        today: Callable[[], date] = date.today,
        timeout_s: float = 60,  # shortcut: HasData advises 300 s; a chat cannot wait that long
    ) -> None:
        self.token, self.key, self.transport = travelpayouts_token, hasdata_key, transport
        self.today, self.timeout_s = today, timeout_s
        self.codes: dict[str, str] = {}  # city -> IATA code
        self.airlines: dict[str, str] | None = None  # IATA code -> name

    async def search(self, intent: str, args: dict[str, str]) -> Found:
        async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
            try:
                if intent == "SearchHotel":
                    return await self._hotels(http, args)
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
        if not self.token:
            return replace(base, note="Live flight prices are off.")
        params = {"origin": origin, "destination": dest, "departure_at": depart}
        params |= {"one_way": str(not round_trip).lower(), "currency": "usd", "sorting": "price"}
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
        airline = args.get("airlines", "dontcare")
        want = airline.split()[0].lower() if airline != "dontcare" and airline.strip() else ""
        options = []
        for t in _valid(Ticket, body.get("data")):
            name = names.get(t.airline, t.airline)
            link = safe_link(AVIASALES + t.link, "www.aviasales.com")
            if want not in name.lower() or not link:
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
            whose = f"{airline} " if want else ""
            return replace(base, note=f"Aviasales has no recent {whose}price for this trip.")
        return replace(base, options=options[:SHOWN])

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

    async def _hotels(self, http: httpx.AsyncClient, args: dict[str, str]) -> Found:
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
        try:
            r = await http.get(HOTELS, params=params, headers={"x-api-key": self.key})
            if r.status_code in HASDATA_ERRORS:
                return replace(base, note=HASDATA_ERRORS[r.status_code])
            r.raise_for_status()
            body = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("hotels_failed", error=type(e).__name__)
            return replace(base, note="The hotel price service did not answer.")
        properties = _valid(Property, body.get("properties") if isinstance(body, dict) else None)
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
