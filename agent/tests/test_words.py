import pytest

from agent.sgd import with_wishes
from agent.tests.fixtures import SERVICE, TRAVEL_DATASET, slot
from agent.words import (
    asks_cheaper,
    closes,
    denied,
    ground,
    named_option,
    next_intent,
    one_day,
    own_fields,
    price_limit,
    stops_said,
    topic_said,
    trip_budget,
    yes_or_no,
)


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
    hello = "I can find a restaurant, a hotel or a flight. What would you like?"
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


def test_a_space_after_a_comma_does_not_matter_and_the_users_words_win():
    hotel = {"slots": [slot("destination")]}
    said = "Hotels in Viman Nagar, Pune on Jan 3rd."
    for written in ("Viman Nagar,Pune", "viman nagar Pune", "Viman Nagar,  Pune"):
        assert ground(hotel, {"destination": written}, said)[0] == {
            "destination": "Viman Nagar, Pune"
        }
    assert ground(hotel, {"destination": "Nagar Viman"}, said)[0] == {}
    assert ground(hotel, {"destination": "York"}, "a hotel in Yorkshire")[0] == {}


@pytest.mark.parametrize(
    "message",
    [
        "Don't book anything yet",
        "I do not want to reserve now, just looking",
        "Is the booking refundable?",
        "Do I need a reservation there?",
        "Please don’t buy it",
    ],
)
def test_a_booking_word_is_no_order_after_no_or_in_a_question(message):
    assert next_intent(SERVICE, "FindRestaurants", "", message) == "FindRestaurants"


@pytest.mark.parametrize(
    "message",
    [
        "Can you book the first one?",
        "Could we reserve a table for two?",
        "No, book the second one",
        "I don't like that one. Book Il Forno",
        "Why not, book it",
    ],
)
def test_a_polite_question_or_a_no_to_something_else_still_books(message):
    assert next_intent(SERVICE, "FindRestaurants", "", message) == "ReserveRestaurant"


@pytest.mark.parametrize(
    ("message", "means"),
    [
        ("Yes, book it", True),
        ("yep, go ahead", True),
        ("yes", True),
        ("Yes please!", True),
        ("ok", True),
        ("That’s right, confirm the booking", True),
        ("No, don't book it", False),
        ("cancel that", False),
        ("no thanks", False),
        ("Do not book it", False),
        ("Yes, but at 8 pm", None),  # a change: the booking must show again first
        ("Great, thank you", None),
        ("Is it good for children?", None),
        ("ok?", None),
        ("yes or no", None),
        ("please", None),
        ("", None),
    ],
)
def test_only_a_message_of_yes_or_no_words_answers_the_confirm_question(message, means):
    assert yes_or_no(message) is means


FLIGHTS = {
    "slots": [
        slot("airlines", ["United Airlines", "Delta Airlines"]),
        slot("seating_class", ["Economy", "Business"]),
        slot("refundable", ["True", "False"]),
        slot("number_stops", ["0", "1"]),
        slot("max_price"),
        slot("wish"),
    ]
}
PLACES_ = {
    "slots": [
        slot("cuisine"),
        slot("serves_alcohol", ["True", "False"]),
        slot("has_live_music", ["True", "False"]),
        slot("has_wifi", ["True", "False"]),
        slot("star_rating", ["4", "5"]),
    ]
}


@pytest.mark.parametrize(
    ("service", "message", "cleared"),
    [
        (PLACES_, "Forget the alcohol part", {"serves_alcohol"}),
        (PLACES_, "The stars don't matter after all", {"star_rating"}),
        (PLACES_, "I don't need wifi", {"has_wifi"}),
        (PLACES_, "French food, no need for live music", {"has_live_music"}),
        (FLIGHTS, "Never mind the airline, show me all", {"airlines"}),
        (FLIGHTS, "It does not need to be nonstop", {"number_stops"}),
        (FLIGHTS, "Remove the price limit", {"max_price"}),
        (PLACES_, "Never mind. A place with live music", set()),
        (PLACES_, "I need wifi", set()),
        (PLACES_, "It needs wifi and the stars don't matter", {"star_rating"}),
        (FLIGHTS, "I don't care, but refundable please", set()),
    ],
)
def test_the_user_can_take_a_wish_back(service, message, cleared):
    assert denied(service, {}, message).cleared == cleared


