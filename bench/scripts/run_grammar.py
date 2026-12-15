"""Grammar engine benchmark (spec 15.1, H1 and H2) on the local MLX model.

Conditions. All are greedy and use the same model and max_tokens:
  unconstrained  the user prompt plus "Answer in JSON." No schema, no mask.
  prompt_only    the schema in the system prompt (gateway.worker.prompt). No mask.
  ours           the same prompt, decoded with this repo's grammar mask.
  outlines       the same prompt, decoded with Outlines' JSON Schema constraint.

Each prompt runs all conditions in turn, so slow drift (heat, swap) hits every condition.
Writes bench/results/grammar.csv (one row per request, written as it runs) and
bench/results/grammar_summary.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import jsonschema
import numpy as np
from common import RESULTS, ROOT, header

from gateway.grammar.masker import Masker
from gateway.grammar.sampler import LogitsFn, generate
from gateway.grammar.schema_to_cfg import compile_schema
from gateway.worker.mlx_backend import MLXBackend
from gateway.worker.prompt import build_messages

CONDITIONS = ("unconstrained", "prompt_only", "ours", "outlines")
FIELDS = (
    "repeat condition schema prompt valid valid_lenient tokens ttft_ms seconds decode_tok_s "
    "mask_ms_mean mask_ms_max output"
).split()


def free_decode(step: LogitsFn, eos: set[int], max_tokens: int) -> Iterator[int]:
    """Greedy decoding without a mask."""
    tok: int | None = None
    for _ in range(max_tokens):
        tok = int(np.argmax(step(tok)))
        if tok in eos:
            return
        yield tok


def is_valid(text: str, schema: dict[str, Any]) -> bool:
    try:
        return jsonschema.Draft202012Validator(schema).is_valid(json.loads(text))
    except ValueError:
        return False


def timed(chunks: Iterator[bytes]) -> tuple[str, int, float, float]:
    """Text, token count, time to first token (s) and total time (s) of a stream of tokens."""
    t0, ttft, parts = time.perf_counter(), 0.0, []
    for part in chunks:
        ttft = ttft or time.perf_counter() - t0
        parts.append(part)
    # Join bytes before decoding: one token can hold half of a UTF-8 character.
    return b"".join(parts).decode("utf-8", "replace"), len(parts), ttft, time.perf_counter() - t0


Runner = Callable[[str, dict[str, Any]], Iterator[bytes]]


def local_runners(backend: MLXBackend, max_tokens: int, mask_ms: list[float]) -> dict[str, Runner]:
    """The three conditions that use this repo's decode loop; mask_ms collects ours."""
    eos = set(backend.tokenizer.eos_token_ids)
    token_bytes = backend.masker.trie.token_bytes

    def free(messages: list[dict[str, str]]) -> Iterator[bytes]:
        for t in free_decode(backend.logits_fn(messages), eos, max_tokens):
            yield token_bytes[t] or b""  # control tokens have no bytes

    def ours(prompt: str, schema: dict[str, Any]) -> Iterator[bytes]:
        step = backend.logits_fn(build_messages(prompt, schema))
        mask_ms.clear()
        for e in generate(step, compile_schema(schema), backend.masker, max_tokens):
            if e.mask_ms > 0:  # 0 marks tokens forced by the budget guard
                mask_ms.append(e.mask_ms)
            yield e.data

    return {
        "unconstrained": lambda p, s: free([{"role": "user", "content": f"{p}\nAnswer in JSON."}]),
        "prompt_only": lambda p, s: free(build_messages(p, s)),
        "ours": ours,
    }


def outlines_runner(backend: MLXBackend, max_tokens: int) -> Runner:
    # Imported here: the other conditions run without Outlines (uv run --group baseline).
    from outlines import from_mlxlm
    from outlines.inputs import Chat
    from outlines.types import JsonSchema

    model = from_mlxlm(backend.model, backend.tokenizer)

    def run(prompt: str, schema: dict[str, Any]) -> Iterator[bytes]:
        chat = Chat(build_messages(prompt, schema))
        for text in model.stream(chat, JsonSchema(json.dumps(schema)), max_tokens=max_tokens):
            yield text.encode()

    return run


def pct(values: list[float], q: float) -> float | None:
    return round(float(np.percentile(values, q)), 3) if values else None


