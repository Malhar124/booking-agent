"""HTTP clients for the cloud (mock cloud) and the local inference worker."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from gateway.middleware import forward


class CloudError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason  # cloud_503, cloud_429, cloud_timeout, cloud_invalid_json, ...


class LocalError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CloudClient:
    def __init__(self, http: httpx.AsyncClient, timeout_s: float) -> None:
        self.http, self.timeout_s = http, timeout_s

    async def generate(
        self, prompt: str, schema: dict[str, Any], max_tokens: int, temperature: float
    ) -> tuple[Any, int | None]:
        """Returns (parsed output, tokens). The caller still validates the output."""
        body = {
            "prompt": prompt,
            "schema": schema,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        try:
            # wait_for, not httpx timeouts: it also bounds in-process ASGI transports. timeout=None:
            # the httpx default of 5 s would win over a longer timeout_s.
            call = self.http.post("/v1/generate", json=body, timeout=None)
            r = await asyncio.wait_for(call, self.timeout_s)
        except TimeoutError as e:
            raise CloudError("cloud_timeout") from e
        except httpx.HTTPError as e:
            raise CloudError("cloud_unreachable") from e
        if r.status_code != 200:
            raise CloudError(f"cloud_{r.status_code}")
        try:  # cloud output is untrusted text
            data = r.json()
            output = json.loads(data["text"])
        except (ValueError, KeyError, TypeError) as e:
            raise CloudError("cloud_invalid_json") from e
        tokens = data.get("tokens")
        return output, tokens if isinstance(tokens, int) else None


class LocalClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    async def stream(
        self, prompt: str, schema: dict[str, Any], max_tokens: int, temperature: float
    ) -> AsyncIterator[dict[str, Any]]:
        body = {
            "prompt": prompt,
            "schema": schema,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        try:
            async with self.http.stream("POST", "/generate", json=body, headers=forward()) as r:
                if r.status_code != 200:
                    raise LocalError(f"worker_{r.status_code}")
                async for line in r.aiter_lines():
                    if line:
                        event: dict[str, Any] = json.loads(line)
                        yield event
        except httpx.HTTPError as e:
            raise LocalError("worker_unavailable") from e
