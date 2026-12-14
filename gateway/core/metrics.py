"""Aggregate logged requests into dashboard metrics."""

from __future__ import annotations

from typing import Any

import numpy as np

from gateway.core.models import Metrics, PathName, PathStats


def _rate(n: float, total: int) -> float | None:
    return round(n / total, 4) if total else None


def summarize(rows: list[dict[str, Any]], window_s: int, cost_per_request: float) -> Metrics:
    answered = [r for r in rows if not r["error"]]
    paths: dict[PathName, PathStats] = {}
    for name in ("cache", "cloud", "local"):
        rs = [r for r in answered if r["path"] == name]
        lat = [r["latency_ms"] for r in rs]
        p50, p99 = (
            (round(float(x), 1) for x in np.percentile(lat, [50, 99])) if lat else (None, None)
        )
        tps = None
        if name == "local":  # decode speed: tokens after the first one
            gen = [
                (r["tokens"], (r["latency_ms"] - r["ttft_ms"]) / 1000)
                for r in rs
                if r["tokens"] and r["ttft_ms"] is not None and r["latency_ms"] > r["ttft_ms"]
            ]
            secs = sum(s for _, s in gen)
            tps = round(sum(t for t, _ in gen) / secs, 1) if secs > 0 else None
        valid = sum(r["valid"] for r in rs)
        paths[name] = PathStats(
            count=len(rs),
            valid_rate=_rate(valid, len(rs)),
            p50_ms=p50,
            p99_ms=p99,
            tokens_per_s=tps,
        )
    n_cache = paths["cache"].count
    return Metrics(
        window_s=window_s,
        total=len(rows),
        answered=len(answered),
        errors=len(rows) - len(answered),
        valid_rate=_rate(sum(r["valid"] for r in answered), len(answered)),
        cache_hit_rate=_rate(n_cache, len(answered)),
        fallbacks=sum(
            1
            for r in answered
            if r["path"] == "local" and r["fallback_reason"] not in (None, "forced_local")
        ),
        cost_usd=round(sum(r["cost_usd"] or 0.0 for r in answered), 6),
        cost_saved_usd=round(n_cache * cost_per_request, 6),
        paths=paths,
    )
