import pytest

from agent.tests.fixtures import SERVICE, slot
from agent.words import closes, ground, named_option, next_intent


@pytest.mark.parametrize(
    ("context", "message", "ends"),
    [
        ("I found these options:", "Thanks, bye", True),
        ("Is there anything else?", "No, that is all. Thank you!", True),
        ("Is there anything else?", "No, that\u2019s all", True),
        ("I found these options:", "ok thanks, goodbye", True),
        ("Please confirm. Reserve a table: time: 7 pm.", "No thanks", True),
        ("Shall I search for hotels?", "ok thanks", False),  # this can mean yes
        ("Please confirm. Reserve a table: time: 7 pm.", "okay, thank you", False),
        ("Please confirm. Reserve a table: time: 7 pm.", "Great, thank you", False),
        ("Is there anything else I can help you with?", "ok thanks", True),
        ("I found these options:", "Perfect, thanks for everything", True),
        ("I found these options:", "Thanks, make it 2 rooms", False),
        ("I found these options:", "Thanks, book the first one", False),
        ("I found these options:", "Thanks, \u092a\u0941\u0923\u0947", False),  # a city, in Hindi
        ("Do you need wifi?", "No", False),  # this answers the question
        ("I found these options:", "Is that all? Thanks", False),
        ("", "", False),
    ],
)
def test_a_close_is_only_thanks_or_goodbye(context, message, ends):
    assert closes(context, message) is ends


def test_a_listed_count_needs_its_digit_or_number_word():
    assert ground(SERVICE, {"party_size": "2"}, "a table for two")[0] == {"party_size": "2"}
    assert ground(SERVICE, {"party_size": "2"}, "a table at 7 pm")[1] == {"party_size": "2"}


def test_a_time_may_be_in_another_form_but_not_another_time():
    said = "Book the first one for 2 people on March 12th at 7 pm"
    assert ground(SERVICE, {"time": "19:00"}, said)[0] == {"time": "19:00"}
    for wrong in ("07:00", "20:00", "evening", "kansas city 19:00"):
        assert ground(SERVICE, {"time": wrong}, said)[1] == {"time": wrong}
    assert ground(SERVICE, {"time": "19:00"}, "a table at 7")[1] == {"time": "19:00"}


@pytest.mark.parametrize("written", ["2022-01-12", "January 12, 2022", "12 Jan"])
def test_a_date_in_another_form_becomes_the_words_of_the_user(written):
    service = {"slots": [slot("departure_date")]}
    said = "Where to?\nA flight to Los Angeles on January 12th, back on the 20th of January"
    assert ground(service, {"departure_date": written}, said)[0] == {
        "departure_date": "January 12th"
    }  # without the year, which nobody said


def test_another_date_than_the_said_one_is_dropped():
    service = {"slots": [slot("departure_date")]}
    for wrong in ("2022-01-13", "2022-12-01", "February 12th", "2022-01-99"):
        kept, dropped = ground(service, {"departure_date": wrong}, "to Rome on January 12th")
        assert (kept, dropped) == ({}, {"departure_date": wrong})


def test_a_listed_yes_no_or_price_value_needs_a_topic_word():
    wifi = {"slots": [slot("has_wifi", ["True", "False"])]}
    assert ground(wifi, {"has_wifi": "True"}, "free wifi please")[0] == {"has_wifi": "True"}
    assert ground(wifi, {"has_wifi": "False"}, "a hotel in Paris")[1] == {"has_wifi": "False"}
    cheap = {"price_range": "cheap"}
    assert ground(SERVICE, cheap, "somewhere inexpensive")[0] == cheap
    assert ground(SERVICE, cheap, "Italian food in San Jose")[1] == cheap


def test_a_listed_name_must_appear_in_what_was_said():
    airline = {"slots": [slot("airlines", ["Delta Airlines", "United Airlines"])]}
    delta = {"airlines": "Delta Airlines"}
    assert ground(airline, delta, "fly delta airlines")[0] == delta
    assert ground(airline, delta, "a flight to Paris")[1] == delta


