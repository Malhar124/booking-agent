"""Is the chosen plan the true best? 40 trips on the recorded prices. The truth comes from every
pair of the raw data of the world, with its own score and tax: it uses no code of the solver."""

from datetime import date, timedelta

import pytest

from agent.script import Script
from agent.tools import Tools
from agent.travel import Travel
from agent.trip import Trip, change, read
from bench.goals.world import TODAY, World, days, hotels, legs, rooms, true_flight, true_hotel

STOP, RATING, WISH = 1000, 1000, 3000  # the default costs, written here again on purpose
CITY = {"DEL": "Delhi", "BOM": "Mumbai", "BLR": "Bangalore", "GOI": "Goa", "COK": "Kochi"}
CITY |= {"HYD": "Hyderabad", "VNS": "Varanasi"}
MONTHS = {"January": ("2027-01-01", "2027-01-31"), "February": ("2027-02-01", "2027-02-28")}
ROUTES = [("DEL", "GOI"), ("BOM", "GOI"), ("DEL", "BOM"), ("DEL", "BLR"), ("DEL", "VNS")]
ROUTES += [("HYD", "GOI"), ("BLR", "GOI"), ("DEL", "COK")]


def worlds():
    """8 routes, each with 5 trips: another month, party, stay, budget and limit."""
    for r, (origin, dest) in enumerate(ROUTES):
        for k in range(5):
            people, nights = (1, 2, 2, 4, 3)[k], (3, 4, 2, 3, 5)[(k + r) % 5]
            yield {
                "from": origin,
                "to": dest,
                "month": ("January", "February")[(r + k) % 2],
                "people": people,
                "nights": nights,
                "budget": (None, 14_000, 30_000, 9_000, 18_000)[(k + r) % 5],  # for one person
                "max_stops": 0 if k == 2 else 9,
                "min_rating": 4.0 if k == 3 else 0,
                "wish": "a pool" if k == 4 else "",
            }


WORLDS = list(worlds())


def tax(price):
    return round(price * (0.05 if price <= 7500 else 0.18) + 1e-9)


def every_plan(w, live_on=None):
    """(score, total) of each pair of the free flights and the hotels that breaks no limit, or with
    the live flights of one day."""
    out, n, party = [], w["nights"], w["people"]
    for day in [live_on] if live_on else days(*MONTHS[w["month"]]):
        back = (date.fromisoformat(day) + timedelta(days=n)).isoformat()
        for f in legs(w["from"], w["to"], day):
            for h in legs(w["to"], w["from"], back):
                stops = max(f["stops"], h["stops"])
                if not (live_on or f["free"] and h["free"]) or stops > w["max_stops"]:
                    continue
                fare = (f["price"] + h["price"]) * party
                for r in hotels(w["to"]):
                    if (r["rating"] or 0) < w["min_rating"]:
                        continue
                    stay = (r["price"] + tax(r["price"])) * rooms(party) * n
                    if w["budget"] and fare + stay > w["budget"] * party:
                        continue
                    score = fare + stay + STOP * stops * party
                    score += round(RATING * (5 - (r["rating"] or 3)) * rooms(party) * n)
                    if w["wish"] and "pool" not in " ".join(r["amenities"]).lower():
                        score += WISH * rooms(party) * n
                    out.append((score, fare + stay))
    return out


def trip_of(w):
    said = f"{CITY[w['from']]} to {CITY[w['to']]} in {w['month']} for {w['nights']} nights, "
    trip = read(f"{said}{w['people']} people, flight and hotel", Trip(), TODAY)
    if w["budget"]:
        trip = change(trip, "budget_inr", w["budget"] * w["people"], TODAY)
    if w["max_stops"] == 0:
        trip = change(trip, "max_stops", 0, TODAY)
    if w["min_rating"]:
        trip = change(trip, "min_rating", w["min_rating"], TODAY)
    return change(trip, "prefer", [w["wish"]], TODAY) if w["wish"] else trip


async def solved(trip):
    world = World()
    travel = Travel(
        "token", "key", world.transport, lambda: TODAY, currency="INR", region="in"
    )  # fmt: skip
    return await Script(Tools(travel, trip)).run(), world


def total(w, plan):
    """The total from the raw data of the world."""
    flight, hotel = true_flight(plan.flight.option), true_hotel(plan.hotel.option)
    stay = (hotel["price"] + tax(hotel["price"])) * rooms(w["people"]) * w["nights"]
    return flight["fare"] * w["people"] + stay


def score(w, plan):
    hotel = true_hotel(plan.hotel.option)
    stay = rooms(w["people"]) * w["nights"]
    out = total(w, plan) + STOP * true_flight(plan.flight.option)["stops"] * w["people"]
    out += round(RATING * (5 - (hotel["rating"] or 3)) * stay)
    return out + (
        WISH * stay if w["wish"] and "pool" not in " ".join(hotel["amenities"]).lower() else 0
    )


@pytest.mark.parametrize("w", WORLDS, ids=lambda w: f"{w['from']}-{w['to']}-{w['people']}")
async def test_the_plan_is_the_true_best_of_all_combinations(w):
    got, world = await solved(trip_of(w))
    truth = every_plan(w)
    assert world.credits <= 45
    assert got.total == total(w, got)
    if not truth:
        assert bool(got.missed) != bool(every_plan(w, live_on=got.flight.day))
        assert got.ways if got.missed else got.flight.source == "Google Flights"
        return
    assert not got.missed
    assert score(w, got) == min(s for s, _ in truth)
    cheapest = next(p for p in [got, *got.others] if "cheapest" in p.label.lower())
    if "Next" not in cheapest.label:
        assert cheapest.total == min(t for _, t in truth)


def test_the_worlds_have_both_kinds():
    fits = [bool(every_plan(w)) for w in WORLDS]
    assert len(WORLDS) == 40 and fits.count(True) >= 20 and fits.count(False) >= 5


@pytest.mark.parametrize(
    "w", [w for w in WORLDS if every_plan(w)], ids=lambda w: f"{w['from']}-{w['to']}-{w['people']}"
)
async def test_a_budget_that_only_the_cheapest_plan_meets_still_finds_it(w):
    least = min(t for _, t in every_plan(w))
    got, world = await solved(change(trip_of(w), "budget_inr", least, TODAY))
    assert (got.missed, got.total) == ([], least)
    assert world.credits <= 45
