import json

import httpx
import pytest

from agent.core import (
    Agent,
    Gate,
    GateError,
    State,
    closes,
    ground,
    named_option,
    next_intent,
    search,
)
from agent.llm import LLMError, Reply
from agent.tests.fixtures import (
    DATASET,
    SERVICE,
    TRAVEL_DATASET,
    FakeGate,
    FakeGemma,
    FakeTravel,
    slot,
)
from agent.travel import Found

FIND = {"cuisine": "Italian", "city": "San Jose"}


async def say(agent, state, message):
    return [e async for e in agent.turn(state, message)]


def steps(events, name):
    return [e for e in events if e.get("step") == name]


async def test_gemma_picks_the_tool_and_code_fills_its_arguments_from_schemagate():
    gemma = FakeGemma(Reply("", "FindRestaurants", 50))
    agent, state = Agent(DATASET, FakeGate({"Italian in San Jose": FIND}), gemma), State()
    events = await say(agent, state, "Italian in San Jose")
    assert steps(events, "tool")[0]["args"] == {"cuisine": "Italian", "city": "San Jose"}
    assert [r["restaurant_name"] for r in state.results] == ["Il Forno"]
    assert "Il Forno" in events[-1]["text"]
    messages, tools = gemma.seen[0]
    assert tools == ["FindRestaurants", "ReserveRestaurant"]
    assert "city=San Jose" in messages[-1][1]  # Gemma sees the state, not raw guesses


async def test_nothing_is_booked_until_the_user_confirms_the_chosen_option():
    gate = FakeGate({"Italian in San Jose": FIND, "at 7 pm": {"time": "7 pm"}})
    gemma = FakeGemma(Reply("", "FindRestaurants", 1), Reply("", "ReserveRestaurant", 1))
    agent, state = Agent(DATASET, gate, gemma), State()
    await say(agent, state, "Italian in San Jose")
    assert (
        "time" in (await agent.select(state, 0))[-1]["text"]
    )  # the option has no time: ask for it
    await say(agent, state, "at 7 pm")
    args = {"restaurant_name": "Il Forno", "city": "San Jose", "time": "7 pm", "party_size": "2"}
    assert state.pending == {"domain": "restaurant", "intent": "ReserveRestaurant", "args": args}
    assert state.bookings == []
    agent.confirm(state, accept=True)
    assert state.pending is None and state.bookings[0]["args"] == args
    assert state.bookings[0]["confirmation"].startswith("BD-")


async def test_a_tool_call_with_a_missing_field_asks_for_it_instead():
    gemma = FakeGemma(Reply("", "FindRestaurants", 1))
    agent, state = (
        Agent(DATASET, FakeGate({"Italian food": {"cuisine": "Italian"}}), gemma),
        State(),
    )
    events = await say(agent, state, "Italian food")
    assert steps(events, "tool")[0]["missing"] == ["city"]
    assert "city" in events[-1]["text"] and state.results == []


async def test_rules_take_over_when_gemma_fails():
    gemma = FakeGemma(LLMError("rate_limited"))
    agent, state = Agent(DATASET, FakeGate({"Italian in San Jose": FIND}), gemma), State()
    events = await say(agent, state, "Italian in San Jose")
    assert steps(events, "plan")[0] | {"tool": None} == {
        "type": "step",
        "step": "plan",
        "tool": None,
        "by": "rules",
        "error": "rate_limited",
    }
    assert state.results  # the rules ran the search
    agent.llm = None
    events = await say(agent, state, "thanks")  # nothing new: no second search
    assert events[-1]["text"] == "Is there anything else I can help you with?"


async def test_a_schemagate_failure_changes_no_value():
    agent, state = Agent(DATASET, FakeGate({}, fail=True), None), State()
    events = await say(agent, state, "Italian in San Jose")
    assert "try again" in events[-1]["text"] and state.slots == {}
    assert [role for role, _ in state.history] == ["user", "model"]


def refuse(_):
    raise httpx.ConnectError("refused")


def answer(status, code):
    return lambda _: httpx.Response(status, json={"detail": {"code": code, "message": ""}})


