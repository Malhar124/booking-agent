import re
import time
from datetime import date

import pytest

from agent.trip import Refused, Trip, change, missing, read, understand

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
        ("delhi se goa, 4 pax", {"origin": "Delhi", "destination": "Goa", "people": 4}),
        ("delhi-goa return trip", {"origin": "Delhi", "destination": "Goa", "nights": 0}),
        ("jaipur stay with swimming pool", {"hotel": True, "prefer": ["with swimming pool"]}),
        ("goa me room chahiye", {"hotel": True, "destination": "Goa", "flight": None}),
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


# --- One field, changed by the user on the page or by the planner --------------------------------
TRIP = read("Delhi to Goa, 2 people, 3 nights in January, hotel near the beach", Trip(), TODAY)


@pytest.mark.parametrize(
    ("name", "value", "kept"),
    [
        ("origin", "Bombay", "Mumbai"),
        ("people", 4, 4),
        ("nights", 5, 5),
        ("nights", None, None),
        ("budget_inr", 40000, 40000),
        ("budget_inr", None, None),
        ("max_stops", 0, 0),
        ("stars", 4, 4),
        ("cabin", "business", "Business"),
        ("wifi", True, True),
        ("leave_after", "17:30", "17:30"),
        ("airlines", ["indigo"], "IndiGo"),
        ("airlines", [], None),
    ],
)
def test_a_field_takes_a_value_or_loses_it(name, value, kept):
    got = change(TRIP, name, value, TODAY)
    fact = {**got.model_dump(), **got.must, **got.avoid}.get(name)
    assert (fact and (fact["value"] if isinstance(fact, dict) else fact.value)) == kept
    assert not TRIP.must and not TRIP.avoid  # the old trip is not changed


@pytest.mark.parametrize(
    ("name", "value", "why"),
    [
        ("origin", "Atlantis", "I do not know a city with the name Atlantis."),
        ("origin", "Goa", "The trip starts and ends in the same city."),
        ("people", 0, "from 1 to 9"),
        ("people", "many", "from 1 to 9"),
        ("people", True, "from 1 to 9"),
        ("nights", 31, "from 1 to 30"),
        ("budget_inr", -5, "from 500"),
        ("date_from", "2026-12-16", "in the past"),
        ("date_from", "next week", "a date"),
        ("date_from", "2028-01-01", "in the next 330 days"),
        ("cabin", "cargo", "Economy"),
        ("leave_after", "25:00", "a time"),
        ("airlines", ["Delta"], "IndiGo"),
        ("prefer", ["x" * 101], "100 characters"),
        ("password", "x", "no field"),
    ],
)
def test_a_wrong_value_is_refused_with_a_reason(name, value, why):
    with pytest.raises(Refused, match=re.escape(why)):
        change(TRIP, name, value, TODAY)


def test_the_first_and_the_last_day_stay_in_order():
    one = change(TRIP, "date_from", "2027-02-10", TODAY)  # after the last day: one day now
    assert (one.date_from.value, one.date_to.value) == ("2027-02-10", "2027-02-10")
    later = change(one, "date_from", "2027-02-12", TODAY)  # a single day moves as one
    assert (later.date_from.value, later.date_to.value) == ("2027-02-12", "2027-02-12")
    more = change(later, "date_to", "2027-02-20", TODAY)
    assert (more.date_from.value, more.date_to.value) == ("2027-02-12", "2027-02-20")
    none = change(more, "date_from", None, TODAY)
    assert (none.date_from, none.date_to, missing(none)) == (None, None, "date")


def test_wishes_are_one_list():
    got = change(TRIP, "prefer", ["quiet", "with a pool"], TODAY)
    assert [f.value for f in got.prefer] == ["quiet", "with a pool"]
    assert change(got, "prefer", None, TODAY).prefer == []


@pytest.mark.parametrize(
    ("said", "must"),
    [
        ("Delhi to Goa in business class", {"cabin": "Business"}),
        ("A business trip, Delhi to Goa, first week of January", {}),
        ("Delhi to Goa, a morning flight", {"leave_before": "12:00"}),
        ("Delhi to Goa, leave after 6 pm", {"leave_after": "18:00"}),
        ("Delhi to Goa before 10:30 am", {"leave_before": "10:30"}),
        ("Delhi to Goa, fly in the afternoon", {"leave_after": "12:00", "leave_before": "17:00"}),
        ("Delhi to Goa for 3 nights", {}),
        ("Delhi to Goa, not before 5 January", {}),
    ],
)
def test_cabin_and_time_of_the_flight(said, must):
    assert {k: f.value for k, f in read(said, Trip(), TODAY).must.items()} == must


