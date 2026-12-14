"""Gateway API (port 8000), spec section 9."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from sse_starlette import EventSourceResponse

from gateway.config import Settings
from gateway.core.circuit_breaker import CircuitBreaker
from gateway.core.clients import CloudClient, LocalClient
from gateway.core.metrics import summarize
from gateway.core.models import (
    BreakerSnapshot,
    GenerateRequest,
    GenerateResponse,
    Health,
    Metrics,
    RequestRow,
)
from gateway.core.router import Prepared, RouteError, Router
from gateway.db import queries
from gateway.db.connection import connect
from gateway.mock_cloud.chaos import Chaos

_WINDOW = re.compile(r"^(\d{1,6})([smhd])$")
_UNIT_S = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _error(status: int, code: str, message: str, retry: bool = False) -> HTTPException:
    headers = {"Retry-After": "1"} if retry else None
    return HTTPException(status, detail={"code": code, "message": message}, headers=headers)


def create_app(
    settings: Settings | None = None,
    *,
    cloud_transport: httpx.AsyncBaseTransport | None = None,
    worker_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = await connect(settings.db_path)
        cloud_http = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{settings.mock_cloud_port}", transport=cloud_transport
        )
        worker_http = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{settings.worker_port}",
            transport=worker_transport,
            timeout=httpx.Timeout(None, connect=5.0),  # generations can take a minute
        )
        breaker = CircuitBreaker(
            settings.breaker_failures, settings.breaker_window_s, settings.breaker_cooldown_s
        )
        app.state.cloud_http, app.state.worker_http, app.state.db = cloud_http, worker_http, db
        app.state.router = Router(
            settings,
            db,
            CloudClient(cloud_http, settings.cloud_timeout_s),
            LocalClient(worker_http),
            breaker,
        )
        yield
        await cloud_http.aclose()
        await worker_http.aclose()
        await db.close()

    app = FastAPI(title="SchemaGate", version="0.1.0", lifespan=lifespan)

    def prepare(req: GenerateRequest) -> tuple[Router, Prepared]:
        router: Router = app.state.router
        try:
            return router, router.prepare(req)
        except RouteError as e:
            raise _error(e.status, e.code, e.message) from e

    @app.post("/v1/generate", response_model=GenerateResponse)
    async def generate(req: GenerateRequest) -> dict[str, Any]:
        router, p = prepare(req)
        last: tuple[str, dict[str, Any]] = ("error", {})
        async for kind, data in router.run(p):  # run to the end, so the request is logged
            if kind in ("done", "error"):
                last = (kind, data)
        kind, data = last
        if kind == "error":
            raise _error(data["status"], data["code"], data["message"], data["status"] == 429)
        return data

    @app.post("/v1/generate/stream")
    async def generate_stream(req: GenerateRequest) -> EventSourceResponse:
        router, p = prepare(req)

        async def events() -> AsyncIterator[dict[str, str]]:
            async for kind, data in router.run(p):
                yield {"event": kind, "data": json.dumps(data, ensure_ascii=False)}

        return EventSourceResponse(events())

    @app.get("/v1/metrics", response_model=Metrics)
    async def metrics(window: str = "1h") -> Metrics:
        m = _WINDOW.match(window)
        if not m:
            raise _error(422, "bad_window", "window must look like 30s, 15m, 1h or 7d")
        seconds = int(m[1]) * _UNIT_S[m[2]]
        rows = await queries.requests_since(app.state.db, seconds)
        return summarize(rows, seconds, settings.cloud_cost_per_request_usd)

    @app.get("/v1/requests", response_model=list[RequestRow])
    async def requests(limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        return await queries.recent_requests(app.state.db, limit)

    @app.get("/v1/breaker", response_model=BreakerSnapshot)
    async def breaker() -> dict[str, Any]:
        router: Router = app.state.router
        return router.breaker.snapshot()

    @app.get("/v1/chaos", response_model=Chaos)
    async def get_chaos() -> Any:
        return await _cloud_call(app, "GET")

    @app.put("/v1/chaos", response_model=Chaos)
    async def put_chaos(chaos: Chaos) -> Any:
        return await _cloud_call(app, "PUT", chaos.model_dump())

    @app.get("/healthz", response_model=Health)
    async def healthz() -> Health:
        async def up(http: httpx.AsyncClient) -> str:
            try:
                r = await http.get("/healthz", timeout=1.0)
                return "ok" if r.status_code == 200 else f"http_{r.status_code}"
            except httpx.HTTPError:
                return "down"

        return Health(
            gateway="ok",
            worker=await up(app.state.worker_http),
            mock_cloud=await up(app.state.cloud_http),
        )

    return app


async def _cloud_call(app: FastAPI, method: str, body: dict[str, Any] | None = None) -> Any:
    try:
        r = await app.state.cloud_http.request(method, "/chaos", json=body, timeout=2.0)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise _error(503, "mock_cloud_unavailable", "the mock cloud is not reachable") from e
    return r.json()


app = create_app()
