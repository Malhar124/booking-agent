"""Login by a link, the trips of an account, and the limits of each user."""

import asyncio
import json
import re
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta

import httpx
import psycopg
import pytest
import structlog
from pydantic import ValidationError

from agent.api import AgentSettings, TripView
from agent.tests.fixtures import break_, repair, rows
from agent.tests.test_trips import FLIGHT, desk, run
from bench.goals.world import World

LINK = re.compile(r"http://localhost:5174/#login=([\w-]{43})$")
FROM = "x-forwarded-for"  # the header with the network address, as on Vercel
BY_GOOGLE = {"/v1/agent/login/google", "/v1/agent/login/google/done"}
OPEN = {"/v1/agent/login", "/v1/agent/login/confirm", "/healthz"} | BY_GOOGLE


def public(tmp_path, **settings):
    return desk(tmp_path, login="email", **settings)


@pytest.fixture
def client(tmp_path):
    with public(tmp_path) as c:
        yield c


def ask(client, email) -> str:
    """Ask for a link, and read its key where the prototype writes it: in the log."""
    with structlog.testing.capture_logs() as logs:
        assert client.post("/v1/agent/login", json={"email": email}).status_code == 204
    (entry,) = [e for e in logs if e["event"] == "login_link"]
    assert email not in str(logs)
    return LINK.match(entry["link"])[1]


def confirm(client, token):
    return client.post("/v1/agent/login/confirm", json={"token": token})


def log_in(client, email) -> dict[str, str]:
    """The header of a browser that is logged in. The client itself stays logged out."""
    r = confirm(client, ask(client, email))
    assert r.status_code == 200 and r.json() == {"email": email.strip().lower()}
    client.cookies.clear()
    return {"Cookie": r.headers["set-cookie"].split(";")[0]}


def test_only_the_owner_can_read_change_or_delete_a_trip(client):
    ann, bob = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")
    tid = run(client, FLIGHT, headers=ann)[0]["trip_id"]
    trip, runs = f"/v1/agent/trips/{tid}", "/v1/agent/runs"
    before = client.get(trip, headers=ann).json()
    edit = {"field": "nights", "value": 9}
    for who, status in ((bob, 404), ({}, 401)):
        assert client.get(trip, headers=who).status_code == status
        assert client.patch(trip, json=edit, headers=who).status_code == status
        for body in ({"message": "in May"}, {}, {"about": "live"}, {"about": "sellers"}):
            r = client.post(runs, json={"trip_id": tid} | body, headers=who)
            assert r.status_code == status, body
    # A delete says nothing about the trip of another user, and the trip stays.
    assert client.delete(f"/v1/agent/sessions/{tid}", headers=bob).status_code == 204
    assert client.get(trip, headers=ann).json() == before
    assert client.patch(trip, json=edit, headers=ann).json()["trip"]["nights"]["value"] == 9


def test_each_path_of_the_api_needs_a_login(client):
    """Also a path that somebody adds later."""
    seen = 0
    for route in client.app.routes:  # also one that the description of the API does not show
        path = route.path
        if path in OPEN:
            continue
        for method in route.methods:
            url = path.replace("{run_id}", "1").replace("{tid}", "0" * 32)
            url = url.replace("{sid}", "0" * 32).replace("{bid}", "0" * 32)
            r = client.request(method, url, json={})
            assert r.status_code == 401 and r.json()["detail"]["code"] == "no_login", path
            seen += 1
    assert seen >= 17


def test_a_link_works_once_and_only_for_15_minutes(client, tmp_path):
    token = ask(client, "ann@example.com")
    assert confirm(client, token).status_code == 200
    again = confirm(client, token)
    assert again.status_code == 401 and again.json()["detail"]["code"] == "old_link"
    late = ask(client, "ann@example.com")
    rows(tmp_path, "UPDATE links SET expires = '2020-01-01T00:00:00+00:00'")
    assert confirm(client, late).status_code == 401
    assert confirm(client, "x" * 43).status_code == 401
    assert confirm(client, "x").status_code == 422


def test_the_cookie_is_hidden_from_scripts_and_the_database_has_no_key(client, tmp_path):
    token = ask(client, "ann@example.com")
    waiting = rows(tmp_path, "SELECT * FROM links")
    set_cookie = confirm(client, token).headers["set-cookie"]
    key = set_cookie.split(";")[0].split("=", 1)[1]
    assert "HttpOnly" in set_cookie and "samesite=strict" in set_cookie.lower()
    assert token not in str(waiting) and key not in str(rows(tmp_path, "SELECT * FROM browsers"))


