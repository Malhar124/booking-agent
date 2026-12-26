import json
from datetime import date
from pathlib import Path

import httpx

from agent.ledger import facts_of
from agent.tools import Tools
from agent.travel import Ticket, Travel
from agent.trip import Trip, read
from bench.goals.world import TODAY, World


def live(now=1_800_000_000.0):
    world = World()
    clock = [now]
    travel = Travel(
        "token", "key", world.transport, lambda: TODAY,
        clock=lambda: clock[0], currency="INR", region="in",
    )  # fmt: skip
    return travel, clock, world


def tools(travel, said="Delhi to Goa from January 18th for 3 nights, 2 people, with a hotel"):
    return Tools(travel, read(said, Trip(), TODAY))


async def test_each_offer_says_its_source_and_how_long_it_is_fresh():
    travel, _, _ = live()
    t = tools(travel)
    [flight, *_], [hotel, *_] = await t.scan(), await t.hotels("2027-01-18")
    assert (flight.source, hotel.source) == ("Aviasales", "Google Hotels")
    for offer in (flight, hotel):
        assert offer.fetched_at == "2027-01-15T08:00:00+00:00"
        assert offer.fresh_until == "2027-01-15T08:30:00+00:00"


async def test_a_kept_paid_answer_has_the_time_of_its_search():
    travel, clock, world = live()
    first = (await tools(travel).hotels("2027-01-18"))[0]
    clock[0] += 600
    again = (await tools(travel).hotels("2027-01-18"))[0]
    assert world.credits == 10
    assert again.fetched_at == first.fetched_at


async def test_the_facts_of_an_offer_are_rows_with_their_source():
    travel, _, _ = live()
    t = tools(travel)
    await t.scan()
    rows = {f.kind: f for f in facts_of(t.offers) if f.offer == "f1"}
    assert set(rows) == {"price", "time", "stops", "link"}
    assert (rows["price"].value, rows["price"].unit) == (
        "31214",
        "INR, for 2 travellers, both ways",
    )
    assert {f.source for f in rows.values()} == {"Aviasales"}


async def test_a_free_price_names_its_seller_and_the_day_it_was_found():
    link = "/search/DEL1502GOI1?t=QP1&search_date=26122026&expected_price=7342"
    row = {"airline": "QP", "price": 7342, "departure_at": "2027-02-15T12:10:00+05:30"}
    ticket = Ticket.model_validate(row | {"link": link, "gate": "Kupi.com"})
    assert (ticket.gate, ticket.found) == ("Kupi.com", date(2026, 12, 26).isoformat())
    for bad in ("/search/DEL1502GOI1", "/search/X?search_date=99999999"):
        assert Ticket.model_validate(row | {"link": bad}).found == ""


async def test_an_advertisement_never_becomes_an_option():
    """Part of a real answer for Goa, bought on December 26th, 2026. Google lists the ads apart."""
    real = json.loads((Path(__file__).parent / "data/hotels-goa-2027-02.json").read_text())
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=real))
    travel = Travel("", "key", transport, lambda: TODAY, currency="INR", region="in")
    names = {o.option["hotel_name"] for o in await tools(travel).hotels("2027-02-10")}
    assert names and names <= {p["name"] for p in real["properties"]}
    assert not names & {a["name"] for a in real["ads"]}
