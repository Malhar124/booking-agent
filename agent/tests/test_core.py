import json

import httpx
import pytest

from agent.core import Agent, Gate, GateError, State, search
from agent.llm import LLMError, Reply
from agent.tests.fixtures import (
    DATASET,
    TRAVEL_DATASET,
    FakeGate,
    FakeGemma,
    FakeTravel,
)
from agent.travel import Found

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
