"""Live flight and hotel search, and links that hand the booking to the site that sells it.

BookingDesk books no flight or hotel. Flights come from the Travelpayouts Aviasales Data API:
prices that Aviasales users found in the last 48 hours, so cached, not live. When it has no
price for a trip, HasData's Google Flights API answers (15 credits a search). Hotels come from
HasData's Google Hotels API (10 credits a search). With no key, or when a call fails, the answer
is the same search on Aviasales or Booking.com, with no options.
"""

from __future__ import annotations

import asyncio
import difflib
import itertools
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, TypeVar
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import structlog
from pydantic import BaseModel, Field, ValidationError

from agent import india
from agent.cities import KNOWN, known_city, plain
from agent.dates import india_today, say_date, to_count, to_date
from agent.money import Currency, money
from agent.words import split_wish, wish_words

log = structlog.get_logger()
M = TypeVar("M", bound=BaseModel)
Answer = tuple[dict[str, Any], str]  # the body, or {} and why there is none
Fits = Callable[[str, int, float], bool]  # airline, stops, price

# Search path /search/{from}{DDMM}{to}[{DDMM}]{adults}: from the docs' `link` example, and
# checked in a browser on 2026-12-15 (NYC0503CHI1 = New York to Chicago, 5 March, 1 adult).
AVIASALES = "https://www.aviasales.com"
# https://support.travelpayouts.com/hc/en-us/articles/203956163-Aviasales-Data-API
PRICES = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
# shortcut: the next two are not documented; they answered without a token in December 2026.
# agent/cities.py answers first, so flights in India do not need PLACES.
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
FREE = "Aviasales"  # the source of the free flight prices
SHOWN = 3
KEPT_OFFERS = 20  # of one search: a page of Google Hotels
BEFORE_TAXES = " before taxes"  # after a hotel price that has no taxes
NEAR = 3  # how many days before or after a date are "other days"
KEEP_S, KEPT = 30 * 60, 50  # how long, and how many, paid answers are used again
LIVE = ("SearchHotel", "SearchOnewayFlight", "SearchRoundtripFlights")
# Slots a live search needs that SGD does not require: HasData needs both dates of a stay.
NEEDS = {"SearchHotel": ["check_in_date", "number_of_days"]}
CREDITS = {HOTELS: 10, GOOGLE_FLIGHTS: 15}  # what HasData takes for a search
# https://docs.hasdata.com/credits-and-concurrency (a call takes no credits: checked 2026-12-28)
USAGE = "https://api.hasdata.com/user/me/usage"
NO_FLIGHT = "found no flight"
HASDATA_ERRORS = {  # https://docs.hasdata.com/api-codes
    401: "refused the key",
    403: "has no credits left this month",
}


WHICH_CITY = {
    "origin_city": "Which city do you leave from?",
    "destination_city": "Which city do you fly to?",
}


class Credits(BaseModel):
    """Of the HasData account, in its present month. All servers with the key share them."""

    total: int = Field(alias="totalCredits")
    available: int = Field(alias="availableCredits")


class Usage(BaseModel):
    data: Credits


class Offer(BaseModel):
    """One flight or hotel with its facts as data, so that code can check it and add its price.
    `option` is the same offer in the words of the page, with its link."""

    kind: Literal["flight", "hotel"]
    option: dict[str, str]
    price: int | None  # a flight: all travellers and both ways. A hotel: one room for one night
    day: str  # ISO: the day to leave, or to check in
    nights: int = 0  # 0: one way
    airlines: list[str] = Field(default_factory=list)
    stops: int = 0  # of the way with the most stops
    cabin: str = ""  # the cabin that was searched, "" for the cheapest one
    time: str = ""  # HH:MM when it leaves
    minutes: int | None = None  # the travel time with its stops, of both ways
    stars: int | None = None
    rating: float | None = None
    amenities: list[str] = Field(default_factory=list)
    open: list[str] = Field(default_factory=list)  # what the source does not say about it
    # Where the facts are from. All "" in a plan that was saved before the ledger.
    source: str = ""
    # Who sells at this price. "": the source does not say it. Google Flights never does.
    seller: str = ""
    found: str = ""  # ISO: the day on which Aviasales got this price from the seller
    people: int = 1  # how many travellers `price` of a flight is for
    fetched_at: str = ""  # ISO, UTC
    fresh_until: str = ""


def stamp(at: float) -> dict[str, str]:
    """When a source answered, and until when its answer counts as fresh. No source gives an expiry
    time, so it is the time for which a paid answer is kept."""
    times = (
        datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds") for t in (at, at + KEEP_S)
    )
    return dict(zip(("fetched_at", "fresh_until"), times, strict=True))


@dataclass
class Found:
    options: list[dict[str, str]] = field(default_factory=list)  # each has "link" and "site"
    note: str = ""  # why there are no options, for the user
    site: str = ""  # the site that `link` searches
    link: str = ""  # the same search on that site
    unchecked: list[str] = field(default_factory=list)  # wishes that the options may not meet
    read: str = ""  # which city was searched, when the name that the user gave can mean two
    guess: dict[str, str] = field(default_factory=dict)  # slot -> the city that the note asks about
    answered: bool = False  # a service answered: no option fits, so another search can help
    offers: list[Offer] = field(default_factory=list)  # all that fit, also after the first SHOWN
    credits: int = 0  # the most that the search can cost
    sources: dict[str, bool] = field(default_factory=dict)  # each one asked -> whether it answered


