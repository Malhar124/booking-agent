import json
from copy import deepcopy

import httpx
import pytest

from agent.core import Agent, Gate, GateError, State, _options, search
from agent.llm import LLMError, Reply
from agent.sgd import Dataset
from agent.tests.fixtures import (
    DATASET,
    TRAVEL_DATASET,
    FakeGate,
    FakeGemma,
    FakeTravel,
    slot,
)
from agent.travel import Check, Found

FIND = {"cuisine": "Italian", "city": "San Jose"}


async def say(agent, state, message):
    return [e async for e in agent.turn(state, message)]


def steps(events, name):
    return [e for e in events if e.get("step") == name]


async def test_the_rules_pick_the_step_and_code_fills_its_arguments_from_schemagate():
    gemma = FakeGemma()  # a call would fail: it has no answer
    agent, state = Agent(DATASET, FakeGate({"Italian in San Jose": FIND}), gemma), State()
    events = await say(agent, state, "Italian in San Jose")
    assert steps(events, "tool")[0]["args"] == {"cuisine": "Italian", "city": "San Jose"}
    assert [r["restaurant_name"] for r in state.results] == ["Il Forno"]
    assert "Il Forno" in events[-1]["text"]
    assert steps(events, "plan")[0]["by"] == "rules" and gemma.seen == []


async def test_gemma_writes_the_answer_when_the_rules_have_no_step():
    gemma = FakeGemma(Reply("It is on Main Street.", 50))
    gate = FakeGate({"Italian in San Jose": FIND, "Where is it?": {}})
    agent, state = Agent(DATASET, gate, gemma), State()
    await say(agent, state, "Italian in San Jose")
    events = await say(agent, state, "Where is it?")
    plan = {"type": "step", "step": "plan", "tool": None, "by": "gemma", "tokens": 50}
    assert steps(events, "plan") == [plan] and steps(events, "tool") == []
    assert events[-1]["text"] == "It is on Main Street."
    seen = gemma.seen[0][-1][1]  # the state, not raw guesses, and the options at any time
    assert "city=San Jose" in seen and "1. Il Forno: cuisine Italian" in seen


async def test_nothing_is_booked_until_the_user_confirms_the_chosen_option():
    gate = FakeGate({"Italian in San Jose": FIND, "at 7 pm": {"time": "7 pm"}})
    agent, state = Agent(DATASET, gate, None), State()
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


async def test_a_step_with_a_missing_field_asks_for_it_instead():
    gate = FakeGate({"Italian food": {"cuisine": "Italian"}})
    agent, state = Agent(DATASET, gate, None), State()
    events = await say(agent, state, "Italian food")
    assert steps(events, "tool")[0]["missing"] == ["city"]
    assert "city" in events[-1]["text"] and state.results == []


async def test_rules_answer_when_gemma_fails():
    agent = Agent(DATASET, FakeGate({"Hi": {}}), FakeGemma(LLMError("rate_limited")))
    state = State(domain="restaurant", intents={"restaurant": "FindRestaurants"})
    state.slots = {"restaurant": dict(FIND)}
    events = await say(agent, state, "Hi")
    assert steps(events, "plan")[0] == {
        "type": "step",
        "step": "plan",
        "tool": None,
        "by": "rules",
        "error": "rate_limited",
    }
    assert events[-1]["text"].startswith("I found nothing new to search or book")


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
    events = await say(agent, state, "make it 8 pm")
    assert text in events[-1]["text"]
    assert events[-1]["state"]["pending"]  # the booking still waits: the message was not read


async def test_another_search_drops_an_unconfirmed_booking_and_says_so():
    gate = FakeGate({"Find Italian in San Jose": FIND})
    agent, state = Agent(DATASET, gate, None), State(domain="restaurant")
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    events = await say(agent, state, "Find Italian in San Jose")
    assert state.pending is None and state.results
    assert events[-1]["text"].endswith("The booking that waited was not made.")


def test_cancel_books_nothing():
    agent, state = Agent(DATASET, FakeGate({}), None), State(domain="restaurant")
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


async def test_gate_keeps_requests_off_the_cloud_and_the_cache_and_rejects_invalid_answers():
    sent = []

    def gateway(request):
        sent.append(json.loads(request.content))
        valid = len(sent) == 1
        return httpx.Response(200, json={"output": {"domain": "hotel"}, "valid": valid})

    gate = Gate("http://gw", transport=httpx.MockTransport(gateway))
    out, _ = await gate.json("p", {"type": "object"}, 16)
    assert out == {"domain": "hotel"}
    assert (sent[0]["options"]["cloud"], sent[0]["options"]["use_cache"]) == (False, False)
    with pytest.raises(GateError):
        await gate.json("p", {"type": "object"}, 16)


