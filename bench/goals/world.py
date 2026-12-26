"""The travel services for the 50 goals, with no network: recorded prices behind the real HTTP code
of agent/travel.py.

- Free flight prices (Aviasales): recorded on 2026-12-17, with their real gaps.
- Hotels in Goa: one real answer of Google Hotels, 2026-12-17. Other cities: made up.
- Google Flights: made up from the recorded prices of the route: a real search costs credits.
  It knows the recorded flights of the day and three more.

Nothing is random: the same search always gives the same answer. A search outside the recording
finds nothing and is counted in `missing`.
"""

from __future__ import annotations

import json
import re
import zlib
from datetime import date, timedelta
from functools import cache
from math import ceil
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import urlencode

import httpx

from agent.cities import KNOWN, known_city, plain

Json = dict[str, Any]
TODAY = date(2026, 12, 17)
FILES = Path(__file__).parent / "recordings"
FLIGHTS: dict[str, list[list[Any]]] = json.loads((FILES / "flights.json").read_text())
AIRLINES = {
    "6E": "IndiGo",
    "AI": "Air India",
    "IX": "Air India Express",
    "QP": "Akasa Air",
    "SG": "SpiceJet",
}
AVIASALES_PATH = r"/search/([A-Z]{3})(\d{4})([A-Z]{3})(\d{4})?(\d{1,2})"
AIRPORTS = {"GOI": ["GOI", "GOX"], "DEL": ["DEL", "DXN"], "BOM": ["BOM", "NMI"]}
CITY_OF = {a: city for city, airports in AIRPORTS.items() for a in airports}
CABIN_PRICE = {"economy": 1.0, "premiumEconomy": 1.7, "business": 3.5, "first": 6.0}
HOTELS = [  # in the cities with no recording: name, stars, price of a night, rating, amenities
    ("Backpackers Yard", None, 900, 4.1, ["Free Wi-Fi"]),
    ("Station Inn", 2, 1400, 3.6, ["Free parking"]),
    ("Courtyard Stay", 3, 2300, 4.2, ["Free Wi-Fi", "Breakfast ($)"]),
    ("Lotus Residency", 3, 2900, 3.9, ["Free Wi-Fi", "Outdoor pool"]),
    ("Old Fort Hotel", 4, 4600, 4.4, ["Free Wi-Fi", "Outdoor pool", "Spa"]),
    ("Grand Mahal", 5, 9800, 4.6, ["Free Wi-Fi", "Outdoor pool", "Spa", "Fitness center"]),
]
PRICE_OF = {"VNS": 0.9, "JAI": 1.0, "UDR": 1.2, "COK": 1.0, "DEL": 1.3, "BOM": 1.6, "BLR": 1.3}


def rooms(people: int) -> int:
    """Two adults share a room."""
    return ceil(people / 2)


@cache
def legs(origin: str, dest: str, day: str) -> list[Json]:
    """The flights of a day, one way, for one adult: the recorded ones first (`free`)."""
    rows = FLIGHTS.get(f"{origin}-{dest}", [])
    found = [
        {"time": r[1], "code": r[2], "stops": r[3], "price": r[4], "ends": r[5:7], "free": True}
        for r in rows
        if r[0] == day
    ]
    if rows:
        usual = median(r[4] for r in rows)
        busy = 1.15 if date.fromisoformat(day).weekday() in (4, 6) else 1.0  # Friday and Sunday
        for n, code in enumerate(("6E", "AI", "SG")):
            luck = zlib.crc32(f"{origin}{dest}{day}{code}".encode()) % 30 / 100
            found.append(
                {
                    "time": f"{7 + 5 * n:02}:{5 * (n + 1):02}",
                    "code": code,
                    "stops": n // 2,
                    "price": round(usual * busy * (1.0 + luck + 0.05 * n)),
                    "ends": [AIRPORTS.get(origin, [origin])[0], AIRPORTS.get(dest, [dest])[0]],
                    "free": False,
                }
            )
    return [f | {"airline": AIRLINES[f["code"]]} for f in found]


@cache
def hotels(city: str) -> list[Json]:
    if city == "GOI":
        rows: list[Json] = json.loads((FILES / "hotels_goa.json").read_text())
        return rows
    name = next((name for code, name in KNOWN.values() if code == city), "")
    factor = PRICE_OF.get(city, 1.0)
    keys = ("name", "stars", "price", "rating", "reviews", "amenities")
    return [
        dict(zip(keys, (f"{name} {n}", s, round(p * factor), r, 640, a), strict=True))
        for n, s, p, r, a in HOTELS
        if name
    ]


