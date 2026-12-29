import asyncio
import contextlib
import json
import socket
import sqlite3
import time

import anyio
import httpx
import jsonschema
import pytest
import uvicorn
from fastapi.testclient import TestClient

from gateway.api.main import create_app
from gateway.config import Settings
from gateway.core.models import GenerateRequest
from gateway.db.connection import now_iso
from gateway.mock_cloud.server import create_app as create_cloud
from gateway.worker.fake_backend import FakeBackend
from gateway.worker.server import create_app as create_worker

ORDER = {
    "type": "object",
    "properties": {
        "item": {"type": "string"},
        "quantity": {"type": "integer"},
        "size": {"enum": ["S", "M", "L", "XL"]},
        "city": {"type": "string"},
    },
    "required": ["item", "quantity", "size", "city"],
}
PROMPT = "Extract the order details: 2 blue shirts, size M, deliver to Pune"


REAL = object()  # a worker on a real port (the worker_port setting)


def make_client(tmp_path, cloud=None, worker=None, **overrides) -> TestClient:
    settings = Settings(
        _env_file=None,
        db_path=tmp_path / "t.db",
        index_dir=tmp_path / "index",
        bench_dir=tmp_path,
        embed_model="fake",
        cloud_timeout_s=0.2,
        **overrides,
    )
    app = create_app(
        settings,
        cloud_transport=cloud or httpx.ASGITransport(app=create_cloud(settings)),
        worker_transport=None if worker is REAL else worker or local_worker(),
    )
    return TestClient(app, base_url="http://localhost")


def local_worker():
    return httpx.ASGITransport(app=create_worker(FakeBackend()))


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def generate(client, prompt=PROMPT, schema=ORDER, **options) -> httpx.Response:
    options.setdefault("use_cache", False)
    return client.post(
        "/v1/generate", json={"prompt": prompt, "schema": schema, "options": options}
    )


def test_cloud_json_that_breaks_the_schema_goes_to_local(tmp_path):
    # Well-formed JSON with a wrong type: only the router's schema check can catch it.
    text = json.dumps({"item": "shirt", "quantity": "two", "size": "M", "city": "Pune"})
    cloud = httpx.MockTransport(lambda _: httpx.Response(200, json={"text": text, "tokens": 9}))
    with make_client(tmp_path, cloud=cloud) as client:
        body = generate(client).json()
    assert body["path"] == "local" and body["fallback_reason"] == "cloud_invalid_output"
    jsonschema.validate(body["output"], ORDER)


@pytest.mark.parametrize(
    ("setting", "option"), [({"cloud_mode": "off"}, {}), ({}, {"cloud": False})]
)
def test_cloud_off_answers_from_cache_then_local_and_never_calls_the_cloud(
    tmp_path, setting, option
):
    def no_cloud(_):
        raise AssertionError("the cloud must not be called")

    with make_client(tmp_path, cloud=httpx.MockTransport(no_cloud), **setting) as client:
        first = generate(client, use_cache=True, **option).json()
        second = generate(client, use_cache=True, **option).json()
        forced = generate(client, force_path="cloud", **option)
    assert (first["path"], first["fallback_reason"]) == ("local", "cloud_off")
    assert second["path"] == "cache" and second["output"] == first["output"]
    assert forced.status_code == 400 and forced.json()["detail"]["code"] == "cloud_off"


def chaos(client, rate, kind="503"):
    r = client.put("/v1/chaos", json={"failure_rate": rate, "failure_type": kind})
    assert r.status_code == 200


def test_healthy_cloud_answers_with_a_valid_output(client):
    body = generate(client).json()
    assert body["path"] == "cloud" and body["valid"] and body["fallback_reason"] is None
    jsonschema.validate(body["output"], ORDER)


@pytest.mark.parametrize("kind", ["503", "429", "timeout", "invalid_json"])
def test_each_cloud_failure_type_fails_over_to_a_valid_local_answer(client, kind):
    chaos(client, 1.0, kind)
    body = generate(client).json()
    assert body["path"] == "local" and body["valid"]
    assert body["fallback_reason"] == f"cloud_{kind}"
    assert body["failover_ms"] is not None
    jsonschema.validate(body["output"], ORDER)


