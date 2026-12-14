"""Phase 1 grammar check: constrained decoding on the local model (spec H1, H2).

Writes one row per request to bench/results/grammar.csv and prints the valid rate,
mask time per token (p50/p99) and decode speed.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import time
from importlib.metadata import version
from pathlib import Path

import jsonschema
import numpy as np

from gateway.grammar.sampler import generate
from gateway.grammar.schema_to_cfg import compile_schema
from gateway.worker.mlx_backend import MLXBackend

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="mlx-community/Qwen2.5-3B-Instruct-4bit")
    ap.add_argument("--max-tokens", type=int, default=256)
    args = ap.parse_args()

    backend = MLXBackend(args.model)
    print(f"trie build: {backend.trie_build_s:.2f} s")
    cases = json.loads((ROOT / "bench/datasets/schemas.json").read_text())
    rows, mask_ms, sampled_mask_ms = [], [], []
    for case in cases:
        schema, grammar = case["schema"], compile_schema(case["schema"])
        # The grammar forces compact JSON, so ask for it: spaced examples distort the model.
        compact = json.dumps(schema, separators=(",", ":"))
        system = f"Answer only with compact JSON (no spaces) that matches this schema:\n{compact}"
        for prompt in case["prompts"]:
            step = backend.logits_fn(
                [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
            )
            t0 = time.perf_counter()
            events = list(generate(step, grammar, backend.masker, args.max_tokens))
            seconds = time.perf_counter() - t0
            raw = b"".join(e.data for e in events)
            out = raw.decode(errors="replace")
            try:
                jsonschema.validate(json.loads(raw.decode()), schema)
                valid = True
            except (ValueError, jsonschema.ValidationError):
                valid = False
            mask_ms += [e.mask_ms for e in events]
            sampled_mask_ms += [e.mask_ms for e in events if e.mask_ms > 0]
            rows.append(
                {"schema": case["name"], "valid": valid, "tokens": len(events),
                 "seconds": round(seconds, 3), "tok_per_s": round(len(events) / seconds, 1),
                 "mask_ms_max": round(max(e.mask_ms for e in events), 2), "output": out}
            )  # fmt: skip
            print(f"[{case['name']}] valid={valid} {len(events)} tok {seconds:.2f}s {out}")

    out_path = ROOT / "bench/results/grammar.csv"
    with out_path.open("w", newline="") as f:
        f.write(
            f"# {platform.platform()} {platform.machine()} model={args.model} "
            f"mlx={version('mlx')} mlx_lm={version('mlx-lm')}\n"
        )
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    p50, p99 = np.percentile(sampled_mask_ms, [50, 99])
    total_tokens = sum(r["tokens"] for r in rows)
    total_s = sum(r["seconds"] for r in rows)
    print(
        f"valid {sum(r['valid'] for r in rows)}/{len(rows)} | mask ms p50={p50:.3f} "
        f"p99={p99:.1f} max={max(mask_ms):.1f} | {total_tokens / total_s:.1f} tok/s | {out_path}"
    )


if __name__ == "__main__":
    main()