def test_dontcare_needs_a_phrase_such_as_any_or_doesnt_matter():
    both = {"price_range": "dontcare", "cuisine": "dontcare"}
    assert ground(SERVICE, both, "any price, the food doesn't matter")[0] == both
    assert ground(SERVICE, both, "Italian food in San Jose")[1] == both


def test_the_first_message_searches_unless_it_asks_to_book():
    assert next_intent(SERVICE, None, "", "Italian in San Jose") == "FindRestaurants"
    assert next_intent(SERVICE, None, "", "I'd like to make a reservation") == "ReserveRestaurant"


def test_a_booking_word_or_yes_to_an_offer_books_the_current_search():
    assert next_intent(SERVICE, "FindRestaurants", "", "Great, book it") == "ReserveRestaurant"
    offer = "Shall I reserve a table?"
    assert next_intent(SERVICE, "FindRestaurants", offer, "Yes, please") == "ReserveRestaurant"
    assert next_intent(SERVICE, "FindRestaurants", offer, "No, not now") == "FindRestaurants"
    shown = "I found these options:\n1. Il Forno\nChoose one to book it."
    assert next_intent(SERVICE, "FindRestaurants", shown, "cheaper, please") == "FindRestaurants"
    hello = "I can book a restaurant, a hotel or a flight. What would you like?"
    assert next_intent(SERVICE, None, hello, "A restaurant please") == "FindRestaurants"


def test_a_booking_stays_until_the_user_asks_for_a_search():
    assert next_intent(SERVICE, "ReserveRestaurant", "", "at 7 pm") == "ReserveRestaurant"
    assert next_intent(SERVICE, "ReserveRestaurant", "", "find another place") == "FindRestaurants"


def test_round_trip_or_one_way_picks_the_flight_search():
    names = [
        "SearchOnewayFlight",
        "ReserveOnewayFlight",
        "SearchRoundtripFlights",
        "ReserveRoundtripFlights",
    ]
    flights = {"intents": [{"name": n, "is_transactional": n.startswith("Reserve")} for n in names]}
    assert next_intent(flights, None, "", "round trip flights to Paris") == "SearchRoundtripFlights"
    assert (
        next_intent(flights, "SearchRoundtripFlights", "", "buy the tickets")
        == "ReserveRoundtripFlights"
    )
    assert (
        next_intent(flights, "ReserveRoundtripFlights", "", "one-way instead")
        == "SearchOnewayFlight"
    )


def test_a_named_option_is_the_one_with_the_longest_name_in_the_message():
    shown = [{"restaurant_name": n} for n in ("Il Forno", "Il Forno Bistro", "Roma")]
    find = "FindRestaurants"
    assert named_option(shown, find, "book Il Forno Bistro") == shown[1]
    assert named_option(shown, find, "book il forno, please") == shown[0]
    assert named_option([*shown, {"restaurant_name": "Roma"}], find, "book Roma") is None
    assert named_option(shown, find, "book a table") is None


def test_an_option_may_be_named_by_its_place_in_the_list():
    shown = [{"airlines": "Delta", "price": p} for p in ("100", "200", "300")]
    find = "SearchOnewayFlight"
    assert named_option(shown, find, "Book the first one") == shown[0]
    assert named_option(shown, find, "book the second flight, please") == shown[1]
    assert named_option(shown, find, "book the last option") == shown[2]
    assert named_option(shown[:2], find, "book the third one") is None
    assert named_option(shown, find, "book it for the first of March") is None  # a date


def test_a_free_text_number_may_be_said_as_a_word():
    days = {"slots": [slot("number_of_days")]}
    assert ground(days, {"number_of_days": "2"}, "the room for two days")[0] == {
        "number_of_days": "2"
    }
    assert ground(days, {"number_of_days": "3"}, "the room for two days")[1] == {
        "number_of_days": "3"
    }


def test_a_named_option_must_be_a_whole_word_in_the_message():
    shown = [{"restaurant_name": "B"}, {"restaurant_name": "Toro"}]
    find = "FindRestaurants"
    assert named_option(shown, find, "book a table in toronto") is None  # not "b", not "toro"
    assert named_option(shown, find, "Book B for two") == shown[0]
