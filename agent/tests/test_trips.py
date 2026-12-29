"""The runs and trips of the API, on the recorded prices of bench/goals/world.py."""

import asyncio
import json
import threading
import time
from pathlib import Path

import httpx
import pytest
import structlog
from fastapi.testclient import TestClient

from agent.api import RUN_S, AgentSettings, Running, create_app
from agent.tests.fixtures import TRAVEL_DATASET, FakeGate, FakeGemma, rows
from agent.travel import Travel
from bench.goals.world import TODAY, World

FLIGHT = "A flight from Delhi to Goa on January 18th, back after 3 nights"


def desk(tmp_path, transport=None, google=None, **settings):
    world = World()
    travel = Travel("token", "key", transport or world.transport, lambda: TODAY)
    travel.currency, travel.region = "INR", "in"
    cfg = AgentSettings(_env_file=None, agent_db_path=tmp_path / "agent.db", **settings)
    app = create_app(cfg, TRAVEL_DATASET, FakeGate({}), FakeGemma(), travel, google)
    client = TestClient(app, base_url="http://localhost")
    client.world = world
    return client


@pytest.fixture
def client(tmp_path):
    with desk(tmp_path) as c:
        yield c


def run(client, message=None, trip_id=None, **kw) -> list[dict]:
    body = {"message": message, "trip_id": trip_id}
    with client.stream("POST", "/v1/agent/runs", json=body, **kw) as r:
        assert r.status_code == 200, r.read()
        text = "".join(r.iter_text())
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


def test_now_the_hotel_uses_the_city_and_the_dates_of_the_flight(client):
    first = run(client, FLIGHT)
    assert [e["type"] for e in first] == ["trip", "step", "step", "plan"]
    assert first[0]["trip"]["destination"] == {"value": "Goa", "source": "user", "quote": "Goa"}
    assert first[-1]["plan"]["hotel"] is None

    plan = run(client, "Now the hotel", first[0]["trip_id"])[-1]["plan"]
    assert (plan["hotel"]["day"], plan["hotel"]["nights"]) == ("2027-01-18", 3)
    assert plan["flight"]["day"] == "2027-01-18" and plan["total"] > plan["flight"]["price"]


def test_a_question_waits_for_its_answer(client):
    asked = run(client, "I want to fly to Goa on January 14th")
    assert (asked[-1]["type"], asked[-1]["field"]) == ("question", "origin")
    assert client.world.credits == 0
    assert run(client, "Delhi", asked[0]["trip_id"])[-1]["type"] == "plan"


def test_a_changed_field_needs_no_message(client):
    tid = run(client, FLIGHT)[0]["trip_id"]
    r = client.patch(f"/v1/agent/trips/{tid}", json={"field": "people", "value": 2})
    assert r.json()["trip"]["people"] == {"value": 2, "source": "edit", "quote": None, "each": None}
    r = client.patch(f"/v1/agent/trips/{tid}", json={"field": "nights", "value": None})
    assert r.json()["trip"]["nights"] is None
    flight = run(client, trip_id=tid)[-1]["plan"]["flight"]
    assert (flight["nights"], flight["option"]["link"][-1]) == (0, "2")


