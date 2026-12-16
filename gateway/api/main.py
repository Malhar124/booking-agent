"""Gateway API (port 8000), spec section 9."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sse_starlette import EventSourceResponse

from gateway.config import Settings
from gateway.core.cache import SemanticCache
from gateway.core.circuit_breaker import CircuitBreaker
from gateway.core.clients import CloudClient, LocalClient
from gateway.core.metrics import summarize
from gateway.core.models import (
    BenchSummary,
    BreakerSnapshot,
    CacheEntry,
    CacheGroup,
    GenerateRequest,
    GenerateResponse,
    Health,
    Metrics,
    RequestRow,
    StreamEvent,
)
from gateway.core.router import Event, Prepared, RouteError, Router
from gateway.db import queries
from gateway.db.connection import connect
from gateway.embedding import make_embedder
from gateway.middleware import install
from gateway.mock_cloud.chaos import Chaos


class SSEResponse(EventSourceResponse):
    media_type = "text/event-stream"  # at class level, so the OpenAPI document shows it


_WINDOW = re.compile(r"^(\d{1,6})([smhd])$")
_UNIT_S = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_MAX_WINDOW_S = 366 * 86400


def _error(status: int, code: str, message: str, retry: bool = False) -> HTTPException:
    headers = {"Retry-After": "1"} if retry else None
    return HTTPException(status, detail={"code": code, "message": message}, headers=headers)


async def _while_connected(request: Request, work: Coroutine[Any, Any, Event]) -> Event:
    """Stops the work when the client leaves. The local model does one job at a time, so the next
    user would wait for an answer that nobody reads."""
    job = asyncio.create_task(work)

    async def watch() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass
        job.cancel()

    watcher = asyncio.create_task(watch())
    try:
        return await job
    except asyncio.CancelledError:
        if not watcher.done():
            raise  # the server stops
        raise _error(499, "client_left", "the client closed the connection") from None
    finally:
        watcher.cancel()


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
            timeout=httpx.Timeout(settings.worker_timeout_s, connect=5.0),
        )
        breaker = CircuitBreaker(
            settings.breaker_failures, settings.breaker_window_s, settings.breaker_cooldown_s
        )
        cache = SemanticCache(
            db,
            make_embedder(settings),
            settings.index_dir,
            settings.cache_default_threshold,
            settings.cache_ttl_hours,
        )
        await cache.load()
        app.state.cloud_http, app.state.worker_http, app.state.db = cloud_http, worker_http, db
        app.state.cache = cache
        app.state.router = Router(
            settings,
            db,
            CloudClient(cloud_http, settings.cloud_timeout_s),
            LocalClient(worker_http),
            breaker,
            cache,
        )
        yield
        cache.save()
        await cloud_http.aclose()
        await worker_http.aclose()
        await db.close()

    app = FastAPI(title="SchemaGate", version="0.1.0", lifespan=lifespan)
    install(app, settings.allowed_hosts)

    @app.exception_handler(RecursionError)
    async def too_deep(_: Request, __: Exception) -> JSONResponse:
        detail = {"code": "schema_too_deep", "message": "the schema has too many levels"}
        return JSONResponse({"detail": detail}, 400)

    def prepare(req: GenerateRequest) -> tuple[Router, Prepared]:
        router: Router = app.state.router
        try:
            return router, router.prepare(req)
        except RouteError as e:
            raise _error(e.status, e.code, e.message) from e

    @app.post("/v1/generate", response_model=GenerateResponse)
    async def generate(req: GenerateRequest, request: Request) -> dict[str, Any]:
        router, p = prepare(req)

        async def answer() -> Event:
            last: Event = ("error", {})
            async for kind, data in router.run(p):  # run to the end, so the request is logged
                if kind in ("done", "error"):
                    last = (kind, data)
            return last

        kind, data = await _while_connected(request, answer())
        if kind == "error":
            raise _error(data["status"], data["code"], data["message"], data["status"] == 429)
        return data

    @app.post(
        "/v1/generate/stream",
        response_class=SSEResponse,
        responses={200: {"model": StreamEvent, "description": "SSE: path, token*, done | error"}},
    )
    async def generate_stream(req: GenerateRequest) -> SSEResponse:
        router, p = prepare(req)

        async def events() -> AsyncIterator[dict[str, str]]:
            async for kind, data in router.run(p):
                yield {"event": kind, "data": json.dumps(data, ensure_ascii=False)}

        return SSEResponse(events())

    @app.get("/v1/metrics", response_model=Metrics)
    async def metrics(window: str = "1h") -> Metrics:
        m = _WINDOW.match(window)
        seconds = int(m[1]) * _UNIT_S[m[2]] if m else 0
        if not m or seconds > _MAX_WINDOW_S:
            raise _error(422, "bad_window", "window must look like 30s, 15m, 1h or 7d, up to 366d")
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

    @app.get("/v1/cache", response_model=list[CacheGroup])
    async def list_cache() -> list[CacheGroup]:
        groups: dict[str, CacheGroup] = {}
        for r in await queries.cache_listing(app.state.db):
            g = groups.setdefault(
                r["schema_hash"],
                CacheGroup(
                    schema_hash=r["schema_hash"],
                    schema_=json.loads(r["schema_json"]),
                    threshold=r["threshold"],
                    entries=[],
                ),
            )
            g.entries.append(CacheEntry(**r, output=json.loads(r["output_json"])))
        return list(groups.values())

    @app.delete("/v1/cache/{entry_id}", status_code=204)
    async def delete_entry(entry_id: int) -> Response:
        if not await app.state.cache.delete(entry_id):
            raise _error(404, "not_found", f"no cache entry {entry_id}")
        return Response(status_code=204)

    @app.delete("/v1/cache")
    async def clear_cache() -> dict[str, int]:
        return {"deleted": await app.state.cache.clear()}

    @app.get("/v1/bench", response_model=BenchSummary)
    async def bench() -> BenchSummary:
        path = settings.bench_dir / "summary.json"
        if not path.exists():
            raise _error(404, "bench_missing", "no benchmark results yet; run make bench")
        return BenchSummary.model_validate_json(path.read_text())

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
