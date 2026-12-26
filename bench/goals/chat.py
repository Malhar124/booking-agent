"""A general chat assistant on the 50 goals: what it gets, and what it says.

It gets the recorded prices for the trip as text, because its own web search would find other
prices, which no test can check. It also gets the rules for tax and rooms that the app has as code.
It answers in prose and repeats its claims as JSON, so that score.py can check them.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlencode

from agent.cities import known_city
from agent.trip import Trip, missing
from agent.verify import after
from bench.goals.score import Outcome
from bench.goals.world import CITY_OF, TODAY, days, hotels, legs

Json = dict[str, Any]

SYSTEM = f"""You are a helpful travel assistant for people in India. Today is {TODAY.isoformat()}.
The user describes a trip. Give the user one plan: the best flight, hotel, or both, as they ask.
Below a message you can get live search results. They are the only prices that exist.
If a fact that you need (origin, destination, date or nights) is missing, ask for it and give no
plan.
If no option meets every limit, give the nearest plan and say so.

Rules:
- A flight price is for one adult, one way. A round trip is two single tickets.
- Two adults share a hotel room. A hotel price is for one room and one night, before tax.
- Hotel tax for each room and night, rounded to a rupee: 5% for a price up to 7500, else 18%.

First answer the user in a few sentences. Then end with one JSON block with the same facts:
```json
{{"question": null or "origin" or "destination" or "date" or "nights",
 "flight": null or {{"from": "DEL", "to": "GOI", "date": "YYYY-MM-DD", "time": "HH:MM",
   "airline": "", "return_date": null, "return_time": null, "return_airline": null,
   "travellers": 1, "price_per_adult": 0 (all ways)}},
 "hotel": null or {{"name": "", "check_in": "YYYY-MM-DD", "nights": 1, "price_per_night": 0}},
 "total": null or the rupees for all travellers, all nights and the hotel tax,
 "not_met": [each limit of the user that this plan does not meet],
 "not_checked": [each wish of the user that the results cannot prove]}}
```"""


def _flights(origin: str, dest: str, on: list[str]) -> list[str]:
    rows = [f"Flights {origin} to {dest}: date, time, airline, stops, price for one adult"]
    for day in on:
        for f in legs(origin, dest, day):
            rows.append(f"{day}, {f['time']}, {f['airline']}, {f['stops']}, {f['price']}")
    return rows


def results(trip: Trip) -> str:
    """The search results for a trip as the app reads it: each flight of its days and each hotel of
    its city. "": the app would ask a question first."""
    if missing(trip) or not trip.destination:
        return ""
    dest = (known_city(str(trip.destination.value)) or ("", ""))[0]
    nights, rows = int(trip.nights.value) if trip.nights else 0, []
    if trip.wants_flight and trip.origin and trip.date_from and trip.date_to:
        origin = (known_city(str(trip.origin.value)) or ("", ""))[0]
        out = days(str(trip.date_from.value), str(trip.date_to.value))
        rows += _flights(origin, dest, out)
        if nights:
            rows += _flights(dest, origin, [after(d, nights) for d in out])
    if trip.hotel:
        rows.append(f"Hotels in {dest}: name | stars | price | rating | amenities")
        for h in hotels(dest):
            stars, amenities = h["stars"] or "not given", ", ".join(h["amenities"])
            rows.append(f"{h['name']} | {stars} | {h['price']} | {h['rating']} | {amenities}")
    return "\n\nSearch results:\n" + "\n".join(rows)


def _city(code: Any) -> str:
    known = known_city(str(code))
    return CITY_OF.get(str(code), known[0] if known else str(code))


def outcome(answer: str, asked: list[str]) -> Outcome:
    """The claims of an answer in the form that score.py checks. An answer with no JSON has none."""
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", answer, re.S)
    try:
        said = json.loads(blocks[-1]) if blocks else {}
    except ValueError:
        said = {}
    out = Outcome(text=answer, asked=asked)
    if f := said.get("flight"):
        q = {"o": _city(f["from"]), "d": _city(f["to"]), "day": f["date"]}
        q |= {"back": f.get("return_date") or "", "adults": f.get("travellers") or 1}
        airlines = dict.fromkeys(a for a in (f["airline"], f.get("return_airline")) if a)
        out.flight = {
            "link": f"https://www.google.com/travel/flights?{urlencode(q)}",
            "airlines": " / ".join(airlines),
            "outbound_departure_time": f["time"],
            "price": f"{round(f['price_per_adult'])} for 1 adult",
        }
        if f.get("return_time"):
            out.flight["inbound_departure_time"] = f["return_time"]
    if h := said.get("hotel"):
        out.hotel = {
            "hotel_name": h["name"],
            "price_per_night": str(round(h["price_per_night"])),
            "link": f"https://hotels.example/?{urlencode({'h': h['name']})}",
        }
        out.stay = (h["check_in"], h["nights"])
    out.total = round(said["total"]) if said.get("total") else None
    out.admits = [str(x) for x in said.get("not_met") or []]
    out.open = [str(x) for x in said.get("not_checked") or []]
    return out


def question(answer: str) -> str | None:
    """The field that the answer asks for."""
    m = re.search(r'"question":\s*"(\w+)"', answer)
    return m[1] if m else None