# --- What a message must not be read as -----------------------------------------------------------
@pytest.mark.parametrize(
    ("said", "people"),
    [
        # the children are in the number already
        ("family of 4 with 2 kids", 4),
        ("4 people including 2 children", 4),
        ("4 people: 2 adults and 2 kids", 4),
        # the children come on top of it
        ("2 adults and 2 kids", 4),
        ("2 adults, 1 child", 3),
        ("2 people and a child", 3),
        ("2 people and 1 kid", 3),
        ("me and my wife and 2 kids", 4),
        ("me, my wife and 2 kids", 4),
        ("my husband, 2 kids and I", 4),
        ("2 adults, in a kid friendly hotel", 2),
        # words, up to the most that the page takes
        ("nine people", 9),
        ("a flight for 3", 3),
        ("a flight for 14 and 15 January", None),
    ],
)
def test_each_traveller_counts_once(said, people):
    assert flat(told(f"Delhi to Goa, {said}")).get("people") == people


TOTAL = {"budget_inr": 9000, "max_fare": None, "max_night": None}


@pytest.mark.parametrize(
    ("said", "limits"),
    [
        (
            "flight under 9000 and hotel under 6000 a night",
            {"max_fare": 9000, "max_night": 6000, "budget_inr": None},
        ),
        ("flight under 9000 and hotel under 6000", {"max_fare": 9000, "max_night": 6000}),
        ("a hotel, and under 9000 for the flight", {"max_fare": 9000, "budget_inr": None}),
        (
            "9000 rupees for the flight and 6000 rupees for the hotel",
            {"max_fare": 9000, "max_night": 6000},
        ),
        (
            "hotel, tickets below 9000, total 30000",
            {"max_fare": 9000, "budget_inr": 30000, "max_night": None},
        ),
        ("flight and hotel under 9000", TOTAL),
        ("flight + hotel, under 9000", TOTAL),
        ("a flight under 9000 with hotel", TOTAL),
        ("hotel, under 9000", TOTAL),
    ],
)
def test_a_limit_is_for_the_part_that_the_user_names(said, limits):
    got = flat(told(f"Delhi to Goa in January, 3 nights, {said}"))
    assert {k: got.get(k) for k in limits} == limits


@pytest.mark.parametrize(
    ("said", "limits"),
    [
        ("2 people, flight and hotel, under 5000 per person", {"budget_inr": 10000}),
        ("2 people, flight and hotel, 20000 each", {"budget_inr": 40000}),
        ("2 people, flight and hotel, 40000 pp", {"budget_inr": 80000}),
        ("4 people, flight and hotel, budget of 20,000 rupees per head", {"budget_inr": 80000}),
        ("4 people, flight and hotel, budget per person is 20,000", {"budget_inr": 80000}),
        ("2 people, flight and hotel, ₹1 lakh for each of us", {"budget_inr": 200000}),
        ("2 people, flight under 5000 per person", {"max_fare": 10000}),
        ("2 people, flight under 5000 per ticket", {"max_fare": 10000}),
        ("2 adults, 5000 per person for the flight", {"max_fare": 10000}),
        ("2 adults and 1 child, flight under 5000 a head", {"max_fare": 15000}),
        ("flight under 20000 per person", {"max_fare": 20000}),
        # A hotel limit is for one room, and two people share a room.
        ("3 people, hotel under 1500 a night per person", {"max_night": 2250}),
        ("2 people, hotel under 1500 per person per night", {"max_night": 3000}),
        (
            "2 people, flight under 9000, hotel under 3000 per person a night",
            {"max_fare": 9000, "max_night": 6000, "budget_inr": None},
        ),
        (
            "2 people, hotel, 5000 per person for the flight, total 30000",
            {"max_fare": 10000, "budget_inr": 30000},
        ),
        # These are not for each person.
        ("2 people, hotel under 3000 each night", {"max_night": 3000}),
        ("2 people, flight and hotel, under 5000", {"budget_inr": 5000}),
        ("2 people, one person is tall, flight under 5000", {"max_fare": 5000}),
    ],
)
def test_a_price_per_person_is_for_all_people(said, limits):
    got = flat(told(f"Delhi to Goa in January, 3 nights, {said}"))
    assert {k: got.get(k) for k in limits} == limits


def test_a_price_per_person_follows_the_number_of_people():
    trip = told("Delhi to Goa in January, flight under 5000 per person", "we are 3")
    assert trip.must["max_fare"].value == 15000
    assert change(trip, "people", 2, TODAY).must["max_fare"].value == 10000
    assert change(trip, "people", None, TODAY).must["max_fare"].value == 5000
    own = change(trip, "max_fare", 8000, TODAY)  # the field on the page is for all people
    assert change(own, "people", 2, TODAY).must["max_fare"].value == 8000