def test_a_wrong_change_says_why_and_changes_nothing(client):
    tid = run(client, FLIGHT)[0]["trip_id"]
    before = client.get(f"/v1/agent/trips/{tid}").json()["trip"]
    r = client.patch(f"/v1/agent/trips/{tid}", json={"field": "origin", "value": "Atlantis"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "refused")
    assert "Atlantis" in r.json()["detail"]["message"]
    assert client.get(f"/v1/agent/trips/{tid}").json()["trip"] == before


def test_a_reload_shows_the_same_run(client):
    events = run(client, FLIGHT + ", with a hotel")
    tid = events[0]["trip_id"]
    saved = client.get(f"/v1/agent/trips/{tid}").json()
    assert saved["runs"] == [
        {
            "run_id": events[0]["run_id"],
            "input": FLIGHT + ", with a hotel",
            "events": [e for e in events if e.get("done", True)],
        }
    ]
    assert saved["plan"] == events[-1]["plan"]
    assert client.delete(f"/v1/agent/sessions/{tid}").status_code == 204
    assert client.get(f"/v1/agent/trips/{tid}").status_code == 404


def test_cheaper_is_a_limit_below_the_last_plan(client):
    first = run(client, "A hotel with a pool in Goa from January 18th for 3 nights")
    price = first[-1]["plan"]["hotel"]["price"]
    then = run(client, "Is there a cheaper one?", first[0]["trip_id"])
    assert then[0]["trip"]["must"]["max_night"]["value"] == price - 1
    assert then[-1]["plan"]["hotel"]["price"] < price


def test_nothing_is_cheaper_than_the_cheapest_plan_and_the_answer_says_so(client):
    first = run(client, "Cheapest hotel in Goa from January 18th for 3 nights")
    assert "cheapest" in first[-1]["plan"]["label"]
    plan = run(client, "Is there a cheaper one?", first[0]["trip_id"])[-1]["plan"]
    assert plan["lead"].startswith("No plan that I found has a price of at most")


def test_what_matters_to_the_user_changes_the_best_plan_and_costs_no_credits(client):
    events = run(client, "Delhi to Goa in January for 3 nights, 2 people, with a hotel")
    tid, paid = events[0]["trip_id"], client.world.credits
    before = events[-1]["plan"]["flight"]
    assert before["stops"] == 0
    r = client.patch(f"/v1/agent/trips/{tid}", json={"field": "cost_stop", "value": 0})
    assert r.json()["trip"]["costs"]["stop"]["value"] == 0
    after = run(client, trip_id=tid)[-1]["plan"]["flight"]
    assert after["stops"] == 1 and after["price"] < before["price"]
    assert client.world.credits == paid
    r = client.patch(f"/v1/agent/trips/{tid}", json={"field": "cost_stop", "value": -5})
    assert r.status_code == 422


def test_a_refused_part_of_a_message_costs_no_credits_and_says_why(client):
    asked = run(client, "Delhi to Goa on 5 March 2029 for 12 people, with a hotel for 3 nights")
    assert [e["type"] for e in asked] == ["trip", "question"]
    assert asked[-1]["field"] == "date"
    assert "in the next 330 days" in asked[-1]["text"]
    assert "from 1 to 9 for the travellers" in asked[-1]["text"]
    assert asked[-1]["text"].endswith("do you want to leave?")
    assert client.world.credits == 0
    tid = asked[0]["trip_id"]
    # what the message said rightly is kept, and the answer to the question finishes the trip
    plan = run(client, "18/01/2027", tid)[-1]
    assert (plan["type"], plan["plan"]["flight"]["day"]) == ("plan", "2027-01-18")

    paid = client.world.credits
    again = run(client, "Make it 12 people", tid)
    assert (again[-1]["type"], again[-1]["field"]) == ("question", None)
    assert again[-1]["text"] == "Give a number from 1 to 9 for the travellers."
    assert client.world.credits == paid
    assert client.get(f"/v1/agent/trips/{tid}").json()["plan"] == plan["plan"]


def test_an_unknown_city_is_named_in_the_question(client):
    asked = run(client, "Mumbai to Dubai on January 14th")
    assert asked[-1]["field"] == "destination"
    assert asked[-1]["text"].startswith("I do not know a city with the name Dubai.")
    again = run(client, "Ziro", asked[0]["trip_id"])
    assert again[-1]["text"].startswith("I do not know a city with the name Ziro.")


def test_a_train_costs_no_credits(client):
    asked = run(client, "Train from Delhi to Jaipur on January 20th")
    assert asked[-1]["text"].startswith("I plan flights and hotels, and no trains or buses.")
    assert (asked[-1]["type"], client.world.credits) == ("question", 0)


def test_a_town_with_no_airport_says_where_the_flight_goes(client):
    plan = run(client, "Mumbai to Hampi on January 14th")[-1]["plan"]
    assert "The flight for Hampi goes to Hubli." in plan["tips"]
    assert not any("The flight for" in t for t in run(client, FLIGHT)[-1]["plan"]["tips"])


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("Can I talk to a person?", "no support team"),
        ("customer care number", "no support team"),
        ("Cancel my booking", "takes no bookings"),
        ("What is your refund policy?", "takes no bookings"),
        ("where is my ticket", "takes no bookings"),
        ("How does this work?", "Say where, when and your limits"),
        ("help", "Say where, when and your limits"),
        ("hello", "Say where, when and your limits"),
        ("What do you do with my data?", "30 days"),
        ("thanks", "You are welcome."),
    ],
)
def test_a_question_about_the_app_has_an_answer(client, said, answer):
    first = run(client, said)[-1]
    assert (first["type"], first["field"]) == ("question", "destination")
    assert answer in first["text"] and first["text"].endswith("Which city do you want to go to?")
    # the same while a question waits, and after a plan: the trip stays, and nothing is searched
    waits = run(client, "Delhi to Goa")[0]["trip_id"]
    asked = run(client, said, waits)[-1]
    assert answer in asked["text"] and asked["field"] == "date"
    assert run(client, "January 14th", waits)[-1]["type"] == "plan"
    paid = client.world.credits
    after = run(client, said, waits)[-1]
    assert (after["field"], client.world.credits) == (None, paid) and answer in after["text"]


