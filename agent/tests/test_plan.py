import pytest

from agent.plan import Try, amount, borrow, wishes


def test_the_wishes_that_a_search_can_give_up():
    args = {"origin_city": "Rome", "max_price": "200", "number_stops": "0", "airlines": "dontcare"}
    assert wishes("SearchOnewayFlight", args) == ["max_price", "number_stops", "other_days"]
    assert wishes("SearchHotel", {"destination": "Rome", "star_rating": "5"}) == ["star_rating"]
    assert wishes("SearchHotel", {"destination": "Rome"}) == []


def test_a_try_changes_only_its_own_arguments_and_says_what_it_changes():
    args = {"city": "Rome", "max_price": "200", "has_wifi": "True"}
    assert Try(("max_price",)).apply(args) == {"city": "Rome", "has_wifi": "True"}
    assert Try(instead={"max_price": "98"}).apply(args) == args | {"max_price": "98"}
    assert Try(("max_price", "other_days")).other_days and not Try(("max_price",)).other_days
    assert Try(("other_days",)).label == "on other days"
    both = Try(("max_price", "number_stops", "other_days"))
    assert both.label == "without the price limit and the limit on stops, on other days"


@pytest.mark.parametrize(
    ("option", "people", "total"),
    [
        ({"price": "1,450 USD"}, 1, 1450),
        ({"price": "120 USD for 1 adult"}, 2, 240),
        ({"price": "300 USD in total"}, 2, 300),
        ({"price_per_night": "$270"}, 2, 270),
        ({"hotel_name": "Inn"}, 1, None),
    ],
)
def test_the_amount_of_an_option_is_for_all_travellers(option, people, total):
    assert amount(option, people) == total


FLIGHT = {
    "destination_city": "Rome",
    "departure_date": "March 10th",
    "return_date": "March 14th",
    "passengers": "2",
}


def test_a_topic_takes_place_days_and_people_from_the_trip():
    assert borrow("hotel", {"flight": FLIGHT}) == {
        "destination": "Rome",
        "check_in_date": "March 10th",
        "number_of_days": "4",
    }
    assert borrow("restaurant", {"flight": FLIGHT}) == {
        "city": "Rome",
        "date": "March 10th",
        "party_size": "2",
    }
    stay = {"destination": "Oslo", "check_in_date": "May 30th", "number_of_days": "3"}
    assert borrow("flight", {"hotel": stay}) == {
        "destination_city": "Oslo",
        "departure_date": "May 30th",
        "return_date": "June 2nd",
    }


def test_own_words_win_and_nothing_is_taken_from_no_trip():
    slots = {"flight": FLIGHT, "hotel": {"destination": "Milan", "number_of_days": "2"}}
    assert borrow("hotel", slots) == {"check_in_date": "March 10th"}
    assert borrow("hotel", {"restaurant": {"city": "dontcare"}}) == {}
    assert borrow("hotel", {}) == {}


def test_the_hotel_gets_what_the_flight_leaves_of_the_budget():
    slots = {"flight": FLIGHT}
    assert borrow("hotel", slots, budget=1000, fare=200)["max_price"] == "200"  # 800 for 4 nights
    assert "max_price" not in borrow("hotel", {"hotel": {"destination": "Rome"}}, budget=1000)
    assert "max_price" not in borrow("hotel", slots, budget=100, fare=200)  # nothing is left
    assert borrow("flight", {}, budget=1000) == {"max_price": "1000"}
    assert borrow("flight", {"flight": {"max_price": "300"}}, budget=1000) == {}
    assert "max_price" not in borrow("restaurant", slots, budget=1000)
