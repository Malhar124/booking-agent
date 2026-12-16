"""Real schemas: how many of JSONSchemaBench's 9,558 real-world schemas the grammar compiles.

JSONSchemaBench (Geng et al. 2025, arXiv:2501.10868, MIT licence) is fetched once through the
Hugging Face rows API into data/jsonschemabench/ (gitignored). No model runs: this measures
coverage only. The compiler stops at the first unsupported feature, so the reasons count the
first blocker of each schema, not every gap.
Writes bench/results/jsonschemabench_summary.json.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
from common import RESULTS, ROOT, header

from gateway.grammar.schema_to_cfg import SchemaError, compile_schema

DATASET = "epfl-dlab/JSONSchemaBench"
SUBSETS = [
    "Glaiveai2K",
    "Github_trivial",
    "Github_easy",
    "Github_medium",
    "Github_hard",
    "Github_ultra",
    "JsonSchemaStore",
    "Kubernetes",
    "Snowplow",
    "WashingtonPost",
]
DATA = ROOT / "data/jsonschemabench/schemas.jsonl"
ROWS = "https://datasets-server.huggingface.co/rows"


def page(http: httpx.Client, params: dict[str, Any]) -> Any:
    """One page of rows; waits and retries when the API says 429 (it limits bursts)."""
    for attempt in range(8):
        r = http.get(ROWS, params=params)
        if r.status_code != 429:
            break
        time.sleep(float(r.headers.get("Retry-After", 2**attempt)))
    r.raise_for_status()
    return r.json()


def download(path: Path = DATA) -> Path:
    if path.exists():
        return path
    out = []
    with httpx.Client(timeout=60) as http:
        for subset in SUBSETS:
            for split in ("train", "val", "test"):
                offset = 0
                while True:
                    q = {"dataset": DATASET, "config": subset, "split": split}
                    rows = page(http, q | {"offset": offset, "length": 100})
                    for row in rows["rows"]:
                        out.append(
                            {
                                "subset": subset,
                                "id": row["row"]["unique_id"],
                                "schema": row["row"]["json_schema"],
                                "truncated": "json_schema" in row.get("truncated_cells", []),
                            }
                        )
                    offset += len(rows["rows"])
                    if not rows["rows"] or offset >= rows["num_rows_total"]:
                        break
            print(f"{subset}: {sum(o['subset'] == subset for o in out)}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(o) + "\n" for o in out))
    return path


def blocker(text: str) -> str:
    """'ok', or the first reason the compiler gives up, in a few words."""
    try:
        compile_schema(json.loads(text))
        return "ok"
    except json.JSONDecodeError:
        return "not JSON"
    except RecursionError:
        return "nesting too deep"
    except SchemaError as e:
        msg = str(e).split(": ", 1)[-1]
        if m := re.match(r"unsupported keyword\(s\): ([^,]+)", msg):
            return f"keyword {m[1]}"
        if "start the same" in msg:
            return "choices that start the same"
        if "cannot be used with" in msg:
            return f"other keywords with {msg.split()[-1]}"
        if "is recursive" in msg:
            return "recursive $ref"
        if "is supported as '$ref'" in msg or "points to nothing" in msg:
            return "$ref to another document, or to nothing"
        if "needs 'type'" in msg:
            return "no type (any value)"
        if "additionalProperties" in msg:
            return "additionalProperties schema"
        return msg.split(":")[0][:40]


def main() -> None:
    rows = [json.loads(line) for line in download().read_text().splitlines()]
    per: dict[str, Counter[str]] = {s: Counter() for s in SUBSETS}
    for r in rows:
        per[r["subset"]]["truncated by the API" if r["truncated"] else blocker(r["schema"])] += 1
    total = sum(per.values(), Counter())
    n = sum(total.values())
    summary: dict[str, Any] = {
        "source": f"{DATASET} (MIT), rows API",
        "schemas": n,
        "compiled": total["ok"],
        "coverage": round(total["ok"] / n, 4),
        "by_subset": {
            s: {"schemas": sum(c.values()), "coverage": round(c["ok"] / max(1, sum(c.values())), 4)}
            for s, c in per.items()
        },
        "first_blockers": dict((total - Counter(ok=total["ok"])).most_common(15)),
    }
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / "jsonschemabench_summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(header(), json.dumps(summary, indent=2), sep="")


if __name__ == "__main__":
    main()