def test_the_page_and_the_answers_name_the_contact_address(tmp_path):
    with desk(tmp_path, contact_email="help@example.com", keep_days=7) as client:
        health = client.get("/healthz").json()
        assert (health["contact"], health["keep_days"]) == ("help@example.com", 7)
        assert "Write to help@example.com." in run(client, "Can I talk to a person?")[-1]["text"]
        data = run(client, "What do you do with my data?")[-1]["text"]
        assert "7 days" in data and "Privacy" in data


@pytest.mark.parametrize(
    "said",
    [
        "Cancel the hotel",
        "help me find a flight from Delhi to Goa on January 14th",
        "Hi, Delhi to Goa on January 14th",
        "a refundable flight from Delhi to Goa on January 14th",
        "thanks, now a hotel near the beach for 2 nights",
    ],
)
def test_a_trip_is_no_question_about_the_app(client, said):
    tid = run(client, "Mumbai to Goa on January 14th for 2 nights, flight and hotel")[0]["trip_id"]
    assert run(client, said, tid)[-1]["type"] == "plan"


def test_a_message_with_nothing_new_searches_nothing(client):
    tid = run(client, FLIGHT)[0]["trip_id"]
    events = run(client, "Hmm, let me think about that", tid)
    assert [e["type"] for e in events] == ["trip", "question"]
    assert events[-1]["field"] is None


def test_with_no_keys_the_plan_has_the_searches_on_the_sites(tmp_path):
    cfg = AgentSettings(
        _env_file=None, agent_db_path=tmp_path / "agent.db", sgd_path=tmp_path / "no"
    )
    with TestClient(create_app(cfg), base_url="http://localhost") as client:  # and needs no data
        health = client.get("/healthz").json()
        assert (health["planner"], health["model"], health["flights"]) == ("script", "ok", "link")
        assert client.post("/v1/agent/chat", json={"message": "hi"}).status_code == 404


