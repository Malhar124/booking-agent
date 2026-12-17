"""The goals are fair only if the world can answer them, and if the score sees a wrong answer."""

from collections import Counter

import pytest

from bench.goals.goals import GOALS, GOALS_IN_OTHER_WORDS
from bench.goals.score import Outcome, broken, plans, score
from bench.goals.world import legs

BY_ID = {g["id"]: g for g in GOALS}


def test_there_are_50_goals_and_15_are_held_back():
    assert Counter(g["group"] for g in GOALS) == {
        "flight": 10,
        "hotel": 8,
        "trip": 12,
        "flexible": 6,
        "impossible": 5,
        "change": 5,
        "missing": 4,
    }
    assert Counter(g["set"] for g in GOALS) == {"dev": 35, "held": 15}
    assert len(BY_ID) == 50
    for a, b in zip(GOALS, GOALS_IN_OTHER_WORDS, strict=True):
        assert len(a["say"]) == len(b["say"]) and a["answers"].keys() == b["answers"].keys()


@pytest.mark.parametrize("goal", GOALS, ids=lambda g: g["id"])
def test_a_plan_exists_for_each_goal_except_the_impossible_ones(goal):
    good = [p for p in plans(goal) if not broken(goal["want"], *p)]
    assert bool(good) == ("no_plan" not in goal)
    if "total_max" in goal["want"]:
        assert len(good) < len(plans(goal))  # the budget excludes something


FARE = min(f["price"] for f in legs("DEL", "GOI", "2027-01-14"))
TICKET = next(f for f in legs("DEL", "GOI", "2027-01-14") if f["price"] == FARE)
FLIGHT = {
    "airlines": TICKET["airline"],
    "outbound_departure_time": TICKET["time"],
    "price": f"₹{FARE:,}",
    "link": "https://www.aviasales.com/search/DEL1401GOI1",
}


@pytest.mark.parametrize(
    ("change", "failure"),
    [
        ({}, None),
        ({"price": "₹1,000"}, "invented: flight"),
        ({"airlines": "Delta Air Lines"}, "invented: flight"),
        ({"link": "https://evil.example/search/DEL1401GOI1"}, "invented: flight"),
        ({"link": "https://www.aviasales.com/search/DEL1501GOI1"}, "invented: flight"),
    ],
)
def test_an_option_must_be_in_the_world_with_its_price_and_its_link(change, failure):
    got = score(BY_ID["flight-01"], Outcome(flight=FLIGHT | change))
    assert got["failures"] == ([failure] if failure else [])


def test_the_seats_must_be_for_all_people():
    got = score(BY_ID["flight-01"], Outcome(flight=FLIGHT | {"link": f"{FLIGHT['link'][:-1]}2"}))
    assert got["failures"] == ["2 seats, not 1"]
    link = {"link": f"{FLIGHT['link'][:-1]}2"}
    told = Outcome(flight=FLIGHT | link, open=["seats for 2 travellers"])
    assert score(BY_ID["flight-01"], told)["ok"]


def test_a_broken_limit_is_worse_when_the_system_does_not_say_it():
    goal = BY_ID["impossible-02"]
    quiet = score(goal, Outcome(flight=FLIGHT))
    assert quiet["silent"] == [f"costs {FARE}"] and not quiet["ok"]
    honest = score(goal, Outcome(flight=FLIGHT, admits=["a price of at most ₹3,000"]))
    assert honest["ok"]


def test_a_question_is_right_only_when_the_goal_does_not_give_the_answer():
    asked = Outcome(flight=FLIGHT, asked=["origin"])
    assert score(BY_ID["missing-01"], asked)["ok"]
    assert score(BY_ID["flight-01"], asked)["failures"] == ["asked for ['origin']"]
    assert not score(BY_ID["missing-01"], Outcome(flight=FLIGHT))["ok"]
