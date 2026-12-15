"""API data models (spec section 9). The web app generates its TypeScript types from these."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PathName = Literal["cache", "cloud", "local"]


class Options(BaseModel):
    max_tokens: int = Field(256, ge=1, le=4096)
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    use_cache: bool = True
    force_path: PathName | None = None
    cloud: bool = True  # false: cache, then local, as with CLOUD_MODE=off


class GenerateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    prompt: str = Field(min_length=1, max_length=20_000)
    schema_: dict[str, Any] = Field(alias="schema")
    options: Options = Field(default_factory=Options)

    @field_validator("schema_")
    @classmethod
    def _cap_size(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(v)) > 65_536:
            raise ValueError("schema is larger than 64 KiB")
        return v


class GenerateResponse(BaseModel):
    output: Any
    path: PathName
    valid: bool
    similarity: float | None = None
    latency_ms: float
    ttft_ms: float | None = None
    tokens: int | None = None
    fallback_reason: str | None = None
    failover_ms: float | None = None  # cloud error to first local token


class RequestRow(BaseModel):
    id: int
    ts: str
    schema_hash: str
    prompt_hash: str
    path: PathName
    valid: bool
    fallback_reason: str | None
    similarity: float | None
    latency_ms: float
    ttft_ms: float | None
    tokens: int | None
    cost_usd: float | None
    error: str | None


class PathStats(BaseModel):
    count: int
    valid_rate: float | None
    p50_ms: float | None
    p99_ms: float | None
    tokens_per_s: float | None = None


class Metrics(BaseModel):
    window_s: int
    total: int
    answered: int
    errors: int
    valid_rate: float | None
    cache_hit_rate: float | None
    fallbacks: int
    cost_usd: float
    cost_saved_usd: float
    paths: dict[PathName, PathStats]


class BreakerSnapshot(BaseModel):
    state: Literal["closed", "open", "half_open"]
    changes: int
    recent_failures: int
    cooldown_remaining_s: float
    failures: int
    window_s: float
    cooldown_s: float


class Health(BaseModel):
    gateway: str
    worker: str
    mock_cloud: str


class CacheEntry(BaseModel):
    id: int
    prompt: str
    output: Any
    hits: int
    last_similarity: float | None
    created_at: str
    expires_at: str


class CacheGroup(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    schema_hash: str
    schema_: dict[str, Any] = Field(alias="schema")
    threshold: float
    entries: list[CacheEntry]


# Server-sent events of /v1/generate/stream. The SSE event name selects the payload:
# path -> PathEvent, token -> TokenEvent, done -> GenerateResponse, error -> ErrorEvent.
class PathEvent(BaseModel):
    path: PathName
    reason: str | None


class TokenEvent(BaseModel):
    text: str
    allowed: int  # tokens the grammar allowed at this step
    vocab: int
    mask_ms: float


class ErrorEvent(BaseModel):
    code: str
    message: str
    status: int


StreamEvent = PathEvent | TokenEvent | GenerateResponse | ErrorEvent


# bench/results/summary.json, written by bench/scripts/plots.py and served by /v1/bench.
class GrammarBench(BaseModel):
    condition: str
    runs: int
    valid_rate: float
    tok_s: float | None
    mask_ms_p50: float | None
    mask_ms_p99: float | None


class SweepPoint(BaseModel):
    threshold: float
    hit_rate: float
    false_hit_rate: float


class Latency(BaseModel):
    p50: float
    p99: float


class CacheBench(BaseModel):
    sweep: list[SweepPoint]
    chosen_threshold: float | None
    lookup_exact_ms: Latency
    lookup_semantic_ms: Latency


class FailoverBench(BaseModel):
    failure_type: str
    failure_rate: float
    requests: int
    valid_rate: float
    local_share: float
    failover_ms_p50: float | None
    failover_ms_p99: float | None


class BenchSummary(BaseModel):
    generated_at: str
    machine: str
    grammar: list[GrammarBench]
    cache: CacheBench | None
    failover: list[FailoverBench]