def test_a_step_does_not_say_not_found_when_nobody_searched(tmp_path):
    goal = "Delhi to Goa from January 14th for 3 nights, with a hotel"
    with desk(tmp_path) as client:
        client.app.state.travel.key = client.app.state.travel.token = ""
        steps = [e for e in run(client, goal) if e["type"] == "step" and e["done"]]
    off = {
        "scan_dates": "Live flight prices are off.",
        "search_flights": "Live flight prices are off.",
        "search_hotels": "Live hotel prices are off.",
    }
    assert {s["tool"] for s in steps} >= {"search_flights", "search_hotels"}
    assert all(s["text"] == off[s["tool"]] for s in steps), steps


def test_a_part_that_was_not_found_has_the_search_on_the_site(tmp_path):
    with desk(tmp_path) as client:
        client.app.state.travel.key = ""
        plan = run(client, "A hotel in Goa from January 18th for 3 nights")[-1]["plan"]
    assert plan["hotel"] is None and plan["notes"] == ["Live hotel prices are off."]
    assert [link["site"] for link in plan["links"]] == ["Booking.com"]


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("POST", "/v1/agent/runs", {}, 422),
        ("POST", "/v1/agent/runs", {"message": "x" * 2001}, 422),
        ("POST", "/v1/agent/runs", {"message": "hi", "trip_id": "0" * 32}, 404),
        ("POST", "/v1/agent/runs/1/stop", None, 404),
        ("GET", f"/v1/agent/trips/{'0' * 32}", None, 404),
        ("PATCH", f"/v1/agent/trips/{'0' * 32}", {"field": "nights", "value": 2}, 404),
        ("PATCH", f"/v1/agent/trips/{'0' * 32}", {"field": "nights", "value": "x" * 101}, 422),
    ],
)
def test_wrong_requests(client, method, path, body, status):
    assert client.request(method, path, json=body).status_code == status


def test_a_trip_belongs_to_its_user_and_is_no_session(tmp_path):
    with desk(tmp_path, user_header="X-User") as client:
        ann, bob = {"X-User": "ann"}, {"X-User": "bob"}
        tid = run(client, FLIGHT, headers=ann)[0]["trip_id"]
        assert client.get(f"/v1/agent/trips/{tid}", headers=ann).status_code == 200
        assert client.get(f"/v1/agent/sessions/{tid}", headers=ann).status_code == 404
        body = {"field": "nights", "value": 2}
        assert client.get(f"/v1/agent/trips/{tid}", headers=bob).status_code == 404
        assert client.patch(f"/v1/agent/trips/{tid}", json=body, headers=bob).status_code == 404
        again = client.post("/v1/agent/runs", json={"trip_id": tid}, headers=bob)
        assert again.status_code == 404


def test_stop_ends_a_slow_search_with_the_best_plan(tmp_path):
    """The hotel source never answers. The flight is there, and Stop gives it at once."""
    world, asked = World(), threading.Event()

    async def slow(request):
        if request.url.path.endswith("/google/hotels"):
            asked.set()
            await asyncio.sleep(60)
        return world.answer(request)

    with desk(tmp_path, httpx.MockTransport(slow)) as client:
        events = []
        work = threading.Thread(
            target=lambda: events.extend(run(client, FLIGHT + ", with a hotel")), daemon=True
        )
        work.start()
        assert asked.wait(5)
        began = time.perf_counter()
        assert client.post("/v1/agent/runs/1/stop").status_code == 204
        work.join(5)
        assert time.perf_counter() - began < 2
    assert (events[-1]["type"], events[-1]["stopped"]) == ("plan", True)
    assert events[-1]["plan"]["flight"] and events[-1]["plan"]["hotel"] is None
    assert [e["type"] for e in events if e["type"] == "option"] == ["option"]  # shown early


