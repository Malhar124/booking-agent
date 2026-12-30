"""The short ways in which people type a trip (ADR-034). Each message has one clear meaning."""

from datetime import date

import pytest

from agent.cities import known_city
from agent.trip import NO_CITY_SAID, Trip, missing, understand

TODAY = date(2026, 12, 30)
OUT = {"origin": "DEL", "destination": "GOI", "day": "2027-01-18"}  # Delhi to Goa, one way
BACK = OUT | {"nights": 3}
STAY = {"origin": None, "destination": "GOI", "day": "2027-01-18", "nights": 3, "hotel": True}


def to(origin, destination="DEL"):
    return OUT | {"origin": origin, "destination": destination}


def on(day, **more):
    return OUT | {"day": day} | more


MESSAGES = {
    "no word between the cities": {
        "flight delhi goa 18 jan": OUT,
        "delhi goa 18 jan": OUT,
        "delhi goa flight 18 jan": OUT,
        "Delhi Goa flights on January 18th": OUT,
        "18 jan delhi goa": OUT,
        "cheap flight delhi goa 18 jan": OUT,
        "flights delhi goa 18 jan 2 people": OUT | {"people": 2},
        "delhi goa 18 jan 3 nights with hotel": BACK | {"hotel": True},
        "new delhi goa 18 jan": OUT,
        "delhi, goa, 18 jan": OUT,
        "delhi goa": {"origin": "DEL", "destination": "GOI"},
        "mumbai new delhi 18 jan": to("BOM"),
    },
    "a sign between the cities": {
        f"delhi{sign}goa 18 jan": OUT
        for sign in (
            *("-", " - ", " \u2013 ", " > ", ">", " -> ", " --> ", " => ", " \u2192 ", "/"),
            *(" | ", " \u2708 ", " : ", " .. "),
        )
    },
    "another word between the cities": {
        "delhi 2 goa 18 jan": OUT,
        "delhi t goa 18 jan": OUT,
        "delhi too goa 18 jan": OUT,
        "delhi towards goa 18 jan": OUT,
        "delhi till goa 18 jan": OUT,
        "delhi for goa 18 jan": OUT,
        "delhi into goa 18 jan": OUT,
        "delhi se goa 18 jan": OUT,
        "delhi se goa jana hai 18 jan": OUT,
        "dilli se goa 18 jan ko": OUT,
        "delhi goa ka flight 18 jan": OUT,
        "delhi goa ki ticket 18 jan": OUT,
        "goa delhi se 18 jan": OUT,
        "goa from delhi 18 jan": OUT,
        "goa ex delhi 18 jan": OUT,
        "ex delhi goa 18 jan": OUT,
        "delhito goa 18 jan": OUT,
        "delhi togoa 18 jan": OUT,
    },
    "codes and short names": {
        "DEL GOI 18 jan": OUT,
        "del goi 18 jan": OUT,
        "DEL-GOI 18 jan": OUT,
        "DEL to GOI 18 jan": OUT,
        "DEL/GOI 18 jan": OUT,
        "DELGOI 18 jan": OUT,
        "BOM to DEL 18 jan": to("BOM"),
        "BOM DEL 18 jan": to("BOM"),
        "BLR to DEL 18 jan": to("BLR"),
        "blr del 18 jan": to("BLR"),
        "hyd to blr 18 jan": to("HYD", "BLR"),
        "mum to del 18 jan": to("BOM"),
        "bglr to delhi 18 jan": to("BLR"),
        "blore to delhi 18 jan": to("BLR"),
        "cal to delhi 18 jan": to("CCU"),
        "ccu to del 18 jan": to("CCU"),
        "maa to del 18 jan": to("MAA"),
        "ncr to goa 18 jan": OUT,
        "Delhi (DEL) to Goa (GOI) 18 jan": OUT,
        "delhi t3 to goa 18 jan": OUT | {"named": ['"t3"']},
        "goa mopa from delhi 18 jan": OUT | {"named": ['"mopa"']},
    },
    "labels": {
        "From: Delhi To: Goa Date: 18 Jan": OUT,
        "From Delhi\nTo Goa\nDate 18 Jan": OUT,
        "from - delhi, to - goa, date - 18 jan": OUT,
        "origin delhi destination goa 18 jan": OUT,
        "source delhi dest goa 18 jan": OUT,
        "dep delhi arr goa 18 jan": OUT,
        "frm delhi to goa 18 jan": OUT,
        "from delhi goa 18 jan": OUT,
        "to goa delhi 18 jan": OUT,
        "delhi\ngoa\n18 jan": OUT,
        "starting delhi going goa 18 jan": OUT,
        "i am in delhi want to go goa 18 jan": OUT,
        "going goa from delhi 18 jan": OUT,
        "goa trip from delhi 18 jan": OUT,
        "goa trip 18 jan delhi": OUT,
    },
    "there and back": {
        "delhi goa delhi 18 jan 21 jan": BACK,
        "delhi-goa-delhi 18-21 jan": BACK,
        "delhi goa return 18 jan 21 jan": BACK,
        "delhi goa 18 jan return 21 jan": BACK,
        "delhi to goa 18 jan rt 21 jan": BACK,
        "delhi goa round trip 18-21 jan": BACK,
        "delhi <-> goa 18-21 jan": BACK,
        "delhi goa 18/1 - 21/1": BACK,
        "delhi goa up down 18-21 jan": BACK,
        "delhi goa 18 to 21 jan": BACK,
        "delhi goa and back 18 jan to 21 jan": BACK,
        "delhi goa one way 18 jan": OUT,
        "delhi goa oneway 18 jan": OUT,
    },
    "the day": {
        "delhi to goa 18jan": OUT,
        "delhi to goa jan18": OUT,
        "delhi to goa 18-jan": OUT,
        "delhi to goa 18-jan-27": OUT,
        "delhi to goa 18/01": OUT,
        "delhi to goa 18.01.2027": OUT,
        "delhi to goa 18-01-2027": OUT,
        "delhi to goa 18-01": OUT,
        "delhi to goa 2027-01-18": OUT,
        "delhi to goa 18.1": OUT,
        "delhi to goa 18th": OUT,
        "delhi to goa 18 janaury": OUT,
        "delhi to goa 18 january'27": OUT,
        "delhi to goa 18 jan 27": OUT,
        "delhi to goa 180127": OUT,
        "delhi to goa eighteenth january": OUT,
        "delhi to goa january eighteenth": OUT,
        "delhi to goa janaury 18": OUT,
        "delhi to goa 18/1": OUT,
        "flight sat evening delhi to goa": on("2027-01-02", leave_after="17:00"),
        "delhi to goa tmrw": on("2026-12-31"),
        "delhi to goa tmr": on("2026-12-31"),
        "delhi to goa tom": on("2026-12-31"),
        "delhi to goa kal": on("2026-12-31"),
        "delhi to goa mon": on("2027-01-04"),
        "delhi to goa nxt monday": on("2027-01-04"),
        "delhi to goa this fri": on("2027-01-01"),
    },
    "the first and the last day": {
        "delhi to goa 18-21 jan": BACK,
        "delhi to goa 18 - 21 jan": BACK,
        "delhi to goa 18/21 jan": BACK,
        "delhi to goa 18 & 21 jan": BACK,
        "delhi to goa jan 18-21": BACK,
        "delhi to goa 18jan-21jan": BACK,
        "delhi to goa 18 jan - 21 jan": BACK,
        "delhi to goa 18/1-21/1": BACK,
        "delhi to goa 18/01/27 21/01/27": BACK,
        "delhi to goa 18 jan 21 jan": BACK,
        "delhi to goa 18th-21st jan": BACK,
        "delhi to goa 18-01-2027 to 21-01-2027": BACK,
        "delhi to goa 30 jan - 2 feb": on("2027-01-30", nights=3),
        "delhi to goa fri-sun": on("2027-01-01", nights=2),
        "delhi to goa fri to sun": on("2027-01-01", nights=2),
    },
    "travellers and nights": {
        "delhi to goa 18 jan 2 pax": OUT | {"people": 2},
        "delhi to goa 18 jan 2pax": OUT | {"people": 2},
        "delhi to goa 18 jan x2": OUT | {"people": 2},
        "delhi to goa 18 jan 2 ppl": OUT | {"people": 2},
        "delhi to goa 18 jan 2a": OUT | {"named": ['"2a"']},  # also a class of a train
        "delhi to goa 18 jan 2 adults 1 child": OUT | {"people": 3},
        "delhi to goa 18 jan 2A1C": OUT | {"people": 3},
        "delhi to goa 18 jan 2+1": OUT | {"people": 3},
        "delhi to goa 18 jan for two": OUT | {"people": 2},
        "delhi to goa 18 jan 2 tickets": OUT | {"people": 2},
        "delhi to goa 18 jan 3n hotel": BACK | {"hotel": True},
        "delhi to goa 18 jan 3N/4D hotel": BACK | {"hotel": True},
        "delhi to goa 18 jan 3n4d hotel": BACK | {"hotel": True},
        "delhi to goa 18 jan 4d3n hotel": BACK | {"hotel": True},
        "delhi to goa 18 jan 3 nites hotel": BACK | {"hotel": True},
        "delhi to goa 18 jan 3nights hotel": BACK | {"hotel": True},
    },
    "money": {
        "delhi to goa 18 jan under 10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan <10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan max 10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan budget 10000": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan upto 10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan within 10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan 10000 budget": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan 10k budget": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan rs 10,000 max": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan 10k max": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan less than 10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan 10k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan rs 10000": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan \u20b910k": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan 10k pp": OUT | {"max_fare": 10000},
        "delhi to goa 18 jan 10000": OUT | {"named": ['"10000"']},
        "delhi to goa 18 jan 10-12k": OUT | {"named": ['"10-12k"']},
    },
    "the flight": {
        "delhi to goa 18 jan after 6pm": OUT | {"leave_after": "18:00"},
        "delhi to goa 18 jan after 6 pm": OUT | {"leave_after": "18:00"},
        "delhi to goa 18 jan after 18:00": OUT | {"leave_after": "18:00"},
        "delhi to goa 18 jan morn": OUT | {"leave_before": "12:00"},
        "delhi to goa 18 jan eve": OUT | {"leave_after": "17:00"},
        "morn flight delhi to goa 18 jan": OUT | {"leave_before": "12:00"},
        "eve flight delhi to goa 18 jan": OUT | {"leave_after": "17:00"},
        "delhi to goa 18 jan early morning": OUT | {"leave_before": "12:00"},
        "delhi to goa 18 jan late night": OUT | {"leave_after": "20:00"},
        "delhi to goa 18 jan before noon": OUT | {"leave_before": "12:00"},
        "delhi to goa 18 jan direct": OUT | {"max_stops": 0},
        "delhi to goa 18 jan nonstop": OUT | {"max_stops": 0},
        "delhi to goa 18 jan non-stop": OUT | {"max_stops": 0},
        "delhi to goa 18 jan 0 stop": OUT | {"max_stops": 0},
        "delhi to goa 18 jan no stops": OUT | {"max_stops": 0},
        # leave or arrive, morning or evening: the message does not say it
        "delhi to goa 18 jan after 6": OUT | {"named": ['"after 6"']},
        "delhi to goa 18 jan 7pm": OUT | {"named": ['"7pm"']},
        "delhi to goa 18 jan 7 pm": OUT | {"named": ['"7 pm"']},
        "delhi to goa 18 jan 19:00": OUT | {"named": ['"19:00"']},
        "delhi to goa 18 jan at 7": OUT | {"named": ['"7"']},
        "delhi to goa 18 jan 6-9pm": OUT | {"named": ['"6-9pm"']},
        "delhi to goa 18 jan around 7pm": OUT | {"named": ['"around 7pm"']},
    },
    "spelling": {
        "dehli to goa 18 jan": OUT,
        "DELHI TO GOA 18 JAN": OUT,
        "flite delhi to goa 18 jan": OUT,
        "fligt from delhi to goa 18 jan": OUT,
        "mumbay to delhi 18 jan": to("BOM"),
        "bombay to delhi 18 jan": to("BOM"),
        "banglore to delhi 18 jan": to("BLR"),
        "bengaluru to delhi 18 jan": to("BLR"),
        "hydrabad to delhi 18 jan": to("HYD"),
        "calcutta to delhi 18 jan": to("CCU"),
        "ahemdabad to delhi 18 jan": to("AMD"),
    },
    "a hotel": {
        "hotel goa 18 jan 3 nights": STAY,
        "goa hotel 18-21 jan": STAY,
        "hotels goa 18 jan 3 nights under 3k": STAY | {"max_night": 3000},
        "stay goa 18-21 jan": STAY,
        "goa 18-21 jan hotel only": STAY,
        "htl goa 18-21 jan": STAY,
        "5* hotel goa 18-21 jan": STAY | {"stars": 5},
        "5star hotel goa 18-21 jan": STAY | {"stars": 5},
        "goa hotel 18-21 jan 3k/night": STAY | {"max_night": 3000},
        "goa hotel 18-21 jan 3000 pn": STAY | {"max_night": 3000},
        "delhi to goa flight+hotel 18-21 jan": BACK | {"hotel": True},
        "delhi to goa flight & hotel 18-21 jan": BACK | {"hotel": True},
        "delhi to goa flt+htl 18-21 jan": BACK | {"hotel": True},
        "delhi to goa 18-21 jan w/o hotel": BACK,
        "delhi to goa w/ hotel 18-21 jan": BACK | {"hotel": True},
        "delhi to goa package 18-21 jan": BACK | {"hotel": True},
        "delhi to goa 18-21 jan hotel w/ pool": BACK | {"hotel": True, "named": ["with pool"]},
    },
}
LIMITS = ("max_fare", "max_night", "stars", "leave_after", "leave_before", "max_stops")


