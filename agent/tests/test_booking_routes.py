"""The routes of the saved flights, on the recorded prices of bench/goals/world.py. The day is
17 December 2026."""

import json

import pytest
import structlog

from agent.tests.fixtures import rows
from agent.tests.test_accounts import log_in, public
from agent.tests.test_trips import desk

BOOKINGS = "/v1/agent/bookings"
TICKET = {
    "origin": "Delhi",
    "destination": "Goa",
    "day": "2027-01-18",
    "time": "07:05",
    "back": None,
    "airline": "IndiGo",
    "flight": "6E 2341",
    "price": 20_000,
    "people": 1,
    "booked_on": "2026-12-16",
    "booked_at": "23:59",
    "direct": True,
}


@pytest.fixture
def client(tmp_path):
    with desk(tmp_path) as c:
        yield c


@pytest.fixture
def server(tmp_path):
    with public(tmp_path) as c:
        yield c


def keep(client, headers=None, **changes) -> str:
    r = client.post(BOOKINGS, json=TICKET | changes, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_a_saved_ticket_comes_back_with_its_free_time(client):
    bid = keep(client)
    (row,) = client.get(BOOKINGS).json()["bookings"]
    assert (row["id"], row["booking"]) == (bid, TICKET)
    assert row["guard"]["state"] == "free" and "December 18th at 23:59" in row["guard"]["text"]


def test_the_next_flight_is_first(client):
    keep(client, day="2027-03-01")
    keep(client, day="2027-01-05")
    days = [b["booking"]["day"] for b in client.get(BOOKINGS).json()["bookings"]]
    assert days == ["2027-01-05", "2027-03-01"]


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"origin": "Atlantis"}, "Atlantis"),
        ({"destination": "New York"}, "New York"),
        ({"destination": "Gurgaon"}, "the same"),
        ({"booked_on": "2026-12-18"}, "after now"),
        ({"day": "2026-12-15"}, "already left"),
        ({"day": "2026-12-16", "time": "00:01"}, "already left"),
        ({"day": "2028-01-18"}, "more than a year"),
        ({"back": "2027-01-17"}, "before the first flight"),
    ],
)
def test_a_wrong_ticket_says_why_and_is_not_kept(client, changes, words):
    r = client.post(BOOKINGS, json=TICKET | changes)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "refused")
    assert words in r.json()["detail"]["message"]
    assert client.get(BOOKINGS).json() == {"bookings": []}


@pytest.mark.parametrize(
    "changes",
    [
        {"price": 0},
        {"price": 10**9},
        {"people": 10},
        {"time": "25:00"},
        {"airline": "x" * 41},
        {"airline": "<b>\n"},
        {"direct": None},
        {"pnr": "ABC123"},  # it is not kept, so it is not taken
        {"user": "bob"},
    ],
)
def test_the_server_checks_each_field(client, changes):
    assert client.post(BOOKINGS, json=TICKET | changes).status_code == 422


def test_only_the_owner_can_read_check_or_delete_a_booking(server):
    ann, bob = log_in(server, "ann@example.com"), log_in(server, "bob@example.com")
    bid = keep(server, ann)
    assert server.get(BOOKINGS, headers=bob).json() == {"bookings": []}
    assert server.get(f"{BOOKINGS}/{bid}/calendar", headers=bob).status_code == 404
    for live in (True, False):
        r = server.post(f"{BOOKINGS}/{bid}/price", json={"live": live}, headers=bob)
        assert r.status_code == 404
    assert server.world.credits == 0
    # A delete says nothing about the booking of another user, and the booking stays.
    assert server.delete(f"{BOOKINGS}/{bid}", headers=bob).status_code == 204
    assert len(server.get(BOOKINGS, headers=ann).json()["bookings"]) == 1
    assert server.delete(f"{BOOKINGS}/{bid}", headers=ann).status_code == 204
    assert server.get(BOOKINGS, headers=ann).json() == {"bookings": []}