def test_a_new_message_replaces_the_run_that_is_busy(tmp_path):
    world, asked = World(), threading.Event()

    async def slow(request):
        if request.url.path.endswith("/google/hotels") and not asked.is_set():
            asked.set()
            await asyncio.sleep(60)
        return world.answer(request)

    with desk(tmp_path, httpx.MockTransport(slow)) as client:
        tid = run(client, "I want to go to Goa on January 18th for 3 nights")[0]["trip_id"]
        first = []
        work = threading.Thread(
            target=lambda: first.extend(run(client, "from Delhi with a hotel", tid)), daemon=True
        )
        work.start()
        assert asked.wait(5)
        then = run(client, "make it 4 nights", tid)  # another stay, so another paid search
        work.join(5)
    assert first[-1]["stopped"] and not then[-1]["stopped"]
    assert then[-1]["plan"]["hotel"]["nights"] == then[-1]["plan"]["flight"]["nights"] == 4


def open_page(app, message):
    """A page that waits for its run, and the event that closes it."""
    closed, asked = asyncio.Event(), False

    async def receive():
        nonlocal asked
        if asked:
            await closed.wait()
            return {"type": "http.disconnect"}
        asked = True
        return {"type": "http.request", "body": json.dumps({"message": message}).encode()}

    async def send(_):
        pass

    headers = [(b"host", b"localhost"), (b"content-type", b"application/json")]
    scope = {"type": "http", "method": "POST", "path": "/v1/agent/runs", "headers": headers}
    scope |= {"query_string": b"", "http_version": "1.1", "scheme": "http"}
    return asyncio.create_task(app(scope, receive, send)), closed


def waiting_hotels():
    """Prices where the hotel search waits: it has begun (the first event), it may go on."""
    world, begun, go = World(), asyncio.Event(), asyncio.Event()

    async def answer(request):
        if request.url.path.endswith("/google/hotels"):
            begun.set()
            await go.wait()
        return world.answer(request)

    return httpx.MockTransport(answer), begun, go


async def test_a_run_goes_on_when_its_page_is_closed(tmp_path):
    transport, begun, go = waiting_hotels()
    app = desk(tmp_path, transport).app
    web = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://localhost")
    async with app.router.lifespan_context(app), web:
        page, closed = open_page(app, FLIGHT + ", with a hotel")
        await asyncio.wait_for(begun.wait(), 5)
        closed.set()
        await asyncio.wait_for(page, 5)
        tid = (await web.get("/v1/agent/trips")).json()["trips"][0]["trip_id"]

        async def see(ready):
            """The trip, as soon as it is `ready`: each event is saved a moment after its work."""
            for _ in range(200):
                view = (await web.get(f"/v1/agent/trips/{tid}")).json()
                if ready(view, [e["type"] for e in view["runs"][0]["events"]]):
                    return view
                await asyncio.sleep(0.02)
            raise AssertionError(view)

        view = await see(lambda _, types: "step" in types and "option" in types)
        assert view["busy"] and view["plan"] is None
        go.set()
        view = await see(lambda view, _: not view["busy"])
    end = view["runs"][0]["events"][-1]
    assert (end["type"], end["stopped"]) == ("plan", False)
    assert view["plan"]["hotel"] and view["plan"] == end["plan"]


async def test_a_server_that_stops_saves_the_plan_so_far(tmp_path):
    transport, begun, _ = waiting_hotels()
    app = desk(tmp_path, transport).app
    async with app.router.lifespan_context(app):
        page, closed = open_page(app, FLIGHT + ", with a hotel")
        await asyncio.wait_for(begun.wait(), 5)
    closed.set()
    await page
    [(events,)] = rows(tmp_path, "SELECT events FROM turns")
    assert json.loads(events)[-1]["type"] == "plan"


def test_a_run_ends_before_the_host_ends_it(tmp_path, monkeypatch):
    """The hotel source never answers. The page gets the flight, and the reason."""
    monkeypatch.setattr("agent.api.RUN_S", 0.5)
    with desk(tmp_path, waiting_hotels()[0]) as client:
        end = run(client, FLIGHT + ", with a hotel")[-1]
        assert (end["type"], end["stopped"], end["late"]) == ("plan", True, True)
        assert end["plan"]["flight"] and end["plan"]["hotel"] is None
        fast = run(client, FLIGHT)[-1]
        assert (fast["stopped"], fast["late"]) == (False, False)