def test_breaker_opens_after_three_failures_and_skips_the_cloud(client):
    chaos(client, 1.0)
    reasons = [generate(client).json()["fallback_reason"] for _ in range(4)]
    assert reasons == ["cloud_503"] * 3 + ["breaker_open"]
    assert client.get("/v1/breaker").json()["state"] == "open"


@pytest.mark.parametrize("rate", [0.0, 0.5, 1.0])
def test_every_answer_is_valid_at_any_failure_rate(client, rate):
    chaos(client, rate)
    for i in range(20):
        r = generate(client, prompt=f"{PROMPT} #{i}")
        assert r.status_code == 200
        jsonschema.validate(r.json()["output"], ORDER)


def test_forced_paths(client):
    assert generate(client, force_path="local").json()["fallback_reason"] == "forced_local"
    chaos(client, 1.0)
    r = generate(client, force_path="cloud")
    assert r.status_code == 502 and r.json()["detail"]["code"] == "cloud_503"


def test_full_local_queue_sheds_load_with_429(tmp_path):
    with make_client(tmp_path, queue_max_depth=0) as c:
        r = generate(c, force_path="local")
        assert r.status_code == 429 and r.headers["retry-after"] == "1"
        assert r.json()["detail"]["code"] == "overloaded"


def nested(depth, min_items=0):
    schema = {"type": "integer"}
    for _ in range(depth):
        schema = {"type": "array", "items": schema, "minItems": min_items}
    return schema


@pytest.mark.parametrize(
    ("schema", "code"),
    [
        ({"type": "string", "pattern": "a"}, "unsupported_schema"),
        ({"type": "array", "items": {"type": "null"}, "minItems": 300}, "max_tokens_too_small"),
        # 10 GB for the shortest answer of the first; it took the memory of the whole computer
        ({"type": "array", "items": {"type": "null"}, "minItems": 2 * 10**9}, "unsupported_schema"),
        (nested(5, min_items=100), "unsupported_schema"),
        (nested(400), "schema_too_deep"),
        (nested(900), "schema_too_deep"),
    ],
)
def test_bad_schemas_are_rejected_before_routing(client, schema, code):
    r = generate(client, schema=schema)
    assert r.status_code == 400 and r.json()["detail"]["code"] == code


def test_stream_sends_path_tokens_and_done(client):
    chaos(client, 1.0)
    body = {"prompt": PROMPT, "schema": ORDER, "options": {"use_cache": False}}
    with client.stream("POST", "/v1/generate/stream", json=body) as r:
        events, name = [], None
        for line in r.iter_lines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                events.append((name, json.loads(line.split(":", 1)[1])))
    names = [n for n, _ in events]
    assert names[0] == "path" and names[-1] == "done" and "token" in names
    assert events[0][1] == {"path": "local", "reason": "cloud_503"}
    done = events[-1][1]
    text = "".join(d["text"] for n, d in events if n == "token")
    assert json.loads(text) == done["output"]


def test_an_old_row_of_the_request_log_goes(tmp_path):
    with make_client(tmp_path, request_log_days=7) as client:
        generate(client)
        with sqlite3.connect(tmp_path / "t.db") as db:
            for days in (6.9, 7.1, 400):
                db.execute(
                    "INSERT INTO requests SELECT NULL, ?, schema_hash, prompt_hash, path, valid,"
                    " fallback_reason, similarity, latency_ms, ttft_ms, tokens, cost_usd, error"
                    " FROM requests WHERE id = 1",
                    (now_iso(-days * 86400),),
                )
        assert len(client.get("/v1/requests").json()) == 4
        generate(client)
        rows = client.get("/v1/requests").json()
        assert [r["ts"] > now_iso(-7 * 86400) for r in rows] == [True] * 3