@pytest.mark.parametrize(
    ("gateway", "text"),
    [
        (refuse, "not ready"),  # SchemaGate is down
        (answer(503, "worker_unavailable"), "not ready"),  # the model is loading
        (answer(429, "overloaded"), "not ready"),
        (answer(502, "generation_failed"), "could not read"),
    ],
)
async def test_the_user_is_told_when_the_model_is_not_ready(gateway, text):
    agent = Agent(DATASET, Gate("http://gw", httpx.MockTransport(gateway)), None)
    state = State(domain="restaurant")
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    events = await say(agent, state, "yes please")
    assert text in events[-1]["text"]
    assert events[-1]["state"]["pending"]  # the booking still waits: the message was not read


async def test_a_new_message_drops_an_unconfirmed_booking_and_cancel_books_nothing():
    agent, state = Agent(DATASET, FakeGate({}), None), State(domain="restaurant")
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    await say(agent, state, "hmm")
    assert state.pending is None
    assert agent.confirm(state, accept=True)[-1]["text"] == "There is no booking to confirm."
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    assert agent.confirm(state, accept=False)[-1]["text"] == "Cancelled. Nothing was booked."
    assert state.bookings == []


async def test_select_refuses_an_option_that_was_not_shown():
    agent = Agent(DATASET, FakeGate({}), None)
    with pytest.raises(IndexError):
        await agent.select(State(domain="restaurant"), 0)


def test_search_matches_case_blind_and_shows_the_asked_date_and_count():
    pool = [{"name": "A", "city": "San Jose", "date": "2019-03-05", "party_size": "4"}]
    args = {"city": "san jose", "date": "Friday", "party_size": "2", "price_range": "dontcare"}
    assert search(pool, args) == [
        {"name": "A", "city": "San Jose", "date": "Friday", "party_size": "2"}
    ]
    assert search(pool, {"city": "Fremont"}) == []


async def test_gate_keeps_requests_off_the_cloud_and_rejects_invalid_answers():
    sent = []

    def gateway(request):
        sent.append(json.loads(request.content))
        valid = len(sent) == 1
        return httpx.Response(200, json={"output": {"domain": "hotel"}, "valid": valid})

    gate = Gate("http://gw", transport=httpx.MockTransport(gateway))
    out, _ = await gate.json("p", {"type": "object"}, 16)
    assert out == {"domain": "hotel"} and sent[0]["options"]["cloud"] is False
    with pytest.raises(GateError):
        await gate.json("p", {"type": "object"}, 16)


async def test_gate_errors_name_the_gateways_error_code():
    detail = {"detail": {"code": "max_tokens_too_small", "message": "needs 18 tokens"}}
    gate = Gate(
        "http://gw", transport=httpx.MockTransport(lambda _: httpx.Response(400, json=detail))
    )
    with pytest.raises(GateError, match="400: max_tokens_too_small"):
        await gate.json("p", {"type": "object"}, 16)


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


async def test_a_goodbye_calls_no_model_and_keeps_the_known_values():
    said = "No, that is all. Thanks"
    gate = FakeGate({said: {"city": "all"}})  # the local model read a city in "that is all"
    agent = Agent(DATASET, gate, FakeGemma())  # a call would fail: it has no answer
    state = State(domain="restaurant", intents={"restaurant": "FindRestaurants"})
    state.slots = {"restaurant": dict(FIND)}
    events = await say(agent, state, said)
    assert state.slots["restaurant"] == FIND
    assert [e["step"] for e in events[:-1]] == ["plan"]
    assert events[-1]["text"] == "Is there anything else I can help you with?"


async def test_a_goodbye_before_the_confirm_says_that_nothing_is_booked():
    agent, state = Agent(DATASET, FakeGate({}), FakeGemma()), State(domain="restaurant")
    state.history = [("model", "Please confirm. Reserve a table: time: 7 pm.")]
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    events = await say(agent, state, "Thanks, bye")
    assert state.pending is None and state.bookings == []
    assert events[-1]["text"].startswith("Nothing was booked.")


async def test_a_tool_that_was_not_offered_falls_back_to_the_rules():
    agent = Agent(DATASET, FakeGate({}), FakeGemma(Reply("", "ReserveRestaurant", 1)))
    events = await say(agent, State(), "hello")  # no topic yet, so no tools were offered
    assert steps(events, "plan")[0]["by"] == "rules" and state_free(events)


def state_free(events):
    return events[-1]["state"]["pending"] is None and events[-1]["text"].startswith("I can book")


