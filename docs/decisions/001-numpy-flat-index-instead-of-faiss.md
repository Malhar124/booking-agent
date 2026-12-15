# ADR-001: Use a numpy flat index instead of faiss-cpu

## Status
Accepted

## Date
2026-12-15

## Context
The spec puts one FAISS `IndexFlatIP` per schema hash behind the semantic cache. The gateway
also loads sentence-transformers, which loads torch. On macOS arm64 the `faiss-cpu` wheel
bundles its own OpenMP runtime, and torch brings a second one. With both loaded:

- `run_cache.py` crashed with a segfault (exit 139).
- A minimal script that imports faiss and then runs a parallel torch op aborted with
  "OMP Error #15" (exit -6). `OMP_NUM_THREADS=1` did not prevent it.

## Decision
Replace faiss with `FlatIndex` in `gateway/core/cache.py`: a numpy matrix of normalized vectors
per schema hash. Search is an exact inner product (cosine), the same math as `IndexFlatIP`.
Each index is saved as `data/index/{schema_hash}.npz` and rebuilt from SQLite when the file is
missing, damaged or out of step.

## Alternatives considered
- **`KMP_DUPLICATE_LIB_OK=TRUE`.** Hides the abort. The runtime's own error message calls this
  workaround unsafe: it "may cause crashes or silently produce incorrect results". Rejected: a
  cache must not risk wrong answers.
- **faiss from conda.** Shares one OpenMP runtime, but the project uses uv and PyPI wheels.
  Rejected: a second package manager for one index type.
- **An approximate index (hnswlib, usearch).** Another native dependency, and approximate
  search is not needed at this scale. Rejected.

## Consequences
- No native vector library, so no OpenMP clash. `gateway/tests/test_openmp.py` runs torch
  next to the gateway in a subprocess and fails if the process crashes.
- `add` copies the matrix, so it is O(n). The code marks this with a `shortcut:` comment; use
  a growable buffer past about 100k entries per schema.
- Search is O(n·d). At 10k entries the lookup time is dominated by the embedding, not by the
  search (`bench/results/cache_summary.json`).
