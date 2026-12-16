import json

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.api import AgentSettings, create_app
from agent.core import Gate
from agent.llm import Reply
from agent.tests.fixtures import DATASET, FakeGate, FakeGemma

FIND = {"cuisine": "Italian", "city": "San Jose"}


@pytest.fixture
def client(tmp_path):
    gate = FakeGate({"Italian in San Jose": FIND, "at 7 pm": {"time": "7 pm"}})
    gemma = FakeGemma(Reply("", "FindRestaurants", 1), Reply("", "ReserveRestaurant", 1))
    settings = AgentSettings(_env_file=None, agent_db_path=tmp_path / "agent.db")
    app = create_app(settings, DATASET, gate, gemma)
    with TestClient(app, base_url="http://localhost") as c:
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
    health = {"status": "ok", "planner": "rules", "flights": "link", "hotels": "link"}
    assert client.get("/healthz").json() == health


@pytest.mark.parametrize(
    ("keys", "flights"),
    [
        ({"hasdata_api_key": "h"}, "hasdata"),
        ({"hasdata_api_key": "h", "travelpayouts_token": "t"}, "travelpayouts"),
    ],
)
def test_healthz_names_the_first_source_of_flights(tmp_path, keys, flights):
    settings = AgentSettings(_env_file=None, agent_db_path=tmp_path / "agent.db", **keys)
    app = create_app(settings, DATASET, FakeGate({}), FakeGemma())
    with TestClient(app, base_url="http://localhost") as c:
        assert c.get("/healthz").json()["flights"] == flights


def test_the_gateway_gets_the_id_of_the_chat_request(tmp_path):
    seen = []

    def gateway(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["x-request-id"])
        return httpx.Response(200, json={"valid": True, "output": {"domain": "other"}})

    settings = AgentSettings(_env_file=None, agent_db_path=tmp_path / "agent.db")
    gate = Gate("http://gateway", httpx.MockTransport(gateway))
    app = create_app(settings, DATASET, gate, FakeGemma(Reply("Hi!", None, 1)))
    with TestClient(app, base_url="http://localhost") as c:
        r = c.post("/v1/agent/chat", json={"message": "hello"})
    assert seen == [r.headers["x-request-id"]]
