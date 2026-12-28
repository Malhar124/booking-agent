"""A small service and dialogue in the SGD format, written by hand for the tests."""

import os
import sqlite3
from contextlib import closing
from typing import Any

import psycopg

from agent.core import GateError
from agent.sgd import Dataset
from agent.travel import Found


def rows(tmp_path, query: str, *values: object) -> list[tuple[Any, ...]]:
    """Run this in the database of the test, as another program."""
    if url := os.environ["DATABASE_URL"]:
        with psycopg.connect(url) as server:
            answer = server.execute(query.replace("?", "%s"), values or None)
            return answer.fetchall() if answer.description else []
    with closing(sqlite3.connect(tmp_path / "agent.db")) as file, file:
        return file.execute(query, values).fetchall()


def break_(tmp_path, change: str, table: str, when: str = "1 = 1") -> None:
    """From now on this change of a row fails, as on a full disk."""
    trigger = f"CREATE TRIGGER broken BEFORE {change} ON {table} "
    if os.environ["DATABASE_URL"]:
        body = "BEGIN RAISE integrity_constraint_violation; END"
        rows(tmp_path, f"CREATE FUNCTION no() RETURNS trigger LANGUAGE plpgsql AS '{body}'")
        rows(tmp_path, f"{trigger} FOR EACH ROW WHEN ({when}) EXECUTE FUNCTION no()")
    else:
        rows(tmp_path, f"{trigger} WHEN {when} BEGIN SELECT RAISE(ABORT, 'disk full'); END")


def repair(tmp_path, table: str) -> None:
    on = f" ON {table}" if os.environ["DATABASE_URL"] else ""
    rows(tmp_path, f"DROP TRIGGER broken{on}")


def slot(name: str, values: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": f"The {name.replace('_', ' ')}",
        "is_categorical": values is not None,
        "possible_values": values or [],
    }


SERVICE: dict[str, Any] = {
    "service_name": "Restaurants_1",
    "description": "Find and book restaurants",
    "slots": [
        slot("restaurant_name"),
        slot("city"),
        slot("cuisine"),
        slot("time"),
        slot("party_size", ["1", "2", "3", "4"]),
        slot("price_range", ["cheap", "moderate", "pricey"]),
        slot("phone_number"),  # a result detail: no intent takes it
    ],
    "intents": [
        {
            "name": "FindRestaurants",
            "description": "Find a restaurant",
            "is_transactional": False,
            "required_slots": ["cuisine", "city"],
            "optional_slots": {"price_range": "dontcare"},
            "result_slots": ["restaurant_name", "city", "cuisine", "price_range"],
        },
        {
            "name": "ReserveRestaurant",
            "description": "Book a table",
            "is_transactional": True,
            "required_slots": ["restaurant_name", "city", "time"],
            "optional_slots": {"party_size": "2"},
            "result_slots": ["restaurant_name", "city", "time", "party_size"],
        },
    ],
}

RESULTS = [
    {
        "restaurant_name": "Sushi Ya",
        "city": "San Jose",
        "cuisine": "Japanese",
        "price_range": "cheap",
    },
    {
        "restaurant_name": "Il Forno",
        "city": "San Jose",
        "cuisine": "Italian",
        "price_range": "moderate",
    },
    {"restaurant_name": "Roma", "city": "Fremont", "cuisine": "Italian", "price_range": "pricey"},
]


def act(
    name: str, slot_name: str = "", values: list[str] | None = None, **kw: Any
) -> dict[str, Any]:
    return {"act": name, "slot": slot_name, "values": values or [], **kw}


def user(text: str, actions: list[dict[str, Any]], intent: str, state: dict[str, list[str]]):
    frame = {
        "service": "Restaurants_1",
        "slots": [],
        "actions": actions,
        "state": {"active_intent": intent, "requested_slots": [], "slot_values": state},
    }
    return {"speaker": "USER", "utterance": text, "frames": [frame]}


def system(text: str, actions: list[dict[str, Any]], call: dict[str, Any] | None = None):
    frame: dict[str, Any] = {"service": "Restaurants_1", "slots": [], "actions": actions}
    if call:
        frame |= {"service_call": call, "service_results": RESULTS[1:2]}
    return {"speaker": "SYSTEM", "utterance": text, "frames": [frame]}


FIND = {"cuisine": ["Italian"], "city": ["San Jose"]}
BOOK = FIND | {"restaurant_name": ["Il Forno"], "time": ["7 pm", "19:00"], "party_size": ["2"]}

