"""What a hostile client sends: too much, something unknown, from another website, or at the wrong
moment. Who can read what is in test_accounts.py."""

import json
import time
from datetime import date

import pytest
import structlog

from agent.api import Running
from agent.money import digits
from agent.tests.fixtures import rows
from agent.tests.test_accounts import log_in, public
from agent.tests.test_trips import FLIGHT, desk, run
from agent.trip import Trip, understand

RUNS = "/v1/agent/runs"


@pytest.fixture
def client(tmp_path):
    with desk(tmp_path) as c:
        yield c


@pytest.fixture
def server(tmp_path):
    with public(tmp_path) as c:
        yield c


def test_a_long_list_is_refused_and_a_name_is_saved_once(client):
    trip = f"/v1/agent/trips/{run(client, FLIGHT)[0]['trip_id']}"
    for field in ("airlines", "prefer"):
        body = {"field": field, "value": ["IndiGo"] * (51)}
        assert client.patch(trip, json=body).status_code == 422
    names = ["IndiGo", "indigo", "Air India", "IndiGo"]
    saved = client.patch(trip, json={"field": "airlines", "value": names}).json()["trip"]
    assert saved["avoid"]["airlines"]["value"] == "IndiGo, Air India"


def test_a_request_has_a_largest_size(client):
    big = json.dumps({"message": "hi", "x": "x" * 70_000}).encode()
    kind = {"content-type": "application/json"}
    assert client.post(RUNS, content=big, headers=kind).status_code == 413
    # With no content-length: the size is known only when it is all there
    parts = (big[n : n + 9_000] for n in range(0, len(big), 9_000))
    assert client.post(RUNS, content=parts, headers=kind).status_code == 413


def test_an_error_does_not_send_the_input_back(client):
    r = client.post(RUNS, json={"message": "hush" * 501})
    assert r.status_code == 422 and "hush" not in r.text
    assert r.json()["detail"][0]["loc"] == ["body", "message"]  # the page shows this
    many = client.post(RUNS, json={"message": "hi"} | {f"x{n}": n for n in range(3_000)})
    assert many.status_code == 422 and len(many.content) < 2_000


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", RUNS, {"message": "hi", "user": "bob"}),
        ("PATCH", f"/v1/agent/trips/{'0' * 32}", {"field": "nights", "value": 2, "user": "bob"}),
        ("POST", "/v1/agent/chat", {"message": "hi", "state": {}}),
        ("POST", f"/v1/agent/sessions/{'0' * 32}/select", {"index": 0, "price": 1}),
        ("POST", f"/v1/agent/sessions/{'0' * 32}/confirm", {"accept": True, "price": 1}),
        ("POST", "/v1/agent/login", {"email": "ann@example.com", "admin": True}),
        ("POST", "/v1/agent/login/confirm", {"token": "x" * 43, "user": "bob"}),
    ],
)
def test_an_unknown_field_is_refused(tmp_path, method, path, body):
    with public(tmp_path) if "login" in path else desk(tmp_path) as c:
        assert c.request(method, path, json=body).status_code == 422


@pytest.mark.parametrize(
    "text",
    [
        *("1" * 2000, "1," * 1000, "under " + "9" * 1990, "1." * 1000, "1 " * 1000),
        *(
            "9" * 1990 + " rs",
            "below 99 " * 222,
            "with a " * 285,
            "monday morning " * 133,
            "friday evening to " * 111,
            "18 january, " * 166,
            "a" + " " * 1998 + "b",
            "delhito " * 75,  # short forms, up to the longest message that has them
            "2+1 " * 150,
            "10k/n " * 100,
            "DELGOI " * 285,
        ),
    ],
    ids=lambda t: t[:8],
)
def test_a_text_of_digits_is_read_in_a_moment(text):
    """All users of one server wait while it reads."""
    began = time.perf_counter()
    understand(text, Trip(), date(2027, 1, 1))
    assert time.perf_counter() - began < 0.5


def test_a_long_number_is_still_one_number():
    assert (
        digits("1,50,000 or 2.5 lakh or 40k, 1.2.5 lakh") == "1,50,000 or 250000 or 40000, 1.250000"
    )


@pytest.mark.parametrize("cookie", [None, "", "x", "x" * 5_000, "x" * 42 + "'"])
def test_a_cookie_that_is_no_key_does_not_reach_the_database(server, monkeypatch, cookie):
    async def no(*_):
        raise AssertionError("asked the database")

    monkeypatch.setattr(server.app.state.db, "execute", no)
    who = {} if cookie is None else {"Cookie": f"desk={cookie}"}
    assert server.get("/v1/agent/me", headers=who).status_code == 401


def test_the_list_of_all_routes_is_not_public(server, client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert server.get(path).status_code == client.get(path).status_code == 404


def test_another_website_can_change_nothing(server):
    """The cookie says SameSite=Strict too. This one works when a browser or a setting does not."""
    ann = log_in(server, "ann@example.com")
    bad = ann | {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"}
    assert server.post("/v1/agent/logout", headers=bad).status_code == 403
    assert server.delete("/v1/agent/me", headers=bad).status_code == 403
    assert server.get("/v1/agent/me", headers=ann).status_code == 200


def test_the_log_shows_refusals_and_logins_and_no_person(tmp_path):
    with public(tmp_path, user_daily_messages=1) as c, structlog.testing.capture_logs() as logs:
        c.get("/v1/agent/me")
        ann = log_in(c, "ann@example.com")
        for _ in range(2):
            c.post(RUNS, json={"message": "Goa"}, headers=ann)
        c.post("/v1/agent/logout", headers=ann)
        c.delete("/v1/agent/me", headers=log_in(c, "ann@example.com"))
    events = [e for e in logs if e["event"] in ("refused", "login", "logout", "account_deleted")]
    assert [(e["event"], e.get("code")) for e in events] == [
        ("refused", "no_login"),
        ("login", None),
        ("refused", "daily_limit"),
        ("logout", None),
        ("login", None),
        ("account_deleted", None),
    ]
    key = ann["Cookie"].split("=")[1]
    assert "ann@example.com" not in str(logs) and key not in str(logs)


def test_a_first_message_brings_no_deleted_account_back(server, tmp_path, monkeypatch):
    """The account goes after the check of the login, and before the first save of the trip."""
    ann = log_in(server, "ann@example.com")

    def gone(*of):
        for table in ("browsers", "users"):
            rows(tmp_path, f"DELETE FROM {table}")
        return Running(*of)

    monkeypatch.setattr("agent.api.Running", gone)
    assert run(server, FLIGHT, headers=ann)[-1]["code"] == "session_not_found"
    for table in ("sessions", "turns", "facts"):
        assert rows(tmp_path, f"SELECT * FROM {table}") == [], table