@pytest.mark.parametrize(
    ("said", "prefer"),
    [
        ("I do not want to stay near the highway", ["not near the highway"]),
        ("I don\u2019t want a hotel near the airport", ["not near the airport"]),
        (
            "i dont want a noisy hotel near the airport",
            ["not near the airport", '"i dont want a noisy hotel"'],
        ),
        ("we would not like a place that is near the highway", ["not near the highway"]),
        ("hotel, avoid places near the highway", ["not near the highway"]),
        ("no hotels near the airport please", ["not near the airport"]),
        ("nothing near the airport", ["not near the airport"]),
        ("never put us near the airport", ["not near the airport"]),
        ("hotel not near the highway", ["not near the highway"]),
        (
            "I don't want a hotel near the airport or near the highway",
            ["not near the airport", "not near the highway"],
        ),
        # The "not" is about another thing.
        ("I don't want a layover, hotel near the beach", ["near the beach"]),
        ("I don't want a layover and want a hotel near the beach", ["near the beach"]),
        ("I do not want to pay more than 5000 for a hotel near the beach", ["near the beach"]),
        ("flight without a layover and a hotel near the beach", ["near the beach"]),
        ("no stops, hotel near the beach", ["near the beach"]),
        ("no I want a hotel near the beach", ["near the beach"]),
        ("hotel not near the highway and with a pool", ["not near the highway", "with a pool"]),
        ("I don't want to miss a hotel near the beach", ["near the beach"]),
        ("I don't need a hotel near the beach", []),
    ],
)
def test_a_wish_that_the_user_does_not_want_is_no_wish(said, prefer):
    got = told(f"Delhi to Goa in January for 3 nights. {said}")
    assert [f.value for f in got.prefer] == prefer


@pytest.mark.parametrize(
    ("said", "must", "prefer"),
    [
        ("I do not want to leave before 10 am", {"leave_after": "10:00"}, []),
        ("I don't want to fly after 9 pm", {"leave_before": "21:00"}, []),
        ("never fly before 6 am", {"leave_after": "06:00"}, []),
        ("no flights before 6:30 am", {"leave_after": "06:30"}, []),
        ("no morning flights", {"leave_after": "12:00"}, []),
        ("I don't want a morning flight", {"leave_after": "12:00"}, []),
        ("not a night flight please", {"leave_before": "20:00"}, []),
        ("I do not want to fly in the evening", {"leave_before": "17:00"}, []),
        ("no afternoon flights", {}, ["not afternoon flights"]),
        ("I do not want to arrive after 9 pm", {}, ["not arrive after 9 pm"]),
        # The "not" is about another thing.
        ("no layover, leave after 6 pm", {"max_stops": 0, "leave_after": "18:00"}, []),
        (
            "I don't want a layover, a morning flight",
            {"max_stops": 0, "leave_before": "12:00"},
            [],
        ),
    ],
)
def test_a_time_that_the_user_does_not_want_is_turned_around(said, must, prefer):
    trip = told(f"Delhi to Goa on 14 January, {said}")
    assert {k: v for k, v in flat(trip).items() if k.startswith(("leave", "max_"))} == must
    assert [f.value for f in trip.prefer] == prefer


@pytest.mark.parametrize(
    ("said", "must", "prefer"),
    [
        ("Monday morning", {"leave_before": "12:00"}, []),
        ("I need a cheap flight from Delhi to Goa Monday morning", {"leave_before": "12:00"}, []),
        ("tomorrow evening", {"leave_after": "17:00"}, []),
        ("18 January, afternoon", {"leave_after": "12:00", "leave_before": "17:00"}, []),
        ("January 18th in the morning", {"leave_before": "12:00"}, []),
        ("on the evening of January 18th", {"leave_after": "17:00"}, []),
        ("on 18 Jan at night", {"leave_after": "20:00"}, []),
        ("tonight", {"leave_after": "17:00"}, []),
        ("on Monday, not in the morning", {"leave_after": "12:00"}, []),
        ("I do not want to fly on Monday morning", {"leave_after": "12:00"}, []),
        # the way back and the arrival: no source checks them
        ("Friday evening, back Sunday night", {"leave_after": "17:00"}, ["back sunday night"]),
        ("Friday evening to Sunday night", {"leave_after": "17:00"}, ["sunday night"]),
        ("18 January to 21 January evening", {}, ["21 january evening"]),
        ("on Monday, return flight Wednesday evening", {}, ["wednesday evening"]),
        # another day than the day to leave
        (
            "Sunday morning, a meeting Monday afternoon",
            {"leave_before": "12:00"},
            ["monday afternoon", '"meeting"'],
        ),
        ("Friday evening or Saturday morning", {"leave_after": "17:00"}, ["saturday morning"]),
        ("on January 18th, I decide tonight", {}, ["tonight", '"I decide"']),
        # the time is not about the day before it
        ("18-21 January, evening departure", {"leave_after": "17:00"}, []),
        ("Monday evening, no night flights", {"leave_after": "17:00", "leave_before": "20:00"}, []),
        # a clock is more exact than a part of the day
        ("Monday morning before 10 am", {"leave_before": "10:00"}, []),
        ("I must arrive Monday morning", {}, ["arrive monday morning"]),
        # no limit can say this
        ("Monday morning or evening", {}, ["monday morning or evening"]),
        ("Monday morning or Monday evening", {}, ["monday morning", "monday evening"]),
        ("Monday morning or Monday afternoon", {}, ["monday morning", "monday afternoon"]),
        ("on January 18th, yoga in the morning", {}, ['"yoga"']),
        ("Good morning! On January 18th", {}, []),
    ],
)
def test_a_day_with_a_part_of_the_day_says_when_the_flight_leaves(said, must, prefer):
    trip = flat(told("Delhi to Goa", said))
    times = {k: v for k, v in trip.items() if k in ("leave_after", "leave_before")}
    assert (times, trip.get("prefer", [])) == (must, prefer)
    assert "date_from" in trip