class Seller(BaseModel):
    name: str
    price: int | None  # all travellers, both ways. None: Google names the seller with no price


class Sellers(BaseModel):
    """Who sells one flight, as Google Flights says it."""

    found: list[Seller] = Field(default_factory=list)  # the cheapest first
    back: str = ""  # the return flight that these prices are for
    note: str = ""  # how many, or why there are none


class Ticket(BaseModel):
    airline: str
    price: float
    departure_at: datetime
    return_at: datetime | None = None
    transfers: int = 0
    return_transfers: int | None = None
    duration: int | None = None  # minutes with the stops, of both ways
    origin_airport: str | None = None  # of the way out; the way back can use others
    destination_airport: str | None = None
    link: str
    gate: str = ""  # who sells it: "Kupi.com"

    @property
    def found(self) -> str:
        """The day in the link, "search_date=26122026". Not documented, so it can be missing."""
        said = parse_qs(urlsplit(self.link).query).get("search_date", [""])[0]
        try:
            return datetime.strptime(said, "%d%m%Y").date().isoformat()
        except ValueError:
            return ""


class Fare(BaseModel):
    """The lowest recent price of a day: one way, for one adult."""

    time: str
    airline: str
    stops: int
    price: float
    ends: tuple[str, str]  # the two airports
    minutes: int | None = None
    seller: str = ""
    found: str = ""
    at: float = 0  # when the source answered


@dataclass
class Scan:
    route: tuple[str, str] = ("", "")  # the codes of the two cities
    days: dict[str, list[Fare]] = field(default_factory=dict)  # ISO day -> the cheapest first
    note: str = ""  # why there are none, for the user
    sources: dict[str, bool] = field(default_factory=dict)  # as in Found

    @property
    def fares(self) -> dict[str, Fare]:
        """The lowest price of each day."""
        return {day: fares[0] for day, fares in self.days.items()}


class Check(BaseModel):
    """One wish of the user, and whether the options that are shown meet it."""

    wish: str
    result: Literal["met", "not met", "not checked"]


class City(BaseModel):
    code: str = Field(pattern=r"^[A-Z]{3}$")
    name: str = Field(min_length=1)
    country: str = Field("", alias="country_code")
    country_name: str = ""
    weight: int = 0  # how many people ask for it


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
    cabin: str = Field("", alias="travelClass")  # "Economy"


class Itinerary(BaseModel):
    # Of all travellers; of both ways for a round trip.
    price: float = Field(gt=0, allow_inf_nan=False)
    flights: list[Leg] = Field(min_length=1)  # the way out only
    minutes: int | None = Field(None, alias="totalDuration")  # of this way only
    # What asks for the flights back, or for the sellers. It works for a short time.
    departure_token: str = Field("", alias="departureToken")
    booking_token: str = Field("", alias="bookingToken")

    @property
    def airline(self) -> str:
        return ", ".join(dict.fromkeys(x.airline for x in self.flights))

    @property
    def time(self) -> str:
        return self.flights[0].start.time[11:].zfill(5)


class Booking(BaseModel):
    """shortcut: only the sellers of all flights together. All 14 of a real answer were of this
    kind, on 2026-12-26. Upgrade when an answer has another kind."""

    seller: str = Field(min_length=1, alias="bookWith")
    price: float | None = Field(None, gt=0, allow_inf_nan=False)


class BookingOption(BaseModel):
    together: Booking


class Rate(BaseModel):
    """The source gives the lowest price for the US, and one before taxes and fees for India."""

    lowest: float | None = Field(None, alias="extractedLowest")
    before_taxes: float | None = Field(None, alias="extractedBeforeTaxesFees")

    @property
    def amount(self) -> float | None:
        return self.lowest or self.before_taxes


class SellerRate(BaseModel):
    source: str = ""  # "Agoda"
    rate: Rate = Field(alias="ratePerNight")


class Property(BaseModel):
    name: str = Field(min_length=1)
    type: str = ""  # "hotel" or "vacation rental"
    link: str | None = None
    rate: Rate | None = Field(None, alias="ratePerNight")
    rating: float | None = Field(None, alias="overallRating")
    reviews: int | None = None
    stars: int | None = Field(None, alias="extractedHotelClass")
    prices: Any = None  # SellerRate, for the few hotels that name one
    amenities: list[str] | None = None  # "Outdoor pool", "Beach access", "Pet-friendly"


# How a wish that no source can check is named to the user.
WISHES = {
    "max_price": "a price of at most {}",
    "refundable": "refundable tickets",
    "number_of_rooms": "a price for {} rooms",
    "seating_class": "{} class",
    "serves_alcohol": "alcohol",
    "has_live_music": "live music",
}
# The wishes that a search always checks, or that only a live search has.
CHECKED = WISHES | {
    "number_stops": "at most {} stop",
    "airlines": "{}",
    "passengers": "seats for {} travellers",
    "star_rating": "{} stars",
    "has_wifi": "Wi-Fi",
}
# What users say, and the word that an amenity has for it.
AMENITY = {"gym": "fitness", "swim": "pool", "dog": "pet", "cat": "pet", "child": "kid"}
AMENITY |= {"children": "kid", "families": "kid", "family": "kid", "wheelchair": "accessible"}
# No amenity of a hotel proves these: "Luggage storage" is no bag on the flight.
AMENITY |= dict.fromkeys("bag bags baggage luggage cab taxi insurance smoking non".split(), "(?!)")
AMENITY |= {"wifi": "wi-?fi", "beachside": "beach", "beachfront": "beach", "seaside": "beach"}