def test_an_old_or_wrong_cookie_is_no_login(client, tmp_path):
    ann = log_in(client, "ann@example.com")
    assert client.get("/v1/agent/me", headers=ann).json() == {"email": "ann@example.com"}
    assert client.get("/v1/agent/me", headers={"Cookie": "desk=x"}).status_code == 401
    rows(tmp_path, "UPDATE browsers SET expires = '2020-01-01T00:00:00+00:00'")
    assert client.get("/v1/agent/me", headers=ann).status_code == 401


def test_log_out_ends_this_browser_only(client):
    one, two = log_in(client, "ann@example.com"), log_in(client, "ann@example.com")
    assert client.post("/v1/agent/logout", headers=one).status_code == 204
    assert client.get("/v1/agent/me", headers=one).status_code == 401
    assert client.get("/v1/agent/me", headers=two).status_code == 200


def test_log_out_everywhere_ends_each_browser_of_this_user_only(client):
    one, two = log_in(client, "ann@example.com"), log_in(client, "ann@example.com")
    bob = log_in(client, "bob@example.com")
    out = client.post("/v1/agent/logout", params={"everywhere": True}, headers=one)
    assert out.status_code == 204
    assert [client.get("/v1/agent/me", headers=who).status_code for who in (one, two, bob)] == [
        401,
        401,
        200,
    ]


def test_a_login_ends_after_7_days_with_no_use_and_always_after_30(client, tmp_path, monkeypatch):
    now = [datetime.now(UTC)]

    def later(**time):
        return (now[0] + timedelta(**time)).isoformat()

    monkeypatch.setattr("agent.accounts._in", later)
    used, idle = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")

    def after(days, who):
        now[0] += timedelta(days=days)
        return client.get("/v1/agent/me", headers=who).status_code

    assert [after(6, used) for _ in range(4)] == [200] * 4  # day 24
    assert after(0, idle) == 401
    assert [after(5, used), after(2, used)] == [200, 401]  # day 29 and day 31
    # A login from before this rule has one date only. It goes on, and gets the rule too.
    old = log_in(client, "carl@example.com")
    rows(tmp_path, "UPDATE browsers SET expires = ?", later(days=20))
    assert [after(1, old), after(6, old), after(8, old)] == [200, 200, 401]


def test_the_trips_of_an_account_are_there_on_another_browser(client):
    ann, bob = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")
    first = run(client, FLIGHT, headers=ann)[0]["trip_id"]
    second = run(client, "Mumbai to Goa on January 20th", headers=ann)[0]["trip_id"]
    phone = log_in(client, " Ann@Example.com ")  # the same address
    trips = client.get("/v1/agent/trips", headers=phone).json()["trips"]
    assert [t["trip_id"] for t in trips] == [second, first]
    assert trips[1]["trip"]["origin"]["value"] == "Delhi"
    assert set(trips[0]) == {"trip_id", "trip", "updated", "said"}  # no offers and no plan
    assert client.get("/v1/agent/trips", headers=bob).json() == {"trips": [], "more": False}


def test_the_history_comes_in_pages_and_says_how_each_chat_began(client, monkeypatch):
    monkeypatch.setattr("agent.api.PAGE", 2)
    ann, bob = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")
    said = [FLIGHT, "Mumbai to Goa on January 20th", "Pune to Delhi on January 21st"]
    ids = [run(client, text, headers=ann)[0]["trip_id"] for text in said]
    run(client, "Delhi to Goa on January 22nd", headers=bob)
    run(client, "under 6,000 rupees", ids[0], headers=ann)  # the oldest chat is now the newest

    def page(headers, **before):
        r = client.get("/v1/agent/trips", params=before, headers=headers).json()
        return [(t["trip_id"], t["said"]) for t in r["trips"]], r["more"], r["trips"][-1]["updated"]

    first, more, last = page(ann)
    assert first == [(ids[0], said[0]), (ids[2], said[2])] and more
    second, more, _ = page(ann, before=last)
    assert second == [(ids[1], said[1])] and not more


@pytest.mark.parametrize("before", ["", "yesterday", "2027-01-01", "' OR 1=1 --"])
def test_a_page_starts_only_at_a_time_of_the_list(client, before):
    ann = log_in(client, "ann@example.com")
    r = client.get("/v1/agent/trips", params={"before": before}, headers=ann)
    assert r.status_code == 422