@pytest.mark.parametrize(
    ("first", "then", "must"),
    [
        ("a morning flight", "make it an evening flight", {"leave_after": "17:00"}),
        ("a morning flight", "Monday evening", {"leave_after": "17:00"}),
        (
            "an evening flight",
            "an afternoon flight",
            {"leave_after": "12:00", "leave_before": "17:00"},
        ),
        ("an afternoon flight", "a night flight", {"leave_after": "20:00"}),
        ("an evening flight", "not in the evening", {"leave_before": "17:00"}),
        ("a morning flight", "leave after 9 am", {"leave_after": "09:00", "leave_before": "12:00"}),
        ("a morning flight", "Tuesday", {"leave_before": "12:00"}),
        ("a morning flight", "change it to Monday evening", {"leave_after": "17:00"}),
    ],
)
def test_a_new_time_takes_the_place_of_a_time_that_it_rules_out(first, then, must):
    trip = flat(told(f"Delhi to Goa on 18 January, {first}", then))
    assert {k: v for k, v in trip.items() if k in ("leave_after", "leave_before")} == must
    assert "prefer" not in trip


@pytest.mark.parametrize("answer", ["Sunday evening", "till Sunday night", "Sunday in the morning"])
def test_the_day_to_come_back_with_a_part_of_the_day(answer):
    trip = read("Delhi to Goa on Friday, flight and hotel", Trip(), TODAY)
    trip = flat(read(answer, trip, TODAY, "nights"))
    assert trip["nights"] == 2 and "leave_after" not in trip and "leave_before" not in trip
    assert trip["prefer"][0].startswith("back sunday")


def test_a_hotel_has_no_time_to_leave():
    trip = flat(told("A hotel in Goa from Monday evening for 2 nights"))
    assert "leave_after" not in trip and trip["prefer"] == ["monday evening"]


def test_a_word_many_times_does_not_block_the_reader():
    began = time.perf_counter()
    told("I do not want " + "the hotel " * 26 + "zzz near the sea")
    assert time.perf_counter() - began < 0.5


def test_a_later_message_can_turn_a_wish_around():
    trip = told(
        "Delhi to Goa in January, hotel near the beach", "I do not want to be near the beach"
    )
    assert [f.value for f in trip.prefer] == ["not near the beach"]
    trip = read("a hotel near the beach", trip, TODAY)
    assert [f.value for f in trip.prefer] == ["near the beach"]


BOTH = "Delhi to Goa on 14 January, 3 nights, flight and hotel"


@pytest.mark.parametrize(
    ("said", "flight", "hotel"),
    [
        ("Cancel the hotel", True, None),
        ("Actually I don't want a hotel", True, None),
        ("I don't need a hotel, I will stay with a friend", True, None),
        ("No hotel please", True, None),
        ("Remove the hotel and keep the flight", True, None),
        ("We already booked a hotel", True, None),
        ("The hotel is not needed", True, None),
        ("hotel nahi chahiye", True, None),
        ("Only the flight", True, None),
        ("Flight only please", True, None),
        ("Without a hotel in Goa", True, None),
        ("Cancel the flight", None, True),
        ("I don't need a flight from Delhi", None, True),
        ("We don't want to fly", None, True),
        ("Just the hotel", None, True),
        # still a hotel and a flight
        ("No hotel near the highway", True, True),
        ("I don't want a hotel with a casino", True, True),
        ("Cancel the hotel, find a cheaper hotel", True, True),
        ("Don't cancel the hotel", True, True),
        ("Don't forget the hotel", True, True),
        ("No flights before 6 am", True, True),
        ("I don't want to stay in a hostel", True, True),
        ("A hotel with free cancellation", True, True),
        ("Why is there no hotel?", True, True),
    ],
)
def test_the_user_can_take_a_part_away(said, flight, hotel):
    got = flat(told(BOTH, said))
    assert (got.get("flight"), got.get("hotel")) == (flight, hotel)


