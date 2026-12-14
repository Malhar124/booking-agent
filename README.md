# SchemaGate

A gateway that guarantees schema-valid LLM outputs across a semantic cache, a cloud model and
an on-device MLX model. The full design is in `../SchemaGate_Project.md`.

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | Grammar engine: schema compiler, byte parser, token trie, masker, sampler | Done |
| 2 | Inference worker (streaming server, fake backend) | Next |
| 3 to 6 | Gateway core, semantic cache, frontend, evaluation | Not started |

## Setup

Needs an Apple Silicon Mac and `uv`. uv installs Python 3.11.

```bash
make setup   # uv sync
make test    # pytest: unit, property-based and brute-force mask checks
make lint    # ruff and mypy (strict) on gateway/grammar
uv run python bench/scripts/run_grammar.py   # constrained decoding on Qwen2.5-3B (downloads 1.7 GB)
```

Tests never import MLX, so CI runs them on Linux.

## Grammar engine (`gateway/grammar`)

| Module | Job |
|---|---|
| `schema_to_cfg.py` | Compiles the v1 schema subset to grammar nodes. Rejects other keywords with a clear error. |
| `parser.py` | Pushdown parser over bytes. States are immutable tuples, so a copy is free. Also gives the shortest valid completion of any state. |
| `token_trie.py` | Trie of raw token bytes (GPT-2 byte-level BPE mapping). |
| `masker.py` | Walks trie and parser together, prunes invalid subtrees, caches masks per parser state. |
| `sampler.py` | Masked temperature and top-p sampling, and the generation loop. |

Output form: compact JSON, properties in schema order, no additional properties.

Budget guard: no token may leave fewer tokens than the shortest completion needs. At the end
of the budget the loop emits that completion. A model that loops inside a string still ends
with valid output.

### Decisions that differ from the spec text

- The parser API is functional (`advance(state, byte) -> state | None`). It has no
  `advance`/`copy` methods. Immutable states make copies free, and the masker needs that speed.
- In an accept state, EOS is allowed together with any token that can still extend the
  document. This matters only for a top-level number or a prefix enum such as `[1, 12]`.
  "EOS only" would cut `12` to `1`.
- Numbers have no exponent and at most 15 digits in each part. This keeps floats finite.
- Vector search uses a numpy flat inner-product index (the same math as faiss `IndexFlatIP`),
  not `faiss-cpu`. The faiss wheel bundles a second OpenMP runtime. Next to torch's runtime
  it aborts the process ("OMP Error #15") or segfaults on macOS. Indexes are saved as
  `data/index/{schema_hash}.npz`.
- The default cache threshold is 1.0, not 0.98. At 1.0 the cache is in exact mode: a hit
  also needs the same prompt text, found by an indexed hash. The H3 sweep found no threshold
  from 0.90 to 0.999 that keeps false hits under 1% (`bench/results/cache_summary.json`).
  A schema can set a lower threshold in the `schemas` table to turn on semantic hits.
- `cache_entries` has two extra columns: `prompt_hash` (indexed, for exact mode) and
  `last_similarity`.

## Phase 1 results

Qwen2.5-3B-Instruct-4bit on an 8 GB Apple Silicon Mac, temperature 0, 6 requests over 3 schemas
(`bench/results/grammar.csv`). The Mac was swapping (11.6 of 12 GB swap used), so the speeds
are low. Repeat with other apps closed (spec 15.5).

| Metric | Result |
|---|---|
| Schema-valid outputs, real model | 6/6 |
| Schema-valid outputs, 500 random schemas with random logits (tests) | 500/500 |
| Mask time per token, p50 | 0.07 to 0.17 ms |
| Mask time per token, p99 | 430 to 870 ms (first walk in a string state, before the cache) |
| Decode speed with mask / stock `mlx_lm.generate` | 4.6 to 5.3 / 9.7 tok/s |
| Trie build (151,665 tokens) | 1.2 to 3.6 s, 62 MB |

H2 (mask < 5 ms per token) passes at p50 and fails at p99. The cause is the first full trie
walk in each string state (about 147k allowed tokens). Every later step in that state is a
cache hit. The next step is a precomputed set of plain-text tokens for string states.

Prompt note: the grammar forces compact JSON, but the model writes spaced JSON by default. A
spaced schema in the prompt gave wrong values ("Ancient Corp" for "Acme Corp"). A compact
schema and "no spaces" in the prompt fixed all six answers.