def test_a_deleted_account_leaves_nothing_of_the_user(client, tmp_path):
    ann, bob = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")
    run(client, FLIGHT, headers=ann)
    kept = run(client, FLIGHT, headers=bob)[0]["trip_id"]
    ask(client, "ann@example.com")  # a link that waits
    assert client.delete("/v1/agent/me", headers=ann).status_code == 204
    assert client.get("/v1/agent/me", headers=ann).status_code == 401
    assert rows(tmp_path, "SELECT email FROM users") == [("bob@example.com",)]
    assert rows(tmp_path, "SELECT * FROM links") == []
    for table, column in (("sessions", "id"), ("turns", "session_id"), ("facts", "trip_id")):
        assert rows(tmp_path, f"SELECT DISTINCT {column} FROM {table}") == [(kept,)], table
    assert b"ann@example.com" not in b"".join(p.read_bytes() for p in tmp_path.iterdir())


def test_a_user_can_take_all_of_their_data_away(client):
    ann, bob = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")
    ids = [run(client, FLIGHT, headers=ann)[0]["trip_id"] for _ in range(2)]
    run(client, "Mumbai to Goa on January 20th", headers=bob)
    r = client.get("/v1/agent/me/data", headers=ann)
    assert r.headers["content-disposition"] == 'attachment; filename="bookingdesk.json"'
    data = r.json()
    assert data["email"] == "ann@example.com" and [t["trip_id"] for t in data["trips"]] == ids
    assert data["trips"][0] == client.get(f"/v1/agent/trips/{ids[0]}", headers=ann).json()
    assert "Mumbai" not in r.text and "bob@" not in r.text
    carl = client.get("/v1/agent/me/data", headers=log_in(client, "carl@example.com")).json()
    assert carl == {"email": "carl@example.com", "trips": [], "bookings": []}


def test_a_trip_that_goes_while_the_file_is_written_does_not_break_it(client, tmp_path):
    ann = log_in(client, "ann@example.com")
    ids = [run(client, FLIGHT, headers=ann)[0]["trip_id"] for _ in range(3)]
    dump = TripView.model_dump_json

    def gone(view):
        rows(tmp_path, "DELETE FROM sessions WHERE id = ?", ids[1])
        return dump(view)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(TripView, "model_dump_json", gone)
        data = client.get("/v1/agent/me/data", headers=ann).json()
    assert [t["trip_id"] for t in data["trips"]] == [ids[0], ids[2]]


def test_an_account_goes_with_all_its_trips_or_not_at_all(client, tmp_path):
    ann = log_in(client, "ann@example.com")
    run(client, FLIGHT, headers=ann)
    break_(tmp_path, "DELETE", "facts")
    with pytest.raises((sqlite3.IntegrityError, psycopg.IntegrityError)):
        client.delete("/v1/agent/me", headers=ann)
    assert len(client.get("/v1/agent/trips", headers=ann).json()["trips"]) == 1
    repair(tmp_path, "facts")
    assert client.delete("/v1/agent/me", headers=ann).status_code == 204
    assert client.get("/v1/agent/me", headers=ann).status_code == 401


def test_a_search_that_works_brings_no_deleted_account_back(tmp_path):
    world, asked = World(), threading.Event()

    async def slow(request):
        if request.url.path.endswith("/google/hotels"):
            asked.set()
            await asyncio.sleep(60)
        return world.answer(request)

    with desk(tmp_path, httpx.MockTransport(slow), login="email") as client:
        ann, events = log_in(client, "ann@example.com"), []
        search = threading.Thread(
            target=lambda: events.extend(run(client, FLIGHT + ", with a hotel", headers=ann)),
            daemon=True,
        )
        search.start()
        assert asked.wait(5)
        assert client.delete("/v1/agent/me", headers=ann).status_code == 204
        search.join(5)
        assert events[-1]["code"] == "session_not_found"
        for table in ("users", "browsers", "sessions", "turns", "facts"):
            assert rows(tmp_path, f"SELECT * FROM {table}") == [], table


def test_an_account_that_nobody_uses_is_forgotten(client, tmp_path):
    log_in(client, "ann@example.com")
    bob = log_in(client, "bob@example.com")
    ask(client, "carl@example.com")
    old = "'2020-01-01T00:00:00+00:00'"
    rows(tmp_path, f"UPDATE links SET expires = {old}")
    ann = "(SELECT id FROM users WHERE email = 'ann@example.com')"
    rows(tmp_path, f'UPDATE browsers SET expires = {old} WHERE "user" = {ann}')
    run(client, FLIGHT, headers=bob)  # each new run cleans
    assert rows(tmp_path, "SELECT email FROM users") == [("bob@example.com",)]
    assert rows(tmp_path, "SELECT * FROM links") == []