def stats(rs: list[dict[str, Any]], masks: list[float]) -> dict[str, float | None]:
    speed = [r["decode_tok_s"] for r in rs if r["decode_tok_s"]]
    return {
        "valid_rate": round(sum(r["valid"] for r in rs) / len(rs), 4),
        "valid_rate_lenient": round(sum(r["valid_lenient"] for r in rs) / len(rs), 4),
        "decode_tok_s_p50": pct(speed, 50),
        "decode_tok_s_mean": round(float(np.mean(speed)), 2) if speed else None,
        "ttft_ms_p50": pct([r["ttft_ms"] for r in rs], 50),
        "ttft_ms_p99": pct([r["ttft_ms"] for r in rs], 99),
        "tokens_mean": round(float(np.mean([r["tokens"] for r in rs])), 1),
        "mask_ms_p50": pct(masks, 50),
        "mask_ms_p99": pct(masks, 99),
        "mask_ms_mean": round(float(np.mean(masks)), 3) if masks else None,
    }


def summarize(rows: list[dict[str, Any]], masks: dict[int, list[float]]) -> list[dict[str, Any]]:
    """Pooled metrics per condition, and the spread (max - min) of each across repeats."""
    out = []
    for cond in dict.fromkeys(r["condition"] for r in rows):
        rs = [r for r in rows if r["condition"] == cond]
        m = masks if cond == "ours" else {}
        per = [stats([r for r in rs if r["repeat"] == k], m.get(k, [])) for k in masks]
        pooled = stats(rs, [x for v in m.values() for x in v])
        spread = {}
        for k in pooled:
            if vals := [v for p in per if (v := p[k]) is not None]:
                spread[k] = round(max(vals) - min(vals), 3)
        out.append({"condition": cond, "runs": len(rs), **pooled, "spread": spread})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="mlx-community/Qwen2.5-3B-Instruct-4bit")
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--limit", type=int, default=None, help="use only the first N schemas")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--conditions", nargs="+", choices=CONDITIONS, default=list(CONDITIONS))
    args = ap.parse_args()

    backend = MLXBackend(args.model)
    mask_ms: list[float] = []
    run = local_runners(backend, args.max_tokens, mask_ms)
    if "outlines" in args.conditions:
        run["outlines"] = outlines_runner(backend, args.max_tokens)
    run = {k: run[k] for k in CONDITIONS if k in args.conditions}
    cases = json.loads((ROOT / "bench/datasets/schemas.json").read_text())[: args.limit]
    for fn in run.values():  # warm-up (spec 15.5), not recorded
        timed(fn("Warm up: reply with any valid answer.", cases[0]["schema"]))

    rows: list[dict[str, Any]] = []
    all_masks: dict[int, list[float]] = {}
    out_path = RESULTS / "grammar.csv"
    with out_path.open("w", newline="") as f:
        f.write(header(model=args.model, max_tokens=args.max_tokens, trie_s=backend.trie_build_s))
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for rep in range(args.repeats):
            backend.masker = Masker(backend.masker.trie)  # each repeat starts with a cold cache
            all_masks[rep] = []
            for case, i, prompt in ((c, i, p) for c in cases for i, p in enumerate(c["prompts"])):
                for cond, fn in run.items():
                    text, n, ttft, secs = timed(fn(prompt, case["schema"]))
                    lo, hi = text.find("{"), text.rfind("}")
                    valid = is_valid(text, case["schema"])
                    masks = list(mask_ms) if cond == "ours" else []
                    all_masks[rep] += masks
                    row = {
                        "repeat": rep,
                        "condition": cond,
                        "schema": case["name"],
                        "prompt": i,
                        "valid": valid,
                        "valid_lenient": valid or is_valid(text[lo : hi + 1], case["schema"]),
                        "tokens": n,
                        "ttft_ms": round(ttft * 1000, 1),
                        "seconds": round(secs, 3),
                        "decode_tok_s": round((n - 1) / (secs - ttft), 2) if n > 1 else None,
                        "mask_ms_mean": round(float(np.mean(masks)), 3) if masks else None,
                        "mask_ms_max": round(max(masks), 2) if masks else None,
                        "output": text,
                    }
                    rows.append(row)
                    writer.writerow(row)
                    f.flush()
                    print(f"[{rep}:{case['name']}/{i}] {cond:>13} {valid=} {n} tok {secs:.1f}s")

    summary = {
        "model": args.model,
        "machine": header().lstrip("# ").strip(),
        "trie_build_s": round(backend.trie_build_s, 2),
        "repeats": args.repeats,
        "conditions": summarize(rows, all_masks),
    }
    (RESULTS / "grammar_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    for c in summary["conditions"]:
        print(c)


if __name__ == "__main__":
    main()
