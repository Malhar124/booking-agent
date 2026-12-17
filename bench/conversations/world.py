"""A small made-up travel world behind the real HTTP code of agent/travel.py.

It answers in the format of the real services (Aviasales, HasData). The world knows the truth of
each option, also what an answer does not say. So a check can ask: is this option what the user
wanted? Nothing here is random: the same search always gives the same answer.
"""

from __future__ import annotations

import zlib
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

TODAY = date(2027, 2, 1)
# city -> city code, airports
CITIES = {
    "new york": ("NYC", ["JFK", "EWR"]),
    "los angeles": ("LAX", ["LAX"]),
    "san francisco": ("SFO", ["SFO"]),
    "chicago": ("CHI", ["ORD", "MDW"]),
    "boston": ("BOS", ["BOS"]),
    "denver": ("DEN", ["DEN"]),
    "miami": ("MIA", ["MIA"]),
    "seattle": ("SEA", ["SEA"]),
    "san diego": ("SAN", ["SAN"]),
    "austin": ("AUS", ["AUS"]),
    "london": ("LON", ["LHR", "LGW"]),
    "paris": ("PAR", ["CDG", "ORY"]),
}
CITY_OF = {a: code for code, airports in CITIES.values() for a in [code, *airports]}
# IATA code, the name on Google, the name in the Aviasales list, stops. The cheapest has stops.
AIRLINES = [
    ("UA", "United", "United Airlines", 1),
    ("B6", "JetBlue", "JetBlue Airways", 2),
    ("DL", "Delta", "Delta Air Lines", 0),
    ("AA", "American", "American Airlines", 1),
    ("AS", "Alaska", "Alaska Airlines", 0),
]
CABIN_NAME = {"premiumEconomy": "Premium economy"}  # the others: "Economy", "Business", "First"
CABIN_PRICE = {"economy": 1.0, "premiumEconomy": 1.8, "business": 4.0, "first": 7.0}
# No flight at all on these days, so only another day helps.
NO_FLIGHTS = {
    ("BOS", "DEN", "2027-03-05"),
    ("SEA", "AUS", "2027-03-12"),
    ("CHI", "MIA", "2027-04-02"),
}
# The cache of Aviasales has no price for these days: Google Flights has one.
NOT_CACHED = {("CHI", "SEA", "2027-03-09"), ("AUS", "BOS", "2027-03-16")}

HOTELS = [  # name, stars, price a night, amenities
    ("Budget Inn", 2, 70, ["Free parking"]),
    ("Corner Lodge", 3, 110, ["Free Wi-Fi", "Free parking"]),
    ("Garden Hotel", 3, 140, ["Free Wi-Fi", "Breakfast"]),
    ("City Suites", 4, 190, ["Free Wi-Fi", "Fitness center"]),
    ("Harbor House", 4, 230, ["Free Wi-Fi", "Beach access", "Outdoor pool"]),
    ("Plaza", 4, 260, ["Wi-Fi ($)", "Outdoor pool", "Spa"]),
    ("Grand Palace", 5, 420, ["Free Wi-Fi", "Spa", "Indoor pool"]),
    ("Royal Bay", 5, 510, ["Free Wi-Fi", "Beach access", "Spa"]),
]


def flights(origin: str, dest: str, day: str) -> list[dict[str, Any]]:
    """The real flights of a day. `price` is for one adult in economy."""
    if origin == dest or (origin, dest, day) in NO_FLIGHTS:
        return []
    base = 90 + zlib.crc32(f"{origin}{dest}{day}".encode()) % 60
    return [
        {
            "id": f"{origin}-{dest}-{day}-{code}",
            "code": code,
            "airline": name,
            "stops": stops,
            "time": f"{6 + 3 * n:02}:{base % 60:02}",
            "price": base + 45 * n,
        }
        for n, (code, name, _, stops) in enumerate(AIRLINES)
    ]


def hotels(place: str) -> list[dict[str, Any]]:
    factor = 4 if "aspen" in place.lower() else 1  # Aspen has no cheap hotel
    area = place.split(",")[0].strip()
    return [
        {"name": f"{area} {name}", "stars": s, "price": p * factor, "amenities": a, "place": place}
        for name, s, p, a in HOTELS
    ]


def _places(q: dict[str, str]) -> Any:
    term = q["term"].strip().lower()
    if term not in CITIES:
        return []
    code, airports = CITIES[term]
    if q["types[]"] == "city":
        return [{"code": code, "name": term.title()}]
    return [{"code": a, "city_code": code, "weight": 9} for a in airports]