async def test_gate_errors_name_the_gateways_error_code():
    detail = {"detail": {"code": "max_tokens_too_small", "message": "needs 18 tokens"}}
    gate = Gate(
        "http://gw", transport=httpx.MockTransport(lambda _: httpx.Response(400, json=detail))
    )
    with pytest.raises(GateError, match="400: max_tokens_too_small"):
        await gate.json("p", {"type": "object"}, 16)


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


async def test_a_typed_booking_request_after_a_search_books_that_option():
    book = {"restaurant_name": "Il Forno", "time": "7 pm"}
    gate = FakeGate({"Italian in San Jose": FIND, "book Il Forno at 7 pm": book})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    await say(agent, state, "book Il Forno at 7 pm")
    assert state.pending and state.pending["intent"] == "ReserveRestaurant"


async def test_a_typed_booking_takes_the_values_of_the_shown_option_it_names():
    gate = FakeGate({"Italian in San Jose": FIND, "book Il Forno at 7 pm": {"time": "7 pm"}})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    events = await say(agent, state, "book Il Forno at 7 pm")  # the model missed the name
    assert state.pending and state.pending["args"]["restaurant_name"] == "Il Forno"
    assert steps(events, "extract")[0]["option"] == "Il Forno"


async def test_a_live_option_may_be_booked_by_its_place_in_the_list():
    said = {"San Diego from March 10th for 3 days": STAY, "book the second one": {}}
    agent, _ = hotel_agent(Found([BAHIA, BAHIA | {"hotel_name": "Hotel Del"}]), said)
    state = State(domain="hotel")
    await say(agent, state, "San Diego from March 10th for 3 days")
    events = await say(agent, state, "book the second one")
    assert events[-1]["text"] == "Open Hotel Del on bahiahotel.com to book it."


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


async def test_a_list_after_another_line_gives_no_value_either():
    first, copied = "Cheap Italian in San Jose", {"restaurant_name": "Il Forno"}
    gate = FakeGate(
        {first: FIND | {"price_range": "cheap"}, "In Fremont": {"city": "Fremont"} | copied}
    )
    agent, state = Agent(DATASET, gate, None), State()
    events = await say(agent, state, first)
    assert events[-1]["text"].startswith("Nothing fits all your wishes.")
    events = await say(agent, state, "In Fremont")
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


def booking_agent(**more):
    """A session in which Il Forno at 7 pm waits for the confirm."""
    said = {"Italian in San Jose": FIND, "book Il Forno at 7 pm": {"time": "7 pm"}}
    gate = FakeGate(said | more)
    return Agent(DATASET, gate, None), State()


async def wait_for_confirm(agent, state):
    await say(agent, state, "Italian in San Jose")
    await say(agent, state, "book Il Forno at 7 pm")
    assert state.pending


async def test_a_typed_yes_books_what_waits_and_calls_no_model():
    agent, state = booking_agent()
    await wait_for_confirm(agent, state)
    agent.gate.fail = True
    events = await say(agent, state, "Yes, book it")
    assert len(state.bookings) == 1 and state.pending is None
    assert events[-1]["text"].startswith("Booked.")
    await say(agent, state, "yes")
    assert len(state.bookings) == 1  # a second yes books nothing


async def test_a_typed_no_cancels_what_waits():
    agent, state = booking_agent()
    await wait_for_confirm(agent, state)
    events = await say(agent, state, "No, don't book it")
    assert state.bookings == [] and state.pending is None
    assert events[-1]["text"] == "Cancelled. Nothing was booked."


async def test_a_question_keeps_the_booking_that_waits():
    agent, state = booking_agent(**{"Does it have parking?": {}})
    await wait_for_confirm(agent, state)
    waits = state.pending
    events = await say(agent, state, "Does it have parking?")
    assert state.pending == waits and "still waits" in events[-1]["text"]


async def test_a_change_shows_the_booking_again_before_it_is_booked():
    agent, state = booking_agent(**{"Yes, but at 8 pm": {"time": "8 pm"}})
    await wait_for_confirm(agent, state)
    await say(agent, state, "Yes, but at 8 pm")
    assert state.bookings == [] and state.pending["args"]["time"] == "8 pm"


