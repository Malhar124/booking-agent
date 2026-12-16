"""Mock cloud (port 8001): canned answers or a real OpenAI-compatible API, behind chaos."""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from gateway.config import Settings
from gateway.core.schema_canon import canonical_json, grammar_for
from gateway.grammar.schema_to_cfg import SchemaError
from gateway.middleware import install
from gateway.mock_cloud.chaos import Chaos
from gateway.worker.prompt import build_messages

_HANG_S = 30  # the "timeout" failure: far longer than any client timeout


class CloudRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    prompt: str = Field(min_length=1, max_length=20_000)
    schema_: dict[str, Any] = Field(alias="schema")
    max_tokens: int = Field(256, ge=1, le=4096)
    temperature: float = Field(0.0, ge=0.0, le=2.0)


def create_app(
    settings: Settings | None = None,
    *,
    http: httpx.AsyncClient | None = None,
    rng: random.Random | None = None,
) -> FastAPI:
    settings = settings or Settings()
    rng = rng or random.Random()
    app = FastAPI(title="SchemaGate mock cloud")
    install(app)
    app.state.chaos = Chaos()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "mode": settings.cloud_mode}

    @app.get("/chaos")
    async def get_chaos() -> Chaos:
        chaos: Chaos = app.state.chaos
        return chaos

    @app.put("/chaos")
    async def put_chaos(chaos: Chaos) -> Chaos:
        app.state.chaos = chaos
        return chaos

    @app.post("/v1/generate", response_model=None)
    async def generate(req: CloudRequest) -> dict[str, Any] | JSONResponse:
        chaos: Chaos = app.state.chaos
        if chaos.latency_ms:
            await asyncio.sleep(chaos.latency_ms / 1000)
        if rng.random() < chaos.failure_rate:
            kind = chaos.failure_type
            if kind == "timeout":
                await asyncio.sleep(_HANG_S)
            if kind == "invalid_json":
                return {"text": '{"truncated": ', "tokens": 3}
            status = 429 if kind == "429" else 503
            headers = {"Retry-After": "1"} if status == 429 else None
            return JSONResponse({"error": f"injected {kind}"}, status, headers=headers)
        if settings.cloud_mode == "real":
            return await _forward(settings, http, req)
        try:  # canned: the shortest valid answer, so the offline demo needs no API
            text = grammar_for(canonical_json(req.schema_)).shortest.decode()
        except SchemaError as e:
            raise HTTPException(
                400, detail={"code": "unsupported_schema", "message": str(e)}
            ) from e
        return {"text": text, "tokens": len(text)}

    return app


async def _forward(
    settings: Settings, http: httpx.AsyncClient | None, req: CloudRequest
) -> dict[str, Any] | JSONResponse:
    client = http or httpx.AsyncClient()
    body = {
        "model": settings.cloud_model,
        "max_tokens": req.max_tokens,
        "temperature": req.temperature,
        "response_format": {"type": "json_object"},
        "messages": build_messages(req.prompt, req.schema_),
    }
    key = settings.cloud_api_key.get_secret_value()
    try:
        r = await client.post(
            f"{settings.cloud_api_base.rstrip('/')}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {key}"},
            timeout=30,
        )
    except httpx.HTTPError:
        return JSONResponse({"error": "provider unreachable"}, 503)
    finally:
        if http is None:
            await client.aclose()
    if r.status_code != 200:  # keep 429 and 503 so the gateway sees the real failure kind
        status = r.status_code if r.status_code in (429, 503) else 502
        return JSONResponse({"error": f"provider returned {r.status_code}"}, status)
    try:  # a model that stops early sends a message with no content
        data = r.json()
        text = data["choices"][0]["message"]["content"]
        return {"text": text, "tokens": data.get("usage", {}).get("completion_tokens")}
    except (ValueError, KeyError, IndexError, TypeError):
        return JSONResponse({"error": "provider sent no answer"}, 502)


app = create_app()
