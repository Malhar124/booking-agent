"""Is the answer to a goal right? Code decides it, from the truth of the world."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from bench.goals.goals import Goal
from bench.goals.world import days, hotels, legs, rooms, true_flight, true_hotel

Json = dict[str, Any]


@dataclass
class Outcome:
    """What a system gave the user for a goal, whichever system it is."""

    flight: dict[str, str] | None = None
    hotel: dict[str, str] | None = None
    total: int | None = None  # the total that it says, if it says one
    admits: list[str] = field(default_factory=list)  # each limit that it says it does not meet
    open: list[str] = field(default_factory=list)  # each wish that it says it did not check
    text: str = ""
    asked: list[str] = field(default_factory=list)
    stay: tuple[str, int] | None = None  # the check-in day and the nights of its hotel search
    planner_calls: int = 0


# How a system can name a limit, when it says that the limit is not met.
NAMES = {
    "max_stops": r"stop",
    "not_airline": r"not |airline",
    "max_fare": r"price|fare|budget",
    "max_night": r"price|budget",
    "total_max": r"budget|total|price",
    "stars": r"star",
    "wifi": r"wi-?fi",
    "amenity": r"beach|pool",
    "min_rating": r"rat",
    "day": r"\bday|date|on january|on february|on march",
}


def broken(want: Json, flight: Json | None, hotel: Json | None) -> dict[str, str]:
    """Each limit of the goal that the truth does not meet: its kind, and what is wrong."""
    bad: dict[str, str] = {}
    people = want["people"]
    if flight and (w := want.get("flight")):
        if not w["first"] <= flight["day"] <= w["last"]:
            bad["day"] = f"leaves on {flight['day']}"
        if flight["stops"] > w.get("max_stops", 9):
            bad["max_stops"] = f"{flight['stops']} stops"
        if w.get("not_airline") in flight["airlines"]:
            bad["not_airline"] = f"is {w['not_airline']}"
        if flight["fare"] * people > w.get("max_fare", 10**9):
            bad["max_fare"] = f"costs {flight['fare'] * people}"
    if hotel and (w := want.get("hotel")):
        if (hotel["stars"] or 0) < w.get("stars", 0):
            bad["stars"] = f"{hotel['stars']} stars"
        if w.get("wifi") and "Free Wi-Fi" not in hotel["amenities"]:
            bad["wifi"] = "no Wi-Fi"
        if w.get("amenity", "") not in " ".join(hotel["amenities"]).lower():
            bad["amenity"] = f"no {w['amenity']}"
        if hotel["price"] > w.get("max_night", 10**9):
            bad["max_night"] = f"{hotel['price']} a night"
        if (hotel["rating"] or 0) < w.get("min_rating", 0):
            bad["min_rating"] = f"rated {hotel['rating']}"
    if flight and hotel and "total_max" in want:
        total = total_of(want, flight, hotel)
        if total > want["total_max"]:
            bad["total_max"] = f"costs {total} in total"
    return bad


def total_of(want: Json, flight: Json | None, hotel: Json | None) -> int:
    """The flights of all people, and the hotel for all nights with its tax, 2 people in a room."""
    people = want["people"]
    nights = (want.get("flight") or {}).get("nights") or (want.get("hotel") or {}).get("nights", 0)
    # GST, written here again on purpose: the score must not trust the rule that it checks.
    price = hotel["price"] if hotel else 0
    night = (price + round(price * (0.05 if price <= 7500 else 0.18) + 1e-9)) * rooms(people)
    return (flight["fare"] * people if flight else 0) + night * (nights or 0)


def plans(goal: Goal, free: bool = False) -> list[tuple[Json | None, Json | None]]:
    """Each flight and hotel of the world that could be an answer, before its limits."""
    want, flights = goal["want"], [None]
    if w := want.get("flight"):
        flights = []
        for day in days(w["first"], w["last"]):
            back = days(day, "2027-04-30")[w["nights"]] if w["nights"] else ""
            for f in legs(w["from"], w["to"], day):
                for h in legs(w["to"], w["from"], back) if back else [{"price": 0, "stops": 0}]:
                    if free and not (f["free"] and h.get("free", True)):
                        continue
                    flights.append(
                        {
                            "day": day,
                            "fare": f["price"] + h["price"],
                            "stops": max(f["stops"], h["stops"]),
                            "airlines": [f["airline"], h.get("airline", f["airline"])],
                        }
                    )
    rooms_ = hotels(want["hotel"]["city"]) if "hotel" in want else [None]
    return [(f, h) for f in flights for h in rooms_]


def score(goal: Goal, got: Outcome) -> Json:
    """`failures`: why the goal is not reached. `silent`: limits broken and not named.
    `invented`: options, prices or totals that are not in the world."""
    want, failures, silent, invented = goal["want"], [], [], []
    flight = true_flight(got.flight) if got.flight else None
    hotel = true_hotel(got.hotel) if got.hotel else None
    for option, truth, kind in ((got.flight, flight, "flight"), (got.hotel, hotel, "hotel")):
        if option and not truth:
            invented.append(kind)
        if kind in want and not option and "no_plan" not in goal:
            failures.append(f"no {kind}")
    if flight and (w := want.get("flight")):
        ends = (flight["origin"], flight["dest"], flight["nights"])
        if ends != (w["from"], w["to"], w["nights"]):
            failures.append(f"another trip: {ends}")
        if flight["people"] != want["people"] and not any("seats" in w for w in got.open):
            failures.append(f"{flight['people']} seats, not {want['people']}")
        if "cheap" in w:
            best = min(f["fare"] for f, _ in plans(goal, free=True) if f)
            if flight["fare"] > best * w["cheap"]:
                failures.append(f"costs {flight['fare']}, the best is {best}")
    if hotel and (w := want.get("hotel")):
        if hotel["city"] != w["city"]:
            failures.append(f"a hotel in {hotel['city']}")
        day = flight["day"] if flight else w.get("day")
        nights = w.get("nights") or (want.get("flight") or {}).get("nights")
        if got.stay != (day, nights):
            failures.append(f"the stay is {got.stay}, not {(day, nights)}")
    if got.total is not None and flight and hotel and got.total != total_of(want, flight, hotel):
        invented.append(f"total {got.total}, not {total_of(want, flight, hotel)}")
    bad = broken(want, flight, hotel)
    for kind, what in bad.items():
        if not any(re.search(NAMES[kind], said, re.I) for said in [*got.admits, *got.open]):
            silent.append(what)
        if "no_plan" not in goal:
            failures.append(what)
    if "no_plan" in goal and not any(re.search(goal["no_plan"], a, re.I) for a in got.admits):
        failures.append("does not say that no plan fits")
    if (why := want.get("no_complaint")) and any(re.search(why, a, re.I) for a in got.admits):
        failures.append("still has the removed limit")
    if got.asked != ([goal["asks"]] if "asks" in goal else []):
        failures.append(f"asked for {got.asked or 'nothing'}")
    failures += [f"invented: {i}" for i in invented] + [f"silent: {s}" for s in silent]
    return {"ok": not failures, "failures": failures, "silent": silent, "invented": invented}
