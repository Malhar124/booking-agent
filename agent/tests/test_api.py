import asyncio
import gc
import json
import os
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import structlog
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agent.api import AgentSettings, create_app
from agent.core import Gate
from agent.dates import india_today
from agent.llm import Reply
from agent.tests.fixtures import DATASET, TRAVEL_DATASET, FakeGate, FakeGemma, break_, rows

FIND = {"cuisine": "Italian", "city": "San Jose"}


TABLES = ("sessions", "turns")


def desk(tmp_path, **settings) -> TestClient:
    gate = FakeGate({"Italian in San Jose": FIND, "at 7 pm": {"time": "7 pm"}})
    gemma = FakeGemma(*[Reply("Hi!", 1)] * 9)
    settings = {
        "planner": "classic",
        "topics": ["restaurant", "hotel", "flight"],
    } | settings  # the sample restaurants
    cfg = AgentSettings(_env_file=None, agent_db_path=tmp_path / "agent.db", **settings)
    client = TestClient(create_app(cfg, DATASET, gate, gemma), base_url="http://localhost")
    client.path = tmp_path
    return client


@pytest.fixture
def client(tmp_path):
    with desk(tmp_path) as c:
        yield c


@pytest.fixture
def on_file(tmp_path, monkeypatch):
    """The database is a file, also in a run of the tests on Postgres."""
    monkeypatch.setenv("DATABASE_URL", "")
    with desk(tmp_path) as c:
        yield c


def chat(client, message, session_id=None) -> list[dict]:
    body = {"message": message, "session_id": session_id}
    with client.stream("POST", "/v1/agent/chat", json=body) as r:
        assert r.status_code == 200
        text = "".join(r.iter_text())
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


def test_a_chat_books_only_after_confirm_and_the_session_keeps_it(client):
    events = chat(client, "Italian in San Jose")
    assert [e.get("step") for e in events[:-1]] == ["route", "extract", "plan", "tool"]
    sid = events[-1]["session_id"]
    assert events[-1]["state"]["results"][0]["restaurant_name"] == "Il Forno"

    asked = client.post(f"/v1/agent/sessions/{sid}/select", json={"index": 0}).json()
    assert "time" in asked[-1]["text"]
    assert chat(client, "at 7 pm", sid)[-1]["state"]["pending"]["intent"] == "ReserveRestaurant"
    assert client.get(f"/v1/agent/sessions/{sid}").json()["state"]["bookings"] == []

    done = client.post(f"/v1/agent/sessions/{sid}/confirm", json={"accept": True}).json()
    assert done[-1]["text"].startswith("Booked.")
    session = client.get(f"/v1/agent/sessions/{sid}").json()
    assert session["state"]["bookings"][0]["args"]["restaurant_name"] == "Il Forno"
    assert len(session["state"]["history"]) == 8  # four user steps, four replies


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("POST", "/v1/agent/chat", {"message": "   "}, 422),
        ("POST", "/v1/agent/chat", {"message": "hi", "session_id": "../x"}, 422),
        ("POST", "/v1/agent/chat", {"message": "hi", "session_id": "0" * 32}, 404),
        ("GET", f"/v1/agent/sessions/{'0' * 32}", None, 404),
        ("POST", f"/v1/agent/sessions/{'0' * 32}/confirm", {"accept": True}, 404),
    ],
)
def test_bad_input_and_unknown_sessions_are_rejected(client, method, path, body, status):
    assert client.request(method, path, json=body).status_code == status


def test_choosing_an_option_that_was_not_shown_is_a_conflict(client):
    sid = chat(client, "hello")[-1]["session_id"]
    r = client.post(f"/v1/agent/sessions/{sid}/select", json={"index": 0})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_such_option"


def test_healthz_names_the_planner_and_the_travel_searches(client):
    health = {"status": "ok", "writer": "rules", "flights": "link", "hotels": "link"}
    health |= {"model": "ok", "planner": "classic", "login": "off", "contact": "", "keep_days": 30}
    health["login_url"] = ""
    health["database"] = "postgres" if os.environ["DATABASE_URL"] else "sqlite"
    assert client.get("/healthz").json() == health