HOME = {"slots": [slot("return_date")]}


@pytest.mark.parametrize(
    ("service", "read", "message", "avoid"),
    [
        (FLIGHTS, {}, "anything except Delta Airlines", {"airlines": ["Delta Airlines"]}),
        (FLIGHTS, {}, "but not with United", {"airlines": ["United Airlines"]}),
        (PLACES_, {"cuisine": "Italian"}, "anything but Italian", {"cuisine": ["Italian"]}),
        (FLIGHTS, {"airlines": "JetBlue"}, "I don't want JetBlue", {"airlines": ["JetBlue"]}),
        (FLIGHTS, {}, "No, I want Delta Airlines", {}),
        (FLIGHTS, {}, "No that is OK. Find me Delta Airlines flights", {}),
        (PLACES_, {"cuisine": "Thai"}, "I don't think I like it. Thai food please", {}),
        (HOME, {"return_date": "the 11th"}, "I'm not returning until the 11th", {}),
    ],
)
def test_a_value_after_except_or_not_is_one_to_avoid(service, read, message, avoid):
    no = denied(service, read, message)
    assert no.avoid == avoid and no.dropped == set(avoid)


def test_without_alcohol_is_a_wish_for_none():
    assert denied(PLACES_, {}, "a place without alcohol").false == {"serves_alcohol"}
    assert denied(PLACES_, {}, "a place that serves alcohol").false == set()


@pytest.mark.parametrize(
    ("message", "value"),
    [
        ("A nonstop flight to Rome", "0"),
        ("only direct flights", "0"),
        ("I don't want any layovers", "0"),
        ("without stops please", "0"),
        ("at most one stop", "1"),
        ("It does not have to be nonstop", None),
        ("Which of them stop in Denver?", None),
        ("Direct me to the cheapest", None),
    ],
)
def test_the_number_of_stops_is_read_from_the_words(message, value):
    assert stops_said(message) == value


@pytest.mark.parametrize(
    ("message", "limit"),
    [
        ("a flight for less than $200", 200),
        ("under $1,500 a night", 1500),
        ("I have at most 180 dollars", 180),
        ("my budget is 200 per night", 200),
        ("max $1000 per night", 1000),
        ("not more than 99.50 usd", 99),
        ("I can't pay more than $250 a night", 250),
        ("we cannot go over $80", 80),
        ("$300 is the maximum", 300),
        ("$120 a night is my limit", 120),
        ("I can pay more than $200", None),
        ("under 3 stops", None),
        ("for less than 2 hours", None),
        ("under 5000 rupees", None),  # another currency cannot be compared
        ("it costs $200", None),
        ("more than $200", None),
    ],
)
def test_a_price_limit_is_read_from_the_words(message, limit):
    assert price_limit(message) == limit


@pytest.mark.parametrize(
    ("message", "limit"),
    [
        ("under \u20b95,000 a night", 5000),
        ("below Rs. 5,000", 5000),
        ("max 4500 rupees", 4500),
        ("not more than 6000/-", 6000),
        ("a flight under 40k", 40000),
        ("hotel upto 7000", 7000),
        ("upto Rs 2,500 a night", 2500),
        ("at most 1.5 lakh", 150000),
        ("\u20b91,20,000 max", 120000),
        ("a hotel in Goa under 5000", 5000),  # most users write no sign
        ("under 5000, 2 nights", 5000),
        ("within 500 metres of the beach", None),
        ("less than 300 m from the beach", None),
        ("under 2 hours", None),
        ("under $40 a night", None),  # another currency cannot be compared
    ],
)
def test_a_price_limit_is_read_in_rupees(message, limit):
    assert price_limit(message, "INR") == limit


@pytest.mark.parametrize(
    ("message", "currency", "wish"),
    [
        ("under $40 a night", "INR", "at most $40"),
        ("my budget for the whole trip is 900 euros", "INR", "at most 900 euros"),
        ("under 5000 rupees", "USD", "at most 5000 rupees"),
        ("under $40 a night", "USD", None),
        ("it costs $40", "INR", None),
    ],
)
def test_a_limit_in_another_currency_is_kept_as_a_wish_that_nobody_checked(message, currency, wish):
    service = {"slots": [{"name": "max_price"}, {"name": "wish"}]}
    read = own_fields(service, {}, message, currency)
    assert read == ({"wish": wish} if wish else read)
    assert wish or "wish" not in read