async def test_a_yes_with_no_booking_that_waits_books_nothing():
    agent, state = booking_agent(**{"yes": {}})
    await say(agent, state, "Italian in San Jose")
    await say(agent, state, "yes")
    assert state.bookings == [] and state.pending is None


async def test_a_wish_can_be_taken_back():
    gate = FakeGate(
        {
            "Cheap Japanese in San Jose": FIND | {"cuisine": "Japanese", "price_range": "cheap"},
            "Forget the price": {"price_range": "cheap"},  # the model repeats the old value
        }
    )
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Cheap Japanese in San Jose")
    events = await say(agent, state, "Forget the price")
    assert "price_range" not in state.slots["restaurant"]
    assert steps(events, "extract")[0]["cleared"] == ["price_range"]
    assert "price_range" not in steps(events, "tool")[0]["args"] or (
        steps(events, "tool")[0]["args"]["price_range"] == "dontcare"
    )


async def test_an_option_to_avoid_is_not_shown_until_the_user_asks_for_it():
    both = [
        {"restaurant_name": n, "city": "Rome", "cuisine": c, "price_range": "cheap"}
        for n, c in (("A", "Italian"), ("B", "Thai"))
    ]
    gate = FakeGate({"Rome, anything but Thai": {"city": "Rome"}, "Thai then": {"cuisine": "Thai"}})
    agent, state = Agent(DATASET, gate, None), State()
    agent.pool = {"FindRestaurants": both}
    gate.answers["Rome, anything but Thai"] = {"city": "Rome", "cuisine": "Thai"}
    await say(agent, state, "Rome, anything but Thai")
    assert [r["cuisine"] for r in state.results] == ["Italian"]
    await say(agent, state, "Thai then")
    assert [r["cuisine"] for r in state.results] == ["Thai"]


async def test_limits_are_read_by_code_and_sent_to_the_search():
    message = "A nonstop flight under $200"
    gate = FakeGate({message: {"origin_city": "x"}}, domain="hotel")
    agent = Agent(TRAVEL_DATASET, gate, None, FakeTravel(Found()))
    state = State()
    state.slots = {"hotel": {"destination": "Rome", "check_in_date": "May 1st"}}
    state.slots["hotel"]["number_of_days"] = "2"
    await say(agent, state, message)
    assert state.slots["hotel"]["max_price"] == "200"
    assert agent.travel.seen[0][1]["max_price"] == "200"
    assert "number_stops" not in state.slots["hotel"]  # a hotel has no stops


async def test_the_answer_names_the_wishes_that_nobody_checked():
    option = {"hotel_name": "Inn", "link": "https://a.example/", "site": "a.example"}
    found = Found([option], unchecked=["a price for 2 rooms", "quiet"])
    gate = FakeGate({"A quiet hotel in Rome on May 1st, 2 nights": {"destination": "Rome"}})
    gate.domain = "hotel"
    agent, state = Agent(TRAVEL_DATASET, gate, None, FakeTravel(found)), State()
    state.slots = {"hotel": {"check_in_date": "May 1st", "number_of_days": "2"}}
    events = await say(agent, state, "A quiet hotel in Rome on May 1st, 2 nights")
    assert "I could not check: a price for 2 rooms, quiet." in events[-1]["text"]
    assert steps(events, "tool")[0]["unchecked"] == ["a price for 2 rooms", "quiet"]


async def test_the_sample_data_names_the_wishes_that_it_cannot_check():
    message = "Italian in San Jose with a terrace under $30"
    gate = FakeGate({message: FIND})
    agent, state = Agent(DATASET, gate, None), State()
    events = await say(agent, state, message)
    assert "I could not check: a price of at most $30, with a terrace." in events[-1]["text"]


@pytest.mark.parametrize(
    ("message", "wish"),
    [
        ("Italian in San Jose, quiet", "quiet"),
        ("Italian in San Jose, with a low price", None),  # the price has its own field
        ("Italian in San Jose", None),
    ],
)
async def test_a_wish_is_what_no_other_field_holds(message, wish):
    agent, state = Agent(DATASET, FakeGate({message: FIND}), None), State()
    await say(agent, state, message)
    assert state.slots["restaurant"].get("wish") == wish


async def test_wishes_add_up_and_one_of_them_can_go():
    first, second, third = "Italian in San Jose with a terrace", "and a quiet one", "Forget quiet"
    gate = FakeGate({first: FIND, second: {}, third: {}})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, first)
    await say(agent, state, second)
    assert state.slots["restaurant"]["wish"] == "with a terrace; quiet"
    await say(agent, state, third)
    assert state.slots["restaurant"]["wish"] == "with a terrace"


