"""Shared benchmark helpers (spec 15.5: record hardware and versions in every results file)."""

import platform
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "bench/results"


def header(**extra: object) -> str:
    def v(pkg: str) -> str:
        try:
            return version(pkg)
        except PackageNotFoundError:
            return "none"

    parts = [platform.platform(), platform.machine(), f"python={platform.python_version()}"]
    parts += [f"{p}={v(p)}" for p in ("mlx", "mlx-lm", "sentence-transformers", "torch")]
    parts += [f"{k}={val}" for k, val in extra.items()]
    return "# " + " ".join(parts) + "\n"
