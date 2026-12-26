"""The fixed script on the recorded world. It is the fallback of the planner, so these tests run in
CI. They need no model and no network."""

import httpx
import pytest

from agent.script import Script
from agent.tools import Tools
from agent.travel import Travel
from agent.trip import Trip, read
from bench.goals.goals import GOALS
from bench.goals.score import total_of, true_flight, true_hotel
from bench.goals.world import TODAY, World, legs


async def plan(said, transport=None, **kw):
    world = World()
    travel = Travel(
        "token",
        "key",
        transport=transport or world.transport,
        today=lambda: TODAY,
        currency="INR",
        region="in",
        **kw,
    )
    return await Script(Tools(travel, read(said, Trip(), TODAY))).run(), world


async def test_the_best_day_can_cost_more_than_the_cheapest_one_for_a_nonstop_flight():
    got, world = await plan("Delhi to Goa, 2 people, 3 nights in January, under ₹45,000, hotel")
    flight, hotel = true_flight(got.flight.option), true_hotel(got.hotel.option)
    want = {"people": 2, "flight": {"nights": 3}, "hotel": {}}
    assert got.total == total_of(want, flight, hotel) <= 45000
    assert (got.flight.day, flight["day"], flight["nights"]) == ("2027-01-30", "2027-01-30", 3)
    [cheapest] = got.others
    assert (cheapest.label, cheapest.flight.day) == ("Cheapest", "2027-01-18")
    assert (got.flight.stops, cheapest.flight.stops) == (0, 1)
    assert got.total - cheapest.total == 1214 < 2 * 1000  # a stop less is worth 1,000 each
    assert world.credits == 30  # three days with hotels: the flights were free
    assert [(c.wish, c.result) for c in got.checks] == [
        ("seats for 2 travellers", "not checked"),  # the free price is for 1 adult
        ("a total of at most ₹45,000", "met"),
    ]


async def test_no_plan_fits_so_the_nearest_one_comes_with_the_difference():
    got, world = await plan("Delhi to Goa, 2 people, 3 nights in January, under ₹15,000, hotel")
    assert got.text.startswith("No plan that I found has a total of at most ₹15,000.")
    assert f"₹{got.total - 15000:,} more than your budget" in got.text
    assert world.credits <= 45


async def test_without_a_nonstop_flight_the_answer_says_so():
    """Only flights with a stop are on this route."""
    world = World()

    def one_stop(request):
        answer = world.answer(request)
        if request.url.path.endswith("prices_for_dates"):
            direct = request.url.params.get("direct") == "true"
            data = [] if direct else [t | {"transfers": 1} for t in answer.json()["data"]]
            return httpx.Response(200, json={"data": data})
        if request.url.path.endswith("/google/flights"):
            return httpx.Response(200, json=answer.json() | {"bestFlights": []})
        return answer

    got, _ = await plan(
        "A nonstop flight from Delhi to Goa on January 14th", httpx.MockTransport(one_stop)
    )
    assert got.flight.option["number_stops"] == "1"
    assert [(c.wish, c.result) for c in got.checks] == [("nonstop", "not met")]


async def test_a_flight_with_no_free_price_costs_one_paid_search():
    assert not any(f["free"] for f in legs("BLR", "DEL", "2027-02-05"))
    got, world = await plan("A flight from Bangalore to Delhi on February 5th under 2000")
    assert (world.credits, got.flight.option["site"]) == (15, "Google Flights")


async def test_used_up_credits_leave_the_free_flight_and_a_reason():
    async def none_left(credits):
        return False

    got, world = await plan(
        "Delhi to Goa for 3 nights from January 18th with a hotel", spend=none_left
    )
    assert got.flight and not got.hotel and got.total is None and world.credits == 0
    assert "The hotel price service has no searches left for today or this month." in got.text


async def test_no_service_answers():
    dead = httpx.MockTransport(lambda request: httpx.Response(500))
    got, _ = await plan("Delhi to Goa for 3 nights from January 18th with a hotel", dead)
    assert (got.flight, got.hotel, got.total) == (None, None, None)
    assert "did not answer" in got.text


async def test_a_missing_field_is_asked_and_nothing_is_searched():
    got, world = await plan("I want to fly to Goa on January 14th")
    assert (got.ask, got.text, world.credits) == ("origin", "Which city do you leave from?", 0)


@pytest.mark.parametrize("goal", [g for g in GOALS if g["set"] == "dev"], ids=lambda g: g["id"])
async def test_a_run_costs_at_most_45_credits(goal):
    _, world = await plan(" ".join(goal["say"]))
    assert world.credits <= 45


async def test_the_open_check_of_a_flight_stays_when_a_later_search_finds_nothing():
    """Google Flights does not say the stops of the way back."""
    got, world = await plan(
        "A nonstop flight and a hotel, Delhi to Srinagar, 15 to 19 January, under ₹5,000"
    )
    assert got.flight.option["site"] == "Google Flights"
    assert world.credits == 25  # the flight alone is over the budget: one hotel search is enough
    assert ("the stops on the way back", "not checked") in [(c.wish, c.result) for c in got.checks]


async def test_a_free_round_trip_is_two_single_tickets_and_the_answer_says_so():
    got, _ = await plan("Delhi to Goa and back, 3 nights from January 18th")
    assert "(two single tickets)" in got.text


async def test_the_tips_name_the_holiday_the_leave_and_the_train():
    got, _ = await plan("Delhi to Goa from January 24th for 3 nights")
    assert got.tips == [
        "January 26th is a holiday: Republic Day.",
        "Train: not checked. See IRCTC. Booking opened on November 25th.",
    ]
    got, _ = await plan("Delhi to Goa in January for 3 nights")
    assert "Republic Day is Tuesday January 26th. Take Monday off and get 4 days." in got.tips