async def test_a_free_text_value_must_appear_in_the_message_or_the_agents_last_message():
    said = "book Il Forno at 7 pm"
    invented = {"restaurant_name": "Il Forno", "time": "7 pm", "city": "not specified"}
    agent, state = Agent(DATASET, FakeGate({said: invented}), None), State(domain="restaurant")
    state.slots["restaurant"] = {"city": "San Jose"}
    events = await say(agent, state, said)
    assert steps(events, "extract")[0]["dropped"] == {"city": "not specified"}
    assert state.slots["restaurant"] == {
        "city": "San Jose",
        "restaurant_name": "Il Forno",
        "time": "7 pm",
    }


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


async def test_a_typed_booking_request_after_a_search_books_that_option():
    book = {"restaurant_name": "Il Forno", "time": "7 pm"}
    gate = FakeGate({"Italian in San Jose": FIND, "book Il Forno at 7 pm": book})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    await say(agent, state, "book Il Forno at 7 pm")
    assert state.pending and state.pending["intent"] == "ReserveRestaurant"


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


async def test_a_typed_booking_takes_the_values_of_the_shown_option_it_names():
    gate = FakeGate({"Italian in San Jose": FIND, "book Il Forno at 7 pm": {"time": "7 pm"}})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    events = await say(agent, state, "book Il Forno at 7 pm")  # the model missed the name
    assert state.pending and state.pending["args"]["restaurant_name"] == "Il Forno"
    assert steps(events, "extract")[0]["option"] == "Il Forno"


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


async def test_a_live_option_may_be_booked_by_its_place_in_the_list():
    said = {"San Diego from March 10th for 3 days": STAY, "book the second one": {}}
    agent, _ = hotel_agent(Found([BAHIA, BAHIA | {"hotel_name": "Hotel Del"}]), said)
    state = State(domain="hotel")
    await say(agent, state, "San Diego from March 10th for 3 days")
    events = await say(agent, state, "book the second one")
    assert events[-1]["text"] == "Open Hotel Del on bahiahotel.com to book it."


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


async def test_a_value_the_user_gives_wins_over_the_named_option():
    gate = FakeGate({"Italian in San Jose": FIND, "book Il Forno, cheap": {"price_range": "cheap"}})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    await say(agent, state, "book Il Forno, cheap")  # the option says "moderate"
    assert state.slots[state.domain]["price_range"] == "cheap"


async def test_a_new_search_takes_no_value_from_the_list_before_it():
    # The extractor copies from the agent's list: "In Fremont" also gave a name and a price range.
    copied = {"restaurant_name": "Il Forno", "price_range": "moderate"}
    gate = FakeGate({"Italian in San Jose": FIND, "In Fremont": {"city": "Fremont"} | copied})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    events = await say(agent, state, "In Fremont")
    assert state.slots[state.domain] == {"cuisine": "Italian", "city": "Fremont"}
    assert steps(events, "extract")[0]["dropped"] == copied


async def test_a_booking_may_take_the_name_from_the_list():
    gate = FakeGate(
        {"Italian in San Jose": FIND, "book the first one": {"restaurant_name": "Il Forno"}}
    )
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    await say(agent, state, "book the first one")
    assert state.slots[state.domain]["restaurant_name"] == "Il Forno"


BAHIA = {
    "hotel_name": "Bahia Resort Hotel",
    "price_per_night": "$270",
    "link": "https://www.bahiahotel.com/",
    "site": "bahiahotel.com",
}
STAY = {"destination": "San Diego", "check_in_date": "March 10th", "number_of_days": "3"}


def hotel_agent(found, said):
    travel = FakeTravel(found)
    return Agent(TRAVEL_DATASET, FakeGate(said, domain="hotel"), None, travel), travel


async def test_a_live_hotel_search_asks_for_the_stay_dates_before_it_searches():
    agent, travel = hotel_agent(
        Found([BAHIA]), {"a hotel in San Diego": STAY | {"check_in_date": ""}}
    )
    state = State(domain="hotel")
    events = await say(agent, state, "a hotel in San Diego")
    assert steps(events, "tool")[0]["missing"] == ["check_in_date", "number_of_days"]
    assert travel.seen == []