def test_one_address_gets_five_links_a_day(client):
    for _ in range(5):
        ask(client, "ann@example.com")
    r = client.post("/v1/agent/login", json={"email": "ANN@example.com"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many_links"
    ask(client, "bob@example.com")


def test_nobody_uses_up_the_links_of_another_person(tmp_path):
    with public(tmp_path, address_header=FROM) as client:

        def ask_from(address, email="ann@example.com"):
            where = {FROM: address}
            return client.post("/v1/agent/login", json={"email": email}, headers=where).status_code

        assert [ask_from("203.0.113.7") for _ in range(6)] == [204] * 5 + [429]
        assert ask_from("198.51.100.4") == 204  # Ann herself, at home
        many = [ask_from("203.0.113.7", f"p{n}@example.com") for n in range(16)]
        assert many == [204] * 15 + [429]  # one computer that writes to all addresses


def test_with_no_login_each_network_address_has_limits(tmp_path, monkeypatch):
    day = [date(2027, 1, 19)]
    monkeypatch.setattr("agent.api.india_today", lambda: day[0])
    hotel = "A hotel in Goa from January 18th for 3 nights"
    limits = {"user_daily_messages": 2, "user_daily_credits": 10}
    with desk(tmp_path, address_header=FROM, **limits) as client:
        client.app.state.travel.spend = client.app.state.spend  # the test brings its own Travel

        def send(address, message=hotel):
            where = {FROM: address} if address else {}
            r = client.post("/v1/agent/runs", json={"message": message}, headers=where)
            return r.status_code, "no searches left" in r.text

        assert send("203.0.113.7") == (200, False)
        assert send("203.0.113.7", hotel.replace("Goa", "Jaipur")) == (200, True)
        assert send("203.0.113.7") == (429, False)
        # Our own web server writes the last address, and a visitor can write the ones before it
        assert send("192.0.2.1, 203.0.113.7") == (429, False)
        assert send("198.51.100.4", hotel.replace("Goa", "Jaipur")) == (200, False)
        # One home has a whole /64 of IPv6 addresses
        home = [send(f"2001:db8::{n}", "Goa")[0] for n in (1, 2, 3)]
        assert home == [200, 200, 429]
        for this_computer in ("127.0.0.1", "::1", ""):
            assert [send(this_computer, "Goa")[0] for _ in range(3)] == [200] * 3
        seen = [what for (what,) in rows(tmp_path, "SELECT what FROM used")]
        assert not any("203.0" in what or "2001" in what for what in seen)
        # The next day only the total of the month is still there
        day[0] = date(2027, 1, 20)
        assert send("203.0.113.7", "Goa") == (200, False)
        old = rows(tmp_path, "SELECT what FROM used WHERE day = '2027-01-19'")
        assert old == [("credits",)]


@pytest.mark.parametrize("email", ["", "ann", "a b@example.com", "a@b.c\nBcc: x@y.z", "a@b@c.de"])
def test_a_wrong_address_is_refused(client, email):
    assert client.post("/v1/agent/login", json={"email": email}).status_code == 422


def test_each_user_has_a_number_of_paid_credits_a_day(tmp_path):
    """One hotel search costs 10. The limit of the app has room for both users."""
    hotel = "A hotel in Goa from January 18th for 3 nights"
    other = "A hotel in Jaipur from January 18th for 3 nights"
    with public(tmp_path, user_daily_credits=10) as client:
        client.app.state.travel.spend = client.app.state.spend  # the test brings its own Travel
        ann, bob = log_in(client, "ann@example.com"), log_in(client, "bob@example.com")
        assert run(client, hotel, headers=ann)[-1]["plan"]["hotel"]
        refused = run(client, other, headers=ann)[-1]["plan"]
        assert refused["hotel"] is None and "no searches left" in json.dumps(refused)
        assert run(client, other, headers=bob)[-1]["plan"]["hotel"]
    used = dict(rows(tmp_path, "SELECT what, n FROM used WHERE what LIKE 'credits%'"))
    assert used.pop("credits") == 20 and list(used.values()) == [10, 10]


def test_with_no_login_there_is_no_account(tmp_path):
    with desk(tmp_path) as client:
        assert client.get("/healthz").json()["login"] == "off"
        body = {"email": "ann@example.com"}
        assert client.post("/v1/agent/login", json=body).status_code == 404
        assert client.get("/v1/agent/me").status_code == 404
        assert client.delete("/v1/agent/me").status_code == 404


@pytest.mark.parametrize(
    "wrong",
    [
        {"public_url": "https://desk.example.com"},  # the link would only go to the log
        {"user_header": "x-desk-user"},  # two ways to name the user
        {"planner": "classic"},
    ],
)
def test_a_login_that_cannot_work_stops_the_start(wrong):
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, login="email", **wrong)
