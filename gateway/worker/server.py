"""Inference worker (port 8002). One generation at a time, streamed as NDJSON lines.

Events: {"event": "token", "text", "allowed", "vocab", "mask_ms"}, then
{"event": "done", "output", "tokens", "ttft_ms", "latency_ms"} or {"event": "error", ...}.
"""

from __future__ import annotations

import asyncio
import codecs
import json
import threading
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any, Protocol

import structlog
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from gateway.config import Settings
from gateway.grammar.masker import Masker
from gateway.grammar.sampler import LogitsFn, generate
from gateway.grammar.schema_to_cfg import Node, SchemaError, compile_schema
from gateway.middleware import install
from gateway.worker.prompt import build_messages

log = structlog.get_logger()


class Backend(Protocol):
    masker: Masker

    def logits_fn(self, messages: list[dict[str, str]]) -> LogitsFn: ...


class GenerateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    prompt: str = Field(min_length=1, max_length=20_000)
    schema_: dict[str, Any] = Field(alias="schema")
    max_tokens: int = Field(256, ge=1, le=4096)
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    top_p: float = Field(1.0, gt=0.0, le=1.0)


@lru_cache(maxsize=256)
def _grammar(schema_json: str) -> Node:
    return compile_schema(json.loads(schema_json))


def _load_backend(settings: Settings) -> Backend:
    if settings.inference_backend == "fake":
        from gateway.worker.fake_backend import FakeBackend

        return FakeBackend()
    from gateway.worker.mlx_backend import MLXBackend  # imports mlx: macOS only

    return MLXBackend(settings.local_model)


def warm_up(b: Backend) -> None:
    """One tiny generation, so the first real request does not pay for the first run."""
    schema = {"type": "boolean"}
    grammar = _grammar(json.dumps(schema, separators=(",", ":")))
    for _ in generate(b.logits_fn(build_messages("Is this a test?", schema)), grammar, b.masker, 8):
        pass


def create_app(backend: Backend | None = None) -> FastAPI:
    # MLX streams belong to one thread: load the model and run every generation on it.
    executor = ThreadPoolExecutor(max_workers=1)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if app.state.backend is None:
            t0 = time.perf_counter()
            loop = asyncio.get_running_loop()
            backend = await loop.run_in_executor(executor, _load_backend, Settings())
            await loop.run_in_executor(executor, warm_up, backend)
            app.state.backend = backend  # /healthz says ready only after the warm-up
            log.info("worker_ready", load_s=round(time.perf_counter() - t0, 2))
        yield
        executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="SchemaGate worker", lifespan=lifespan)
    install(app)
    app.state.backend = backend

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        b = app.state.backend
        if b is None:
            raise HTTPException(503, detail={"code": "loading", "message": "model is loading"})
        return {"status": "ok", "backend": type(b).__name__, "vocab": len(b.masker.trie.plain)}

    @app.post("/generate")
    async def generate_endpoint(req: GenerateRequest) -> StreamingResponse:
        b: Backend | None = app.state.backend
        if b is None:
            raise HTTPException(503, detail={"code": "loading", "message": "model is loading"})
        try:
            grammar = _grammar(json.dumps(req.schema_, separators=(",", ":")))
        except SchemaError as e:
            raise HTTPException(
                400, detail={"code": "unsupported_schema", "message": str(e)}
            ) from e
        if len(grammar.shortest) > req.max_tokens:
            msg = f"the shortest valid output needs {len(grammar.shortest)} tokens"
            raise HTTPException(400, detail={"code": "max_tokens_too_small", "message": msg})

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        stop = threading.Event()  # set when the client goes away
        vocab = len(b.masker.trie.plain)

        def run() -> None:
            def put(item: dict[str, Any] | None) -> None:
                loop.call_soon_threadsafe(queue.put_nowait, item)

            decoder = codecs.getincrementaldecoder("utf-8")()  # no split characters in "text"
            data, n = bytearray(), 0
            try:
                if stop.is_set():  # the client left while the job waited for the model
                    return
                step = b.logits_fn(build_messages(req.prompt, req.schema_))
                events = generate(
                    step, grammar, b.masker, req.max_tokens, req.temperature, req.top_p
                )
                for ev in events:
                    if stop.is_set():
                        return
                    data += ev.data
                    n += 1
                    text = decoder.decode(ev.data)
                    put(
                        {
                            "event": "token",
                            "text": text,
                            "allowed": ev.allowed,
                            "vocab": vocab,
                            "mask_ms": round(ev.mask_ms, 3),
                        }
                    )
                put({"event": "done", "output": data.decode(), "tokens": n})
            except Exception:  # report it: the stream must never hang
                log.exception("generation_failed")
                failed = "The model failed. The log of the worker has the reason."
                put({"event": "error", "code": "generation_failed", "message": failed})
            finally:
                put(None)

        loop.run_in_executor(executor, run)

        async def lines() -> AsyncIterator[str]:
            t0, ttft = time.perf_counter(), None
            try:
                while (item := await queue.get()) is not None:
                    ms = round((time.perf_counter() - t0) * 1000, 1)
                    if item["event"] == "token" and ttft is None:
                        ttft = ms
                    if item["event"] == "done":
                        item |= {"ttft_ms": ttft if ttft is not None else ms, "latency_ms": ms}
                    yield json.dumps(item) + "\n"
            finally:
                stop.set()

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    return app


app = create_app()
