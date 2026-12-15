import jsonschema
import pytest

from agent import sgd
from agent.tests.fixtures import DATASET, SERVICE
from gateway.grammar.schema_to_cfg import compile_schema


def test_extraction_schema_compiles_and_accepts_a_partial_answer():
    schema = sgd.extraction_schema(SERVICE)
    compile_schema(schema)  # the local model's grammar must support it
    jsonschema.validate({"intent": "FindRestaurants", "city": "San Jose"}, schema)
    jsonschema.validate({}, schema)  # every field is optional


def test_categorical_slots_become_enums_with_dontcare():
    schema = sgd.extraction_schema(SERVICE)
    assert schema["properties"]["party_size"]["enum"] == ["1", "2", "3", "4", "dontcare"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"party_size": "12"}, schema)


def test_tool_schema_requires_the_intents_required_slots():
    reserve = SERVICE["intents"][1]
    schema = sgd.tool_schema(SERVICE, reserve)
    compile_schema(schema)
    assert schema["required"] == ["restaurant_name", "city", "time"]
    assert set(schema["properties"]) == {"restaurant_name", "city", "time", "party_size"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"restaurant_name": "Roma", "city": "Fremont"}, schema)


def test_domain_schema_compiles():
    compile_schema(sgd.domain_schema())


def test_cases_take_the_turns_own_values_and_what_the_system_did_next():
    find, book, yes, thanks = sgd.cases(DATASET)
    assert (find.intent, find.slots, find.context) == (
        "FindRestaurants",
        {"cuisine": ["Italian"], "city": ["San Jose"]},
        "",
    )
    assert (find.action, find.call["method"]) == ("call:FindRestaurants", "FindRestaurants")
    # SELECT counts: the user accepts an offered name. Canonical values are kept as variants.
    assert book.slots == {
        "restaurant_name": ["Il Forno"],
        "time": ["7 pm", "19:00"],
        "party_size": ["2"],
    }
    assert (book.context, book.action, book.call) == (
        "How about Il Forno?",
        "confirm:ReserveRestaurant",
        None,
    )
    assert (yes.affirm, yes.action) == (True, "call:ReserveRestaurant")
    assert (thanks.slots, thanks.intent, thanks.action) == ({}, None, "respond")
    assert [c.active_intent for c in (find, book, yes)] == [
        "FindRestaurants",
        "ReserveRestaurant",
        "ReserveRestaurant",
    ]


def test_results_pool_keeps_each_recorded_option_once_per_method():
    pool = sgd.results_pool(DATASET)
    assert [e["restaurant_name"] for e in pool["FindRestaurants"]] == ["Il Forno"]
    assert pool["ReserveRestaurant"] == pool["FindRestaurants"]  # the fixture repeats one result


def test_score_counts_values_that_match_an_accepted_variant():
    gold = {"city": ["San Jose"], "cuisine": ["Italian", "italian food"], "party_size": ["2"]}
    pred = {"city": " san jose", "cuisine": "Italian food", "time": "7 pm", "party_size": 2}
    assert sgd.score(pred, gold) == 2  # time is not gold; 2 is not a string