def test_the_last_part_of_a_trip_stays():
    assert told("A hotel in Goa", "Cancel the hotel").hotel
    assert told("A flight from Delhi to Goa", "Cancel the flight").flight
    assert told("Delhi to Goa, no hotel").hotel is None
    assert told("A hotel in Goa, no flight").flight is None


@pytest.mark.parametrize(
    ("said", "must", "prefer"),
    [
        # the time of an arrival or of the way back is no time to leave
        ("reach before 6 pm", {}, ["reach before 6 pm"]),
        ("reach Goa by 6 pm", {}, ["reach by 6 pm"]),
        ("arrive before 6 pm", {}, ["arrive before 6 pm"]),
        ("return after 6 pm", {}, ["return after 6 pm"]),
        ("return in the evening", {}, ["return in the evening"]),
        ("before 6 pm on the way back", {}, ["on the way back before 6 pm"]),
        (
            "leave after 9 am and return before 6 pm",
            {"leave_after": "09:00"},
            ["return before 6 pm"],
        ),
        (
            "leave in the morning and come back in the evening",
            {"leave_before": "12:00"},
            ["come back in the evening"],
        ),
        # the time to leave, which is checked: it is no open wish also
        ("leaving after 6 pm", {"leave_after": "18:00"}, []),
        ("leave by 10 am", {"leave_before": "10:00"}, []),
        ("a return trip, leaving in the evening", {"leave_after": "17:00"}, []),
    ],
)
def test_the_time_of_an_arrival_is_not_the_time_to_leave(said, must, prefer):
    trip = told(f"Delhi to Goa on 14 January, {said}")
    assert {k: f.value for k, f in trip.must.items()} == must
    assert [f.value for f in trip.prefer] == prefer


@pytest.mark.parametrize(
    ("said", "asked", "ends", "why"),
    [
        ("Mumbai to Dubai on 14 January", None, ("Mumbai", None), "the name Dubai"),
        ("flights from Mumbai to ziro", None, ("Mumbai", None), "the name ziro"),
        ("I want to go to Ziro", None, (None, None), "the name Ziro"),
        ("A hotel in Ziro from 14 January", None, (None, None), "the name Ziro"),
        ("Goa from Mysuruu", None, (None, "Goa"), "the name Mysuruu"),
        ("Ziro", "destination", (None, None), "the name Ziro"),
        ("hmm I am not sure about that yet", "origin", (None, None), "a city in that answer"),
        ("Pune to Delhi to Goa", None, (None, None), "between two cities"),
        ("from Delhi to Goa and then to Mumbai", None, ("Delhi", None), "between two cities"),
        # there is nothing to refuse
        ("Delhi to Goa on 10 January and Goa to Delhi on 14 January", None, ("Delhi", "Goa"), ""),
        ("Delhi-Goa-Delhi", None, ("Delhi", "Goa"), ""),
        ("a hotel in Goa to relax", None, (None, "Goa"), ""),
        ("mumbai se chahiye", None, ("Mumbai", None), ""),  # Hindi: "I want it from Mumbai"
        ("I want to go to the beach from Delhi", None, ("Delhi", None), ""),
        ("from Delhi to somewhere warm", None, ("Delhi", None), ""),
        ("from Monday, Delhi to Goa", None, ("Delhi", "Goa"), ""),
        ("Delhi", "origin", ("Delhi", None), ""),
    ],
)
def test_a_city_that_the_app_does_not_know_is_named(said, asked, ends, why):
    trip, refused = understand(said, Trip(), TODAY, asked)
    got = flat(trip)
    assert (got.get("origin"), got.get("destination")) == ends
    assert why in " ".join(refused) and bool(why) == bool(refused)


def test_an_unknown_city_takes_the_place_of_the_old_one():
    trip, refused = understand("Mumbai to Dubai", told("Delhi to Goa on 14 January"), TODAY)
    assert (trip.origin.value, trip.destination, len(refused)) == ("Mumbai", None, 1)


def test_the_way_back_between_two_cities_is_no_other_trip():
    trip = told("Delhi to Goa on 10 January and Goa to Delhi on 14 January")
    assert (trip.date_from.value, trip.nights.value) == ("2027-01-10", 4)
    assert missing(told("Delhi-Goa-Delhi on 10 January")) == "nights"


