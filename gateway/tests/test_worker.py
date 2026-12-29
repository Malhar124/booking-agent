import json
import sys
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient

from gateway.worker.fake_backend import FakeBackend
from gateway.worker.server import create_app

CASES = json.loads((Path(__file__).parents[2] / "bench/datasets/schemas.json").read_text())


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(FakeBackend()), base_url="http://localhost") as c:
        yield c


def stream(client, **body) -> list[dict]:
    with client.stream("POST", "/generate", json=body) as r:
        assert r.status_code == 200
        return [json.loads(line) for line in r.iter_lines() if line]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_streams_token_events_then_a_schema_valid_done_event(client, case):
    events = stream(client, prompt=case["prompts"][0], schema=case["schema"], max_tokens=200)
    tokens, done = events[:-1], events[-1]
    assert done["event"] == "done"
    assert tokens and all(e["event"] == "token" for e in tokens)
    assert {"text", "allowed", "vocab", "mask_ms"} <= tokens[0].keys()
    assert "".join(e["text"] for e in tokens) == done["output"]
    assert done["tokens"] == len(tokens) and done["ttft_ms"] <= done["latency_ms"]
    jsonschema.validate(json.loads(done["output"]), case["schema"])


def test_same_prompt_gives_the_same_output(client):
    body = {"prompt": "p", "schema": CASES[0]["schema"]}
    assert stream(client, **body)[-1]["output"] == stream(client, **body)[-1]["output"]


def test_unsupported_schema_is_a_400_with_a_code(client):
    r = client.post("/generate", json={"prompt": "p", "schema": {"type": "string", "pattern": "x"}})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "unsupported_schema"


def test_budget_below_the_shortest_output_is_a_400(client):
    schema = {"type": "array", "items": {"type": "null"}, "minItems": 9}
    r = client.post("/generate", json={"prompt": "p", "schema": schema, "max_tokens": 5})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "max_tokens_too_small"


@pytest.mark.parametrize("bad", [{"max_tokens": 0}, {"temperature": 3}, {"prompt": ""}])
def test_out_of_range_input_is_a_422(client, bad):
    body = {"prompt": "p", "schema": {"type": "null"}, **bad}
    assert client.post("/generate", json=body).status_code == 422


def test_healthz_reports_the_backend(client):
    assert client.get("/healthz").json()["backend"] == "FakeBackend"


def test_fake_backend_never_imports_mlx():
    assert "mlx" not in sys.modules


def test_warm_up_runs_one_generation(monkeypatch):
    from gateway.worker import server

    backend, calls = FakeBackend(), []
    real = backend.logits_fn
    monkeypatch.setattr(
        backend, "logits_fn", lambda messages: calls.append(messages) or real(messages)
    )
    server.warm_up(backend)
    assert len(calls) == 1


def test_an_error_in_the_model_stays_in_the_log():
    class Broken(FakeBackend):
        def logits_fn(self, messages):
            raise RuntimeError("/Users/ann/models/hush.safetensors is broken")

    with TestClient(create_app(Broken()), base_url="http://localhost") as c:
        (event,) = stream(c, prompt="p", schema={"type": "null"})
    assert event["code"] == "generation_failed" and "hush" not in str(event)
