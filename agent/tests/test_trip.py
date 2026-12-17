from datetime import date

import pytest

from agent.trip import Trip, missing, read

TODAY = date(2026, 12, 17)


def told(*messages, asked=None):
    trip = Trip()
    for m in messages:
        trip = read(m, trip, TODAY, asked)
    return trip


def flat(trip):
    """Each fact that is set, with its value only."""
    out = {}
    for name, fact in trip:
        if isinstance(fact, dict):
            out |= {k: f.value for k, f in fact.items()}
        elif isinstance(fact, list):
            out |= {name: [f.value for f in fact]} if fact else {}
        elif fact is not None:
            out[name] = fact.value
    return out


def test_one_sentence_gives_the_whole_trip():
    said = "Delhi to Goa, 2 people, 3 nights in January, under ₹40,000 total, hotel near the beach"
    trip = told(said)
    assert flat(trip) == {
        "flight": True,
        "hotel": True,
        "origin": "Delhi",
        "destination": "Goa",
        "date_from": "2027-01-01",
        "date_to": "2027-01-31",
        "nights": 3,
        "people": 2,
        "budget_inr": 40000,
        "prefer": ["near the beach"],
    }
    assert trip.people.source == "user" and trip.people.quote in said


@pytest.mark.parametrize(
    ("said", "facts"),
    [
        ("A nonstop flight from Mumbai to Goa", {"max_stops": 0}),
        ("Delhi to Goa, but not Air India Express", {"airlines": "Air India Express"}),
        ("A flight from Pune to Delhi under 10k", {"max_fare": 10000}),
        ("A hotel in Goa under ₹6,000 a night", {"max_night": 6000}),
        ("A 4-star hotel in Jaipur with wifi", {"stars": 4, "wifi": True, "destination": "Jaipur"}),
        ("A hotel in Udaipur rated 4.5 or better", {"min_rating": 4.5}),
        ("Goa hotel, 4 of us", {"destination": "Goa", "people": 4}),
        ("A trip from Delhi to Goa for two", {"people": 2, "flight": True}),
        ("flight and hotel, Delhi to Goa, within 1 lakh", {"budget_inr": 100000}),
        (
            "flight and hotel, total 60000, and the hotel at most 5000 a night",
            {"budget_inr": 60000, "max_night": 5000},
        ),
        ("2 adults and 1 child from Delhi to Goa", {"people": 3}),
        ("me and my wife, Delhi to Goa", {"people": 2}),
        ("delhi se goa, 4 pax", {"origin": "delhi", "destination": "goa", "people": 4}),
        ("delhi-goa return trip", {"origin": "delhi", "destination": "goa", "nights": 0}),
        ("jaipur stay with swimming pool", {"hotel": True, "prefer": ["with swimming pool"]}),
        ("goa me room chahiye", {"hotel": True, "destination": "goa", "flight": None}),
        ("goa beachside hotel", {"prefer": ["beachside"]}),
        ("pool hotel in goa", {"prefer": ["pool"]}),
        ("delhi to goa with hotel total under 25000", {"budget_inr": 25000, "prefer": None}),
        ("delhi to goa, flight + hotel, capped at 35000", {"budget_inr": 35000}),
        ("delhi to goa, flight + hotel, budget < 30000", {"budget_inr": 30000}),
    ],
)
def test_what_a_message_says(said, facts):
    got = flat(told(said))
    assert {k: got.get(k) for k in facts} == facts


@pytest.mark.parametrize(
    "said", ["2 male adults to Goa", "A flight to Goa", "I may fly to Goa, 5 star hotel"]
)
def test_what_a_message_does_not_say_stays_empty(said):
    trip = told(said)
    assert (trip.origin, trip.destination.value, trip.date_from) == (None, "Goa", None)


def test_a_later_message_changes_only_what_it_says():
    trip = told("Delhi to Goa, 14 to 17 January, hotel, 2 people, total 40000", "Make it 4 nights")
    assert flat(trip) | {"nights": 4} == flat(trip)
    assert flat(trip)["date_from"] == flat(trip)["date_to"] == "2027-01-14"
    assert flat(read("Sorry, from Mumbai, not Delhi", trip, TODAY))["origin"] == "Mumbai"


@pytest.mark.parametrize("said", ["Forget the price limit", "Any price is fine"])
def test_a_limit_can_be_removed(said):
    assert "max_fare" in told("A flight from Delhi to Goa under 5000").must
    assert told("A flight from Delhi to Goa under 5000", said).must == {}


def test_an_answer_fills_the_field_that_was_asked():
    trip = told("I want to fly to Goa on January 14th")
    assert missing(trip) == "origin"
    assert read("Delhi", trip, TODAY, "origin").origin.value == "Delhi"
    trip = told("A hotel in Goa from February 2nd")
    assert missing(trip) == "nights"
    assert read("3", trip, TODAY, "nights").nights.value == 3
    trip = told("Flights from Mumbai to Goa")
    assert missing(trip) == "date"
    assert read("the 21st", trip, TODAY, "date").date_from.value == "2026-12-21"


@pytest.mark.parametrize(
    ("said", "field"),
    [
        ("Delhi to Goa on January 14th", None),  # one way
        ("Delhi to Goa and back, leaving on January 14th", "nights"),
        ("Delhi to Goa on January 14th with a hotel", "nights"),
        ("Delhi to Delhi on January 14th", "destination"),
        ("A trip from Delhi in January, 3 nights, flight and hotel", "destination"),
        ("hello", "destination"),
    ],
)
def test_the_first_field_that_a_search_needs(said, field):
    assert missing(told(said)) == field