def test_the_contact_address_is_an_address_or_nothing(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "")
    assert AgentSettings(_env_file=None).contact_email == ""
    monkeypatch.setenv("CONTACT_EMAIL", "help@example.com")
    assert AgentSettings(_env_file=None).contact_email == "help@example.com"
    monkeypatch.setenv("CONTACT_EMAIL", "help at example.com")
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None)


def test_an_old_setting_for_dollars_changes_nothing(tmp_path, monkeypatch):
    """The page and the plans say rupees, so the prices must be in rupees."""
    monkeypatch.setenv("CURRENCY", "USD")
    settings = AgentSettings(_env_file=None, agent_db_path=tmp_path / "agent.db")
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        assert client.app.state.travel.currency == "INR"


def refuse(_):
    raise httpx.ConnectError("refused")


@pytest.mark.parametrize(
    ("gateway", "model"),
    [
        (lambda _: httpx.Response(200, json={"gateway": "ok", "worker": "ok"}), "ok"),
        (lambda _: httpx.Response(200, json={"gateway": "ok", "worker": "down"}), "down"),
        (lambda _: httpx.Response(200, text="<html>"), "down"),
        (refuse, "down"),
    ],
)
def test_healthz_says_if_the_model_can_answer(tmp_path, gateway, model):
    settings = AgentSettings(_env_file=None, planner="classic", agent_db_path=tmp_path / "agent.db")
    gate = Gate("http://gateway", httpx.MockTransport(gateway))
    app = create_app(settings, DATASET, gate, FakeGemma())
    with TestClient(app, base_url="http://localhost") as c:
        r = c.get("/healthz")
    assert r.status_code == 200 and r.json()["model"] == model


@pytest.mark.parametrize(
    ("keys", "flights"),
    [
        ({"hasdata_api_key": "h"}, "hasdata"),
        ({"hasdata_api_key": "h", "travelpayouts_token": "t"}, "travelpayouts"),
    ],
)
def test_healthz_names_the_first_source_of_flights(tmp_path, keys, flights):
    settings = AgentSettings(
        _env_file=None, planner="classic", agent_db_path=tmp_path / "agent.db", **keys
    )
    app = create_app(settings, DATASET, FakeGate({}), FakeGemma())
    with TestClient(app, base_url="http://localhost") as c:
        assert c.get("/healthz").json()["flights"] == flights


def test_the_gateway_gets_the_id_of_the_chat_request(tmp_path):
    seen = []

    def gateway(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["x-request-id"])
        return httpx.Response(200, json={"valid": True, "output": {"domain": "other"}})

    settings = AgentSettings(_env_file=None, planner="classic", agent_db_path=tmp_path / "agent.db")
    gate = Gate("http://gateway", httpx.MockTransport(gateway))
    app = create_app(settings, DATASET, gate, FakeGemma(Reply("Hi!", 1)))
    with TestClient(app, base_url="http://localhost") as c:
        r = c.post("/v1/agent/chat", json={"message": "hello"})
    assert seen == [r.headers["x-request-id"]]


def broken_for(client, message):
    """The second write of a save fails for this message."""
    break_(client.path, "INSERT", "turns", f"NEW.input = '{message}'")


def count(client, table):
    return rows(client.path, f"SELECT count(*) FROM {table}")[0][0]


def test_a_turn_that_cannot_be_saved_gives_an_error_and_no_reply(client):
    broken_for(client, "hello")
    events = chat(client, "hello")
    assert events[-1]["code"] == "agent_error"
    assert "reply" not in [e.get("type") for e in events]


def test_a_failed_save_leaves_nothing_for_the_next_one_to_commit(client):
    broken_for(client, "hello")
    chat(client, "hello")
    chat(client, "Italian in San Jose")
    assert (count(client, "sessions"), count(client, "turns")) == (1, 1)


def test_the_reply_comes_after_the_save(client):
    with client.stream("POST", "/v1/agent/chat", json={"message": "hello"}) as r:
        for line in r.iter_lines():
            if line.startswith("data:") and '"reply"' in line:
                assert count(client, "sessions") == 1