@pytest.mark.parametrize(
    ("said", "trip"), [(m, t) for group in MESSAGES.values() for m, t in group.items()]
)
def test_a_short_message_is_read(said, trip):
    got, refused = understand(said, Trip(), TODAY)
    code = {k: known_city(str(v.value))[0] if v else None for k, v in got if k in OUT}
    other = {"nights": got.nights, "people": got.people, "hotel": got.hotel}
    assert code == {k: trip.get(k) for k in code}
    assert (got.date_from and got.date_from.value) == trip.get("day")
    assert {k: f.value for k, f in other.items() if f} == {k: trip[k] for k in other if k in trip}
    assert {k: f.value for k, f in got.must.items()} == {k: trip[k] for k in LIMITS if k in trip}
    # nothing is lost, and nothing that the app understands is shown as "not checked"
    assert [f.value for f in got.prefer] == trip.get("named", [])
    assert refused == []


@pytest.mark.parametrize(
    ("said", "names"),
    [
        ("delhi & goa 18 jan", ["goa"]),
        ("trip to goa and delhi 18 jan", ["delhi"]),
        ("delhi goa mumbai 18 jan", ["goa", "mumbai"]),
        ("delhi mumbai goa 18 jan", ["mumbai", "goa"]),
        ("delhi goa or mumbai 18 jan", ["goa", "mumbai"]),
        ("delhi/mumbai to goa 18 jan", ["delhi"]),
        ("delhi to goa/mumbai 18 jan", ["mumbai"]),
    ],
)
def test_the_app_asks_when_the_cities_have_more_than_one_meaning(said, names):
    refused = understand(said, Trip(), TODAY)[1]
    assert refused == [f"I plan one trip between two cities. I left out {' and '.join(names)}."]


