import asyncio

import httpx
import pytest
import structlog
from fastapi import Body, FastAPI

from gateway.config import Settings
from gateway.middleware import forward, install
from gateway.mock_cloud.server import create_app as create_cloud
from gateway.tests.test_gateway import make_client
from gateway.worker.fake_backend import FakeBackend
from gateway.worker.server import create_app as create_worker


@pytest.fixture
def app():
    app = FastAPI()
    install(app)

    @app.get("/id")
    async def request_id():
        await asyncio.sleep(0)  # another request can run here
        return forward()

    @app.post("/id")
    async def change(n: int = Body(embed=True)):
        return n

    return app


def call(app, host="localhost", method="GET", body=None, **headers):
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://{host}")
    return http.request(method, "/id", json=body, headers=headers)


def test_an_error_in_the_log_has_no_local_variables(app, capsys):
    """`rich` is installed, and structlog then prints the variables of each frame: one is the
    header with the API key."""

    def paid_call():
        headers = {"x-api-key": "key-" + "123"}
        raise RuntimeError(f"failed with {len(headers)} header")

    try:
        paid_call()
    except RuntimeError:
        structlog.get_logger().exception("it_failed")
    out = capsys.readouterr().out
    assert "RuntimeError: failed with 1 header" in out and "paid_call" in out
    assert "key-123" not in out


@pytest.mark.parametrize(("host", "status"), [("localhost:5174", 200), ("evil.example", 400)])
async def test_only_known_hosts_are_served(app, host, status):
    """A web page can point its own name at 127.0.0.1 (DNS rebinding): the Host header shows it."""
    assert (await call(app, host)).status_code == status


async def test_every_program_refuses_an_unknown_host(tmp_path):
    cloud = create_cloud(Settings(_env_file=None))
    for served in (create_worker(FakeBackend()), cloud, make_client(tmp_path).app):
        assert (await call(served, "evil.example")).status_code == 400


async def test_a_request_keeps_its_id_and_a_bad_id_is_replaced(app):
    r = await call(app, **{"x-request-id": "turn-1"})
    assert r.headers["x-request-id"] == "turn-1" and r.json() == {"x-request-id": "turn-1"}
    bad = (await call(app, **{"x-request-id": "a b\tc"})).headers["x-request-id"]
    assert len(bad) == 32


async def test_requests_at_the_same_time_do_not_share_an_id(app):
    answers = await asyncio.gather(*[call(app) for _ in range(5)])
    ids = {r.json()["x-request-id"] for r in answers}
    assert len(ids) == 5 and ids == {r.headers["x-request-id"] for r in answers}
    assert forward() == {}  # nothing stays after the requests


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({}, 200),  # no browser
        ({"sec-fetch-site": "same-origin", "origin": "http://localhost:5174"}, 200),  # the dev page
        ({"sec-fetch-site": "none"}, 200),
        ({"sec-fetch-site": "cross-site"}, 403),
        ({"sec-fetch-site": "same-site"}, 403),  # another port of this computer
        ({"origin": "http://localhost"}, 200),  # a browser from before Sec-Fetch-Site
        ({"origin": "https://evil.example"}, 403),
        ({"origin": "null"}, 403),
    ],
)
async def test_a_page_of_another_site_can_change_nothing(app, headers, status):
    assert (await call(app, method="POST", body={"n": 1}, **headers)).status_code == status
    assert (await call(app, **headers)).status_code == 200  # a link may come from anywhere


async def test_no_cache_keeps_an_answer(app):
    assert (await call(app)).headers["cache-control"] == "no-store"


async def test_a_wrong_or_big_body_is_not_sent_back(app):
    wrong = await call(app, method="POST", body={"n": "hush"})
    assert wrong.status_code == 422 and "hush" not in wrong.text
    assert (await call(app, method="POST", body={"n": "x" * 1_100_000})).status_code == 413