def test_a_stop_of_the_user_is_no_time_out():
    run = Running("", "a trip")
    run.stop.set()
    run.end_late()  # while the run still makes its plan
    assert not run.late


def test_the_time_of_a_run_is_below_the_limit_of_the_host():
    host = json.loads(Path("deploy/vercel/vercel.json").read_text())
    limits = [f["maxDuration"] for f in host["functions"].values()]
    assert RUN_S + 10 <= min(limits)


def test_an_error_before_the_first_event_reaches_the_page(client, monkeypatch):
    def broken(*_):
        raise OSError("the disk is full")

    monkeypatch.setattr(client.app.state.db, "transaction", broken)
    with client.stream("POST", "/v1/agent/runs", json={"message": FLIGHT}) as r:
        assert "event: error" in "".join(r.iter_text())
    monkeypatch.undo()


def test_each_price_on_the_page_is_in_the_ledger(client, tmp_path):
    events = run(client, FLIGHT + ", with a hotel")
    tid, run_id = events[0]["trip_id"], events[0]["run_id"]
    plan = events[-1]["plan"]
    query = "SELECT trip_id, run_id, value, source, fetched_at FROM facts WHERE kind = 'price'"
    known = set(rows(tmp_path, query))
    for offer in (plan["flight"], plan["hotel"]):
        fact = (tid, run_id, str(offer["price"]), offer["source"], offer["fetched_at"])
        assert fact in known
    assert sum(line["amount"] for line in plan["lines"]) == plan["total"]


def test_a_deleted_trip_takes_its_facts_with_it(client, tmp_path):
    tid = run(client, FLIGHT)[0]["trip_id"]
    other = run(client, FLIGHT)[0]["trip_id"]
    client.delete(f"/v1/agent/sessions/{tid}")
    assert {r[0] for r in rows(tmp_path, "SELECT trip_id FROM facts")} == {other}


def test_a_reply_that_the_audit_refuses_is_recorded(client, monkeypatch):
    monkeypatch.setattr("agent.api.audit", lambda *_: ["the lead"])
    with structlog.testing.capture_logs() as logs:
        assert run(client, FLIGHT)[-1]["type"] == "plan"
    [refused] = [e for e in logs if e["event"] == "audit_refused"]
    assert refused["problems"] == ["the lead"]


@pytest.mark.parametrize(
    ("people", "told"),
    [
        ("2 adults and 1 child", True),
        ("family of 4 with 2 kids", True),
        ("me, my wife and a small child", True),
        ("3 people", False),
        ("2 people, a child-friendly hotel", False),
    ],
)
def test_the_page_says_that_a_child_has_the_price_of_an_adult(client, people, told):
    events = run(client, f"Delhi to Goa on January 14th for 3 nights, {people}")
    plan = events[-1]["plan"]
    for p in [plan, *plan["others"]]:
        assert any("each child as an adult" in t for t in p["tips"]) is told
    tid = events[0]["trip_id"]  # a new number from the page says nothing about children
    client.patch(f"/v1/agent/trips/{tid}", json={"field": "people", "value": 2})
    assert not any("child" in t for t in run(client, trip_id=tid)[-1]["plan"]["tips"])


def test_the_same_request_in_small_letters_is_not_searched_again(client):
    first = run(client, "Pune to Delhi flight 5th Jan")
    paid = client.world.credits
    again = run(client, "pune to delhi flight 5th jan", first[0]["trip_id"])
    assert [e["type"] for e in again] == ["trip", "question"]  # a search is a "step"
    assert "nothing new" in again[-1]["text"]
    new_trip = run(client, "pune to delhi flight 5th jan")
    assert new_trip[-1]["plan"]["flight"] == first[-1]["plan"]["flight"]
    assert client.world.credits == paid  # the kept answer