def test_a_program_that_reads_the_file_does_not_stop_a_save(on_file):
    client = on_file
    sid = chat(client, "Italian in San Jose")[-1]["session_id"]
    with sqlite3.connect(client.path / "agent.db") as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM sessions").fetchone()
        r = client.post(f"/v1/agent/sessions/{sid}/select", json={"index": 0})
    assert r.status_code == 200


def test_a_deleted_conversation_leaves_nothing_in_the_files(on_file):
    client = on_file

    def in_files(text):
        return any(text in f.read_bytes() for f in client.path.iterdir())

    sid = chat(client, "Italian in San Jose")[-1]["session_id"]
    other = chat(client, "hello")[-1]["session_id"]
    assert in_files(b"San Jose")
    assert client.delete(f"/v1/agent/sessions/{sid}").status_code == 204
    assert not in_files(b"San Jose") and in_files(b"hello")
    assert client.delete(f"/v1/agent/sessions/{sid}").status_code == 204  # sent again
    assert client.get(f"/v1/agent/sessions/{sid}").status_code == 404
    assert client.get(f"/v1/agent/sessions/{other}").status_code == 200
    assert (count(client, "sessions"), count(client, "turns")) == (1, 1)


def test_conversations_are_deleted_after_the_time_limit(tmp_path):
    def age(days):
        then = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        rows(tmp_path, "UPDATE sessions SET updated = ?", then)

    with desk(tmp_path, keep_days=30) as client:
        chat(client, "old")
        age(29)
        chat(client, "new")
        assert (count(client, "sessions"), count(client, "turns")) == (2, 2)
        age(31)
        chat(client, "newer")  # a save also deletes
        assert (count(client, "sessions"), count(client, "turns")) == (1, 1)
        age(31)
    with desk(tmp_path, keep_days=30) as client:  # a start also deletes
        assert (count(client, "sessions"), count(client, "turns")) == (0, 0)


async def test_a_message_that_waits_while_its_session_is_deleted_gives_an_error(tmp_path):
    started, go = asyncio.Event(), asyncio.Event()

    class SlowGate(FakeGate):
        async def json(self, prompt, schema, max_tokens):
            if "slow" in prompt:
                started.set()
                await go.wait()
            return await super().json(prompt, schema, max_tokens)

    settings = AgentSettings(_env_file=None, planner="classic", agent_db_path=tmp_path / "agent.db")
    app = create_app(settings, DATASET, SlowGate({}), FakeGemma(*[Reply("Hi!", 1)] * 4))
    async with app.router.lifespan_context(app):
        web = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=web, base_url="http://localhost") as http:
            r = await http.post("/v1/agent/chat", json={"message": "one"})
            sid = re.search(r'"session_id": "(\w+)"', r.text)[1]

            def say(text):
                body = {"message": text, "session_id": sid}
                return asyncio.create_task(http.post("/v1/agent/chat", json=body))

            slow = say("slow")
            await started.wait()
            delete = asyncio.create_task(http.delete(f"/v1/agent/sessions/{sid}"))
            await asyncio.sleep(0.02)
            late = say("late")
            await asyncio.sleep(0.02)
            go.set()
            assert '"reply"' in (await slow).text and (await delete).status_code == 204
            assert "session_not_found" in (await late).text
            assert (await http.get(f"/v1/agent/sessions/{sid}")).status_code == 404


def hotel_app(tmp_path, calls, account=None, **settings):
    """An app with a HasData key; `calls` gets every paid request to HasData. `account`: the
    credits of the key, which all servers share."""
    account = account or {"totalCredits": 1000, "availableCredits": 1000}

    def hasdata(request):
        if request.url.path == "/user/me/usage":
            assert request.headers["x-api-key"] == "k"
            return httpx.Response(200, json={"status": "ok", "data": account})
        account["availableCredits"] -= 10
        calls.append(request.url.params["q"])
        return httpx.Response(200, json={"properties": [{"name": "Bahia", "type": "hotel"}]})

    stay = {"check_in_date": "March 10th", "number_of_days": "3"}
    cities = ("Boston", "Chicago", "Denver", "Austin")
    said = {f"{c} March 10th 3 nights": stay | {"destination": c} for c in cities}
    cfg = AgentSettings(
        _env_file=None,
        planner="classic",
        agent_db_path=tmp_path / "agent.db",
        hasdata_api_key="k",
        **settings,
    )
    app = create_app(cfg, TRAVEL_DATASET, FakeGate(said, domain="hotel"), FakeGemma())
    client = TestClient(app, base_url="http://localhost")

    def ask(city):
        app.state.travel.transport = httpx.MockTransport(hasdata)
        return chat(client, f"{city} March 10th 3 nights")[-1]["text"]

    return client, ask


