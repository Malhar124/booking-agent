"""The audit of a reply, on the replies of the script to the 100 goals: none is refused, and each
planted error is caught."""

import re

import pytest

from agent.audit import check, clean
from agent.script import Script, check_live
from agent.tools import Tools
from agent.travel import Travel
from agent.trip import Trip, read
from bench.goals.goals import GOALS, GOALS_IN_OTHER_WORDS
from bench.goals.world import TODAY, World


async def result(goal):
    """The last trip and plan of a goal, and all offers of its search."""
    travel = Travel(
        "token", "key", World().transport, lambda: TODAY, currency="INR", region="in"
    )  # fmt: skip
    trip, plan, answers = Trip(), None, dict(goal["answers"])
    for line in goal["say"]:
        say, field = line, None
        while say:
            trip = read(say, trip, TODAY, field)
            script = Script(Tools(travel, trip))
            plan = await script.run()
            field = plan.ask
            say = answers.pop(field, None)
    return trip, plan, [*script.flights, *script.hotels, *script.tools.offers.values()]


async def answer(goal):
    return (await result(goal))[:2]


ALL = [*GOALS, *GOALS_IN_OTHER_WORDS]


@pytest.mark.parametrize("goal", ALL, ids=lambda g: f"{g['id']}-{g['words']}")
async def test_no_true_reply_is_refused(goal):
    trip, plan = await answer(goal)
    if not plan.ask:
        assert check(plan.text, trip, plan) == []


@pytest.mark.parametrize("goal", ALL, ids=lambda g: f"{g['id']}-{g['words']}")
async def test_no_true_sentence_is_hidden(goal):
    trip, plan, offers = await result(goal)
    before = plan.model_copy(deep=True)
    assert plan.ask or (clean(trip, plan, offers), plan) == ([], before)


PLACES = ("lead", "notes", "ways", "trades", "tips")


def sentences(plan):
    """Each sentence that the page shows, with its place."""
    for n, p in enumerate((plan, *plan.others)):
        for place in PLACES:
            told = getattr(p, place)
            yield from ((n, place, s) for s in ([told] if isinstance(told, str) else told) if s)


def lies(text):
    """The sentence with one wrong fact, for each fact in it."""
    if re.search(MONEY, text):
        yield re.sub(MONEY, lambda m: f"₹{int(m[1].replace(',', '')) + 137:,}", text, count=1)
    if re.search(DATE_ANY, text):
        yield re.sub(DATE_ANY, lambda m: f"{m[1]} {int(m[2]) % 28 + 1}th", text, count=1)
    if m := re.search(r"rated (\d\.\d)", text):
        yield text.replace(m[1], "3.3")
    if m := re.search(r"(\d) (nights?|stars|days)\b", text):
        yield text.replace(m[0], f"{int(m[1]) + 5} {m[2]}")
    for m in re.finditer(r"[A-Z][a-z]+day(?= [A-Z][a-z]+ \d| off)", text):
        yield text[: m.start()] + ("Friday" if m[0] != "Friday" else "Sunday") + text[m.end() :]
    for right, wrong in (("save", "add"), (" more.", " more. You save it.")):
        if right in text and "₹" in text and "budget" not in text:
            yield text.replace(right, wrong)
    for name in ("Republic Day", "Holi", "Resort", "Hotel"):
        if name in text:
            yield text.replace(name, "Diwali")


DATE_ANY = r"((?:Jan|Febr)uary|March|November|December) (\d+)(?:st|nd|rd|th)"


async def test_each_wrong_sentence_is_hidden_and_the_others_stay():
    tried = {place: 0 for place in PLACES}
    seen = set()
    for goal in ALL:
        trip, plan, offers = await result(goal)
        for n, place, text in [] if plan.ask else sentences(plan):
            if text in seen:
                continue
            seen.add(text)
            for lie in lies(text):
                wrong = plan.model_copy(deep=True)
                part = (wrong, *wrong.others)[n]
                old = getattr(part, place)
                new = lie if place == "lead" else [lie if s == text else s for s in old]
                setattr(part, place, new)
                assert clean(trip, wrong, offers), lie
                left = [*sentences(wrong)]
                assert (n, place, lie) not in left, lie
                rest = [s for s in sentences(plan) if s != (n, place, text)]
                assert [s for s in rest if s not in left] == [], lie
                if place == "lead":  # the user still learns that a limit is not met
                    assert "does not meet" in getattr(part, place)
                tried[place] += 1
    assert all(tried.values()) and sum(tried.values()) > 60, tried


async def test_a_fact_of_one_hotel_proves_nothing_about_another():
    goal = next(g for g in GOALS if g["id"] == "trip-05")
    trip, plan, offers = await result(goal)
    [text] = plan.trades
    assert "rated" in text
    other = next(
        o.option["hotel_name"]
        for o in offers
        if o.kind == "hotel" and o.option["hotel_name"] not in text and o != plan.hotel
    )
    plan.trades = [re.sub(r"^.*?(?=, rated)", other, text)]
    assert clean(trip, plan, offers) and plan.trades == []