def _aviasales(q: dict[str, str]) -> Any:
    origin, dest, when = q["origin"], q["destination"], q["departure_at"]
    days = [when]
    if len(when) == 7:  # a month
        first = date.fromisoformat(f"{when}-01")
        days = [(first + timedelta(days=n)).isoformat() for n in range(31)]
        days = [d for d in days if d[:7] == when]
    rows = []
    for day in days:
        if (origin, dest, day) in NOT_CACHED:
            continue
        for f in flights(origin, dest, day)[:3]:  # the cache never has all airlines
            if q.get("direct") == "true" and f["stops"]:
                continue
            row = {
                "airline": f["code"],
                "price": f["price"],
                "departure_at": f"{day}T{f['time']}:00-05:00",
                "transfers": f["stops"],
                "origin_airport": next(a for a, c in CITY_OF.items() if c == origin and a != c)
                if origin in ("NYC", "CHI", "LON", "PAR")
                else origin,
                "destination_airport": dest if dest not in ("NYC", "CHI", "LON", "PAR") else None,
                "link": f"/t/{f['id']}",
            }
            if back := q.get("return_at"):
                if len(back) == 7:  # a month: one return for each departure, 2 to 7 days later
                    nights = 2 + int(day[-2:]) % 6
                    back = (date.fromisoformat(day) + timedelta(days=nights)).isoformat()
                    if back[:7] != q["return_at"]:
                        continue
                if not flights(dest, origin, back):
                    continue
                row |= {
                    "price": round(f["price"] * 1.9),
                    "return_at": f"{back}T18:00:00-05:00",
                    "return_transfers": f["stops"],
                }
            rows.append(row)
    rows.sort(key=lambda r: r["price"])
    return {"success": True, "currency": "usd", "data": rows[: int(q.get("limit", 30))]}


def _google(q: dict[str, str]) -> Any:
    origin, dest = (CITY_OF[q[k].split(",")[0]] for k in ("departureId", "arrivalId"))
    day, cabin, adults = q["outboundDate"], q["travelClass"], int(q["adults"])
    ways = 1.9 if q["type"] == "roundTrip" else 1
    found = []
    for f in flights(origin, dest, day):
        legs = f["stops"] + 1
        ends = [origin, *["DFW", "ATL"][: f["stops"]], dest]
        found.append(
            {
                "price": round(f["price"] * CABIN_PRICE[cabin] * adults * ways),
                "flights": [
                    {
                        "airline": f["airline"],
                        "departureAirport": {"id": ends[n], "time": f"{day} {f['time']}"},
                        "arrivalAirport": {"id": ends[n + 1], "time": f"{day} 23:00"},
                        "travelClass": CABIN_NAME.get(cabin, cabin.title()),
                    }
                    for n in range(legs)
                ],
            }
        )
    key = {"o": origin, "d": dest, "day": day, "cabin": cabin, "adults": adults}
    url = f"https://www.google.com/travel/flights?{urlencode(key)}"
    return {"requestMetadata": {"status": "ok", "url": url}, "bestFlights": found}


def _hotels(q: dict[str, str]) -> Any:
    found = []
    for h in hotels(q["q"]):
        if q.get("hotelClass") and str(h["stars"]) not in q["hotelClass"].split(","):
            continue
        if "hotelFreeWifi" in q.get("amenity[]", "") and "Free Wi-Fi" not in h["amenities"]:
            continue
        if q.get("maxPrice") and h["price"] > float(q["maxPrice"]):
            continue
        found.append(
            {
                "name": h["name"],
                "type": "hotel",
                "link": f"https://hotels.example/{urlencode({'h': h['name']})}",
                "ratePerNight": {"lowest": f"${h['price']}", "extractedLowest": h["price"]},
                "overallRating": 4.2,
                "reviews": 900,
                "hotelClass": f"{h['stars']}-star hotel",
                "extractedHotelClass": h["stars"],
                "amenities": h["amenities"],
            }
        )
    return {"requestMetadata": {"status": "ok"}, "properties": found}


class World:
    """An httpx transport, and the credits that the paid searches would have cost."""

    def __init__(self) -> None:
        self.credits = 0
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, request: httpx.Request) -> httpx.Response:
        q, path = dict(request.url.params), request.url.path
        if path.endswith("/places2"):
            return httpx.Response(200, json=_places(q))
        if path.endswith("/airlines.json"):
            return httpx.Response(200, json=[{"code": c, "name": n} for c, _, n, _ in AIRLINES])
        if path.endswith("/prices_for_dates"):
            return httpx.Response(200, json=_aviasales(q))
        if path.endswith("/google/flights"):
            self.credits += 15
            return httpx.Response(200, json=_google(q))
        if path.endswith("/google/hotels"):
            self.credits += 10
            return httpx.Response(200, json=_hotels(q))
        return httpx.Response(404)


def truth(option: dict[str, str]) -> dict[str, Any]:
    """What an option really is: a flight (by its link), a hotel (by its name) or a restaurant."""
    link = httpx.URL(option.get("link", ""))
    if link.host == "www.aviasales.com":
        origin, dest, *day, code = link.path.removeprefix("/t/").split("-")
        day_ = "-".join(day)
        f = next(f for f in flights(origin, dest, day_) if f["code"] == code)
        return f | {"origin": origin, "dest": dest, "date": day_, "cabin": "economy"}
    if link.host == "www.google.com":
        q = dict(link.params)
        f = next(
            f
            for f in flights(q["o"], q["d"], q["day"])
            if f["airline"] == option["airlines"] and f["time"] == option["outbound_departure_time"]
        )
        price = round(f["price"] * CABIN_PRICE[q["cabin"]])
        return f | {
            "origin": q["o"],
            "dest": q["d"],
            "date": q["day"],
            "cabin": q["cabin"],
            "price": price,
        }
    if "hotel_name" in option:
        name = option["hotel_name"]
        area = next(name.removesuffix(h[0]).strip() for h in HOTELS if name.endswith(h[0]))
        return next(h for h in hotels(area) if h["name"] == name)
    return dict(option)
