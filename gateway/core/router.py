"""The request pipeline (spec 6.2): cache, then cloud, then local. Every answer is validated."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import aiosqlite
import structlog

from gateway.config import Settings
from gateway.core.cache import SemanticCache, Vector
from gateway.core.circuit_breaker import CircuitBreaker
from gateway.core.clients import CloudClient, CloudError, LocalClient, LocalError
from gateway.core.models import GenerateRequest
from gateway.core.schema_canon import canonical_json, grammar_for, is_valid, sha256
from gateway.db import queries
from gateway.grammar.schema_to_cfg import SchemaError

log = structlog.get_logger()
Event = tuple[str, dict[str, Any]]


class RouteError(Exception):
    """A request that gets no answer. status is the HTTP status for /v1/generate."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class Prepared:
    req: GenerateRequest
    canonical: str
    schema_hash: str


def _ms(since: float) -> float:
    return round((time.perf_counter() - since) * 1000, 1)


class Router:
    def __init__(
        self,
        settings: Settings,
        db: aiosqlite.Connection,
        cloud: CloudClient,
        local: LocalClient,
        breaker: CircuitBreaker,
        cache: SemanticCache | None = None,
    ) -> None:
        self.settings, self.db, self.cloud, self.local = settings, db, cloud, local
        self.breaker, self.cache = breaker, cache
        self.local_depth = 0  # local jobs waiting or running (load shedding, spec 8.6)

    def prepare(self, req: GenerateRequest) -> Prepared:
        """Checks the schema before any routing or streaming. Raises RouteError(400)."""
        canonical = canonical_json(req.schema_)
        try:
            grammar = grammar_for(canonical)
        except SchemaError as e:
            raise RouteError(400, "unsupported_schema", str(e)) from e
        if len(grammar.shortest) > req.options.max_tokens:
            msg = f"the shortest valid output needs {len(grammar.shortest)} tokens"
            raise RouteError(400, "max_tokens_too_small", msg)
        return Prepared(req, canonical, sha256(canonical))

    async def run(self, p: Prepared) -> AsyncIterator[Event]:
        """Yields ("path"|"token", data)... then ("done", response) or ("error", error)."""
        t0 = time.perf_counter()
        row: dict[str, Any] = {
            "schema_hash": p.schema_hash,
            "prompt_hash": sha256(p.req.prompt),
            "path": "cloud",
            "valid": 0,
            "fallback_reason": None,
            "similarity": None,
            "latency_ms": None,
            "ttft_ms": None,
            "tokens": None,
            "cost_usd": None,
            "error": "unfinished",  # until there is an answer: the client left, or a crash
        }
        try:
            async for event in self._route(p, t0, row):
                yield event
        except RouteError as e:
            row["error"] = e.code
            yield "error", {"code": e.code, "message": e.message, "status": e.status}
        finally:
            if row["latency_ms"] is None:
                row["latency_ms"] = _ms(t0)
            log.info(
                "request", **{k: row[k] for k in ("path", "fallback_reason", "error", "latency_ms")}
            )
            await asyncio.shield(self._log(row))  # also when the client left

    async def _route(self, p: Prepared, t0: float, row: dict[str, Any]) -> AsyncIterator[Event]:
        req, opts = p.req, p.req.options
        vec: Vector | None = None
        if opts.use_cache and self.cache and opts.force_path in (None, "cache"):
            row["path"] = "cache"
            hit = None
            try:
                hit, vec = await self.cache.lookup(p.schema_hash, req.prompt, p.canonical)
            except Exception:  # the models can still answer
                log.exception("cache_lookup_failed")
            if hit:
                yield "path", {"path": "cache", "reason": None}
                yield "done", self._done(row, t0, "cache", hit.output, similarity=hit.similarity)
                return
        if opts.force_path == "cache":
            row["path"] = "cache"
            raise RouteError(404, "cache_miss", "no cached answer for this prompt and schema")

        reason, failed_at = "forced_local", None
        if opts.force_path != "local":
            if self.settings.cloud_mode == "off" or not opts.cloud:
                if opts.force_path == "cloud":
                    raise RouteError(400, "cloud_off", "the cloud path is turned off")
                reason = "cloud_off"
            elif opts.force_path == "cloud" or self.breaker.allow():
                try:
                    output, tokens = await self.cloud.generate(
                        req.prompt, req.schema_, opts.max_tokens, opts.temperature
                    )
                    if not is_valid(output, p.canonical):
                        raise CloudError("cloud_invalid_output")
                except CloudError as e:
                    self.breaker.record_failure()
                    reason, failed_at = e.reason, time.perf_counter()
                    if opts.force_path == "cloud":
                        raise RouteError(502, e.reason, "the cloud call failed") from e
                else:
                    self.breaker.record_success()
                    yield "path", {"path": "cloud", "reason": None}
                    cost = self.settings.cloud_cost_per_request_usd
                    yield "done", self._done(row, t0, "cloud", output, tokens=tokens, cost_usd=cost)
                    await self._store(p, output, vec)
                    return
            else:
                reason = "breaker_open"

        row["path"], row["fallback_reason"] = "local", reason
        if self.local_depth >= self.settings.queue_max_depth:
            raise RouteError(429, "overloaded", "the local queue is full; retry later")
        self.local_depth += 1
        try:
            yield "path", {"path": "local", "reason": reason}
            text, tokens, ttft, failover = None, 0, None, None
            stream = self.local.stream(req.prompt, req.schema_, opts.max_tokens, opts.temperature)
            async for ev in stream:
                if ev["event"] == "token":
                    if ttft is None:
                        ttft = _ms(t0)
                        failover = _ms(failed_at) if failed_at else None
                    yield "token", {k: ev[k] for k in ("text", "allowed", "vocab", "mask_ms")}
                elif ev["event"] == "done":
                    text, tokens = ev["output"], ev["tokens"]
                elif ev["event"] == "error":
                    raise RouteError(502, ev["code"], ev["message"])
        except LocalError as e:
            raise RouteError(503, e.reason, "the local worker is unavailable") from e
        finally:
            self.local_depth -= 1
        if text is None:
            raise RouteError(502, "worker_stream_ended", "the worker stream ended early")
        output = json.loads(text)
        if not is_valid(output, p.canonical):  # never return an invalid answer
            raise RouteError(500, "invalid_output", "the local output failed validation")
        yield (
            "done",
            self._done(row, t0, "local", output, ttft_ms=ttft, tokens=tokens, failover_ms=failover),
        )
        await self._store(p, output, vec)

    async def _store(self, p: Prepared, output: Any, vec: Vector | None) -> None:
        # After "done", so the store does not add to the answer's latency.
        if p.req.options.use_cache and self.cache:
            try:
                await self.cache.store(p.schema_hash, p.canonical, p.req.prompt, output, vec)
            except Exception:  # the client has its answer
                log.exception("cache_store_failed")

    async def _log(self, row: dict[str, Any]) -> None:
        try:
            await queries.insert_request(self.db, row, self.settings.request_log_days)
        except Exception:  # a full disk must not take the answer with it
            log.exception("request_log_failed")

    def _done(
        self, row: dict[str, Any], t0: float, path: str, output: Any, **extra: Any
    ) -> dict[str, Any]:
        row.update(path=path, valid=1, error=None, latency_ms=_ms(t0))
        for k in ("similarity", "ttft_ms", "tokens", "cost_usd"):
            row[k] = extra.get(k)
        return {
            "output": output,
            "path": path,
            "valid": True,
            "similarity": row["similarity"],
            "latency_ms": row["latency_ms"],
            "ttft_ms": row["ttft_ms"],
            "tokens": row["tokens"],
            "fallback_reason": row["fallback_reason"],
            "failover_ms": extra.get("failover_ms"),
        }