@pytest.mark.parametrize(
    ("said", "field", "why"),
    [
        ("on 1 December 2026", "date_from", "in the past"),
        ("on 5 March 2029", "date_from", "in the next 330 days"),
        ("in March 2029", "date_from", "in the next 330 days"),
        ("on 31 April", "date_from", "I could not read the day"),
        ("for 12 people", "people", "from 1 to 9 for the travellers"),
        ("for a group of 100", "people", "from 1 to 9 for the travellers"),
        ("for 45 nights", "nights", "from 1 to 30 for the nights"),
        ("budget 100", "max_fare", "for the flight price"),
        ("rated 9", "min_rating", "from 1 to 5 for the guest rating"),
        (
            "flight under 9000, hotel total under 20000",
            "max_night",
            "Give the hotel price for one night.",
        ),
    ],
)
def test_a_message_has_the_limits_of_the_page(said, field, why):
    trip, refused = understand(f"Delhi to Goa {said}", Trip(), TODAY)
    assert field not in flat(trip)
    assert len(refused) == 1 and why in refused[0]
    assert flat(trip)["destination"] == "Goa"  # the rest of the message counts


def test_a_day_to_come_back_is_no_day_to_leave():
    trip = told("Delhi to Goa on 14 January", "The return should be on 18 January")
    assert (trip.date_from.value, trip.nights.value) == ("2027-01-14", 4)
    trip = told("Delhi to Goa on 14 January", "A return trip on 18 January")
    assert (trip.date_from.value, trip.nights.value) == ("2027-01-18", 0)


@pytest.mark.parametrize(
    ("said", "asked"),
    [
        ("back on the 17th", None),
        ("return on Sunday", None),
        # the answers to "How many nights?"
        ("the 17th", "nights"),
        ("Sunday", "nights"),
        ("till 17 January", "nights"),
        ("3", "nights"),
    ],
)
def test_a_later_day_to_come_back_keeps_the_day_to_leave(said, asked):
    trip, refused = understand(said, told("Delhi to Goa on January 14th, hotel"), TODAY, asked)
    assert (trip.date_from.value, trip.nights.value) == ("2027-01-14", 3)
    assert refused == []


@pytest.mark.parametrize(
    ("said", "day", "nights"),
    [
        ("the 14th", "2027-01-14", None),
        ("14", "2027-01-14", None),
        ("2 people, the 14th", "2027-01-14", None),
        ("14th to 17th", "2027-01-14", 3),
        ("the 14th to the 17th", "2027-01-14", 3),
        ("on the 14th and back on the 17th", "2027-01-14", 3),
        ("I must be back on the 17th", None, 0),
    ],
)
def test_the_answer_to_the_question_for_the_day_can_have_two_days(said, day, nights):
    trip = understand(said, told("Delhi to Goa"), TODAY, "date")[0]
    assert (trip.date_from and trip.date_from.value) == day
    assert (trip.nights and trip.nights.value) == nights


def test_a_day_to_come_back_alone_asks_for_the_day_to_leave():
    trip = told("Delhi to Goa, back on 17 January")
    assert trip.date_from is None and missing(trip) == "date"
    trip = told("Delhi to Goa, back on 17 January", "January 14th")
    assert missing(trip) == "nights"  # and not a flight with no way back


def test_a_new_day_after_the_question_for_the_nights_is_a_day_to_leave():
    trip = told("Delhi to Goa on January 14th, hotel")
    trip = understand("no, leave on 16 January", trip, TODAY, "nights")[0]
    assert (trip.date_from.value, trip.nights) == ("2027-01-16", None)


def test_days_that_are_partly_possible_are_cut():
    trip, refused = understand("Delhi to Goa in November 2027", Trip(), TODAY)
    assert (trip.date_from.value, trip.date_to.value) == ("2027-11-01", "2027-11-12")
    assert refused == []


@pytest.mark.parametrize(
    ("said", "asked", "why"),
    [
        ("whenever it suits", "date", "I could not read the day"),
        ("a few", "nights", "I could not read the nights"),
        ("2 people", "date", ""),  # another detail is no wrong answer
    ],
)
def test_an_answer_that_is_not_understood_gets_an_example(said, asked, why):
    refused = understand(said, told("Delhi to Goa with a hotel"), TODAY, asked)[1]
    assert why in " ".join(refused) and bool(why) == bool(refused)


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("Delhi to Goa then Mumbai then back to Delhi, 5 nights in January", "between two cities"),
        ("Delhi to Goa and Jaipur in January", "between two cities"),
        # the same city by another name, and a city that is no part of the way
        ("Delhi to Goa, a hotel in Panjim", ""),
        ("Delhi to Goa in January, I live in Pune", ""),
        ("Delhi to Goa via Mumbai", ""),
        ("Delhi to Goa with no layover in Mumbai", ""),
    ],
)
def test_a_third_city_is_not_left_out_in_silence(said, why):
    trip, refused = understand(said, Trip(), TODAY)
    assert (trip.origin.value, trip.destination.value) == ("Delhi", "Goa")
    assert why in " ".join(refused) and bool(why) == bool(refused)


