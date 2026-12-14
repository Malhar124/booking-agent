"""H3: semantic cache threshold sweep and lookup latency (spec 15.2).

Builds a labelled pair set (paraphrases vs. hard negatives), embeds it with the real
embedder, sweeps the threshold from 0.90 to 0.99 and picks the lowest threshold with a
false-hit rate below 1%. False-hit rate = wrong hits / all hits.
"""

from __future__ import annotations

import asyncio
import csv
import json
import random
import tempfile
import time
from collections.abc import Callable
from itertools import product
from pathlib import Path

import numpy as np
from common import RESULTS, ROOT, header

from gateway.config import Settings
from gateway.core.cache import FlatIndex, SemanticCache
from gateway.core.schema_canon import sha256
from gateway.db import queries as queries_db
from gateway.db.connection import connect, now_iso
from gateway.embedding import HashEmbedder, make_embedder

TEMPLATES = [
    "Extract the order details: {q} {item}s, size {size}, deliver to {city}",
    "I want {q} {item}s in size {size} shipped to {city}.",
    "Please order {q} {item}s (size {size}) for delivery in {city}.",
    "Order request: {item} x{q}, size {size}, ship to {city}",
]
SLOTS = {
    "q": ["1", "2", "3", "4", "5"],
    "item": ["blue shirt", "black hoodie", "red cap", "green jacket", "white sneaker"],
    "size": ["S", "M", "L", "XL"],
    "city": ["Pune", "Mumbai", "Delhi", "Chennai", "Kolkata"],
}
# (base, paraphrase, negation) for intents where one word flips the meaning.
INTENTS = [
    ("Cancel my order {n}.", "Please cancel order {n}.", "Do not cancel my order {n}."),
    (
        "Refund order {n} to my card.",
        "Please refund order {n} to my card.",
        "Do not refund order {n} to my card.",
    ),
    ("Ship order {n} today.", "Please ship order {n} today.", "Do not ship order {n} today."),
    ("Mark invoice {n} as paid.", "Set invoice {n} to paid.", "Mark invoice {n} as unpaid."),
]


# A long prompt where one number changes: mean pooling dilutes a one-token change.
LONG = (
    "Extract the invoice. Vendor: Acme Corp, 14 Mill Road, Pune. Buyer: Blue River Traders. "
    "Items: steel brackets, hex bolts, door hinges, paint tins, wood screws and wall plugs. "
    "Payment terms: net 30, bank transfer only, late fee 2% per month. Notes: deliver to the "
    "back gate between 9 and 5, call ahead, and keep the packing list with the goods. "
    "Invoice number {n}. Total due: {amount} INR."
)


def build_pairs(seed: int = 0) -> list[dict[str, object]]:
    rng = random.Random(seed)
    pairs: list[dict[str, object]] = []
    combos = rng.sample(list(product(*SLOTS.values())), 40)
    for combo in combos:
        slots = dict(zip(SLOTS, combo, strict=True))
        for i, j in rng.sample([(i, j) for i in range(4) for j in range(4) if i < j], 2):
            pairs.append(
                {
                    "a": TEMPLATES[i].format(**slots),
                    "b": TEMPLATES[j].format(**slots),
                    "same": True,
                    "kind": "paraphrase",
                }
            )
        t = rng.choice(TEMPLATES)
        for key in rng.sample(list(SLOTS), 2):
            other = dict(slots, **{key: rng.choice([v for v in SLOTS[key] if v != slots[key]])})
            pairs.append(
                {
                    "a": t.format(**slots),
                    "b": t.format(**other),
                    "same": False,
                    "kind": f"changed_{key}",
                }
            )
    for base, para, neg in INTENTS:
        for n in rng.sample(range(1000, 9999), 10):
            pairs.append(
                {"a": base.format(n=n), "b": para.format(n=n), "same": True, "kind": "paraphrase"}
            )
            pairs.append(
                {"a": base.format(n=n), "b": neg.format(n=n), "same": False, "kind": "negation"}
            )
            pairs.append(
                {
                    "a": base.format(n=n),
                    "b": base.format(n=n + 1),
                    "same": False,
                    "kind": "changed_number",
                }
            )
    for n in rng.sample(range(1000, 9999), 10):
        a, b = rng.sample(range(10_000, 99_999), 2)
        pairs.append(
            {
                "a": LONG.format(n=n, amount=a),
                "b": LONG.format(n=n, amount=b),
                "same": False,
                "kind": "changed_number_long",
            }
        )
    return pairs