async def test_a_wrong_full_text_is_reported():
    trip, plan, offers = await result(GOALS[0])
    plan.text = other_price(plan.text, plan)
    assert clean(trip, plan, offers) == ["the text"]


async def test_a_wrong_total_is_hidden_with_its_calculation():
    goal = next(g for g in GOALS if g["id"] == "trip-01")
    for change in ({"total": 1}, {"tax": 1}, {"lines": "one less"}):
        trip, plan, offers = await result(goal)
        change = {"lines": plan.lines[:1]} if "lines" in change else change
        plan = plan.model_copy(update=change)
        assert clean(trip, plan, offers)
        assert (plan.total, plan.tax, plan.lines) == (None, None, [])


async def test_the_news_of_a_live_price_is_checked():
    trip = read("A flight from Delhi to Goa on January 18th, back after 3 nights", Trip(), TODAY)
    travel = Travel(
        "token", "key", World().transport, lambda: TODAY, currency="INR", region="in"
    )  # fmt: skip
    script = Script(Tools(travel, trip))
    old = await script.run()
    tools = Tools(travel, trip)
    plan, pool = await check_live(tools, old, old.flight, script.flights)
    offers = [*pool, *tools.offers.values()]
    news = plan.news
    assert "₹" in news and clean(trip, plan, offers, old.flight) == [] and plan.news == news
    for lie in lies(news):
        plan.news = lie
        assert clean(trip, plan, offers, old.flight) and plan.news == "", lie


MONEY, DATE = r"₹([\d,]+)", r"(January|February|March) (\d+)(?:st|nd|rd|th)"


def other_price(text, plan):
    return re.sub(MONEY, lambda m: f"₹{int(m[1].replace(',', '')) + 137:,}", text, count=1)


def one_digit(text, plan):
    """Two digits of the last price change places, or its last digit grows."""
    m = list(re.finditer(MONEY, text))[-1]
    n = m[1]
    swapped = n[:-2] + n[-1] + n[-2]
    new = swapped if swapped != n else n[:-1] + str((int(n[-1]) + 1) % 10)
    return text[: m.start(1)] + new + text[m.end(1) :]


def other_day(text, plan):
    return re.sub(DATE, lambda m: f"{m[1]} {int(m[2]) % 28 + 1}th", text, count=1)


def other_airline(text, plan):
    name = plan.flight.option["airlines"].split(" / ")[0]
    return text.replace(name, "Vistara", 1)


def other_hotel(text, plan):
    return text.replace(plan.hotel.option["hotel_name"], "Taj Exotica", 1)


def new_time(text, plan):
    return text + "\nThe flight leaves at 03:17."


def other_city(text, plan):
    return text + "\nThe flight has a stop in Hyderabad."


def new_rating(text, plan):
    return text + "\nThe place is rated 4.95."


def new_airport(text, plan):
    return text + "\nYou land at HYD."


def spelled_price(text, plan):
    return text + "\nBreakfast is 450 rupees more."


FLIGHT_ERRORS = [other_price, one_digit, other_day, other_airline, new_time, other_city]
HOTEL_ERRORS = [other_hotel, new_rating, new_airport, spelled_price]
TRIPS = [g for g in GOALS if g["id"].startswith(("trip", "flexible", "impossible"))]


async def planted():
    """30 replies: ten kinds of error, each in the replies of three goals."""
    plans = [await answer(g) for g in TRIPS]
    both = [(t, p) for t, p in plans if p.flight and p.hotel]
    for n, plant in enumerate([*FLIGHT_ERRORS, *HOTEL_ERRORS] * 3):
        yield plant, *both[n % len(both)]


async def test_each_of_30_planted_errors_is_caught():
    caught, missed = 0, []
    async for plant, trip, plan in planted():
        wrong = plant(plan.text, plan)
        assert wrong != plan.text
        if check(wrong, trip, plan):
            caught += 1
        else:
            missed.append((plant.__name__, wrong))
    assert (caught, missed) == (30, [])


async def test_a_reply_cannot_hide_a_wish_or_say_that_it_is_met():
    seen = 0
    for goal in ALL:
        trip, plan = await answer(goal)
        for c in [] if plan.ask else plan.checks:
            if c.result == "met" or c.wish in ("a flight", "a hotel"):
                continue
            seen += 1
            silent = "\n".join(x for x in plan.text.split("\n") if c.wish not in x)
            assert any(c.wish in p for p in check(silent, trip, plan)), silent
            boast = f"{silent}\nIt has {c.wish}."
            assert any(c.wish in p for p in check(boast, trip, plan)), boast
    assert seen >= 20