def city_in(text: str) -> str | None:
    """The code of the city in a hotel search: "Goa", "hotels near the beach in Goa"."""
    if known := known_city(text):
        return known[0]
    said = f" {plain(text)} "
    return next((code for key, (code, _) in KNOWN.items() if f" {key} " in said), None)


def _ddmm(day: str) -> str:
    return day[8:10] + day[5:7]


def _free(q: dict[str, str]) -> list[Json]:
    origin, dest, when, back = (
        q.get(k, "") for k in ("origin", "destination", "departure_at", "return_at")
    )
    two_ways = q.get("one_way") == "false"
    out = []
    for r in FLIGHTS.get(f"{origin}-{dest}-{origin}" if two_ways else f"{origin}-{dest}", []):
        stops = [r[3], *r[9:10]]
        if not r[0].startswith(when) or (two_ways and not r[7].startswith(back)):
            continue
        if q.get("direct") == "true" and any(stops):
            continue
        path = f"/search/{origin}{_ddmm(r[0])}{dest}{_ddmm(r[7]) if two_ways else ''}1"
        row = {"departure_at": f"{r[0]}T{r[1]}:00+05:30", "airline": r[2], "transfers": r[3]}
        row |= {"price": r[4], "origin_airport": r[5], "destination_airport": r[6], "link": path}
        if two_ways:
            row |= {"return_at": f"{r[7]}T{r[8]}:00+05:30", "return_transfers": r[9]}
        out.append(row)
    return sorted(out, key=lambda r: r["price"])[: int(q.get("limit", 30))]


def _google(q: dict[str, str]) -> Json:
    origin, dest = (
        CITY_OF.get(a, a) for a in (q[k].split(",")[0] for k in ("departureId", "arrivalId"))
    )
    day, back, adults = q["outboundDate"], q.get("returnDate"), int(q["adults"])
    home = min((f["price"] for f in legs(dest, origin, back)), default=None) if back else 0
    if token := q.get("bookingToken"):  # two sellers for each flight
        price = int(token.split("|")[-1])
        names = (("Airline site", price + 150), ("MakeMyTrip", price))
        options = [{"together": {"bookWith": n, "price": p}} for n, p in names]
        return {"requestMetadata": {"status": "ok"}, "bookingOptions": options}
    found = []
    if token := q.get("departureToken"):  # the flights back, with the price of both ways
        out = int(token.split("|")[-1])
        origin, dest, day, home = dest, origin, back or "", out
    for f in legs(origin, dest, day) if home is not None else []:
        ends = [f["ends"][0], *["HYD"][: f["stops"]], f["ends"][1]]
        cabin = {"premiumEconomy": "Premium economy"}.get(q["travelClass"], q["travelClass"])
        price = round((f["price"] + home) * CABIN_PRICE[q["travelClass"]] * adults)
        one_more = bool(back) and "departureToken" not in q
        token = f"{f['price']}" if one_more else f"{price}"
        found.append(
            {
                "price": price,
                "departureToken" if one_more else "bookingToken": f"{f['time']}|{token}",
                "flights": [
                    {
                        "airline": f["airline"],
                        "departureAirport": {"id": ends[n], "time": f"{day} {f['time']}"},
                        "arrivalAirport": {"id": ends[n + 1], "time": f"{day} 23:00"},
                        "travelClass": cabin[0].upper() + cabin[1:],
                    }
                    for n in range(f["stops"] + 1)
                ],
            }
        )
    key = {"o": origin, "d": dest, "day": day, "back": back or "", "adults": adults}
    url = f"https://www.google.com/travel/flights?{urlencode(key)}"
    return {"requestMetadata": {"status": "ok", "url": url}, "bestFlights": found}


def _hotels(q: dict[str, str]) -> Json:
    found = []
    for h in hotels(city_in(q["q"]) or ""):
        if q.get("hotelClass") and str(h["stars"]) not in q["hotelClass"].split(","):
            continue
        if "hotelFreeWifi" in q.get("amenity[]", "") and "Free Wi-Fi" not in h["amenities"]:
            continue
        if q.get("maxPrice") and h["price"] > float(q["maxPrice"]):
            continue
        rate = {"beforeTaxesFees": f"₹{h['price']:,}", "extractedBeforeTaxesFees": h["price"]}
        row = {"name": h["name"], "type": "hotel", "ratePerNight": rate}
        row |= {"link": f"https://hotels.example/?{urlencode({'h': h['name']})}"}
        row |= {"overallRating": h["rating"], "reviews": h["reviews"], "amenities": h["amenities"]}
        found.append(row | ({"extractedHotelClass": h["stars"]} if h["stars"] else {}))
    return {"requestMetadata": {"status": "ok"}, "properties": found}