async def test_the_stops_of_a_chosen_option_do_not_limit_the_next_search():
    option = {"hotel_name": "Inn", "number_stops": "0", "link": "https://a.example/", "site": "a"}
    gate = FakeGate({"Rome on May 1st for 2 nights": {"destination": "Rome"}}, domain="hotel")
    agent, state = Agent(TRAVEL_DATASET, gate, None, FakeTravel(Found([option]))), State()
    agent.services["hotel"] = agent.services["hotel"] | {
        "slots": [*agent.services["hotel"]["slots"], slot("number_stops", ["0", "1"])]
    }
    state.slots = {"hotel": {"check_in_date": "May 1st", "number_of_days": "2"}}
    await say(agent, state, "Rome on May 1st for 2 nights")
    events = await agent.select(state, 0)
    assert events[-1]["link"]["url"] == "https://a.example/"  # the option is still the one named
    assert "number_stops" not in state.slots["hotel"]


# --- More than one search in a turn ----------------------------------------------------------
class Shelf:
    """A live search that finds something only for the searches in `stock`."""

    def __init__(self, *stock):
        self.stock, self.seen = stock, []

    async def search(self, intent, args, avoid, other_days=False, free=False, cheapest=False):
        self.seen.append((args, other_days, free))
        self.cheapest = cheapest
        option = {"hotel_name": "Inn", "price_per_night": "$110"}
        option |= {"link": "https://a.example/", "site": "a.example"}
        fits = any(all(args.get(k) == v for k, v in s.items()) for s in self.stock)
        return Found([option]) if fits else Found(note="Found none.", answered=True)


ROME = {"destination": "Rome", "check_in_date": "May 1st", "number_of_days": "2"}


def trip_agent(travel, message, values):
    gate = FakeGate({message: values}, domain="hotel")
    state = State(slots={"hotel": dict(ROME)})
    return Agent(TRAVEL_DATASET, gate, None, travel), state


async def test_an_empty_search_is_tried_again_without_one_wish_and_says_which():
    message = "under $90 a night"
    agent, state = trip_agent(Shelf({"max_price": None}), message, {"number_of_rooms": "1"})
    events = await say(agent, state, message)
    assert [s["found"] for s in steps(events, "tool")] == [0, 1]
    assert steps(events, "plan")[1]["change"] == "without the price limit"
    assert events[-1]["text"].startswith("Nothing fits all your wishes.")
    assert "without the price limit" in events[-1]["text"]
    assert state.slots["hotel"]["max_price"] == "90"  # the wish stays for the next search
    assert agent.travel.cheapest  # a low price was the wish, so the lowest come first


async def test_the_tries_stop_and_the_answer_names_them():
    message = "under $90 a night"
    agent, state = trip_agent(Shelf(), message, {"number_of_rooms": "1"})
    events = await say(agent, state, message)
    assert len(agent.travel.seen) == 2  # a hotel search costs credits: one more at most
    assert events[-1]["text"].startswith("Found none.")
    assert "I also tried it without the price limit." in events[-1]["text"]
    assert state.results == []


async def test_the_local_model_picks_the_wish_that_goes_first():
    message = "under $90 a night with 3 stars, fewer stars are fine"
    agent, state = trip_agent(Shelf({"star_rating": None}), message, {"star_rating": "3"})
    hotel = deepcopy(TRAVEL_DATASET.services["Hotels_1"])
    hotel["slots"].append(slot("star_rating", ["3"]))
    hotel["intents"][0]["optional_slots"]["star_rating"] = "dontcare"
    agent = Agent(Dataset({"Hotels_1": hotel}, []), agent.gate, None, agent.travel)
    agent.gate.answers["give_up"] = "the stars"
    events = await say(agent, state, message)
    again = steps(events, "plan")[1]
    assert (again["by"], again["change"]) == ("local model", "without the stars")
    assert len(state.results) == 1

    del agent.gate.answers["give_up"]  # the model fails: the order of the rules
    state.slots["hotel"].pop("star_rating")
    events = await say(agent, state, message)
    again = steps(events, "plan")[1]
    assert (again["by"], again["change"]) == ("rules", "without the price limit")