def test_another_city_in_a_later_message_is_not_left_out():
    trip, refused = understand("and then 2 days in Mumbai", told("Delhi to Goa in January"), TODAY)
    assert trip.destination.value == "Goa" and "between two cities" in refused[0]


@pytest.mark.parametrize(
    ("said", "wishes"),
    [
        ("I don't want a pool", ["not a pool"]),
        ("hotel with a pool, gym and free breakfast", ["with a pool", "gym", "free breakfast"]),
        ("I need parking", ["parking"]),
        ("no smoking rooms", ["not smoking"]),
        ("a non-smoking room", ["non-smoking"]),
        ("a hotel away from the main road", ["away from the main road"]),
        ("and a cab from the airport", ["a cab"]),
        ("via Mumbai", ["via mumbai"]),
        ("not via Mumbai", ["not via mumbai"]),
        ("2 adults and an infant", ["the price for an infant"]),
        ("2 people with a baby", ["the price for an infant"]),
        ("a hotel with a baby cot", ["with a baby cot"]),
        # nothing to keep
        ("I don't need a pool", None),
        # no wish for a pool, and no rule reads it
        ("carpool to the airport", ['"carpool to the airport"']),
    ],
)
def test_a_wish_that_no_source_checks_is_kept(said, wishes):
    assert flat(told(f"Delhi to Goa in January, {said}")).get("prefer") == wishes


@pytest.mark.parametrize(
    ("said", "unread"),
    [
        ("somewhere my grandmother would love", ['"somewhere my grandmother would love"']),
        ("for our honeymoon with a hotel", ['"for our honeymoon"']),
        (
            "near the beach, my son is afraid of dogs",
            ["near the beach", '"my son is afraid of dogs"'],
        ),
        ("a private beach for each of us", ['"private beach"']),
        ("hotle with wifi", ['"hotle"']),  # a typing error
        ("sabse sasta hotel, wapas 21 ko", ['"sabse sasta hotel"', '"wapas 21 ko"']),
        # all of it is read, or says nothing
        ("cancel the hotel, 3 people, 5000 per head, rated 4 or better", None),
        ("3 nights, 2 people, under 45000 total, no layovers, 4 star hotel with wifi", None),
        ("hi there, can you please plan a trip for me and my wife? Thanks a lot!", None),
        ("mujhe 14 January ko jana hai, hotel bhi chahiye, 3 din ke liye", None),
        ("back on the 21st, morning flight, not IndiGo, 5000 per night", None),
    ],
)
def test_words_that_no_rule_reads_are_kept_in_quotes(said, unread):
    assert flat(told(f"Delhi to Goa in January, {said}")).get("prefer") == unread


def test_words_that_no_rule_reads_wait_for_the_plan():
    trip = told(
        "a trip that my grandmother would love, and", "Delhi to Goa", "January 14th", "one way"
    )
    assert flat(trip)["prefer"] == ['"trip that my grandmother would love"']
    assert understand("my grandmother says hello", trip, TODAY)[0] == trip  # nothing to search


def test_a_refusal_already_names_the_words_that_it_is_about():
    trip, refused = understand("Delhi to Xyzabad, for our honeymoon", Trip(), TODAY)
    assert "Xyzabad" in refused[0] and flat(trip)["prefer"] == ['"for our honeymoon"']


def test_a_long_story_keeps_the_limits_of_the_wishes():
    trip = told("Delhi to Goa in January. " + ". ".join(f"{i} {'zebra ' * 40}" for i in range(20)))
    wishes = flat(trip)["prefer"]
    assert len(wishes) == 10 and max(map(len, wishes)) <= 100
    assert change(trip, "prefer", wishes, TODAY)  # the page can save them


def test_an_infant_has_no_seat():
    assert told("Delhi to Goa, 2 adults and an infant").people.value == 2
    assert told("Delhi to Goa, 2 adults and a toddler").people.value == 3


@pytest.mark.parametrize(
    ("said", "refused_", "flight"),
    [
        ("Train from Delhi to Jaipur on January 20th", True, False),
        ("Delhi to Jaipur by bus on 20 January", True, False),
        ("Delhi to Jaipur on 20 January, flight or train", False, True),
        ("Delhi to Jaipur on 20 January, no train please", False, True),
        ("Delhi to Jaipur on 20 January, hotel near the train station", False, True),
        ("Delhi to Jaipur on 20 January, hotel near the railway station", False, True),
    ],
)
def test_a_train_is_no_flight(said, refused_, flight):
    trip, refused = understand(said, Trip(), TODAY)
    assert ("no trains or buses" in " ".join(refused)) == refused_ == bool(refused)
    assert bool(trip.flight) == flight
    assert (trip.origin.value, trip.destination.value) == ("Delhi", "Jaipur")


