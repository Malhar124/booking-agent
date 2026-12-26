"""The solver on small made-up offers."""

import pytest

from agent.solver import blind, shortlist, solve
from agent.travel import Offer
from agent.trip import Fact, Trip


def fact(value):
    return Fact(value=value, source="user")


def trip(**more):
    base = {"origin": "Delhi", "destination": "Goa", "nights": 3, "people": 1}
    base |= {"date_from": "2027-01-10", "date_to": "2027-01-20", "flight": True, "hotel": True}
    must = {k: fact(more.pop(k)) for k in ("max_stops", "min_rating", "stars") if k in more}
    costs = {k: fact(v) for k, v in more.pop("costs", {}).items()}
    return Trip(must=must, costs=costs, **{k: fact(v) for k, v in (base | more).items()})


def flight(price, day=14, stops=0, minutes=150, time="10:00", **more):
    option = {"airlines": "IndiGo", "price": f"₹{price}", "outbound_departure_time": time}
    return Offer(
        kind="flight", option=option, price=price, day=f"2027-01-{day}", nights=3,
        airlines=["IndiGo"], stops=stops, time=time, minutes=minutes, **more,
    )  # fmt: skip


def hotel(name, price, rating=4.0, day=14, stars=3):
    option = {"hotel_name": name, "price_per_night": f"₹{price} before taxes"}
    return Offer(
        kind="hotel", option=option, price=price, day=f"2027-01-{day}", nights=3,
        rating=rating, stars=stars,
    )  # fmt: skip


def names(plan):
    return plan.flight.price, plan.hotel.option["hotel_name"]


def test_three_plans_with_true_labels():
    flights = [flight(5000, stops=1, minutes=400), flight(5600, minutes=150)]
    flights += [flight(9000, minutes=130)]
    got = solve(trip(), flights, [hotel("Plain", 1000, 3.0), hotel("Good", 1200, 4.5)])
    assert (got.best.label, names(got.best)) == ("Best overall", (5600, "Good"))
    assert [(p.label, names(p)) for p in got.others] == [
        ("Cheapest", (5000, "Plain")),
        ("Fastest", (9000, "Good")),
    ]


def test_a_plan_that_wins_twice_has_both_labels_and_the_next_one_says_next():
    got = solve(trip(), [flight(5000), flight(9000, minutes=170)], [hotel("Good", 1000, 4.5)])
    assert got.best.label == "Best overall, cheapest and fastest"
    assert [p.label for p in got.others] == ["Next cheapest"]  # it is also the next fastest


def test_no_plan_is_the_fastest_when_a_time_is_not_known():
    got = solve(trip(), [flight(5000), flight(5100, minutes=None)], [hotel("Good", 1000)])
    assert not any("astest" in p.label for p in [got.best, *got.others])


def test_a_flight_goes_only_with_a_hotel_of_its_own_days():
    got = solve(trip(), [flight(5000, day=14), flight(4000, day=15)], [hotel("Good", 1000, day=14)])
    assert got.best.flight.day == got.best.hotel.day == "2027-01-14"


@pytest.mark.parametrize(("cost", "best"), [(0, 5000), (300, 5000), (900, 5600)])
def test_the_user_says_what_a_stop_is_worth(cost, best):
    flights = [flight(5000, stops=1), flight(5600)]
    got = solve(trip(costs={"stop": cost}), flights, [hotel("Good", 1000)])
    assert got.best.flight.price == best


def test_trade_offs_change_one_thing_and_have_true_amounts():
    flights = [flight(8000, day=14), flight(5000, day=12, stops=1)]
    hotels = [hotel("Good", 2000, 4.0), hotel("Great", 5000, 4.6), hotel("Good", 2000, 4.0, day=12)]
    got = solve(trip(costs={"stop": 5000}), flights, hotels)
    assert names(got.best) == (8000, "Good")
    assert got.trades == ["Great, rated 4.6, costs ₹9,450 more."]  # 3 x (3,000 + 150 tax)
    got = solve(trip(costs={"stop": 5000}), [flights[0], flight(7400, day=12)], hotels[:1])
    assert got.trades == []  # no hotel price for that day
    late = [flight(8000, day=14, time="09:00"), flight(7400, day=12)]
    got = solve(trip(costs={"rating": 3000}), late, [*hotels[:2], hotel("Poor", 2000, 3.5, day=12)])
    assert not any("save" in t for t in got.trades)  # the hotel is another one