def test_requests_are_logged_and_summarized(client):
    generate(client)
    chaos(client, 1.0)
    generate(client)
    rows = client.get("/v1/requests?limit=10").json()
    assert [r["path"] for r in rows] == ["local", "cloud"]
    m = client.get("/v1/metrics?window=1h").json()
    assert m["answered"] == 2 and m["valid_rate"] == 1.0 and m["fallbacks"] == 1
    assert m["paths"]["local"]["count"] == 1


@pytest.mark.parametrize(("window", "status"), [("366d", 200), ("367d", 422), ("999999d", 422)])
def test_a_metrics_window_has_a_limit(client, window, status):
    assert client.get(f"/v1/metrics?window={window}").status_code == status


def test_healthz_reports_every_service(client):
    assert client.get("/healthz").json() == {"gateway": "ok", "worker": "ok", "mock_cloud": "ok"}


def test_mock_cloud_real_mode_forwards_to_an_openai_compatible_api(tmp_path):
    seen = {}

    def provider(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        content = '{"item":"shirt","quantity":2,"size":"M","city":"Pune"}'
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"completion_tokens": 17},
            },
        )

    settings = Settings(
        _env_file=None,
        cloud_mode="real",
        cloud_api_base="https://llm.test/v1",
        cloud_api_key="k",
        cloud_model="m",
    )
    cloud = create_cloud(settings, http=httpx.AsyncClient(transport=httpx.MockTransport(provider)))
    with TestClient(cloud, base_url="http://localhost") as c:
        r = c.post("/v1/generate", json={"prompt": PROMPT, "schema": ORDER})
    assert r.json() == {
        "text": '{"item":"shirt","quantity":2,"size":"M","city":"Pune"}',
        "tokens": 17,
    }
    assert seen["auth"] == "Bearer k" and seen["body"]["model"] == "m"
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_only_the_cloud_timeout_setting_limits_a_cloud_call(tmp_path):
    seen = {}

    def cloud(request: httpx.Request) -> httpx.Response:
        seen.update(request.extensions["timeout"])
        text = '{"item":"shirt","quantity":2,"size":"M","city":"Pune"}'
        return httpx.Response(200, json={"text": text, "tokens": 17})

    with make_client(tmp_path, cloud=httpx.MockTransport(cloud)) as c:
        assert generate(c).json()["path"] == "cloud"
    assert seen["read"] is None  # httpx stops at 5 s by default, also when the setting is longer


@pytest.mark.parametrize(
    "answer",
    [
        {"choices": [{"finish_reason": "length", "message": {"role": "assistant"}}]},  # no text
        {"choices": []},
        [{"error": "a list"}],
    ],
)
def test_a_provider_answer_without_text_is_a_502(answer):
    real = {"cloud_mode": "real", "cloud_api_base": "https://llm.test/v1", "cloud_model": "m"}
    settings = Settings(_env_file=None, **real)
    provider = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))
    cloud = create_cloud(settings, http=httpx.AsyncClient(transport=provider))
    with TestClient(cloud, base_url="http://localhost") as c:
        r = c.post("/v1/generate", json={"prompt": PROMPT, "schema": ORDER})
    assert r.status_code == 502 and r.json() == {"error": "provider sent no answer"}


def test_bench_is_404_until_the_benchmarks_ran_then_served(tmp_path):
    with make_client(tmp_path) as c:
        r = c.get("/v1/bench")
        assert r.status_code == 404 and r.json()["detail"]["code"] == "bench_missing"
        summary = {
            "generated_at": "2026-12-15T00:00:00Z",
            "machine": "test",
            "grammar": [],
            "cache": None,
            "failover": [],
        }
        (tmp_path / "summary.json").write_text(json.dumps(summary))
        assert c.get("/v1/bench").json() == summary


@pytest.mark.parametrize("table", ["requests", "cache_entries", "schemas"])
def test_an_answer_does_not_depend_on_the_log_or_the_cache(tmp_path, table):
    with make_client(tmp_path) as client:
        with sqlite3.connect(tmp_path / "t.db") as db:
            db.execute(f"DROP TABLE {table}")
        r = generate(client, use_cache=True)
    assert r.status_code == 200 and r.json()["path"] == "cloud"