FLIGHT = {
    "service_name": "Flights_1",
    "description": "Find flights",
    "slots": [
        *map(slot, ("origin_city", "destination_city", "departure_date", "number_stops")),
        slot("airlines", ["Delta Airlines"]),
    ],
    "intents": [
        {
            "name": "SearchOnewayFlight",
            "description": "Search a flight",
            "is_transactional": False,
            "required_slots": ["origin_city", "destination_city", "departure_date"],
            "optional_slots": {"airlines": "dontcare"},
            "result_slots": ["airlines"],
        }
    ],
}


async def test_a_turn_has_at_most_four_searches_and_the_later_ones_are_free():
    message = "Nonstop with Delta Airlines, under $90"
    trip = {"origin_city": "Boston", "destination_city": "Rome", "departure_date": "May 1st"}
    gate = FakeGate({message: {"airlines": "Delta Airlines"}}, domain="flight")
    travel = Shelf()
    agent = Agent(Dataset({"Flights_1": FLIGHT}, []), gate, None, travel)
    await say(agent, State(domain="flight", slots={"flight": trip}), message)
    assert [free for _, _, free in travel.seen] == [False, True, True, True]


async def test_a_hotel_search_is_paid_twice_at_most_in_a_turn():
    message = "under $90 a night, 3 stars, with wifi"
    hotel = deepcopy(TRAVEL_DATASET.services["Hotels_1"])
    hotel["slots"] += [slot("star_rating", ["3"]), slot("has_wifi", ["True", "False"])]
    hotel["intents"][0]["optional_slots"] |= {"star_rating": "dontcare", "has_wifi": "dontcare"}
    gate = FakeGate({message: {"star_rating": "3", "has_wifi": "True"}}, domain="hotel")
    agent = Agent(Dataset({"Hotels_1": hotel}, []), gate, None, Shelf())
    await say(agent, State(domain="hotel", slots={"hotel": dict(ROME)}), message)
    assert [free for _, _, free in agent.travel.seen] == [False, False]


async def test_the_tries_end_when_the_service_stops_answering():
    class Breaks(Shelf):
        async def search(self, *a, **kw):
            found = await super().search(*a, **kw)
            return found if len(self.seen) == 1 else Found(note="The service did not answer.")

    message = "Nonstop with Delta Airlines, under $90"
    trip = {"origin_city": "Boston", "destination_city": "Rome", "departure_date": "May 1st"}
    gate = FakeGate({message: {"airlines": "Delta Airlines"}}, domain="flight")
    agent = Agent(Dataset({"Flights_1": FLIGHT}, []), gate, None, Breaks())
    await say(agent, State(domain="flight", slots={"flight": trip}), message)
    assert len(agent.travel.seen) == 2


async def test_flights_on_other_days_say_their_day():
    flight = {"airlines": "Delta", "price": "90 USD", "departure_date": "May 3rd"}
    flight |= {"return_date": "May 9th", "link": "https://a.example/", "site": "a.example"}
    assert "departure date May 3rd, return date May 9th" in _options("SearchOnewayFlight", [flight])


@pytest.mark.parametrize(
    "shown",
    [
        "From your trip: May 1st.\nI found these options:\n1. Delta: destination airport SAN",
        "I do not know an airport in SAN.",
    ],
)
async def test_another_topic_takes_no_value_from_the_answer_to_the_last_one(shown):
    message = "Now a hotel there"
    gate = FakeGate({message: {"destination": "SAN"}})
    agent = Agent(TRAVEL_DATASET, gate, None, Shelf({}))
    state = State(domain="flight", searched="SearchOnewayFlight", history=[("model", shown)])
    events = await say(agent, state, message)
    assert steps(events, "extract")[0]["dropped"] == {"destination": "SAN"}


@pytest.mark.parametrize(
    ("message", "city"),
    [
        ("Italian food in San Jose", "San Jose"),  # the local model gave only the food
        ("Italian food, San Jose or Napa", None),  # two cities: the agent asks
        ("Italian food in San Josefina", None),
        ("Italian food, but not in San Jose", None),
    ],
)
async def test_a_city_of_the_sample_data_is_read_when_the_model_misses_it(message, city):
    agent, state = Agent(DATASET, FakeGate({message: {"cuisine": "Italian"}}), None), State()
    agent.cities = {"San Jose", "Napa"}
    await say(agent, state, message)
    assert state.slots["restaurant"].get("city") == city