class World:
    """An httpx transport, the credits that its paid searches cost, and the searches that the
    recording does not have."""

    def __init__(self) -> None:
        self.credits, self.missing = 0, 0
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, request: httpx.Request) -> httpx.Response:
        q, path = dict(request.url.params), request.url.path
        if path.endswith("/places2"):
            known = known_city(q["term"]) if q["types[]"] == "airport" else None
            rows = AIRPORTS.get(known[0], [known[0]]) if known else []
            body: Any = [{"code": a, "city_code": CITY_OF.get(a, a), "weight": 9} for a in rows]
        elif path.endswith("/airlines.json"):
            body = [{"code": c, "name": n} for c, n in AIRLINES.items()]
        elif path.endswith("/prices_for_dates"):
            self.missing += f"{q['origin']}-{q['destination']}" not in FLIGHTS
            body = {"success": True, "currency": "inr", "data": _free(q)}
        elif path.endswith("/google/flights"):
            self.credits += 15
            body = _google(q)
            self.missing += not (body.get("bestFlights") or body.get("bookingOptions"))
        elif path.endswith("/google/hotels"):
            self.credits += 10
            body = _hotels(q)
            self.missing += city_in(q["q"]) is None
        else:
            return httpx.Response(404)
        return httpx.Response(200, json=body)


def _iso(ddmm: str) -> str:
    day = date(TODAY.year, int(ddmm[2:]), int(ddmm[:2]))
    return (day if day >= TODAY else day.replace(year=TODAY.year + 1)).isoformat()


def true_flight(option: dict[str, str]) -> Json | None:
    """What a flight option really is, from its link, its airline and its time. `fare` is for one
    adult, all ways. None: no such flight, date or price is in the world, so it is invented."""
    link = httpx.URL(option.get("link", ""))
    if link.host == "www.google.com":
        q = dict(link.params)
        origin, dest, day, back, adults = (q[k] for k in ("o", "d", "day", "back", "adults"))
    elif link.host == "www.aviasales.com" and (m := re.fullmatch(AVIASALES_PATH, link.path)):
        origin, dest, adults = m[1], m[3], m[5]
        day, back = _iso(m[2]), _iso(m[4]) if m[4] else ""
    else:
        return None
    names = option["airlines"].split(" / ")  # "IndiGo / Air India": another airline on the way back
    out = [
        f
        for f in legs(origin, dest, day)
        if f["airline"] == names[0] and f["time"] == option["outbound_departure_time"]
    ]
    if not out:
        return None
    homes = legs(dest, origin, back) if back else [{"price": 0, "stops": 0}]
    if at := option.get("inbound_departure_time"):
        homes = [f for f in homes if f["time"] == at and f["airline"] == names[-1]]
    fares = {(f["price"] + h["price"], max(f["stops"], h["stops"])) for f in out for h in homes}
    if back:  # the recorded prices of both ways together
        fares |= {
            (r[4], max(r[3], r[9]))
            for r in FLIGHTS.get(f"{origin}-{dest}-{origin}", [])
            if (r[0], r[1], AIRLINES[r[2]], r[7]) == (day, out[0]["time"], names[0], back)
        }
    said = int(re.sub(r"\D", "", option["price"].split(" for ")[0]))
    said = round(said / int(adults)) if "in total" in option["price"] else said
    # shortcut: economy only, because no goal asks for another cabin.
    real = next((f for f in fares if abs(f[0] - said) <= 1), None)
    if real is None:
        return None
    nights = (date.fromisoformat(back) - date.fromisoformat(day)).days if back else None
    truth = {"origin": origin, "dest": dest, "day": day, "nights": nights, "fare": real[0]}
    return truth | {"people": int(adults), "stops": real[1], "airlines": names}


def true_hotel(option: dict[str, str]) -> Json | None:
    """The hotel of an option. None: no such hotel, or another price or link."""
    if httpx.URL(option.get("link", "")).params.get("h") != option["hotel_name"]:
        return None
    said = int(re.sub(r"\D", "", option.get("price_per_night", "")) or 0)
    for city in {code for code, _ in KNOWN.values()}:
        for h in hotels(city):
            if h["name"] == option["hotel_name"]:
                return h | {"city": city} if h["price"] == said else None
    return None


def days(first: str, last: str) -> list[str]:
    start, n = date.fromisoformat(first), (date.fromisoformat(last) - date.fromisoformat(first))
    return [(start + timedelta(days=k)).isoformat() for k in range(n.days + 1)]