async def test_a_request_whose_client_left_is_not_counted_as_an_answer(tmp_path):
    async def hang(_):
        await asyncio.sleep(60)

    app = make_client(tmp_path, cloud_mode="off", worker=httpx.MockTransport(hang)).app
    async with app.router.lifespan_context(app):
        router = app.state.router
        job = router.run(router.prepare(GenerateRequest(prompt=PROMPT, schema=ORDER)))

        async def answer():
            return [event async for event in job]

        async with anyio.create_task_group() as group:  # as in the SSE library: it cancels each
            group.start_soon(answer)  # later `await` of the task too
            while not router.local_depth:
                await asyncio.sleep(0.01)
            group.cancel_scope.cancel()
        with sqlite3.connect(tmp_path / "t.db") as db:  # another connection: is it committed?
            for _ in range(100):
                rows = db.execute("SELECT path, valid, error FROM requests").fetchall()
                if rows:
                    break
                await asyncio.sleep(0.01)
    assert rows == [("local", 0, "unfinished")]


@pytest.fixture
async def running():
    """Starts programs on real ports: only a real server tells an app that its client left."""
    servers = []

    async def start(app):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="critical", timeout_graceful_shutdown=1)
        )
        servers.append((server, asyncio.create_task(server.serve(sockets=[sock]))))
        while not server.started:
            await asyncio.sleep(0.01)
        return sock.getsockname()[1]

    yield start
    for server, task in reversed(servers):  # each puts back the signal handlers that it found
        server.should_exit = True
        await task


class SlowBackend(FakeBackend):
    """Counts the prompts and the tokens that the model works on."""

    def __init__(self):
        super().__init__()
        self.prompts = self.tokens = 0

    def logits_fn(self, messages):
        step = super().logits_fn(messages)

        def slow(token):
            self.prompts += token is None
            self.tokens += 1
            time.sleep(0.01)
            return step(token)

        return slow


NAMES = [f"field_{n}" for n in range(40)]
LONG = {  # at least 400 tokens, 4 s
    "schema": {
        "type": "object",
        "properties": {name: {"type": "string"} for name in NAMES},
        "required": NAMES,
    },
    "options": {"use_cache": False, "max_tokens": 1000},
}


@pytest.mark.parametrize("path", ["/v1/generate", "/v1/generate/stream"])
async def test_the_model_stops_when_the_client_leaves(tmp_path, running, path):
    backend = SlowBackend()
    worker_port = await running(create_worker(backend))
    app = make_client(tmp_path, cloud_mode="off", worker_port=worker_port, worker=REAL).app
    url = f"http://127.0.0.1:{await running(app)}"

    async def leave_after(seconds, prompt):
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds), httpx.AsyncClient(timeout=None) as http:
                await http.post(url + path, json=LONG | {"prompt": prompt})

    first = asyncio.create_task(leave_after(0.6, "the model works on this one"))
    await asyncio.sleep(0.2)
    await asyncio.gather(first, *[leave_after(0.1, f"waits {n}") for n in range(3)])
    async with asyncio.timeout(2):
        while app.state.router.local_depth:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
        stopped_at = backend.tokens
        await asyncio.sleep(0.2)
    assert backend.tokens == stopped_at < 100
    assert backend.prompts == 1  # the three that waited for the model never started


async def test_a_worker_that_never_answers_is_given_up(tmp_path, running):
    async def silent(scope, receive, send):
        if scope["type"] == "http":
            await asyncio.sleep(60)

    port = await running(silent)
    client = make_client(
        tmp_path, cloud_mode="off", worker_port=port, worker=REAL, worker_timeout_s=0.2
    )
    async with client.app.router.lifespan_context(client.app), asyncio.timeout(5):
        http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=client.app), base_url="http://localhost", timeout=None
        )
        r = await http.post("/v1/generate", json={"prompt": PROMPT, "schema": ORDER})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "worker_unavailable"