def name_wish(slot: str, value: str, currency: Currency) -> str:
    if slot == "max_price":
        value = money(int(value), currency)
    if slot == "passengers":
        value = str(to_count(value))
    if slot == "number_stops" and value == "0":
        return "nonstop"
    return CHECKED.get(slot, "{}").format(value).replace("Class class", "Class")


def checks(
    asked: dict[str, str],
    without: tuple[str, ...],
    unchecked: list[str],
    avoid: dict[str, list[str]],
    currency: Currency,
    before_taxes: bool = False,
) -> list[Check]:
    """Each wish in `asked`. The options shown meet all of them, because a search drops the
    others, except those that it ran `without` and those that no source can check. With prices
    `before_taxes`, a price limit is met only before taxes."""
    out: dict[str, Check] = {}
    for slot, value in asked.items():
        one = slot == "passengers" and to_count(value) == 1
        if value in ("dontcare", "False") or one or slot not in {*CHECKED, "wish"}:
            continue
        for wish in split_wish(value) if slot == "wish" else [name_wish(slot, value, currency)]:
            open_ = "not checked" if wish in unchecked else "met"
            result = "not met" if slot in without else open_
            if slot == "max_price" and before_taxes and result == "met":
                wish += BEFORE_TAXES
            out[wish] = Check(wish=wish, result=result)
    if "other_days" in without:
        day = f"a flight on {asked['departure_date']}"
        out[day] = Check(wish=day, result="not met")
    for name in itertools.chain(*avoid.values()):
        out[f"not {name}"] = Check(wish=f"not {name}", result="met")
    for wish in unchecked:
        out.setdefault(wish, Check(wish=wish, result="not checked"))
    return list(out.values())


def offers_wish(amenities: list[str] | None, wish: str) -> bool:
    """Whether an amenity of the hotel has a word of the wish: "near the beach", "Beach access"."""
    if wish.startswith('"') or re.search(r"\b(?:no|not|without)\b|n't", wish.lower()):
        # In quotes: words that no rule reads. "My son is afraid of the beach" is no wish for one.
        return False  # and an amenity cannot show that something is absent
    has = " ".join(amenities or []).lower()
    return any(re.search(rf"\b{AMENITY.get(w, w)}", has) for w in wish_words(wish))


def safe_link(url: str, host: str | None = None) -> str | None:
    """The URL if it is an https link (to `host`, when given), else None."""
    parts = urlsplit(url)
    ok = parts.scheme == "https" and bool(parts.hostname) and host in (None, parts.hostname)
    return url if ok else None


def read_limit(args: dict[str, str], slot: str) -> int | None:
    value = args.get(slot, "")
    return int(value) if value.isdecimal() else None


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


def _near(at: datetime, day: str) -> bool:
    return abs((at.date() - date.fromisoformat(day)).days) <= NEAR


def _months(day: str | None) -> list[str | None]:
    """The months (YYYY-MM) of the days near a date."""
    if day is None:
        return [None]
    ends = [date.fromisoformat(day) + timedelta(days=n) for n in (-NEAR, NEAR)]
    return [f"{m:%Y-%m}" for m in dict.fromkeys(d.replace(day=1) for d in ends)]


async def no_limit(credits: int) -> bool:
    return True


async def no_answer(search: str, now: float) -> dict[str, Any] | None:
    return None


async def not_kept(search: str, body: dict[str, Any]) -> None:
    pass