@pytest.mark.parametrize(
    "message, read, day",
    [
        ("A hotel in San Diego from March 10th for 3 nights", {}, "March 10th"),
        ("A hotel on March 10th", {"check_in_date": "March 10th"}, "March 10th"),
        ("A hotel, but not on March 10th", {}, None),
    ],
)
async def test_the_check_in_day_is_read_when_the_model_misses_it(message, read, day):
    """granite left it out of "A quiet hotel with a pool in San Diego from March 10th ..."."""
    agent, state = hotel_agent(Found([]), {message: read})[0], State()
    await say(agent, state, message)
    assert state.slots["hotel"].get("check_in_date") == day


async def test_a_day_in_a_flight_message_can_be_the_way_back():
    message = "A flight to Phoenix, back on March 10th"
    gate = FakeGate({message: {"destination_airport": "Phoenix"}})
    agent = Agent(Dataset({"Flights_1": FLIGHT}, []), gate, None, Shelf({}))
    state = State()
    await say(agent, state, message)
    assert state.domain == "flight"
    assert "March 10th" not in state.slots["flight"].values()


async def test_a_city_in_the_name_of_an_option_does_not_move_the_booking():
    """SGD has "Napa Valley Burger" in Sausalito."""
    message = "Book Napa Valley Burger"
    agent, state = Agent(DATASET, FakeGate({message: {}}), None), State(domain="restaurant")
    agent.cities = {"Napa", "Sausalito"}
    option = {"restaurant_name": "Napa Valley Burger", "city": "Sausalito", "cuisine": "Burger"}
    state.results, state.searched = [option], "FindRestaurants"
    state.intents = {"restaurant": "FindRestaurants"}
    await say(agent, state, message)
    assert state.slots["restaurant"]["city"] == "Sausalito"


async def test_a_message_that_names_the_topic_needs_no_model_for_it():
    message = "And a hotel"
    gate = FakeGate({message: {}}, domain="restaurant")  # the model would say "restaurant"
    agent, state = Agent(TRAVEL_DATASET, gate, None, Shelf({})), State(domain="restaurant")
    events = await say(agent, state, message)
    assert state.domain == "hotel"
    assert steps(events, "route") == [
        {"type": "step", "step": "route", "domain": "hotel", "path": "rules"}
    ]


async def test_a_service_that_failed_is_not_asked_again():
    message = "under $90 a night"
    travel = FakeTravel(Found(note="The service did not answer."))
    agent, state = trip_agent(travel, message, {"number_of_rooms": "1"})
    await say(agent, state, message)
    assert len(travel.seen) == 1


async def test_the_sample_data_is_also_tried_again():
    message = "Cheap Italian in San Jose"
    gate = FakeGate({message: FIND | {"price_range": "cheap"}})
    agent, state = Agent(DATASET, gate, None), State()
    events = await say(agent, state, message)
    assert [r["restaurant_name"] for r in state.results] == ["Il Forno"]
    assert "without the price range" in events[-1]["text"]


async def test_a_cheaper_one_is_looked_for_under_the_price_shown():
    message = "Is there a cheaper one?"
    agent, state = trip_agent(Shelf({}), message, {})
    agent.gate.answers["Rome"] = {"destination": "Rome"}
    state.slots = {"hotel": {k: v for k, v in ROME.items() if k != "destination"}}
    await say(agent, state, "Rome")
    events = await say(agent, state, message)
    assert agent.travel.seen[-1][0]["max_price"] == "109"
    assert "The lowest price was $110" in events[-1]["text"]
    assert "max_price" not in state.slots["hotel"]


async def test_when_nothing_is_cheaper_the_options_stay():
    message = "Is there a cheaper one?"
    agent, state = trip_agent(Shelf({"max_price": None}), message, {})
    agent.gate.answers["Rome"] = {"destination": "Rome"}
    state.slots = {"hotel": {k: v for k, v in ROME.items() if k != "destination"}}
    await say(agent, state, "Rome")
    shown = state.results
    events = await say(agent, state, message)
    assert state.results == shown and state.searched == "SearchHotel"
    assert events[-1]["text"] == "I found nothing cheaper. The lowest price is $110, for Inn."


# --- One trip --------------------------------------------------------------------------------
async def test_a_hotel_takes_the_place_and_the_day_of_the_flight():
    message = "Now the hotel, 2 nights"
    gate = FakeGate({message: {"number_of_days": "2"}}, domain="hotel")
    agent = Agent(TRAVEL_DATASET, gate, None, Shelf({}))
    state = State(domain="flight")
    state.slots = {"flight": {"destination_city": "Rome", "departure_date": "May 1st"}}
    events = await say(agent, state, message)
    args = agent.travel.seen[0][0]
    assert (args["destination"], args["check_in_date"]) == ("Rome", "May 1st")
    assert "From your trip: Rome, May 1st." in events[-1]["text"]
    assert events[-1]["state"]["borrowed"] == {"destination": "Rome", "check_in_date": "May 1st"}
    assert state.slots["hotel"] == {"number_of_days": "2"}  # read, not copied