def test_a_stop_is_no_third_city():
    trip, refused = understand("delhi goa via mumbai 18 jan", Trip(), TODAY)
    assert (trip.origin.value, trip.destination.value, refused) == ("Delhi", "Goa", [])
    assert [f.value for f in trip.prefer] == ["via mumbai"]


@pytest.mark.parametrize(
    ("said", "trip"),
    [
        # names of people, and words that are also codes
        ("Hi Raj, Delhi to Goa 18 jan", {"origin": "Delhi", "destination": "Goa"}),
        ("my maa and I fly from Pune to Delhi 18 jan", {"origin": "Pune", "destination": "Delhi"}),
        ("Delhi to Goa on 18 jan with Tom", {"date_from": "2027-01-18"}),
        ("goa sun sand, from delhi", {"date_from": None}),
        ("I want to del my account", {"destination": None}),
        # a place that needs no "to"
        ("Leh Ladakh trip from Delhi 18 jan", {"origin": "Delhi", "destination": "Leh"}),
        ("hotel in Panaji, Goa for 2 nights from 18 jan", {"origin": None, "flight": None}),
        ("I live in Delhi and want to visit Goa", {"origin": "Delhi", "destination": "Goa"}),
        ("we are in Goa now, need a hotel from 18 jan", {"origin": None, "destination": "Goa"}),
        # no price limit in rupees
        ("Delhi to Goa under $100", {"max_fare": None}),
        ("Goa hotel $100 per night", {"max_night": None}),
        ("Delhi to Goa 10k usd", {"max_fare": None}),
        ("Delhi to Goa above 10k is too much", {"max_fare": None}),
        ("Delhi to Goa 8k to 10k", {"max_fare": None}),
        ("Delhi to Goa 10k or 12k", {"max_fare": None}),
        ("Delhi to Goa 18 jan 10k and 2 adults", {"max_fare": 10000, "people": 2}),
        # no hotel, no travellers, no day
        ("I do not want a package, only a flight Delhi to Goa", {"hotel": None}),
        ("Delhi to Goa 1+1 offer", {"people": None}),
        ("a flight to Goa, seat on the 21st floor", {"date_from": None}),
        ("Goa hotel rated 4.5", {"date_from": None, "min_rating": 4.5}),
        ("Delhi to Goa 15.5 kg bag", {"date_from": None}),
        # a day with no month is the one to leave, but not after "back"
        ("on the 14th and back on the 17th", {"date_from": "2027-01-14", "nights": 3}),
        ("back on the 17th", {"date_from": None}),
        ("Delhi to Goa 18 jan 28", {"date_from": "2027-01-18"}),
    ],
)
def test_a_short_form_does_not_change_other_words(said, trip):
    got = understand(said, Trip(), TODAY)[0]
    facts = {k: getattr(got, k, None) or got.must.get(k) for k in trip}
    assert {k: f and f.value for k, f in facts.items()} == trip