def test_a_wrong_sentence_does_not_reach_the_page(client, monkeypatch):
    lie = "Leave on Friday January 22nd and save ₹9,999."
    monkeypatch.setattr("agent.solver._trades", lambda *_: [lie])
    with structlog.testing.capture_logs() as logs:
        events = run(client, "Delhi to Goa in January for 3 nights, flight and hotel")
    assert events[-1]["plan"]["trades"] == [] and lie not in json.dumps(events, ensure_ascii=False)
    [refused] = [e for e in logs if e["event"] == "audit_refused"]
    assert refused["problems"] == ["the trades"]


# --- The live price and the sellers of a flight --------------------------------------------------


def about(client, tid, what, plan=0) -> dict:
    body = {"trip_id": tid, "about": what, "plan": plan}
    with client.stream("POST", "/v1/agent/runs", json=body) as r:
        assert r.status_code == 200, r.read()
        text = "".join(r.iter_text())
    lines = [json.loads(x[5:]) for x in text.splitlines() if x.startswith("data:")]
    assert lines[-1]["type"] == "plan"
    return lines[-1]


def test_the_live_price_replaces_the_old_one_and_costs_15_credits(client):
    events = run(client, FLIGHT + ", with a hotel")
    tid, paid, old = events[0]["trip_id"], client.world.credits, events[-1]["plan"]
    assert old["flight"]["source"] == "Aviasales"
    end = about(client, tid, "live")
    plan = [end["plan"], *end["plan"]["others"]][end["open"]]
    assert client.world.credits == paid + 15
    assert plan["flight"]["source"] == "Google Flights"
    said = end["plan"]["news"]
    assert "Air India Express at" in said and "The price before was ₹" in said
    assert f"₹{plan['flight']['price']:,}" in said
    assert plan["total"] == sum(line["amount"] for line in plan["lines"])
    # The answer is kept, so the same key costs nothing now. A reload shows it too.
    about(client, tid, "live")
    assert client.world.credits == paid + 15
    saved = client.get(f"/v1/agent/trips/{tid}").json()
    assert saved["plan"]["news"] and saved["pool"] == []
    assert [r["input"] for r in saved["runs"][1:]] == ["/live", "/live"]


def test_the_live_price_can_make_another_plan_the_best(client):
    events = run(client, "Delhi to Goa in January for 3 nights, 2 people, with a hotel")
    old = events[-1]["plan"]
    assert (old["flight"]["day"], old["others"][0]["flight"]["day"]) == ("2027-01-30", "2027-01-18")
    plan = about(client, events[0]["trip_id"], "live", 1)["plan"]  # the cheapest one
    assert " on January 18th " in plan["news"]
    # That day has a nonstop flight at the same price, which the free prices did not have.
    assert (plan["flight"]["day"], plan["flight"]["stops"]) == ("2027-01-18", 0)
    shown = [plan, *plan["others"]]
    cheapest = next(p for p in shown if "cheapest" in p["label"].lower())
    assert cheapest["total"] == min(p["total"] for p in shown)


def test_a_live_search_that_fails_keeps_the_plan(tmp_path):
    world = World()

    def answer(request):
        google = request.url.path.endswith("/google/flights")
        return httpx.Response(500) if google else world.answer(request)

    with desk(tmp_path, httpx.MockTransport(answer)) as client:
        events = run(client, FLIGHT)
        plan = about(client, events[0]["trip_id"], "live")["plan"]
    assert plan["flight"] == events[-1]["plan"]["flight"]
    assert "did not answer" in plan["news"] and "Google Flights" in plan["unchecked"]


