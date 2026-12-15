"""Correct values: field accuracy on SGD user turns, grammar-constrained vs prompt-only.

A fixed sample of SGD booking turns (the same number per service, all turn kinds) goes to the
local model with the agent's own field prompt and schema (agent/core.py), greedy, 160 tokens:
  prompt_only  the schema in the system prompt, no mask (a plain local call).
  ours         the same prompt with this repo's grammar mask (what SchemaGate returns).
Values match SGD's accepted variants (spoken or canonical, case ignored; agent/sgd.py score).
  precision  share of returned values that agree with SGD's state after the turn: a value the
             user only accepts or repeats is right, since merging it changes nothing.
  recall     share of the values the user gives in this turn (SGD's user INFORM/SELECT acts).
"valid" is strict; values are read from the outermost {...} so prompt-only is not scored as
empty for a code fence alone.
"raw" scores the model's values; "grounded" scores them after the agent's span check.
Writes bench/results/sgd_extract.csv and bench/results/sgd_extract_summary.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from typing import Any

import jsonschema
from common import RESULTS, header
from run_grammar import is_valid, local_runners, timed

from agent import sgd
from agent.core import extract_prompt, ground
from gateway.worker.mlx_backend import MLXBackend

CONDITIONS = ("prompt_only", "ours")
MAX_TOKENS = 160  # the agent's extract budget (agent/core.py)


def values_of(text: str, schema: dict[str, Any], service: dict[str, Any]) -> dict[str, Any]:
    lo, hi = text.find("{"), text.rfind("}")
    try:
        out = json.loads(text[lo : hi + 1])
        jsonschema.validate(out, schema)
    except (ValueError, jsonschema.ValidationError):
        return {}
    return sgd.read_extraction(out, service)  # what the agent keeps from the same output


def prf(ok: int, predicted: int, hit: int, gold: int) -> dict[str, float]:
    p = ok / predicted if predicted else 0.0
    r = hit / gold if gold else 0.0
    return {
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "turns": len(rows),
        "valid_rate": round(sum(r["valid"] for r in rows) / len(rows), 4),
    }
    gold = sum(r["gold_n"] for r in rows)
    for kind in ("raw", "grounded"):
        ok, n, hit = (sum(r[f"{kind}_{x}"] for r in rows) for x in ("ok", "n", "hit"))
        out[kind] = prf(ok, n, hit, gold)
        out[kind]["turn_exact"] = round(
            sum(r[f"{kind}_ok"] == r[f"{kind}_n"] and r[f"{kind}_hit"] == r["gold_n"] for r in rows)
            / len(rows),
            4,
        )
    stated = [r for r in rows if r["gold_intent"]]
    out["intent_accuracy_when_stated"] = (
        round(sum(r["intent"] == r["gold_intent"] for r in stated) / len(stated), 4)
        if stated
        else None
    )
    out["span_check_dropped"] = {
        "right": sum(r["raw_ok"] - r["grounded_ok"] for r in rows),
        "wrong": sum(
            (r["raw_n"] - r["raw_ok"]) - (r["grounded_n"] - r["grounded_ok"]) for r in rows
        ),
    }
    out["seconds_mean"] = round(sum(r["seconds"] for r in rows) / len(rows), 2)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="mlx-community/Qwen2.5-3B-Instruct-4bit")
    ap.add_argument("--per-service", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7, help="another seed draws other turns")
    args = ap.parse_args()

    ds = sgd.load()
    rng = random.Random(args.seed)
    all_cases = sgd.cases(ds)
    cases = [
        c
        for service in sgd.SERVICES.values()
        for c in rng.sample([c for c in all_cases if c.service == service], args.per_service)
    ]
    schemas = {s: sgd.extraction_schema(ds.services[s]) for s in sgd.SERVICES.values()}

    backend = MLXBackend(args.model)
    run = local_runners(backend, MAX_TOKENS, [])
    for cond in CONDITIONS:  # warm-up, not recorded
        timed(run[cond]("Warm up.", schemas[cases[0].service]))

    rows: list[dict[str, Any]] = []
    with (RESULTS / "sgd_extract.csv").open("w", newline="") as f:
        f.write(header(model=args.model, max_tokens=MAX_TOKENS))
        writer: csv.DictWriter[str] | None = None
        for i, c in enumerate(cases):
            prompt, schema = extract_prompt(c.context, c.message), schemas[c.service]
            for cond in CONDITIONS:
                text, n, _, secs = timed(run[cond](prompt, schema))
                values = values_of(text, schema, ds.services[c.service])
                intent = values.pop("intent", None)
                kept, _ = ground(ds.services[c.service], values, f"{c.context}\n{c.message}")
                row = {
                    "condition": cond,
                    "dialogue": c.dialogue_id,
                    "turn": c.turn,
                    "service": c.service,
                    "valid": is_valid(text, schema),
                    "tokens": n,
                    "seconds": round(secs, 2),
                    "gold_n": len(c.slots),
                    "raw_n": len(values),
                    "raw_ok": sgd.score(values, c.state),
                    "raw_hit": sgd.score(values, c.slots),
                    "grounded_n": len(kept),
                    "grounded_ok": sgd.score(kept, c.state),
                    "grounded_hit": sgd.score(kept, c.slots),
                    "gold_intent": c.intent or "",
                    "intent": intent or "",
                    "gold": json.dumps(c.slots),
                    "output": text,
                }
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
                rows.append(row)
            print(f"{i + 1}/{len(cases)}", flush=True)

    summary = {
        "model": args.model,
        "sample": f"{args.per_service} turns per service, seed {args.seed}, all turn kinds",
        **{cond: summarize([r for r in rows if r["condition"] == cond]) for cond in CONDITIONS},
    }
    (RESULTS / "sgd_extract_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(header(), json.dumps(summary, indent=2), sep="")


if __name__ == "__main__":
    main()
