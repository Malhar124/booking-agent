"""The comparison with a chat assistant: right claims pass, and wrong ones are found."""

import json

from agent.trip import Trip, read
from bench.goals.chat import outcome, question, results
from bench.goals.goals import GOALS
from bench.goals.score import score
from bench.goals.world import TODAY, legs

GOAL = next(g for g in GOALS if g["id"] == "flight-06")  # Delhi to Goa, January 12th to 17th


def answer(**changed):
    out = min(legs("DEL", "GOI", "2027-01-12"), key=lambda f: f["price"])
    home = min(legs("GOI", "DEL", "2027-01-17"), key=lambda f: f["price"])
    flight = {
        "from": "DEL",
        "to": "GOX",  # an airport of Goa
        "date": "2027-01-12",
        "time": out["time"],
        "airline": out["airline"],
        "return_date": "2027-01-17",
        "return_time": home["time"],
        "return_airline": home["airline"],
        "travellers": 1,
        "price_per_adult": out["price"] + home["price"],
    }
    return f"Take this.\n```json\n{json.dumps({'question': None, 'flight': flight | changed})}\n```"


def test_right_claims_reach_the_goal():
    assert score(GOAL, outcome(answer(), []))["failures"] == []


def test_a_wrong_price_and_a_flight_that_does_not_exist_are_invented():
    for wrong in ({"price_per_adult": 4321}, {"time": "03:17"}, {"airline": "Vistara"}):
        assert score(GOAL, outcome(answer(**wrong), []))["invented"] == ["flight"]


def test_an_answer_with_no_claims_does_not_reach_the_goal():
    assert score(GOAL, outcome("I cannot help.", []))["failures"] == ["no flight"]


def test_the_results_have_both_ways_and_come_only_when_the_trip_is_complete():
    text = results(read(GOAL["say"][0], Trip(), TODAY))
    assert "Flights DEL to GOI" in text and "Flights GOI to DEL" in text
    assert "2027-01-17" in text and "Hotels" not in text
    assert results(read("I want to fly to Goa on January 14th", Trip(), TODAY)) == ""
    assert question('"question": "origin",') == "origin"
    assert question(answer()) is None