@pytest.mark.parametrize(
    ("said", "city", "near"),
    [
        ("from deli to goa 18 jan", "deli", "Did you mean Delhi? Then write Delhi."),
        ("from delhi to gao 18 jan", "gao", "Did you mean Goa? Then write Goa."),
        ("from delhi to xyzabc 18 jan", "xyzabc", "Give a city in India that has an airport."),
    ],
)
def test_an_unknown_name_gets_the_nearest_city(said, city, near):
    refused = understand(said, Trip(), TODAY)[1]
    assert refused == [f"I do not know a city with the name {city}. {near}"]


def test_the_answer_to_a_question_can_be_short():
    trip = Trip()
    for said, asked in (("goa", "destination"), ("DEL", "origin"), ("18", "date")):
        trip = understand(said, trip, TODAY, asked)[0]
    assert (trip.origin.value, trip.destination.value) == ("Delhi", "Goa")
    assert (trip.date_from.value, trip.prefer) == ("2027-01-18", [])


@pytest.mark.parametrize(
    ("said", "asked", "ends"),
    [
        ("delhi gao 18 jan", "destination", ("Delhi", None)),
        ("dlhi goa 18 jan", "origin", (None, "Goa")),
        ("deli to goa 18 jan", "origin", (None, "Goa")),
    ],
)
def test_a_wrong_name_next_to_a_city_does_not_turn_the_trip_around(said, asked, ends):
    trip, refused = understand(said, Trip(), TODAY)
    assert (trip.origin and trip.origin.value, trip.destination and trip.destination.value) == ends
    assert missing(trip) == asked
    assert "Did you mean" in refused[0]


def test_yes_is_no_city():
    trip = understand("flight from deli to goa", Trip(), TODAY)[0]
    assert understand("yes", trip, TODAY, "origin")[1] == [NO_CITY_SAID]