@pytest.mark.parametrize(
    "message", ["My budget for the whole trip is $500", "Keep the whole trip under $500"]
)
async def test_a_budget_for_the_trip_is_not_the_limit_of_one_search(message):
    agent, state = trip_agent(Shelf({}), message, {})
    state.fare = 100
    await say(agent, state, message)
    assert state.budget == 500 and "max_price" not in state.slots["hotel"]
    assert agent.travel.seen[0][0]["max_price"] == "200"  # (500 - 100) for 2 nights


async def test_the_budget_of_the_trip_can_be_taken_back():
    message = "Forget the budget"
    agent, state = trip_agent(Shelf({}), message, {})
    state.budget = 500
    await say(agent, state, message)
    assert state.budget is None and "max_price" not in agent.travel.seen[0][0]


async def test_the_sample_hotels_also_obey_a_price_limit():
    pool = [{"hotel_name": n, "price_per_night": p} for n, p in (("A", "198"), ("B", "90"))]
    assert [h["hotel_name"] for h in search(pool, {"max_price": "100"})] == ["B"]
    assert len(search(pool, {})) == 2


async def test_a_restaurant_answers_cheaper_with_the_next_lower_price_range():
    gate = FakeGate({"Italian in San Jose": FIND, "Anything cheaper?": {}})
    agent, state = Agent(DATASET, gate, None), State()
    await say(agent, state, "Italian in San Jose")
    shown = state.results
    events = await say(agent, state, "Anything cheaper?")
    assert state.results == shown
    assert events[-1]["text"].startswith("I found nothing cheaper. The lowest price is moderate")


async def test_the_answer_says_for_each_wish_if_the_options_meet_it():
    message = "under $90 a night"
    agent, state = trip_agent(Shelf({"max_price": None}), message, {"star_rating": "3"})
    await say(agent, state, message)
    assert [(c.wish, c.result) for c in state.checks] == [("a price of at most $90", "not met")]


async def test_the_checks_belong_to_the_options_that_stay_on_the_screen():
    agent, state = trip_agent(Shelf({}), "Is there a cheaper one?", {})
    agent.travel.stock = []
    state.domain, state.searched, state.intents = "hotel", "SearchHotel", {"hotel": "SearchHotel"}
    state.results = [{"hotel_name": "Inn", "price_per_night": "$110"}]
    state.checks = [Check(wish="3 stars", result="met")]
    events = await say(agent, state, "Is there a cheaper one?")
    assert "nothing cheaper" in events[-1]["text"]
    assert [c.wish for c in state.checks] == ["3 stars"]


@pytest.mark.parametrize("routed", [None, "restaurant"])
async def test_a_topic_that_the_app_does_not_have_is_said_and_changes_nothing(routed):
    message = "Where can we go this evening?" if routed else "Italian food in San Jose"
    gate = FakeGate({message: FIND}, domain="restaurant")
    agent = Agent(TRAVEL_DATASET, gate, None, Shelf({}), topics=("hotel", "flight"))
    state = State(domain="hotel", slots={"hotel": dict(ROME)})
    events = await say(agent, state, message)
    assert events[-1]["text"].startswith("I have no restaurants.")
    assert (state.domain, state.slots) == ("hotel", {"hotel": ROME})
    assert "restaurant" not in agent.system


def test_a_conversation_from_before_a_change_of_the_settings_goes_on():
    agent = Agent(TRAVEL_DATASET, FakeGate({}), None, Shelf({}), "INR", ("hotel", "flight"))
    old = State(domain="restaurant", searched="FindRestaurants", results=[{"city": "San Jose"}])
    old.slots = {"hotel": ROME | {"max_price": "90"}}
    old.budget, old.pending = 800, {"domain": "restaurant", "intent": "ReserveRestaurant"}
    new = agent.fit(old)
    assert (new.domain, new.searched, new.results, new.pending) == (None, None, [], None)
    assert (new.currency, new.budget, new.slots) == ("INR", None, {"hotel": ROME})
    kept = State(domain="hotel", currency="INR", budget=9000, slots={"hotel": ROME})
    assert agent.fit(kept.model_copy(deep=True)) == kept


