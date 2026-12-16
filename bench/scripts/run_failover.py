"""Failover benchmark (spec 15.3, H4) and cost estimate (spec 15.4).

The gateway, the mock cloud and the fake worker run in one process, so these numbers
measure routing and failover, not model speed (run_grammar.py measures the model).
Writes bench/results/failover.csv (one row per run) and failover_summary.json.
"""

from __future__ import annotations

import csv
import json
import logging
import random
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import numpy as np
import structlog
from common import RESULTS, header
from fastapi.testclient import TestClient

from gateway.api.main import create_app
from gateway.config import Settings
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
TYPES = ("503", "429", "timeout", "invalid_json")
RATES = (0.0, 0.1, 0.5, 1.0)
REQUESTS, REPEATS = 50, 3
ITEMS = ("blue shirts", "steel mugs", "desk lamps", "rain jackets", "tea tins")
CITIES = ("Pune", "Delhi", "Chennai", "Jaipur")


def prompt(i: int) -> str:
    return f"Extract the order: {i % 9 + 1} {ITEMS[i % 5]}, size M, deliver to {CITIES[i % 4]}."


def gateway(tmp: Path) -> TestClient:
    settings = Settings(
        _env_file=None,
        db_path=tmp / "bench.db",
        index_dir=tmp / "index",
        bench_dir=tmp,
        embed_model="fake",
    )
    app = create_app(
        settings,
        cloud_transport=httpx.ASGITransport(app=create_cloud(settings)),
        worker_transport=httpx.ASGITransport(app=create_worker(FakeBackend())),
    )
    return TestClient(app, base_url="http://localhost")


def ask(c: TestClient, text: str, use_cache: bool) -> dict[str, Any]:
    body = {"prompt": text, "schema": ORDER, "options": {"use_cache": use_cache}}
    t0 = time.perf_counter()
    r = c.post("/v1/generate", json=body)
    ms = (time.perf_counter() - t0) * 1000
    out = r.json() if r.status_code == 200 else None
    valid = out is not None and jsonschema.Draft202012Validator(ORDER).is_valid(out["output"])
    return {
        "valid": valid,
        "path": out["path"] if out else None,
        "latency_ms": ms,
        "failover_ms": out.get("failover_ms") if out else None,
    }


def run(kind: str, rate: float) -> tuple[list[dict[str, Any]], int]:
    """One run on a fresh gateway: one warm-up with a healthy cloud, then REQUESTS requests."""
    with tempfile.TemporaryDirectory() as d, gateway(Path(d)) as c:
        ask(c, prompt(-1), use_cache=False)
        chaos = {"failure_rate": rate, "failure_type": kind, "latency_ms": 0}
        c.put("/v1/chaos", json=chaos).raise_for_status()
        rows = [ask(c, prompt(i), use_cache=False) for i in range(REQUESTS)]
        return rows, int(c.get("/v1/breaker").json()["changes"])


def pct(values: list[float], q: float) -> float | None:
    return round(float(np.percentile(values, q)), 2) if values else None


def cost(rate: float, kind: str = "503", distinct: int = 100, seed: int = 0) -> dict[str, Any]:
    """Each prompt is asked twice in random order, with the cache on (spec 15.4).

    Requests arrive faster than one per second, so at a 10% failure rate the breaker
    (3 failures in 30 s) opens and most cloud traffic moves to the local model.
    """
    workload = [prompt(i) + f" Ref {i}." for i in range(distinct)] * 2
    random.Random(seed).shuffle(workload)
    price = Settings(_env_file=None).cloud_cost_per_request_usd
    with tempfile.TemporaryDirectory() as d, gateway(Path(d)) as c:
        chaos = {"failure_rate": rate, "failure_type": kind, "latency_ms": 0}
        c.put("/v1/chaos", json=chaos).raise_for_status()
        rows = [ask(c, p, use_cache=True) for p in workload]
    n = len(rows)
    by = {p: sum(r["path"] == p for r in rows) for p in ("cache", "cloud", "local")}
    per_k = 1000 / n
    return {
        "failure_rate": rate,
        "requests": n,
        "assumptions": f"each prompt asked twice; cloud fails {rate:.0%} ({kind}); "
        f"${price} per successful cloud call; failed calls are free",
        "answered": by,
        "failed": n - sum(r["valid"] for r in rows),
        "gateway_usd_per_1k": round(by["cloud"] * price * per_k, 4),
        "baseline_usd_per_1k": round(n * (1 - rate) * price * per_k, 4),
        "baseline_failed_per_1k": round(n * rate * per_k),
        "gateway_failed_per_1k": round((n - sum(r["valid"] for r in rows)) * per_k),
    }


def main() -> None:
    # One log line per request hides the results.
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))
    lines, summary = [], []
    for kind in TYPES:
        for rate in RATES:
            runs = [run(kind, rate) for _ in range(REPEATS)]
            rows = [r for rs, _ in runs for r in rs]
            for k, (rs, changes) in enumerate(runs):
                lat = [r["latency_ms"] for r in rs]
                lines.append(
                    {
                        "failure_type": kind,
                        "failure_rate": rate,
                        "repeat": k,
                        "requests": len(rs),
                        "valid_rate": sum(r["valid"] for r in rs) / len(rs),
                        "local_share": sum(r["path"] == "local" for r in rs) / len(rs),
                        "latency_ms_p50": pct(lat, 50),
                        "latency_ms_p99": pct(lat, 99),
                        "breaker_changes": changes,
                    }
                )
            fo = [r["failover_ms"] for r in rows if r["failover_ms"] is not None]
            lat = [r["latency_ms"] for r in rows]
            valid = [line["valid_rate"] for line in lines[-REPEATS:]]
            summary.append(
                {
                    "failure_type": kind,
                    "failure_rate": rate,
                    "requests": len(rows),
                    "valid_rate": sum(r["valid"] for r in rows) / len(rows),
                    "valid_rate_spread": round(max(valid) - min(valid), 4),
                    "local_share": sum(r["path"] == "local" for r in rows) / len(rows),
                    "failover_ms_p50": pct(fo, 50),
                    "failover_ms_p99": pct(fo, 99),
                    "failovers": len(fo),
                    "latency_ms_p50": pct(lat, 50),
                    "latency_ms_p99": pct(lat, 99),
                    "breaker_changes_mean": round(
                        sum(line["breaker_changes"] for line in lines[-REPEATS:]) / REPEATS, 2
                    ),
                }
            )
            s = summary[-1]
            print(
                f"{kind:>12} {rate:>4.0%}: valid {s['valid_rate']:.1%} "
                f"local {s['local_share']:.0%} failover p99 {s['failover_ms_p99']} ms, "
                f"latency p99 {s['latency_ms_p99']} ms"
            )

    with (RESULTS / "failover.csv").open("w", newline="") as f:
        f.write(header(backend="fake", requests=REQUESTS, repeats=REPEATS))
        w = csv.DictWriter(f, fieldnames=list(lines[0]))
        w.writeheader()
        w.writerows(lines)
    result = {"runs": summary, "cost": [cost(0.0), cost(0.1)]}
    (RESULTS / "failover_summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["cost"], indent=2))


if __name__ == "__main__":
    main()