async def test_a_typed_booking_of_a_live_option_gives_its_link_and_books_nothing():
    said = {"San Diego from March 10th for 3 days": STAY, "book the Bahia Resort Hotel": {}}
    agent, travel = hotel_agent(Found([BAHIA], site="Booking.com", link="https://b.example/"), said)
    state = State(domain="hotel")
    events = await say(agent, state, "San Diego from March 10th for 3 days")
    assert travel.seen == [("SearchHotel", STAY)]  # "dontcare" defaults are not sent
    assert "Open one on its site to book it." in events[-1]["text"]
    assert events[-1]["link"] == {"site": "Booking.com", "url": "https://b.example/"}

    events = await say(agent, state, "book the Bahia Resort Hotel")
    assert events[-1]["text"] == "Open Bahia Resort Hotel on bahiahotel.com to book it."
    assert events[-1]["link"] == {"site": "bahiahotel.com", "url": "https://www.bahiahotel.com/"}
    assert state.pending is None and state.bookings == []
    assert state.intents["hotel"] == "SearchHotel"  # the options stay on screen


async def test_a_live_booking_takes_no_value_from_the_list_of_options():
    # With real flights, the local model read the city "EWR" from "origin airport EWR" in the list.
    said = {
        "San Diego from March 10th for 3 days": STAY,
        "book the Bahia Resort Hotel": {"destination": "bahiahotel"},
    }
    bahia = BAHIA | {"rating": "4.3 of 5 on bahiahotel"}
    agent, _ = hotel_agent(Found([bahia]), said)
    state = State(domain="hotel")
    await say(agent, state, "San Diego from March 10th for 3 days")
    assert "bahiahotel" in state.history[-1][1]
    events = await say(agent, state, "book the Bahia Resort Hotel")
    assert events[-1]["text"] == "Open Bahia Resort Hotel on bahiahotel.com to book it."
    assert state.slots["hotel"]["destination"] == STAY["destination"]


@pytest.mark.parametrize(
    ("answer", "city"),
    [
        ("It is in La Jolla.", "San Diego"),
        ("It is in La Jolla. Anything else?", "San Diego"),
        ("Do you want a hotel in La Jolla?", "La Jolla"),
    ],
)
async def test_with_live_options_the_agent_gives_a_value_only_in_a_question(answer, city):
    said = {
        "San Diego from March 10th for 3 days": STAY,
        "yes, for 4 days": {"destination": "La Jolla", "number_of_days": "4"},
    }
    agent, _ = hotel_agent(Found([BAHIA]), said)
    state = State(domain="hotel")
    await say(agent, state, "San Diego from March 10th for 3 days")
    state.history.append(("model", answer))
    await say(agent, state, "yes, for 4 days")
    assert state.slots["hotel"]["destination"] == city
    assert state.slots["hotel"]["number_of_days"] == "4"


async def test_a_chosen_live_option_does_not_stop_the_next_search():
    # A live option can have a value that SGD does not list: here 9 rooms, or the airline
    # "Frontier" in a real search.
    said = {"San Diego from March 10th for 3 days": STAY, "for 4 days": {"number_of_days": "4"}}
    agent, travel = hotel_agent(Found([BAHIA | {"number_of_rooms": "9"}]), said)
    state = State(domain="hotel")
    await say(agent, state, "San Diego from March 10th for 3 days")
    await agent.select(state, 0)
    events = await say(agent, state, "for 4 days")
    assert "I found these options" in events[-1]["text"]
    assert travel.seen[-1] == ("SearchHotel", STAY | {"number_of_days": "4"})


async def test_a_live_booking_that_names_no_shown_option_points_at_the_options():
    said = {"San Diego from March 10th for 3 days": STAY, "book it": {}}
    agent, _ = hotel_agent(Found([BAHIA, BAHIA | {"hotel_name": "Hotel Del"}]), said)
    state = State(domain="hotel")
    await say(agent, state, "San Diego from March 10th for 3 days")
    events = await say(agent, state, "book it")
    assert events[-1]["text"] == "Open the option you want on its site to book it."
    assert "link" not in events[-1]


async def test_no_live_options_give_the_reason_and_the_search_on_the_site():
    off = Found(note="Live hotel prices are off.", site="Booking.com", link="https://b.example/")
    agent, _ = hotel_agent(off, {"San Diego from March 10th for 3 days": STAY})
    state = State(domain="hotel")
    events = await say(agent, state, "San Diego from March 10th for 3 days")
    assert events[-1]["text"] == "Live hotel prices are off. Search it on Booking.com."
    assert events[-1]["link"] == {"site": "Booking.com", "url": "https://b.example/"}
