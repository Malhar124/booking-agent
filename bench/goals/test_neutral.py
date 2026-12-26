"""Does a seller change the plan? The 40 trips of test_solver.py, with other sellers, commissions
and advertisements in the answers of the sources. And: does the app name the sources that answered?
"""

import json

import httpx
import pytest

from agent.script import Script
from agent.tools import Tools
from agent.travel import Travel
from bench.goals.test_solver import WORLDS, trip_of
from bench.goals.world import TODAY, World

SOURCES = {"/prices_for_dates": "Aviasales", "/google/flights": "Google Flights"}
SOURCES |= {"/google/hotels": "Google Hotels"}


class Market(World):
    """The world, with a seller and a commission on each row. `turn` changes who sells what."""

    def __init__(self, turn: int, broken: str = "") -> None:
        super().__init__()
        self.turn, self.broken, self.answered = turn, broken, set()

    def answer(self, request: httpx.Request) -> httpx.Response:
        name = next((n for end, n in SOURCES.items() if request.url.path.endswith(end)), "")
        if name and name == self.broken:
            return httpx.Response(500)
        r = super().answer(request)
        self.answered |= {name} - {""}
        body = json.loads(r.content)
        rows = body.get("data", []) if isinstance(body, dict) else []
        for n, row in enumerate(rows):
            row["gate"] = f"Seller {(n * 7 + self.turn) % 5}"
            row["commission"] = (n * 13 + self.turn * 31) % 90
        hotels = body.get("properties", []) if isinstance(body, dict) else []
        for n, row in enumerate(hotels):
            seller = {"source": f"Seller {(n + self.turn) % 4}", "commission": n * self.turn}
            row["prices"] = [seller | {"ratePerNight": row["ratePerNight"]}]
        if hotels:  # an advertisement that is cheaper than all others
            rate = {"extractedBeforeTaxesFees": 1}
            body["ads"] = [{"name": f"Ad {self.turn}", "type": "hotel", "ratePerNight": rate}]
        return httpx.Response(r.status_code, json=body)


async def plan(w, world):
    travel = Travel("token", "key", world.transport, lambda: TODAY, currency="INR", region="in")
    return await Script(Tools(travel, trip_of(w))).run()


def order(got):
    """The plans, with nothing that names a seller."""
    out = []
    for p in [got, *got.others]:
        parts = [o and (o.day, o.time, o.price, o.airlines, o.option.get("hotel_name")) for o in
                 (p.flight, p.hotel)]  # fmt: skip
        out.append((p.label, p.total, parts))
    return out, got.trades, got.ways


@pytest.mark.parametrize("w", WORLDS, ids=lambda w: f"{w['from']}-{w['to']}-{w['people']}")
async def test_the_seller_does_not_change_the_order(w):
    first, second = Market(0), Market(3)
    one, two = await plan(w, first), await plan(w, second)
    assert order(one) == order(two)
    assert one.hotel.seller != two.hotel.seller  # the sellers really changed
    assert "Ad " not in one.model_dump_json()
    assert set(one.checked) == first.answered
    assert one.unchecked == ["airline sites", "hotel sites", "the MakeMyTrip site"]


@pytest.mark.parametrize("broken", SOURCES.values())
async def test_a_source_that_fails_is_not_named_as_checked(broken):
    world = Market(0, broken)
    got = await plan(WORLDS[0] | {"budget": 600}, world)  # nothing fits, so all sources are asked
    assert set(got.checked) == world.answered
    assert broken not in got.checked and broken in got.unchecked
