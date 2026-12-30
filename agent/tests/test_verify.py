from datetime import date

import pytest

from agent.travel import Offer
from agent.trip import Trip, change, read
from agent.verify import make_plan, total, verify

TODAY = date(2026, 12, 17)


def flight(**facts):
    option = {"airlines": "IndiGo", "price": "₹5,000", "link": "https://www.aviasales.com/x"}
    base = {"price": 5000, "day": "2027-01-14", "airlines": ["IndiGo"], "time": "09:00"}
    return Offer(kind="flight", option=option, **(base | facts))


def hotel(**facts):
    option = {"hotel_name": "Sea", "price_per_night": "₹3,000 before taxes"}
    base = {"option": option, "price": 3000, "day": "2027-01-14", "nights": 3}
    base |= {"stars": 4, "rating": 4.2}
    return Offer(kind="hotel", **(base | facts))


def results(said, *offers):
    trip = read(said, Trip(), TODAY)
    return {c.wish: c.result for c in verify(trip, *offers)}


FLY, STAY = "Delhi to Goa on January 14th", "A hotel in Goa from January 14th for 3 nights"


@pytest.mark.parametrize(
    ("said", "facts", "wish", "result"),
    [
        (", nonstop", {}, "nonstop", "met"),
        (", nonstop", {"stops": 1}, "nonstop", "not met"),
        (" under 5000", {}, "a price of at most ₹5,000", "met"),
        (" under 4999", {}, "a price of at most ₹4,999", "not met"),
        (", anything except IndiGo", {}, "not IndiGo", "not met"),
        (", leave after 9 am", {}, "a flight that leaves after 09:00", "met"),
        (", a morning flight", {"time": "12:05"}, "a flight that leaves before 12:00", "not met"),
        (" in business class", {}, "Business class", "not met"),
        (" in business class", {"cabin": "Business"}, "Business class", "met"),
        (
            " in business class",
            {"cabin": "Business", "open": ["Business class"]},
            "Business class",
            "not checked",
        ),
        ("", {"day": "2027-01-15"}, "a flight on January 14th", "not met"),
        (", back after 3 nights", {"nights": 2}, "3 nights", "not met"),
        (" for 2 people", {"open": ["seats"]}, "seats", "not checked"),
    ],
)
def test_each_wish_about_a_flight(said, facts, wish, result):
    assert results(FLY + said, flight(**facts), None)[wish] == result


@pytest.mark.parametrize(
    ("said", "facts", "wish", "result"),
    [
        (", 4 stars", {}, "4 stars", "met"),
        (", 4 stars", {"stars": 5}, "4 stars", "met"),
        (", 4 stars", {"stars": 3}, "4 stars", "not met"),
        (", 4 stars", {"stars": None}, "4 stars", "not checked"),
        (", rated 4.5", {}, "rated 4.5 or better", "not met"),
        (", rated 4.5", {"rating": None}, "rated 4.5 or better", "not checked"),
        (" under 2999 a night", {}, "a price of at most ₹2,999 a night before taxes", "not met"),
        (" near the beach", {"amenities": ["Beach access"]}, "near the beach", "met"),
        # no rule reads this, so an amenity with the same word proves nothing
        (
            ", my son is afraid of the beach",
            {"amenities": ["Beach access"]},
            '"my son is afraid of the beach"',
            "not checked",
        ),
        (" near the beach", {}, "near the beach", "not checked"),  # the list is not complete
        (" with wifi", {"amenities": ["Free Wi-Fi"]}, "Wi-Fi", "met"),
        (" with wifi", {}, "Wi-Fi", "not checked"),
    ],
)
def test_each_wish_about_a_hotel(said, facts, wish, result):
    assert results(STAY + said, None, hotel(**facts))[wish] == result


def test_the_total_has_all_rooms_and_nights():
    trip = read("Delhi to Goa, 3 people, 3 nights from January 14th, hotel, 33000", Trip(), TODAY)
    assert total(trip, flight(price=15000, nights=3), hotel()) == 15000 + (3000 + 150) * 2 * 3
    assert total(trip, flight(price=15000, nights=3), hotel(price=None)) is None


def test_a_plan_over_the_budget_says_by_how_much():
    said = "Delhi to Goa, 3 nights from January 14th, hotel, total under ₹10,000"
    plan = make_plan(read(said, Trip(), TODAY), flight(nights=3), hotel(), [])
    assert plan.missed == ["a total of at most ₹10,000"]
    assert "That is ₹4,450 more than your budget." in plan.text


def test_a_part_that_was_not_found_is_not_met():
    said = "Delhi to Goa, 3 nights from January 14th, hotel"
    plan = make_plan(read(said, Trip(), TODAY), flight(nights=3), None, ["No answer."])
    assert plan.missed == ["a hotel"] and plan.text.endswith("No answer.")
    assert plan.price == 5000


@pytest.mark.parametrize(
    ("said", "offers", "result"),
    [
        (FLY, (flight(), None), "met"),
        (FLY, (flight(price=9001), None), "not met"),
        (STAY, (None, hotel(price=2858)), "not met"),
        (STAY, (None, hotel(price=2857)), "met"),  # with 5% tax: 3000 a night,
        (FLY + ", 3 nights, with a hotel", (flight(nights=3), None), "not checked"),
    ],
)
def test_a_budget_counts_also_when_one_part_is_wanted(said, offers, result):
    trip = change(read(said, Trip(), TODAY), "budget_inr", 9000, TODAY)
    found = [c.result for c in verify(trip, *offers) if c.wish.startswith("a total")]
    assert found == [result]


def test_the_lead_says_only_what_is_known():
    trip = read("Delhi to Goa, 3 nights from January 14th, hotel, nonstop", Trip(), TODAY)
    assert make_plan(trip, flight(nights=3), hotel(), []).lead == ""
    lost = make_plan(trip, flight(nights=3), None, ["Hotel prices are off."])
    assert lost.lead == "I found no hotel with a price."
    both = make_plan(trip, flight(nights=3, stops=1), None, [])
    assert both.lead == "I found no hotel with a price. No plan that I found has nonstop."


@pytest.mark.parametrize("price, tax", [(7500, 375), (7600, 1368)])
def test_the_hotel_tax_is_added_once_and_named(price, tax):
    option = {"hotel_name": "Sea", "price_per_night": f"₹{price:,} before taxes"}
    trip = read("Delhi to Goa, 3 people, 3 nights from January 14th, hotel", Trip(), TODAY)
    plan = make_plan(trip, flight(nights=3), hotel(price=price, option=option), [])
    assert plan.tax == tax * 2 * 3
    assert plan.total == 5000 + (price + tax) * 2 * 3
    assert f"with about ₹{plan.tax:,} hotel tax" in plan.text


def test_no_tax_is_added_when_the_source_does_not_say_that_it_is_missing():
    option = {"hotel_name": "Sea", "price_per_night": "₹3,000"}
    plan = make_plan(read(STAY, Trip(), TODAY), None, hotel(option=option), [])
    assert (plan.tax, plan.total) == (None, 9000)
    assert "the hotel tax in the price" in [c.wish for c in plan.checks if c.result != "met"]


def test_a_hotel_abroad_gets_no_indian_tax():
    trip = read("A hotel in Bali from January 14th for 3 nights", Trip(), TODAY)
    plan = make_plan(trip, None, hotel(), [])
    assert plan.tax is None and "before taxes of the hotel" in plan.text
