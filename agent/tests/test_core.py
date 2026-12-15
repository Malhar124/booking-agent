import json

import httpx
import pytest

from agent.core import Agent, Gate, GateError, State, search
from agent.llm import LLMError, Reply
from agent.tests.fixtures import DATASET

FIND = {"intent": "FindRestaurants", "cuisine": "Italian", "city": "San Jose"}


class FakeGate:
    """Messages in `answers` are about restaurants; their value is what the extractor returns."""

    def __init__(self, answers, fail=False):
        self.answers, self.fail = answers, fail

    async def json(self, prompt, schema, max_tokens):
        if self.fail:
            raise GateError("worker down")
        message = prompt.split("User: ")[1].split("\n")[0]
        if "domain" in schema["properties"]:
            return {"domain": "restaurant" if message in self.answers else "other"}, {}
        return self.answers.get(message, {}), {"path": "local"}


class FakeGemma:
    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    async def chat(self, system, messages, tools):
        self.seen.append((messages, [t.name for t in tools]))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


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
    assert "time" in agent.select(state, 0)[-1]["text"]  # the option has no time: ask for it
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


async def test_a_new_message_drops_an_unconfirmed_booking_and_cancel_books_nothing():
    agent, state = Agent(DATASET, FakeGate({}), None), State(domain="restaurant")
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    await say(agent, state, "hmm")
    assert state.pending is None
    assert agent.confirm(state, accept=True)[-1]["text"] == "There is no booking to confirm."
    state.pending = {"domain": "restaurant", "intent": "ReserveRestaurant", "args": {}}
    assert agent.confirm(state, accept=False)[-1]["text"] == "Cancelled. Nothing was booked."
    assert state.bookings == []


def test_select_refuses_an_option_that_was_not_shown():
    agent = Agent(DATASET, FakeGate({}), None)
    with pytest.raises(IndexError):
        agent.select(State(domain="restaurant"), 0)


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