def test_paid_searches_have_a_daily_limit_that_a_restart_does_not_reset(tmp_path):
    calls: list[str] = []
    client, ask = hotel_app(tmp_path, calls, hasdata_daily_credits=20)
    with client:
        assert "Bahia" in ask("Boston") and "Bahia" in ask("Chicago")
        assert "no searches left for today" in ask("Denver")
    client, ask = hotel_app(tmp_path, calls, hasdata_daily_credits=20)
    with client:
        assert "no searches left for today" in ask("Denver")
        rows(tmp_path, "UPDATE used SET day = '2026-01-01'")  # a day goes by
        assert "Bahia" in ask("Denver")
    assert calls == ["Boston", "Chicago", "Denver"]
    assert rows(tmp_path, "SELECT count(*) FROM used") == [(1,)]  # no old days


def test_a_paid_answer_is_there_on_another_server_and_after_a_restart(tmp_path):
    calls: list[str] = []
    one, ask_one = hotel_app(tmp_path, calls)
    two, ask_two = hotel_app(tmp_path, calls)
    three, ask_three = hotel_app(tmp_path, calls)
    with two:
        with one:
            assert "Bahia" in ask_one("Boston")
        assert "Bahia" in ask_two("Boston") and calls == ["Boston"]
        assert rows(tmp_path, "SELECT sum(n) FROM used") == [(10,)]
        rows(tmp_path, "UPDATE answers SET expires = '2026-01-01T00:00:00+00:00'")
        assert "Bahia" in ask_two("Boston") and calls == ["Boston"] * 2  # prices change
    with three:
        assert "Bahia" in ask_three("Boston") and calls == ["Boston"] * 2


def test_an_old_paid_answer_is_deleted_at_the_start_and_at_the_next_message(tmp_path):
    left, old = "SELECT count(*) FROM answers", "UPDATE answers SET expires = '2026-01-01'"
    client, ask = hotel_app(tmp_path, [])
    with client:
        ask("Boston")
        assert rows(tmp_path, left) == [(1,)]
        rows(tmp_path, old)
        ask("Chicago")
        assert rows(tmp_path, left) == [(1,)]  # Chicago only
        rows(tmp_path, old)
    with hotel_app(tmp_path, [])[0]:
        assert rows(tmp_path, left) == [(0,)]


def test_a_paid_answer_that_cannot_be_saved_still_reaches_the_user(tmp_path):
    calls: list[str] = []
    client, ask = hotel_app(tmp_path, calls)
    with client:
        break_(tmp_path, "INSERT", "answers")
        assert "Bahia" in ask("Boston") and "Bahia" in ask("Boston")
        assert calls == ["Boston"]  # the memory of this server has it
        assert rows(tmp_path, "SELECT count(*) FROM answers") == [(0,)]


def test_a_trip_and_the_credits_use_the_day_in_india(tmp_path, monkeypatch):
    for module in ("api", "plan", "words"):  # each one asks the same clock
        monkeypatch.setattr(f"agent.{module}.india_today", lambda: date(2031, 5, 6))
    calls: list[str] = []
    client, ask = hotel_app(tmp_path, calls)
    with client:
        ask("Boston")
        assert client.app.state.travel.today is india_today
        assert rows(tmp_path, "SELECT DISTINCT day FROM used") == [("2031-05-06",)]