DIALOGUE: dict[str, Any] = {
    "dialogue_id": "1_00001",
    "services": ["Restaurants_1"],
    "turns": [
        user(
            "Find me Italian food in San Jose",
            [
                act("INFORM_INTENT", "intent", ["FindRestaurants"]),
                act("INFORM", "cuisine", ["Italian"], canonical_values=["Italian"]),
                act("INFORM", "city", ["San Jose"], canonical_values=["San Jose"]),
            ],
            "FindRestaurants",
            FIND,
        ),
        system(
            "How about Il Forno?",
            [act("OFFER", "restaurant_name", ["Il Forno"])],
            {"method": "FindRestaurants", "parameters": {"cuisine": "Italian", "city": "San Jose"}},
        ),
        user(
            "Book it for 2 at 7 pm",
            [
                act("INFORM_INTENT", "intent", ["ReserveRestaurant"]),
                act("SELECT", "restaurant_name", ["Il Forno"]),
                act("INFORM", "time", ["7 pm"], canonical_values=["19:00"]),
                act("INFORM", "party_size", ["2"], canonical_values=["2"]),
            ],
            "ReserveRestaurant",
            BOOK,
        ),
        system("Please confirm: Il Forno at 7 pm for 2.", [act("CONFIRM", "time", ["7 pm"])]),
        user("Yes", [act("AFFIRM")], "ReserveRestaurant", BOOK),
        system(
            "Your table is booked.",
            [act("NOTIFY_SUCCESS")],
            {
                "method": "ReserveRestaurant",
                "parameters": {"restaurant_name": "Il Forno", "city": "San Jose", "time": "19:00"},
            },
        ),
        user("Thanks", [act("THANK_YOU")], "ReserveRestaurant", BOOK),
    ],
}

DATASET = Dataset({"Restaurants_1": SERVICE}, [DIALOGUE])

# The hotel service as SGD has it, cut to the slots the live search reads.
HOTEL: dict[str, Any] = {
    "service_name": "Hotels_1",
    "description": "Find and book hotels",
    "slots": [
        slot("destination"),
        slot("check_in_date"),
        slot("number_of_days"),
        slot("hotel_name"),
        slot("price_per_night"),
        slot("number_of_rooms", ["1", "2", "3"]),
    ],
    "intents": [
        {
            "name": "SearchHotel",
            "description": "Find a hotel at a given location",
            "is_transactional": False,
            "required_slots": ["destination"],
            "optional_slots": {"number_of_rooms": "dontcare"},
            "result_slots": ["destination", "hotel_name", "price_per_night"],
        },
        {
            "name": "ReserveHotel",
            "description": "Reserve a selected hotel for given dates",
            "is_transactional": True,
            "required_slots": ["hotel_name", "check_in_date", "number_of_days", "destination"],
            "optional_slots": {"number_of_rooms": "1"},
            "result_slots": ["hotel_name", "check_in_date", "number_of_days", "destination"],
        },
    ],
}
TRAVEL_DATASET = Dataset({"Restaurants_1": SERVICE, "Hotels_1": HOTEL}, [])


class FakeTravel:
    """Gives the same answer to every live search and keeps what it was asked."""

    def __init__(self, found: Found) -> None:
        self.found, self.seen, self.avoid = found, [], []

    async def search(self, intent, args, avoid, **_) -> Found:
        self.seen.append((intent, args))
        self.avoid.append(avoid)
        return self.found


class FakeGate:
    """Messages in `answers` are about `domain`; their value is what the extractor returns."""

    def __init__(self, answers, fail=False, domain="restaurant"):
        self.answers, self.fail, self.domain = answers, fail, domain

    async def ready(self):
        return not self.fail

    async def json(self, prompt, schema, max_tokens):
        if self.fail:
            raise GateError("worker down")
        message = prompt.split("User: ")[1].split("\n")[0]
        if "give_up" in schema["properties"]:
            if "give_up" not in self.answers:
                raise GateError("worker down")
            return {"give_up": self.answers["give_up"]}, {}
        if "domain" in schema["properties"]:
            return {"domain": self.domain if message in self.answers else "other"}, {}
        flat = dict(self.answers.get(message, {}))  # tests write answers flat, the model pairs
        return {"values": [{"slot": k, "value": v} for k, v in flat.items()]}, {"path": "local"}


class FakeGemma:
    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    async def chat(self, system, messages):
        self.seen.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
