"""Collect the benchmark results into summary.json (served by GET /v1/bench) and draw plots.

Reads grammar_summary.json, cache_summary.json, cache_sweep.csv and failover_summary.json
from bench/results. A missing input leaves its section empty, so this runs at any stage.
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from typing import Any

import matplotlib

matplotlib.use("Agg")  # files only, no window
import matplotlib.pyplot as plt
from common import RESULTS, header

from gateway.core.models import BenchSummary

INK, GRAPHITE, RULE = "#17201c", "#56605b", "#dce1dd"
plt.rcParams.update(
    {
        "axes.edgecolor": RULE,
        "axes.labelcolor": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": GRAPHITE,
        "ytick.color": GRAPHITE,
        "font.size": 10,
        "savefig.dpi": 160,
        "savefig.bbox": "tight",
    }
)


def load(name: str) -> Any:
    path = RESULTS / name
    return json.loads(path.read_text()) if path.exists() else None


def sweep() -> list[dict[str, float]]:
    path = RESULTS / "cache_sweep.csv"
    if not path.exists():
        return []
    lines = [line for line in path.read_text().splitlines() if not line.startswith("#")]
    keys = ("threshold", "hit_rate", "false_hit_rate")
    return [{k: float(row[k]) for k in keys} for row in csv.DictReader(lines)]


def build(grammar: Any, cache: Any, failover: Any) -> BenchSummary:
    return BenchSummary.model_validate(
        {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "machine": header().lstrip("# ").strip(),
            "grammar": [
                {
                    "condition": c["condition"],
                    "runs": c["runs"],
                    "valid_rate": c["valid_rate"],
                    "tok_s": c["decode_tok_s_p50"],
                    "mask_ms_p50": c["mask_ms_p50"],
                    "mask_ms_p99": c["mask_ms_p99"],
                }
                for c in (grammar or {}).get("conditions", [])
            ],
            "cache": {
                "sweep": sweep(),
                "chosen_threshold": cache["chosen_threshold"],
                "lookup_exact_ms": cache["lookup_exact_ms"],
                "lookup_semantic_ms": cache["lookup_semantic_ms"],
            }
            if cache
            else None,
            "failover": (failover or {}).get("runs", []),
        }
    )


def label_bars(ax: Any, bars: Any, fmt: str) -> None:
    for b in bars:
        ax.annotate(
            format(b.get_width(), fmt),
            (b.get_width(), b.get_y() + b.get_height() / 2),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            color=INK,
        )


def plot_grammar(s: BenchSummary) -> None:
    rows = s.grammar
    names = [r.condition.replace("_", "-") for r in rows]
    fig, (left, right) = plt.subplots(1, 2, figsize=(9, 2.8), sharey=True)
    label_bars(left, left.barh(names, [r.valid_rate for r in rows], color=INK, height=0.6), ".0%")
    left.set_xlim(0, 1.18)
    left.set_title("Schema-valid outputs", loc="left", color=INK)
    speed = [r.tok_s or 0 for r in rows]
    label_bars(right, right.barh(names, speed, color=GRAPHITE, height=0.6), ".1f")
    right.set_xlim(0, max(speed) * 1.25)
    right.set_title("Decode speed, tokens/s (p50)", loc="left", color=INK)
    left.invert_yaxis()
    fig.savefig(RESULTS / "grammar.png")


def plot_cache(s: BenchSummary) -> None:
    assert s.cache is not None
    pts = s.cache.sweep
    fig, ax = plt.subplots(figsize=(7, 3.2))
    xs = [p.threshold for p in pts]
    ax.plot(xs, [p.hit_rate for p in pts], color=INK, lw=2, marker="o", ms=4, label="Hit rate")
    ax.plot(
        xs,
        [p.false_hit_rate for p in pts],
        color=GRAPHITE,
        lw=2,
        ls="--",
        marker="s",
        ms=4,
        label="False-hit rate (hard negatives)",
    )
    ax.axhline(0.01, color=RULE, lw=1)
    ax.annotate("1% target", (xs[0], 0.01), xytext=(0, 4), textcoords="offset points")
    ax.set_xlabel("Cosine similarity threshold")
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.legend(frameon=False, loc="upper right")
    chosen = s.cache.chosen_threshold
    title = "no threshold meets the 1% target" if chosen is None else f"chosen threshold {chosen}"
    ax.set_title(f"Semantic cache: {title}", loc="left", color=INK)
    fig.savefig(RESULTS / "cache_sweep.png")


def plot_failover(s: BenchSummary) -> None:
    kinds = list(dict.fromkeys(r.failure_type for r in s.failover))
    fig, grid = plt.subplots(1, len(kinds), figsize=(10, 2.8), sharey=True, squeeze=False)
    axes = grid[0]
    for ax, kind in zip(axes, kinds, strict=True):
        rows = [r for r in s.failover if r.failure_type == kind and r.failover_ms_p99 is not None]
        xs = [f"{r.failure_rate:.0%}" for r in rows]
        bars = ax.bar(xs, [r.failover_ms_p99 or 0 for r in rows], color=INK, width=0.6)
        ax.bar_label(bars, fmt="%.0f", color=INK, padding=2)
        ax.axhline(500, color=GRAPHITE, lw=1, ls="--")
        ax.set_title(kind.replace("_", " "), loc="left", color=INK)
        ax.set_xlabel("Cloud failure rate")
    axes[0].set_ylabel("Failover p99 (ms)")
    axes[0].annotate("500 ms target", (0, 500), xytext=(0, 4), textcoords="offset points")
    fig.savefig(RESULTS / "failover.png")


def main() -> None:
    names = ("grammar_summary.json", "cache_summary.json", "failover_summary.json")
    s = build(*(load(n) for n in names))
    (RESULTS / "summary.json").write_text(s.model_dump_json(indent=2) + "\n")
    if s.grammar:
        plot_grammar(s)
    if s.cache and s.cache.sweep:
        plot_cache(s)
    if s.failover:
        plot_failover(s)
    print(f"wrote {RESULTS / 'summary.json'} and plots")


if __name__ == "__main__":
    main()