def test_another_day_is_offered_when_it_saves_enough():
    hotels = [hotel("Good", 2000, 4.5, day=14), hotel("Good", 2000, 4.0, day=12)]
    # The day of the best plan wins by its rating: 3 nights x 0.5 x 1,000 = 1,500.
    got = solve(trip(), [flight(6000, day=14), flight(5200, day=12)], hotels)
    assert got.best.flight.day == "2027-01-14"
    assert got.trades == ["Leave on Tuesday January 12th and save ₹800."]
    got = solve(trip(), [flight(6000, day=14), flight(5700, day=12)], hotels)
    assert got.trades == []  # 300 is under 500 rupees and under 5%


def test_when_nothing_fits_the_smallest_change_of_each_limit_is_named():
    flights = [flight(5000, stops=1), flight(7000)]
    hotels = [hotel("Good", 2000, 4.5), hotel("Plain", 1000, 3.2)]
    got = solve(trip(budget_inr=9000, max_stops=0, min_rating=4.0), flights, hotels)
    assert got.best.missed and got.others == [] and got.trades == []
    assert got.ways == ["A total of ₹13,300."]  # 7,000 + 3 x 2,100: every other way breaks two
    got = solve(trip(budget_inr=12000, max_stops=0, min_rating=4.0), flights, hotels)
    assert got.ways == [
        "A total of ₹13,300.",
        "Without “rated 4 or better”: ₹10,150 in total.",  # the cheapest first
        "Without “nonstop”: ₹11,300 in total.",
    ]


def test_the_order_does_not_depend_on_the_seller_or_the_source():
    flights = [flight(5000, day=14), flight(5000, day=13), flight(5000, day=14, minutes=100)]
    hotels = [hotel("A", 1000, day=14), hotel("A", 1000, day=13)]
    want = solve(trip(), flights, hotels).best.flight
    for seller in ("Kupi.com", "Aviasales", ""):
        other = [o.model_copy(update={"seller": seller, "source": seller}) for o in flights]
        got = solve(trip(), other, hotels).best.flight
        assert (got.day, got.minutes) == (want.day, want.minutes) == ("2027-01-14", 100)


def test_the_days_for_the_paid_searches():
    flights = [flight(5000 + 100 * d, day=10 + d) for d in range(5)]
    flights += [flight(4500, day=18, stops=2), flight(9000, day=19, minutes=60)]
    # The best score, the lowest price and the shortest time.
    days = ["2027-01-10", "2027-01-18", "2027-01-19"]
    assert shortlist(trip(), flights) == days
    assert shortlist(trip(costs={"stop": 0}), flights) == days  # no new paid search


def test_a_tie_goes_to_the_newer_price_and_then_to_the_shorter_time():
    old, new = "2027-01-01", "2027-01-02"
    flights = [flight(5000, minutes=100, found=old), flight(5000, minutes=150, found=new)]
    flights += [flight(5000, minutes=140, found=new)]
    got = solve(trip(), flights, [hotel("A", 1000)]).best.flight
    assert (got.found, got.minutes) == (new, 140)


def test_the_rules_see_no_seller_no_source_and_no_link():
    offer = flight(5000, seller="Kupi.com", source="Aviasales")
    offer.option |= {"link": "https://www.aviasales.com/x", "site": "Aviasales"}
    seen = blind(offer).model_dump_json()
    assert not any(word in seen for word in ("Kupi", "Aviasales", "https"))
    # The plan has all of it again.
    best = solve(trip(), [offer], [hotel("A", 1000)]).best.flight
    assert best is offer or best == offer