def test_the_sellers_of_a_flight(client):
    events = run(client, "A flight from Delhi to Goa on January 18th")
    tid = events[0]["trip_id"]
    about(client, tid, "live")
    paid = client.world.credits
    end = about(client, tid, "sellers")
    sellers = end["plan"]["sellers"]
    assert client.world.credits == paid + 15  # one way: the search is kept
    assert sellers["note"] == "2 sellers found."
    prices = [s["price"] for s in sellers["found"]]
    assert prices == sorted(prices) and all(s["name"] for s in sellers["found"])


def test_the_sellers_of_a_round_trip_need_the_return_flight_first(client):
    tid = run(client, FLIGHT)[0]["trip_id"]
    about(client, tid, "live")
    paid = client.world.credits
    sellers = about(client, tid, "sellers")["plan"]["sellers"]
    assert client.world.credits == paid + 30
    assert sellers["back"].startswith("With the return flight of ")


def test_a_seller_with_no_name_or_price_is_dropped(tmp_path):
    world = World()

    def answer(request):
        r = world.answer(request)
        if "bookingToken" not in request.url.params:
            return r
        good = {"together": {"bookWith": "MakeMyTrip", "price": 5000}}
        same = {"together": {"bookWith": "MakeMyTrip", "price": 5200}}
        bad = [{"departing": {}}, {"together": {"bookWith": "X", "price": -1}}, None, {}]
        return httpx.Response(
            200, json=json.loads(r.content) | {"bookingOptions": [same, *bad, good]}
        )

    with desk(tmp_path, httpx.MockTransport(answer)) as client:
        tid = run(client, "A flight from Delhi to Goa on January 18th")[0]["trip_id"]
        about(client, tid, "live")
        plan = about(client, tid, "sellers")["plan"]
    assert plan["sellers"]["found"] == [{"name": "MakeMyTrip", "price": 5000}]
    assert plan["sellers"]["note"] == "1 seller found."
    assert "MakeMyTrip" not in plan["unchecked"]  # its own site was not checked: say that


def test_a_real_answer_shows_the_airline_that_gives_no_price(tmp_path):
    """Delhi to Goa, read on 2026-12-26: 14 sellers. Only the airline itself had no price."""
    rows = json.loads((Path(__file__).parent / "data/sellers-goa-2027-02.json").read_text())
    world = World()

    def answer(request):
        r = world.answer(request)
        if "bookingToken" not in request.url.params:
            return r
        return httpx.Response(200, json=json.loads(r.content) | {"bookingOptions": rows})

    with desk(tmp_path, httpx.MockTransport(answer)) as client:
        tid = run(client, "A flight from Delhi to Goa on January 18th")[0]["trip_id"]
        about(client, tid, "live")
        sellers = about(client, tid, "sellers")["plan"]["sellers"]
    assert sellers["note"] == "14 sellers found."
    assert sellers["found"][0] == {"name": "wego", "price": 15350}
    assert sellers["found"][-1] == {"name": "Air India Express", "price": None}


def test_a_trip_that_was_saved_with_no_offers_keeps_its_hotel(client, tmp_path):
    events = run(client, FLIGHT + ", with a hotel")
    tid = events[0]["trip_id"]
    [(state,)] = rows(tmp_path, "SELECT state FROM sessions")
    old = {k: v for k, v in json.loads(state).items() if k != "pool"}
    rows(tmp_path, "UPDATE sessions SET state = ?", json.dumps(old))
    plan = about(client, tid, "live")["plan"]
    assert plan["hotel"]["option"] == events[-1]["plan"]["hotel"]["option"]


def test_a_key_for_a_flight_that_is_not_there(client):
    bodies = [{"about": "live"}, {"about": "live", "trip_id": "a" * 32}, {"about": "other"}]
    codes = [client.post("/v1/agent/runs", json=b).status_code for b in bodies]
    assert codes == [422, 404, 422]
    tid = run(client, "A hotel in Goa from January 18th for 3 nights")[0]["trip_id"]
    r = client.post("/v1/agent/runs", json={"about": "live", "trip_id": tid})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "no_flight")
    assert client.world.credits == 10