def test_a_pasted_text_is_read_and_not_kept_and_not_logged(client, tmp_path):
    text = "PNR SECRET1 Ms Person, IndiGo 6E 2341, Delhi to Goa, 18 Jan 2027 at 07:05"
    with structlog.testing.capture_logs() as logs:
        found = client.post(f"{BOOKINGS}/read", json={"text": text}).json()
    assert (found["origin"], found["day"], found["time"]) == ("New Delhi", "2027-01-18", "07:05")
    (line,) = [e for e in logs if e["event"] == "ticket_read"]
    assert "price" in line["missing"] and "day" not in line["missing"]
    assert "SECRET1" not in str(logs) + json.dumps(found) and "Goa" not in str(logs)
    assert rows(tmp_path, "SELECT * FROM bookings") == []
    for wrong in ("", "x" * 20_001):
        assert client.post(f"{BOOKINGS}/read", json={"text": wrong}).status_code == 422


def test_the_free_check_costs_no_credit_and_the_live_one_costs_15(client):
    bid = keep(client)
    free = client.post(f"{BOOKINGS}/{bid}/price", json={}).json()
    assert client.world.credits == 0 and free["offer"]["source"] == "Aviasales"
    live = client.post(f"{BOOKINGS}/{bid}/price", json={"live": True}).json()
    assert client.world.credits == 15 and live["offer"]["source"] == "Google Flights"
    assert live["offer"]["price"] < 20_000 and len(live["steps"]) == 3


def test_a_return_ticket_is_compared_with_both_ways(client):
    bid = keep(client, back="2027-01-21", people=2, price=90_000)
    found = client.post(f"{BOOKINGS}/{bid}/price", json={"live": True}).json()
    assert "for 2 people, both ways" in found["text"]
    assert (found["offer"]["nights"], found["offer"]["people"]) == (3, 2)


def test_a_live_check_ends_at_the_limit_of_the_credits(tmp_path):
    with desk(tmp_path, hasdata_daily_credits=15) as client:
        client.app.state.travel.spend = client.app.state.spend
        first, second = keep(client), keep(client, day="2027-01-19")
        ask = {"live": True}
        assert client.post(f"{BOOKINGS}/{first}/price", json=ask).json()["offer"]
        found = client.post(f"{BOOKINGS}/{second}/price", json=ask).json()
        assert "no searches left" in found["text"] and found["offer"] is None
        assert client.world.credits == 15


def test_a_flight_that_left_is_last_and_costs_no_search(client, tmp_path):
    left = keep(client)
    rows(tmp_path, "UPDATE bookings SET booking = replace(booking, '2027-01-18', '2026-12-16')")
    keep(client, day="2027-03-01")
    found = client.get(BOOKINGS).json()["bookings"]
    assert [b["guard"]["state"] for b in found] == ["free", "left"]
    r = client.post(f"{BOOKINGS}/{left}/price", json={"live": True})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "left")
    assert client.world.credits == 0


def test_the_calendar_is_a_file(client):
    r = client.get(f"{BOOKINGS}/{keep(client)}/calendar")
    assert r.headers["content-type"].startswith("text/calendar")
    assert r.headers["content-disposition"] == 'attachment; filename="flight.ics"'
    assert r.text.startswith("BEGIN:VCALENDAR\r\n") and "6E 2341" in r.text


def test_the_file_of_my_data_has_the_bookings_and_the_account_takes_them_along(server, tmp_path):
    ann, bob = log_in(server, "ann@example.com"), log_in(server, "bob@example.com")
    bid, other = keep(server, ann), keep(server, bob)
    mine = server.get("/v1/agent/me/data", headers=ann).json()
    assert mine["bookings"] == [{"id": bid, "booking": TICKET}] and mine["trips"] == []
    assert server.delete("/v1/agent/me", headers=ann).status_code == 204
    assert rows(tmp_path, "SELECT id FROM bookings") == [(other,)]


def test_a_booking_goes_30_days_after_its_last_flight(client, tmp_path):
    old, kept = keep(client), keep(client)
    rows(tmp_path, "UPDATE bookings SET last_day = '2026-11-16' WHERE id = ?", old)
    rows(tmp_path, "UPDATE bookings SET last_day = '2026-11-17' WHERE id = ?", kept)
    new = keep(client)
    assert {bid for (bid,) in rows(tmp_path, "SELECT id FROM bookings")} == {kept, new}


def test_the_messages_of_a_day_have_a_limit_here_too(tmp_path):
    with public(tmp_path, user_daily_messages=2) as server:
        ann = log_in(server, "ann@example.com")
        bid = keep(server, ann)
        assert server.post(f"{BOOKINGS}/{bid}/price", json={}, headers=ann).status_code == 200
        assert server.post(BOOKINGS, json=TICKET, headers=ann).status_code == 429