@pytest.mark.parametrize("said", ["दिल्ली से गोवा जनवरी में 3 रात", "ಗೋವಾಗೆ ಹೋಗಬೇಕು"])
def test_a_message_in_another_script_gets_an_example(said):
    trip, refused = understand(said, Trip(), TODAY)
    assert trip == Trip() and "English letters" in refused[0]


def test_hindi_words_in_english_letters():
    trip = told("Delhi se Goa jana hai 3 din ke liye January mein, 2 log")
    assert (trip.nights.value, trip.people.value) == (3, 2)
    assert told("Goa mein 2 raat, hotel").nights.value == 2


def test_no_place_is_said():
    trip, refused = understand("Where should I go in January with 30000?", Trip(), TODAY)
    assert "cannot suggest a place" in refused[0] and trip.destination is None
    assert understand("Where can I go from Delhi to Goa?", Trip(), TODAY)[1] == []


@pytest.mark.parametrize(
    ("said", "ends"),
    [
        ("pune to delhi", ("Pune", "Delhi")),
        ("PUNE TO MCLEOD  GANJ", ("Pune", "McLeod Ganj")),
        ("from bombay to goa", ("Bombay", "Goa")),  # the name that the user chose stays
    ],
)
def test_a_city_has_its_capitals_however_it_is_typed(said, ends):
    trip = told(f"{said} flight 5th jan")
    assert (trip.origin.value, trip.destination.value) == ends
    assert trip.origin.quote in said


def test_the_same_trip_in_other_words_is_the_same():
    trip = told("Pune to Delhi flight 5th Jan for 2 people")
    for again in (
        "pune to delhi flight 5th jan for 2 people",
        "2 people, Pune to Delhi, 5 January",
    ):
        assert read(again, trip, TODAY).same_as(trip), again
    for other in ("Pune to Delhi flight 6th Jan", "2 people, one is a child", "nonstop only"):
        assert not read(other, trip, TODAY).same_as(trip), other


@pytest.mark.parametrize("town", ["Coorg", "Hampi", "Nainital", "Lonavala", "Munnar"])
def test_a_town_with_no_airport_is_known(town):
    trip, refused = understand(f"Delhi to {town} in January", Trip(), TODAY)
    assert (trip.destination.value, refused) == (town, [])


def test_two_places_with_one_airport_have_no_flight():
    trip, refused = understand("Mumbai to Alibaug on 14 January, 2 nights", Trip(), TODAY)
    assert refused == [
        "Mumbai and Alibaug use the same airport, so there is no flight. "
        "I can look for a hotel in Alibaug."
    ]
    assert (trip.origin, trip.flight, trip.hotel.value) == (None, None, True)
    assert missing(trip) is None
    with pytest.raises(Refused, match="use the same airport"):
        change(told("Mumbai to Goa in January"), "destination", "Alibaug", TODAY)


@pytest.mark.parametrize(
    ("said", "named"),
    [
        ("Delhi to Goa 18 jan, flight 6E 2134", ['"flight 6E 2134"']),
        ("Delhi to Goa 18 jan, around 10k", ['"around 10k"']),
        ("Delhi to Goa 18 jan under $100", ['"under $100"']),
        (
            "Goa hotel above ₹5000 per night, 18 jan 2 nights",
            ['"hotel above ₹5000 per night"'],
        ),
        ("Goa hotel, minimum 5000 per night, 18 jan 2 nights", ['"minimum 5000 per night"']),
        ("Goa hotel not above ₹5000 per night, 18 jan 2 nights", []),
        ("Goa hotel, 5000 per night, 18 jan 2 nights", []),
        ("Goa hotel 18 jan 2-3 nights", ['"2-3 nights"']),  # the plan takes one of them
        ("Goa hotel 18 jan 2 nights 4 people 3 rooms", ['"3 rooms"']),
        ("Goa hotel 18 jan 2 nights 4 people 2 rooms", []),  # the rooms of the plan
        ("Goa hotel rated 4/5, 18 jan 2 nights", []),
        ("Delhi to Goa January 14th, back in Delhi by the 17th", []),
        ("Delhi to Goa 18 jan 50-50 split", ['"50-50 split"']),
    ],
)
def test_a_number_that_no_rule_reads_is_named(said, named):
    assert [f.value for f in understand(said, Trip(), TODAY)[0].prefer] == named