def test_paid_searches_have_a_monthly_limit(tmp_path):
    calls: list[str] = []
    account = {"totalCredits": 1000, "availableCredits": 1000}
    client, ask = hotel_app(tmp_path, calls, account, hasdata_monthly_credits=20)
    with client:
        assert "Bahia" in ask("Boston") and "Bahia" in ask("Chicago")
        rows(tmp_path, "UPDATE used SET day = substr(day, 1, 8) || '01'")  # a day of this month
        assert "no searches left for today or this month" in ask("Denver")
        rows(tmp_path, "UPDATE used SET day = '2026-01-01' WHERE n > 0")  # a month goes by
        account["availableCredits"] = 1000
        assert "Bahia" in ask("Denver")
    assert calls == ["Boston", "Chicago", "Denver"]


def test_the_monthly_limit_holds_for_servers_that_share_no_database(tmp_path):
    """Each instance on Vercel begins with an empty database. HasData counts for all of them."""
    calls: list[str] = []
    account = {"totalCredits": 1000, "availableCredits": 1000}
    for n, city in enumerate(("Boston", "Chicago", "Denver")):
        (tmp_path / str(n)).mkdir()
        client, ask = hotel_app(tmp_path / str(n), calls, account, hasdata_monthly_credits=20)
        with client:
            said = ask(city)
            assert ("no searches left for today or this month" in said) == (city == "Denver")
    assert calls == ["Boston", "Chicago"]


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (httpx.Response(500), "did not answer"),
        (httpx.Response(200, text="<html>"), "did not answer"),
        (httpx.Response(200, json={"status": "ok", "data": {}}), "did not answer"),
        (httpx.Response(200, json=[]), "did not answer"),
        (httpx.Response(401), "refused the key"),
    ],
)
def test_a_paid_search_waits_until_its_cost_is_known_to_fit(tmp_path, answer, why):
    paid: list[str] = []

    def hasdata(request):
        if request.url.path == "/user/me/usage":
            return answer
        paid.append(request.url.path)
        return httpx.Response(200, json={"properties": []})

    client, _ = hotel_app(tmp_path, [])
    with client:
        client.app.state.travel.transport = httpx.MockTransport(hasdata)
        assert why in chat(client, "Boston March 10th 3 nights")[-1]["text"]
        assert rows(tmp_path, "SELECT sum(n) FROM used")[0][0] in (None, 0)
    assert paid == []


def test_requests_for_unknown_sessions_leave_no_lock_in_memory(client):
    def locks():
        gc.collect()
        return sum(isinstance(o, asyncio.Lock) for o in gc.get_objects())

    before = locks()
    for n in range(50):
        client.post(f"/v1/agent/sessions/{n:032x}/confirm", json={"accept": True})
    assert locks() <= before + 1


async def test_two_messages_of_one_session_run_one_after_the_other(tmp_path):
    running = most = 0

    class SlowGate(FakeGate):
        async def json(self, prompt, schema, max_tokens):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.02)
            running -= 1
            return await super().json(prompt, schema, max_tokens)

    settings = AgentSettings(_env_file=None, planner="classic", agent_db_path=tmp_path / "agent.db")
    gemma = FakeGemma(*[Reply("Hi!", 1)] * 4)
    app = create_app(settings, DATASET, SlowGate({}), gemma)
    async with app.router.lifespan_context(app):
        web = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=web, base_url="http://localhost") as http:
            r = await http.post("/v1/agent/chat", json={"message": "one"})
            sid = re.search(r'"session_id": "(\w+)"', r.text)[1]
            body = {"message": "again", "session_id": sid}
            await asyncio.gather(*[http.post("/v1/agent/chat", json=body) for _ in range(3)])
            state = (await http.get(f"/v1/agent/sessions/{sid}")).json()["state"]
    assert most == 1 and len(state["history"]) == 8


async def test_a_failed_save_takes_nothing_from_another_session(tmp_path):
    settings = AgentSettings(_env_file=None, planner="classic", agent_db_path=tmp_path / "agent.db")
    app = create_app(settings, DATASET, FakeGate({}), FakeGemma(*[Reply("Hi!", 1)] * 20))
    async with app.router.lifespan_context(app):
        break_(tmp_path, "INSERT", "turns", "NEW.input = 'bad'")
        web = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=web, base_url="http://localhost") as http:
            chats = [{"message": m} for m in ["good", "bad"] * 10]
            answers = await asyncio.gather(*[http.post("/v1/agent/chat", json=c) for c in chats])
    replied = sum('"reply"' in r.text for r in answers)
    saved = [rows(tmp_path, f"SELECT count(*) FROM {t}")[0][0] for t in TABLES]
    assert replied == 10 and saved == [10, 10]