@pytest.mark.parametrize(
    ("message", "budget"),
    [
        ("Delhi to Goa, 2 people, under \u20b940,000 total, near the beach", 40000),
        ("Rs. 40,000 in total", 40000),
        ("my total budget is 60k", 60000),
        ("40000 for everything", 40000),
        ("3 nights in total", None),
        ("\u20b95,000 a night", None),
    ],
)
def test_a_budget_for_the_trip_is_read_in_rupees(message, budget):
    assert trip_budget(message, "INR") == budget


@pytest.mark.parametrize(
    ("message", "budget"),
    [
        ("My budget for the whole trip is $900", 900),
        ("I have $1,200 in total for this trip", 1200),
        ("we can spend 800 dollars altogether", 800),
        ("my budget is $200 a night", None),
        ("a flight for less than $200", None),
        ("a trip to Rome under $300", None),  # a limit for this search
    ],
)
def test_a_budget_for_the_trip_is_read_apart_from_a_price_limit(message, budget):
    assert trip_budget(message) == budget


@pytest.mark.parametrize(
    ("message", "cheaper"),
    [
        ("Is there a cheaper one?", True),
        ("anything less expensive", True),
        ("Do you have something at a lower price?", True),
        ("the cheapest one", False),
        ("a cheap hotel", False),
        ("cheaper than $100", False),  # a limit, so a new search
    ],
)
def test_cheaper_compares_with_what_is_shown(message, cheaper):
    assert asks_cheaper(message) is cheaper


@pytest.mark.parametrize(
    ("message", "topic"),
    [
        ("And a hotel", "hotel"),
        ("Where can we stay?", "hotel"),
        ("Find me a Japanese restaurant there", "restaurant"),
        ("I want to fly home on Friday", "flight"),
        ("A hotel near good restaurants", None),  # two topics: the model decides
        ("March 10th please", None),
    ],
)
def test_the_word_for_one_topic_names_the_topic(message, topic):
    assert topic_said(message) == topic


def test_a_date_without_its_ending_is_the_date_that_was_said():
    service = with_wishes(TRAVEL_DATASET.services["Hotels_1"])
    said = "A hotel in Rome from March 10th"
    kept, _ = ground(service, {"check_in_date": "March 10"}, said)
    assert kept == {"check_in_date": "March 10th"}


def test_words_with_no_date_are_no_date():
    service = with_wishes(TRAVEL_DATASET.services["Hotels_1"])
    said = "Is there a cheaper one?"
    assert ground(service, {"check_in_date": said}, said) == ({}, {"check_in_date": said})
    for date in ("next Friday", "tomorrow", "the 13th"):
        assert ground(service, {"check_in_date": date}, f"on {date}")[0] == {"check_in_date": date}


@pytest.mark.parametrize(
    ("message", "values", "wish"),
    [
        ("A quiet Italian place with a terrace in Napa", {}, "quiet; with a terrace"),
        ("A hotel near the beach in San Diego, under $90", {}, "near the beach"),
        ("pet friendly, close to the lake and not near the airport", {}, None),
        ("Food where we can bring a baby", {}, "where we can bring a baby"),
        ("arriving before noon with a window seat", {}, "arriving before noon; with a window seat"),
        ("leaving in the morning", {}, "leaving in the morning"),
        # held by another field
        ("A hotel with wifi", {"has_wifi": "True"}, None),
        ("a flight with Delta, leaving March 10th", {"airlines": "Delta"}, None),
        ("I can't pay more than $250 a night, so fewer stars are okay.", {}, None),
        # no wish
        ("That is perfect, thanks", {}, None),
        ("a table with 4 people", {}, None),
        ("Can you help me with booking a room?", {}, None),
        ("I don't need a hotel with parking", {}, None),
        ("Is there a cheaper one?", {}, None),
    ],
)
def test_code_reads_the_wishes_that_no_other_field_holds(message, values, wish):
    if message.startswith("pet friendly"):
        wish = "pet friendly; close to the lake; not near the airport"
    hotels = TRAVEL_DATASET.services["Hotels_1"]
    wifi = slot("has_wifi", ["True", "False"])  # as in SGD; the fixture has fewer slots
    service = with_wishes(hotels | {"slots": [*hotels["slots"], wifi]})
    assert own_fields(service, values, message).get("wish") == wish