async def test_an_old_conversation_about_a_restaurant_goes_on_with_a_hotel():
    message = "A hotel in Rome on May 1st, 2 nights"
    gate = FakeGate({message: dict(ROME)}, domain="hotel")
    agent = Agent(TRAVEL_DATASET, gate, None, Shelf({}), "INR", ("hotel", "flight"))
    old = State(domain="restaurant", intents={"restaurant": "ReserveRestaurant"})
    old.slots = {"restaurant": {"city": "San Jose", "party_size": "2", "date": "March 8th"}}
    old.avoid = {"restaurant": {"cuisine": ["Thai"]}}
    state = agent.fit(State.model_validate_json(old.model_dump_json()))
    await say(agent, state, message)
    assert (state.domain, state.searched) == ("hotel", "SearchHotel")
    await say(agent, state, "Is there a cheaper one?")
    await say(agent, state, "Forget the dates")


@pytest.mark.parametrize(
    ("answer", "city", "said"),
    [
        ("yes", "Bengaluru", "I found these options"),
        ("no", "Banglore", "Which city do you fly to?"),
    ],
)
async def test_yes_takes_the_city_that_the_agent_asked_about(answer, city, said):
    asked = "I do not know an airport in Banglore. Did you mean Bengaluru?"
    state = State(domain="flight", intents={"flight": "SearchOnewayFlight"})
    flight = {"origin_city": "Pune", "destination_city": "Banglore", "departure_date": "May 1st"}
    state.slots = {"flight": dict(flight)}
    first = FakeTravel(Found(note=asked, guess={"destination_city": "Bengaluru"}))
    # The model put the agent's guess in the wrong field, so it must not read this answer.
    gate = FakeGate({"a nonstop flight": {}, answer: {"origin_city": "Bengaluru"}}, domain="flight")
    agent = Agent(Dataset({"Flights_1": FLIGHT}, []), gate, None, first)
    await say(agent, state, "a nonstop flight")
    assert state.history[-1] == ("model", asked)
    agent.travel = FakeTravel(Found([{"airlines": "IndiGo", "link": "https://a.example/"}]))
    events = await say(agent, state, answer)
    assert events[-1]["text"].startswith(said)
    assert state.slots["flight"] == flight | {"destination_city": city, "number_stops": "0"}
    assert state.guess == {}


async def test_code_reads_the_cities_that_the_model_missed_and_the_model_wins():
    message = "A flight from Bombay to Goa on May 1st"
    agent = Agent(Dataset({"Flights_1": FLIGHT}, []), None, None, FakeTravel(Found()))
    for read, origin in (({}, "Bombay"), ({"origin_city": "dontcare"}, "Bombay")):
        agent.gate, state = FakeGate({message: read}, domain="flight"), State()
        await say(agent, state, message)
        slots = state.slots["flight"]
        assert (slots["origin_city"], slots["destination_city"]) == (origin, "Goa")
    correct = "Not from Bombay to Goa but from Pune to Goa on May 1st"
    agent.gate, state = FakeGate({correct: {"origin_city": "Pune"}}, domain="flight"), State()
    await say(agent, state, correct)
    assert state.slots["flight"]["origin_city"] == "Pune"


async def test_a_city_that_the_trip_has_is_changed_only_by_the_model():
    back = "I want to return to Bombay on May 5th"
    agent = Agent(Dataset({"Flights_1": FLIGHT}, []), None, None, FakeTravel(Found()))
    agent.gate = FakeGate({back: {}}, domain="flight")
    trip = {"origin_city": "Bombay", "destination_city": "Goa", "departure_date": "May 1st"}
    state = State(domain="flight", intent="SearchOnewayFlight", slots={"flight": trip})
    await say(agent, state, back)
    assert state.slots["flight"]["destination_city"] == "Goa"


async def test_a_hotel_price_before_taxes_meets_the_limit_only_before_taxes():
    message = "under ₹5,000 a night"
    inn = {
        "hotel_name": "Inn",
        "price_per_night": "₹4,000 before taxes",
        "link": "https://a.example/",
    }
    agent, state = trip_agent(FakeTravel(Found([inn])), message, {})
    agent.currency = "INR"
    await say(agent, state, message)
    assert [(c.wish, c.result) for c in state.checks] == [
        ("a price of at most ₹5,000 before taxes", "met")
    ]
