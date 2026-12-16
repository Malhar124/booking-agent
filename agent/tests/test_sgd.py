import jsonschema
import pytest

from agent import sgd
from agent.tests.fixtures import DATASET, SERVICE
from gateway.grammar.schema_to_cfg import compile_schema


def test_extraction_schema_compiles_and_takes_slots_in_any_order():
    schema = sgd.extraction_schema(SERVICE)
    compile_schema(schema)  # the local model's grammar must support it
    pairs = [{"slot": "cuisine", "value": "Pizza"}, {"slot": "city", "value": "Napa"}]
    jsonschema.validate({"values": pairs}, schema)
    jsonschema.validate({"values": []}, schema)  # every field is optional
    with pytest.raises(jsonschema.ValidationError):  # code picks the intent (core.next_intent)
        jsonschema.validate({"intent": "FindRestaurants"}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"values": [{"slot": "colour", "value": "red"}]}, schema)


def test_extraction_schema_offers_only_slots_an_intent_takes():
    schema = sgd.extraction_schema(SERVICE)
    slots = schema["properties"]["values"]["items"]["properties"]["slot"]["enum"]
    assert "phone_number" not in slots and "party_size" in slots


def test_read_extraction_keeps_listed_enum_values_and_the_first_value_per_slot():
    out = {
        "values": [
            {"slot": "party_size", "value": "12"},
            {"slot": "city", "value": "Napa"},
            {"slot": "city", "value": "Oakland"},
            {"slot": "party_size", "value": "DontCare"},
            {"slot": "cuisine", "value": ""},
        ],
    }
    assert sgd.read_extraction(out, SERVICE) == {
        "city": "Napa",
        "party_size": "dontcare",
    }


def test_categorical_slots_become_enums_with_dontcare():
    slots = {s["name"]: s for s in SERVICE["slots"]}
    assert sgd.slot_schema(slots["party_size"])["enum"] == ["1", "2", "3", "4", "dontcare"]


def test_the_extractor_always_writes_the_list_of_values():
    """Qwen3-4B wrote `{}` for "Italian food in San Jose" when the list was optional."""
    assert sgd.extraction_schema(SERVICE)["required"] == ["values"]


def test_the_model_is_not_asked_for_the_fields_that_code_reads():
    schema = sgd.extraction_schema(sgd.with_wishes(SERVICE))
    assert schema == sgd.extraction_schema(SERVICE)
    compile_schema(schema)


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