def percentiles(runs_ms: list[list[float]]) -> dict[str, float]:
    p50 = [float(np.percentile(ms, 50)) for ms in runs_ms]
    p99 = [float(np.percentile(ms, 99)) for ms in runs_ms]
    return {
        "p50": round(float(np.mean(p50)), 2),
        "p99": round(float(np.mean(p99)), 2),
        "p99_spread": round(max(p99) - min(p99), 2),
    }


def runs(fn: Callable[[str], object], queries: list[str]) -> dict[str, float]:
    for q in queries[:10]:
        fn(q)
    out = []
    for _ in range(3):
        ms = []
        for q in queries:
            t0 = time.perf_counter()
            fn(q)
            ms.append((time.perf_counter() - t0) * 1000)
        out.append(ms)
    return percentiles(out)


async def exact_lookup_runs(queries: list[str]) -> dict[str, float]:
    """The real exact-mode path (SemanticCache.lookup) over 10k entries in SQLite."""
    with tempfile.TemporaryDirectory() as tmp:
        db = await connect(Path(tmp) / "bench.db")
        await queries_db.upsert_schema(db, "s", "{}", 1.0)
        prompts = [*queries, *(f"filler prompt {i}" for i in range(10_000 - len(queries)))]
        await db.executemany(
            "INSERT INTO cache_entries (schema_hash, prompt, prompt_hash, output_json, faiss_id,"
            " created_at, expires_at) VALUES ('s', ?, ?, '{}', 0, ?, ?)",
            [(p, sha256(p), now_iso(), now_iso(3600)) for p in prompts],
        )
        await db.commit()
        cache = SemanticCache(db, HashEmbedder(), Path(tmp), 1.0, 1)
        for q in queries[:10]:
            await cache.lookup("s", q, "{}")
        out = []
        for _ in range(3):
            ms = []
            for q in queries:
                t0 = time.perf_counter()
                hit, _ = await cache.lookup("s", q, "{}")
                ms.append((time.perf_counter() - t0) * 1000)
                assert hit is not None
            out.append(ms)
        await db.close()
    return percentiles(out)


def main() -> None:
    settings = Settings()
    embedder = make_embedder(settings)
    pairs = build_pairs()
    (ROOT / "bench/datasets/paraphrases.jsonl").write_text(
        "".join(json.dumps(p) + "\n" for p in pairs)
    )
    texts = sorted({str(p[k]) for p in pairs for k in ("a", "b")})
    vec = {t: embedder.encode(t) for t in texts}
    sims = np.array([float(vec[str(p["a"])] @ vec[str(p["b"])]) for p in pairs])
    same = np.array([bool(p["same"]) for p in pairs])

    rows = []
    for t in [*np.round(np.arange(0.90, 0.9951, 0.005), 3).tolist(), 0.999]:
        hit = sims >= t
        tp, fp = int((hit & same).sum()), int((hit & ~same).sum())
        rows.append(
            {
                "threshold": t,
                "hit_rate": round(tp / int(same.sum()), 4),
                "false_hit_rate": round(fp / max(tp + fp, 1), 4),
                "negatives_hit": round(fp / int((~same).sum()), 4),
                "tp": tp,
                "fp": fp,
            }
        )
    # The lowest threshold with < 1% false hits that still hits something. None: no such threshold.
    chosen = next((r for r in rows if r["false_hit_rate"] < 0.01 and r["tp"] > 0), None)
    worst = sorted(
        (
            (float(sims[i]), pairs[i]["kind"], pairs[i]["b"])
            for i in range(len(pairs))
            if not same[i]
        ),
        reverse=True,
    )[:5]

    # Lookup latency over a 10k-entry cache, 3 runs of 200 lookups after a warm-up.
    index = FlatIndex(embedder.dim)
    noise = np.random.default_rng(0).normal(size=(10_000, embedder.dim)).astype(np.float32)
    noise /= np.linalg.norm(noise, axis=1, keepdims=True)
    index.add(np.arange(10_000, dtype=np.int64), noise)
    queries = texts[:200]
    semantic = runs(lambda q: index.search(embedder.encode(q), 4), queries)
    exact = asyncio.run(exact_lookup_runs(queries))

    out = RESULTS / "cache_sweep.csv"
    with out.open("w", newline="") as f:
        f.write(
            header(
                embed_model=settings.embed_model,
                device=settings.embed_device,
                pairs=len(pairs),
                positives=int(same.sum()),
            )
        )
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    summary = {
        "chosen_threshold": chosen["threshold"] if chosen else None,
        "chosen": chosen,
        "lookup_semantic_ms": semantic,
        "lookup_exact_ms": exact,
        "pairs": len(pairs),
        "hardest_negatives": [(round(float(s), 4), k, b) for s, k, b in worst],
    }
    (RESULTS / "cache_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    for r in rows:
        print(r)
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