@pytest.mark.parametrize(
    ("message", "gone"),
    [
        ("Any airline is fine", {"airlines"}),
        ("any other airline works too", {"airlines"}),
        ("Do they have any direct flights?", set()),
        ("Are there any airlines with wifi?", set()),
    ],
)
def test_any_airline_takes_the_wish_for_one_airline_back(message, gone):
    service = with_wishes(
        SERVICE | {"slots": [*SERVICE["slots"], slot("airlines", ["Delta Airlines"])]}
    )
    assert denied(service, {}, message, {"airlines": "Delta Airlines"}).cleared == gone


@pytest.mark.parametrize(
    ("message", "kept"),
    [
        ("Is there a cheaper one?", {}),
        ("I will take the first one", {}),
        ("Which one is near the park?", {}),
        ("One room please", {"number_of_rooms": "1"}),
        ("just one", {"number_of_rooms": "1"}),
        ("a room for one", {"number_of_rooms": "1"}),
        ("1", {"number_of_rooms": "1"}),
    ],
)
def test_one_is_a_number_only_when_it_counts_something(message, kept):
    service = TRAVEL_DATASET.services["Hotels_1"]
    assert ground(service, {"number_of_rooms": "1"}, message)[0] == kept


def test_a_kind_of_food_has_no_word_for_food():
    said = {"cuisine": "Italian food"}
    assert own_fields(SERVICE, said, "Italian food in San Jose") == {"cuisine": "Italian"}
    assert own_fields(SERVICE, {"cuisine": "Fast food"}, "Fast food") == {"cuisine": "Fast food"}


def test_a_wish_is_named_when_this_topic_has_no_field_for_it():
    """A hotel has a field for Wi-Fi, a restaurant has not."""
    service = with_wishes({"slots": [slot("has_live_music", ["True", "False"])], "intents": []})
    assert own_fields(service, {}, "Italian food with wifi").get("wish") == "with wifi"
    assert own_fields(service, {}, "with delivery").get("wish") == "with delivery"  # not "live"
    assert own_fields(service, {}, "with live music").get("wish") is None


@pytest.mark.parametrize(
    "message, day",
    [
        ("A quiet hotel in San Diego from March 10th for 3 nights", "March 10th"),
        ("on the 5th of March, please", "5th of March"),
        ("from March 10th to March 13th", None),  # two days: the model must choose
        ("until March 13th", None),
        ("10-13 March", None),
        ("between 10 and 13 March", None),
        ("we check out on March 13th", None),
        ("not on March 10th", None),
        ("3 nights in Boston", None),
    ],
)
def test_one_clear_day_in_a_message(message, day):
    assert one_day(message) == day


@pytest.mark.parametrize(
    ("message", "open_"),
    [
        ("is there anything under 4k?", False),
        ("Are there any other flights?", False),
        ("do you have any cheaper ones", False),
        ("find me anything below 5000", False),
        ("any airline is fine", True),
        ("I want any airline", True),
        ("Anything is ok", True),
        ("I don't really care about the airline", True),
        ("We don't have a preference", True),
    ],
)
def test_a_question_with_any_is_no_answer_to_the_open_fields(message, open_):
    slots = [{"name": "airlines", "is_categorical": True, "possible_values": ["Delta Airlines"]}]
    service = {"slots": slots}
    kept, dropped = ground(service, {"airlines": "dontcare"}, message)
    assert (bool(kept), bool(dropped)) == (open_, not open_)


def test_a_search_cannot_go_to_any_city_on_any_day():
    names = ("origin_city", "departure_date", "airlines")
    slots = [{"name": n, "is_categorical": n == "airlines", "possible_values": []} for n in names]
    kept, dropped = ground(
        {"slots": slots}, dict.fromkeys(names, "dontcare"), "any will do, whatever"
    )
    assert (list(kept), list(dropped)) == (["airlines"], ["origin_city", "departure_date"])