class Travel:
    def __init__(
        self,
        travelpayouts_token: str = "",
        hasdata_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        today: Callable[[], date] = india_today,
        timeout_s: float = 60,  # shortcut: HasData advises 300 s; a chat cannot wait that long
        clock: Callable[[], float] = time.time,  # not monotonic: that stops while a Mac sleeps
        spend: Callable[[int], Awaitable[bool]] = no_limit,  # False: no credits left
        currency: Currency = "USD",
        region: str = "us",  # the country whose prices the sources show
        monthly: int | None = None,  # the most credits of the key in a month, for all its users
        # The paid answers that all servers share: read one that is still fresh, and add one.
        recall: Callable[[str, float], Awaitable[dict[str, Any] | None]] = no_answer,
        remember: Callable[[str, dict[str, Any]], Awaitable[None]] = not_kept,
    ) -> None:
        self.monthly, self.recall, self.remember = monthly, recall, remember
        self.currency, self.region = currency, region
        self.token, self.key, self.transport = travelpayouts_token, hasdata_key, transport
        self.today, self.timeout_s, self.clock, self.spend = today, timeout_s, clock, spend
        self.paid: dict[str, tuple[float, asyncio.Task[Answer]]] = {}  # search -> start, answer
        self.cities: dict[str, list[City]] = {}  # what the place service knows for a name
        self.airlines: dict[str, str] | None = None  # IATA code -> name

    def _money(self, n: float) -> str:
        return money(n, self.currency)

    def _place(self) -> dict[str, str]:
        """The parameters of HasData for the country of the app."""
        return {"currency": self.currency, "gl": self.region, "hl": "en"}

    async def search(
        self,
        intent: str,
        args: dict[str, str],
        avoid: dict[str, list[str]] | None = None,
        other_days: bool = False,
        free: bool = False,
        cheapest: bool = False,
        live: bool = False,
    ) -> Found:
        """`avoid`: the values that the user does not want, for each slot. `other_days`: flights
        near the date, not on it. `free`: use only paid answers that are kept. `cheapest`: the
        lowest hotel prices first, not the order of the source (flights always have this). `live`:
        do not use the free flight prices, which can be 48 hours old."""
        avoid = avoid or {}
        async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
            try:
                if intent == "SearchHotel":
                    return await self._hotels(args, avoid.get("hotel_name", []), cheapest)
                args = args if intent == "SearchRoundtripFlights" else args | {"return_date": ""}
                return await self._flights(
                    http, args, avoid.get("airlines", []), other_days, free or other_days, live
                )
            except (httpx.HTTPError, ValueError) as e:  # the airport lookup
                log.warning("travel_failed", intent=intent, error=type(e).__name__)
                return Found(note="The airport lookup did not answer. Please try again.")

    async def _flights(
        self,
        http: httpx.AsyncClient,
        args: dict[str, str],
        avoid: list[str],
        other_days: bool,
        free: bool,
        live: bool,
    ) -> Found:
        today = self.today()
        depart = to_date(args.get("departure_date", ""), today)
        back = to_date(args.get("return_date", ""), today)
        if not depart or (args.get("return_date") and not back):
            return Found(note="I could not read the date. Please say it like March 5th.")
        if back and back < depart:
            return Found(note="The return date is before the departure date.")
        ends, read, unknown = await self._ends(http, args)
        if unknown:
            return unknown
        origin, dest = (city.code for city in ends)
        people = to_count(args.get("passengers", "")) or 1
        path = f"/search/{origin}{_ddmm(depart)}{dest}{_ddmm(back) if back else ''}{people}"
        base = Found(site="Aviasales", link=AVIASALES + path, read=" ".join(read))
        airline = args.get("airlines", "dontcare").strip()
        airline = "" if airline == "dontcare" else airline
        most, limit = read_limit(args, "number_stops"), read_limit(args, "max_price")

        def fits(name: str, stops: int, price: float) -> bool:  # the price of all travellers
            return (
                _flown_by(airline, name)
                and not any(_flown_by(a, name) for a in avoid)
                and (most is None or stops <= most)
                and (limit is None or price <= limit)
            )

        kind = {0: "nonstop ", 1: "one-stop "}.get(-1 if most is None else most, "")
        wanted = f"{kind}{airline} price".replace("  ", " ").strip()
        wanted += f" under {self._money(limit)}" if limit else ""
        base.unchecked = ["refundable tickets"] if args.get("refundable") == "True" else []
        base.unchecked += split_wish(args.get("wish", ""))
        cabin = CABINS.get(args.get("seating_class", ""))
        if cabin:
            wish = name_wish("seating_class", args["seating_class"], self.currency)
            note = f"Aviasales has no prices for {wish}."
            found = replace(base, note=note)
        elif live:
            found = base
        else:
            params = {"origin": origin, "destination": dest}
            params |= {"direct": "true"} if most == 0 else {}
            found = await self._aviasales(
                http, base, params, (depart, back), other_days, people, fits, wanted
            )
        if found.options and people > 1:  # the price is for 1 adult, so the seats are not known
            seats = name_wish("passengers", str(people), self.currency)
            found.unchecked = [*found.unchecked, seats]
            for offer in found.offers:
                offer.open = [seats]
        if found.options or not self.key or other_days:
            return found
        params = await self._google_trip(http, ends, (depart, back), cabin, people)
        wanted_cabin = args.get("seating_class", "") if cabin else ""
        offers, link, why, named = await self._google(params, fits, free, wanted_cabin)
        cost = 0 if free else CREDITS[GOOGLE_FLIGHTS]
        if not offers:
            first = f"{found.note} " if self.token and found.note else ""
            answered = found.answered or why == NO_FLIGHT
            note = f"{first}The live price service {why}."
            asked = {} if free else {"Google Flights": why == NO_FLIGHT}
            sources = found.sources | asked
            return replace(found, note=note, answered=answered, credits=cost, sources=sources)
        back_stops = ["the stops on the way back"] if back and most is not None else []
        unchecked = [*back_stops, *base.unchecked]
        if cabin and not named:
            unchecked.append(name_wish("seating_class", args["seating_class"], self.currency))
        for offer in offers:
            offer.open = ["the stops on the way back"] if back else []
            if cabin:
                offer.cabin = args["seating_class"]
                offer.open += [unchecked[-1]] if not named else []
        return Found(
            [o.option for o in offers[:SHOWN]],
            "",
            "Google Flights",
            link,
            unchecked,
            base.read,
            offers=offers,
            credits=cost,
            sources=found.sources | {"Google Flights": True},
        )

    async def _ends(
        self, http: httpx.AsyncClient, args: dict[str, str]
    ) -> tuple[list[City], list[str], Found | None]:
        """The two cities of a flight, how their names were read, and the question about a name
        that is not known."""
        ends, read = [], []
        for slot in ("origin_city", "destination_city"):
            city, told = await self._city(http, args[slot])
            if city is None:
                ask = f"Did you mean {told}?" if told else WHICH_CITY[slot]
                note = f"I do not know an airport in {args[slot]}. {ask}"
                return [], [], Found(note=note, guess={slot: told} if told else {})
            ends.append(city)
            read += [told] if told else []
        return ends, read, None

    async def scan_dates(
        self,
        origin: str,
        destination: str,
        month: str,
        most_stops: int | None = None,
        avoid: tuple[str, ...] = (),
        leaves: tuple[str, str] = ("00:00", "24:00"),  # the first and the last time to leave
    ) -> Scan:
        """The recent prices of each day in a month (YYYY-MM). One free call of the price
        service, in place of a search for each day. Many days have no price."""
        if not self.token:
            return Scan(note="Live flight prices are off.")
        params = {"departure_at": month, "one_way": "true", "sorting": "price", "limit": "1000"}
        params |= {"currency": self.currency.lower(), "market": self.region}
        params |= {"direct": "true"} if most_stops == 0 else {}
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
                cities = {"origin_city": origin, "destination_city": destination}
                ends, _, unknown = await self._ends(http, cities)
                if unknown:
                    return Scan(note=unknown.note)
                route = (ends[0].code, ends[1].code)
                params |= {"origin": route[0], "destination": route[1]}
                tickets = await self._tickets(http, params)
                names = await self._airline_names(http)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("scan_failed", error=type(e).__name__)
            return Scan(note="The flight price service did not answer.", sources={FREE: False})
        scan, at = Scan(route, sources={FREE: True}), self.clock()
        for t in sorted(tickets, key=lambda t: t.price):
            name, day = names.get(t.airline, t.airline), t.departure_at.date()
            if name in avoid or t.transfers > (9 if most_stops is None else most_stops):
                continue
            if not leaves[0] <= f"{t.departure_at:%H:%M}" <= leaves[1]:
                continue
            if day >= self.today() and f"{day:%Y-%m}" == month:
                airports = (t.origin_airport or route[0], t.destination_airport or route[1])
                fare = Fare(
                    time=f"{t.departure_at:%H:%M}",
                    airline=name,
                    stops=t.transfers,
                    price=t.price,
                    ends=airports,
                    minutes=t.duration,
                    seller=t.gate,
                    found=t.found,
                    at=at,
                )
                scan.days.setdefault(day.isoformat(), []).append(fare)
        return scan

    async def _tickets(
        self, http: httpx.AsyncClient, params: Mapping[str, str | None]
    ) -> list[Ticket]:
        r = await http.get(PRICES, params=params, headers={"X-Access-Token": self.token})
        r.raise_for_status()
        body = r.json()
        return _valid(Ticket, body.get("data") if isinstance(body, dict) else None)

    async def _aviasales(
        self,
        http: httpx.AsyncClient,
        base: Found,
        trip: dict[str, str],
        dates: tuple[str, str | None],
        other_days: bool,
        people: int,
        fits: Fits,
        wanted: str,
    ) -> Found:
        """The cached prices for one adult in the cheapest cabin. `wanted` names the wishes that
        `fits` checks, for the note when no ticket meets them."""
        if not self.token:
            return replace(base, note="Live flight prices are off.")
        depart, back = dates
        params = trip | {"one_way": str(not back).lower(), "sorting": "price"}
        params |= {"currency": self.currency.lower(), "market": self.region}
        params["limit"] = "1000" if other_days else "30"
        tickets: list[Ticket] = []
        # A month gives about one price a day: the near days are in one answer or in two.
        outs, homes = ([depart], [back]) if not other_days else (_months(depart), _months(back))
        try:
            for out, home in itertools.product(outs, homes):
                asked = params | {"departure_at": out} | ({"return_at": home} if home else {})
                tickets += await self._tickets(http, asked)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("flights_failed", error=type(e).__name__)
            refused = isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 401
            why = "refused the token" if refused else "did not answer"
            note = f"The flight price service {why}."
            return replace(base, note=note, sources={FREE: False})
        base.sources = {FREE: True}
        names, today = await self._airline_names(http), self.today()
        times = stamp(self.clock())
        offers: list[Offer] = []
        for t in sorted(tickets, key=lambda t: t.price):
            name = names.get(t.airline, t.airline)
            link = safe_link(AVIASALES + t.link, "www.aviasales.com")
            stops = max(t.transfers, t.return_transfers or 0)
            if not fits(name, stops, t.price * people) or not link:
                continue
            if t.departure_at.date() < today or not _near(t.departure_at, depart):
                continue
            if back and not (t.return_at and _near(t.return_at, back)):
                continue
            option = {"airlines": name, "outbound_departure_time": f"{t.departure_at:%H:%M}"}
            if other_days:
                option["departure_date"] = say_date(t.departure_at.date())
                option |= {"return_date": say_date(t.return_at.date())} if t.return_at else {}
            if t.origin_airport and t.destination_airport:
                option["origin_airport"] = t.origin_airport
                option["destination_airport"] = t.destination_airport
            if t.return_at:
                option["inbound_departure_time"] = f"{t.return_at:%H:%M}"
                if t.return_transfers is not None:
                    option["return_stops"] = str(t.return_transfers)
            option |= {"number_stops": str(t.transfers), "price": self._money(t.price)}
            if people > 1:
                option["price"] += " for 1 adult"
            option = {k: v.strip() for k, v in option.items()} | {"link": link, "site": "Aviasales"}
            day, home_day = t.departure_at.date(), t.return_at and t.return_at.date()
            offers.append(
                Offer(
                    kind="flight",
                    option=option,
                    price=round(t.price * people),
                    day=day.isoformat(),
                    nights=(home_day - day).days if home_day else 0,
                    airlines=[name],
                    stops=stops,
                    time=option["outbound_departure_time"],
                    minutes=t.duration,
                    source="Aviasales",
                    seller=t.gate,
                    found=t.found,
                    people=people,
                    **times,
                )
            )
        if not offers:
            note = f"Aviasales has no recent {wanted} for this trip."
            return replace(base, note=note, answered=True)
        return replace(base, options=[o.option for o in offers[:SHOWN]], offers=offers)

    async def _google(
        self, trip: dict[str, str], fits: Fits, free: bool, cabin: str
    ) -> tuple[list[Offer], str, str, bool]:
        """The offers, the same search on Google Flights, why there are no offers, and whether
        each one names its cabin."""
        wanted = cabin.lower().removesuffix(" class")
        body, why = await self._hasdata(GOOGLE_FLIGHTS, trip, free)
        meta = body.get("requestMetadata")
        url = str(meta.get("url", "")) if isinstance(meta, dict) else ""
        link = safe_link(url, "www.google.com")
        if not link:  # nothing to open, so nothing to offer
            return [], "", why or "did not answer", False
        found = _valid(Itinerary, body.get("bestFlights"))
        found += _valid(Itinerary, body.get("otherFlights"))
        nights = 0
        if back := trip.get("returnDate"):
            nights = (date.fromisoformat(back) - date.fromisoformat(trip["outboundDate"])).days
        offers, named = [], []
        for t in sorted(found, key=lambda t: t.price):
            name = t.airline
            other = any(x.cabin and wanted not in x.cabin.lower() for x in t.flights)
            if other or not fits(name, len(t.flights) - 1, t.price):
                continue
            start, end = t.flights[0].start, t.flights[-1].end
            option = {
                "airlines": name,
                "origin_airport": start.id,
                "destination_airport": end.id,
                "outbound_departure_time": t.time,
                "number_stops": str(len(t.flights) - 1),
                "price": self._money(t.price) + (" in total" if trip["adults"] != "1" else ""),
            }
            if "returnDate" in trip:
                # shortcut: the return flights need a second search (15 more credits).
                option["return_flight"] = "choose it on Google Flights"
            offers.append(
                Offer(
                    kind="flight",
                    option=option | {"link": link, "site": "Google Flights"},
                    price=round(t.price),
                    day=trip["outboundDate"],
                    nights=nights,
                    airlines=name.split(", "),
                    stops=len(t.flights) - 1,
                    time=t.time,
                    minutes=None if nights or "returnDate" in trip else t.minutes,
                    source="Google Flights",
                    people=int(trip["adults"]),
                    **stamp(body["fetched_at"]),
                )
            )
            named.append(all(x.cabin for x in t.flights))
        return offers, link, NO_FLIGHT, all(named[:SHOWN])

    async def _google_trip(
        self,
        http: httpx.AsyncClient,
        ends: list[City],
        days: tuple[str, str | None],
        cabin: str | None,
        people: int,
    ) -> dict[str, str]:
        """The parameters of a search. The same ones find a paid answer that is kept."""
        depart, back = days
        return (
            {
                "departureId": await self._airports(http, ends[0]),
                "arrivalId": await self._airports(http, ends[1]),
                "outboundDate": depart,
                "type": "roundTrip" if back else "oneWay",
                "travelClass": cabin or "economy",
                "adults": str(people),
            }
            | ({"returnDate": back} if back else {})
            | self._place()
            | {"sortBy": "price"}
        )

    async def sellers(self, cities: dict[str, str], flight: Offer) -> tuple[Sellers, int]:
        """Who sells a flight of Google Flights, and the most credits that this cost. Google needs
        the flight first, then for a round trip the flight back, then it names the sellers: 15
        credits each, and the first one is often a paid answer that is kept."""
        spent, body, found = 0, dict[str, Any](), Sellers()

        async def ask(more: dict[str, str]) -> str:
            nonlocal spent, body
            began = self.clock()
            body, why = await self._hasdata(GOOGLE_FLIGHTS, trip | more)
            kept = not why and body["fetched_at"] < began
            spent += 0 if kept else CREDITS[GOOGLE_FLIGHTS]
            return why

        def flights() -> list[Itinerary]:
            both = [*_valid(Itinerary, body.get("bestFlights"))]
            return sorted(both + _valid(Itinerary, body.get("otherFlights")), key=lambda t: t.price)

        back = (date.fromisoformat(flight.day) + timedelta(days=flight.nights)).isoformat()
        days = flight.day, back if flight.nights else None
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
                ends, _, unknown = await self._ends(http, cities)
                if unknown:
                    return Sellers(note=unknown.note), 0
                trip = await self._google_trip(
                    http, ends, days, CABINS.get(flight.cabin), flight.people
                )
        except (httpx.HTTPError, ValueError) as e:
            log.warning("travel_failed", intent="sellers", error=type(e).__name__)
            return Sellers(note="The airport lookup did not answer. Please try again."), 0
        gone = "Google Flights does not show this flight now."
        if why := await ask({}):
            return Sellers(note=f"The live price service {why}."), spent
        same = [
            t for t in flights() if (t.airline, t.time) == (", ".join(flight.airlines), flight.time)
        ]
        if not same:
            return Sellers(note=gone), spent
        pick = same[0]
        if flight.nights:
            if not pick.departure_token:
                return Sellers(note=gone), spent
            if why := await ask({"departureToken": pick.departure_token}):
                return Sellers(note=f"The live price service {why}."), spent
            if not (homes := [t for t in flights() if t.booking_token]):
                return Sellers(note="Google Flights shows no flight back."), spent
            pick = homes[0]
            found.back = (
                f"With the return flight of {pick.airline} at {pick.time}, the cheapest one."
            )
        if not pick.booking_token:
            return Sellers(note=gone), spent
        if why := await ask({"bookingToken": pick.booking_token}):
            return Sellers(note=f"The live price service {why}."), spent
        lowest: dict[str, float] = {}
        for option in _valid(BookingOption, body.get("bookingOptions")):
            name, price = option.together.seller, option.together.price or math.inf
            lowest[name] = min(price, lowest.get(name, price))
        ranked = sorted(lowest.items(), key=lambda s: (s[1], s[0]))  # with no price: the last
        found.found = [
            Seller(name=name, price=round(price) if price < math.inf else None)
            for name, price in ranked
        ]
        n = len(ranked)
        found.note = f"{n} seller{'' if n == 1 else 's'} found." if n else "No seller found."
        return found, spent

    async def _hasdata(self, url: str, params: dict[str, str], free: bool = False) -> Answer:
        """The answer, or {} and why there is none. A search costs credits. So an answer is used
        again for 30 minutes, the same search at the same time waits for the first one, and a
        search goes on when its user leaves.

        shortcut: two servers that start the same search at the same time both pay. A row that
        says "one is asking" ends that, when many people use the app."""
        search, now = f"{url}?{urlencode(sorted(params.items()))}".lower(), self.clock()
        self.paid = {k: v for k, v in self.paid.items() if now - v[0] < KEEP_S}
        if search not in self.paid and (kept := await self.recall(search, now)):
            return kept, ""
        if search not in self.paid:  # look again: another user can have started it since then
            if free:
                return {}, "was not asked again"
            if len(self.paid) >= KEPT:
                del self.paid[next(iter(self.paid))]  # the oldest
            self.paid[search] = now, asyncio.create_task(self._pay(search, url, params))
        return await asyncio.shield(self.paid[search][1])

    async def _pay(self, search: str, url: str, params: dict[str, str]) -> Answer:
        why = "did not answer"
        try:
            key = {"x-api-key": self.key}
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
                fits = True
                if self.monthly is not None:  # no answer here: not known to fit, so do not pay
                    # shortcut: searches at the same moment can pass the limit by one search each,
                    # a count in a shared database ends that
                    r = await http.get(USAGE, headers=key, timeout=10)
                    why = HASDATA_ERRORS.get(r.status_code, why)
                    r.raise_for_status()
                    credits = Usage.model_validate(r.json()).data
                    fits = credits.total - credits.available + CREDITS[url] <= self.monthly
                # Counted before the call, also if it fails: a late answer can cost credits too.
                if not fits or not await self.spend(CREDITS[url]):
                    why = "has no searches left for today or this month"
                    log.warning("paid_search_refused", url=url)
                    return {}, why
                log.info("paid_search", url=url)
                r = await http.get(url, params=params, headers=key)
            why = HASDATA_ERRORS.get(r.status_code, why)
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
        body |= {"fetched_at": self.clock()}
        await self.remember(search, body)
        return body, why

    async def _airports(self, http: httpx.AsyncClient, city: City) -> str:
        """The airports of a city, "JFK,EWR,LGA": Google Flights takes no city code ("NYC")."""
        if city.code in {code for code, _ in KNOWN.values()} and (own := india.airports(city.code)):
            return ",".join(own)
        try:
            asked = {"term": city.name, "locale": "en", "types[]": "airport"}
            r = await http.get(PLACES, params=asked)
            r.raise_for_status()
            places = _valid(Place, r.json())
        except (httpx.HTTPError, ValueError):
            places = []  # for many cities the city code is also the airport code
        # Weight 1 is an airport with no airline flights, such as Van Nuys (VNY).
        codes = [p.code for p in places if p.city_code == city.code and p.weight > 1]
        return ",".join(codes) or city.code

    async def _city(self, http: httpx.AsyncClient, said: str) -> tuple[City | None, str]:
        """The city that the user means, and a note when the name can mean two. Or None and the
        name that looks most like it. The place service also answers with names that are only a
        little like the one asked ("Philly": Belize City), so a guess is asked, never searched."""
        if known := known_city(said):
            return City(code=known[0], name=known[1]), ""
        key = plain(said)
        if key not in self.cities:
            r = await http.get(PLACES, params={"term": said, "locale": "en", "types[]": "city"})
            r.raise_for_status()
            if len(self.cities) > 1000:  # the keys are user input: keep the table bounded
                self.cities.clear()
            self.cities[key] = _valid(City, r.json())
        rows, town = self.cities[key], plain(said.partition(",")[0])
        same = [c for c in rows if plain(c.name) == town]
        same = same or [c for c in rows if town and plain(c.name).startswith(f"{town} ")][:1]
        if not same:
            names = {k: name for k, (_, name) in KNOWN.items()} | {
                plain(c.name): c.name for c in rows
            }
            near = [n for n in names if f" {town} " in f" {n} "]
            near = near or difflib.get_close_matches(town, names, 1, 0.7)
            return None, names[near[0]] if town and near else ""
        if "," not in said:  # the own country first, then the city that most people ask for
            same.sort(key=lambda c: (c.country == self.region.upper(), c.weight), reverse=True)
        city = same[0]
        if any(c.weight * 100 > city.weight for c in same[1:]):
            return city, f"I read {said} as {city.name}, {city.country_name}."
        return city, ""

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

    async def _hotels(self, args: dict[str, str], avoid: list[str], cheapest: bool) -> Found:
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

        stars, limit = read_limit(args, "star_rating"), read_limit(args, "max_price")
        base = Found(site="Booking.com", link=booking(place))
        if rooms > 1:
            base.unchecked.append(f"a price for {rooms} rooms")
        if not self.key:
            return replace(base, note="Live hotel prices are off.")
        params = {
            "q": place,
            "checkInDate": checkin,
            "checkOutDate": checkout,
        } | self._place()
        if stars:
            params["hotelClass"] = str(stars)
        if limit:
            params["maxPrice"] = str(limit)
        if args.get("has_wifi") == "True":
            params["amenity[]"] = "hotelFreeWifi"
        body, why = await self._hasdata(HOTELS, params)
        base.credits = CREDITS[HOTELS]
        base.sources = {"Google Hotels": not why}
        if why:
            return replace(base, note=f"The hotel price service {why}.")
        fit = [
            p
            for p in _valid(Property, body.get("properties"))
            if p.type != "vacation rental"
            and p.name not in avoid
            and (stars is None or p.stars in (None, stars))
            and (limit is None or (p.rate and p.rate.amount and p.rate.amount <= limit))
            and (p.rating or 0) >= float(args.get("min_rating", 0))
        ]
        for wish in split_wish(args.get("wish", "")):
            if some := [p for p in fit if offers_wish(p.amenities, wish)]:
                fit = some
            else:
                base.unchecked.append(wish)
        if cheapest:  # a hotel with no price goes last
            fit.sort(key=lambda p: (p.rate and p.rate.amount) or math.inf)
        # The source was asked for these two, but a hotel counts only when its own data says it.
        if stars and any(p.stars is None for p in fit[:SHOWN]):
            base.unchecked.append(name_wish("star_rating", args["star_rating"], self.currency))
        if args.get("has_wifi") == "True" and not all(
            offers_wish(p.amenities, "wifi") for p in fit[:SHOWN]
        ):
            base.unchecked.append(name_wish("has_wifi", "True", self.currency))
        offers = []
        for p in fit[:KEPT_OFFERS]:
            link = safe_link(p.link or "")
            host = urlsplit(link).hostname if link else None
            option = {"hotel_name": p.name}
            if p.rate and p.rate.amount:
                option["price_per_night"] = self._money(p.rate.amount) + (
                    "" if p.rate.lowest else BEFORE_TAXES
                )
            if p.rating:
                option["rating"] = f"{round(p.rating, 1):g} of 5" + (
                    f", {p.reviews:,} reviews" if p.reviews else ""
                )
            option["link"] = link or booking(f"{p.name}, {place}")
            option["site"] = host.removeprefix("www.") if host else "Booking.com"
            offers.append(
                Offer(
                    kind="hotel",
                    option=option,
                    price=round(p.rate.amount) if p.rate and p.rate.amount else None,
                    day=checkin,
                    nights=nights,
                    stars=p.stars,
                    rating=p.rating,
                    amenities=p.amenities or [],
                    source="Google Hotels",
                    seller=next(
                        (
                            s.source
                            for s in _valid(SellerRate, p.prices)
                            if p.rate and s.rate.amount == p.rate.amount
                        ),
                        "",
                    ),
                    **stamp(body["fetched_at"]),
                )
            )
        if not offers:
            kind = f"{stars} star hotel" if stars else "hotel"
            under = f" under {self._money(limit)} a night" if limit else ""
            note = f"The hotel price service found no {kind}{under} for this stay."
            return replace(base, note=note, answered=True)
        return replace(base, options=[o.option for o in offers[:SHOWN]], offers=offers)