def test_each_turn_leaves_one_log_line_with_the_time_of_each_step(client):
    with structlog.testing.capture_logs() as logs:
        chat(client, "Italian in San Jose")
    (turn,) = [entry for entry in logs if entry["event"] == "turn"]
    assert list(turn["ms"]) == ["route", "extract", "plan", "tool"]
    assert turn["by"] == "rules" and turn["outcome"] == "FindRestaurants"
    assert "San Jose" not in str(logs)  # the log holds no words of the user


# --- A public address: the web server does the login and names the user ------------------------
ANNA, BEN = {"x-desk-user": "anna"}, {"x-desk-user": "ben"}


def public(tmp_path, **settings) -> TestClient:
    return desk(tmp_path, user_header="x-desk-user", **settings)


def as_user(client, header) -> TestClient:
    client.headers.update(header)
    return client


def test_with_a_login_a_request_with_no_user_is_refused(tmp_path):
    with public(tmp_path) as c:
        sid = "0" * 32
        for method, path, body in [
            ("POST", "/v1/agent/chat", {"message": "hi"}),
            ("GET", f"/v1/agent/sessions/{sid}", None),
            ("DELETE", f"/v1/agent/sessions/{sid}", None),
            ("POST", f"/v1/agent/sessions/{sid}/select", {"index": 0}),
            ("POST", f"/v1/agent/sessions/{sid}/confirm", {"accept": True}),
        ]:
            r = c.request(method, path, json=body)
            assert r.status_code == 401 and r.json()["detail"]["code"] == "no_login", path
        assert c.get("/healthz").status_code == 200  # it says nothing about a user


def test_a_user_cannot_read_change_or_delete_the_conversation_of_another(tmp_path):
    with public(tmp_path) as c:
        c.headers.update(ANNA)
        sid = chat(c, "Italian in San Jose")[-1]["session_id"]
        path = f"/v1/agent/sessions/{sid}"
        assert c.get(path, headers=BEN).status_code == 404
        assert c.post(f"{path}/select", json={"index": 0}, headers=BEN).status_code == 404
        assert c.post(f"{path}/confirm", json={"accept": True}, headers=BEN).status_code == 404
        body = {"message": "at 7 pm", "session_id": sid}
        assert c.post("/v1/agent/chat", json=body, headers=BEN).status_code == 404
        assert c.delete(path, headers=BEN).status_code == 204  # says nothing about the session
        state = c.get(path).json()["state"]
        assert state["results"] and len(state["history"]) == 2


def test_each_user_has_a_number_of_messages_a_day(tmp_path):
    with public(tmp_path, user_daily_messages=2) as c:
        for _ in range(2):
            chat(as_user(c, ANNA), "hello")
        r = c.post("/v1/agent/chat", json={"message": "hello"}, headers=ANNA)
        assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_limit"
        chat(as_user(c, BEN), "hello")


def test_one_user_on_one_computer_has_no_login_and_no_limit(tmp_path):
    with desk(tmp_path, user_daily_messages=1) as c:
        for _ in range(3):
            chat(c, "hello")


def test_a_file_from_before_the_users_opens_and_keeps_its_conversations(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    with desk(tmp_path) as c:
        sid = chat(c, "hello")[-1]["session_id"]
    rows(tmp_path, "ALTER TABLE sessions DROP COLUMN user")
    with desk(tmp_path) as c:
        assert c.get(f"/v1/agent/sessions/{sid}").status_code == 200
        chat(c, "hello", sid)


@pytest.mark.parametrize("wrong", [{"topics": []}, {"topics": ["car"]}, {"region": "IND"}])
def test_a_wrong_setting_stops_the_start(wrong):
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, **wrong)
