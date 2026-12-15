# ADR-002: Default the cache to exact mode (threshold 1.0)

## Status
Accepted

## Date
2026-12-15

## Context
The spec sets a cosine threshold of 0.98 and expects (H3) a false-hit rate under 1% with a
useful hit rate. The sweep in `bench/scripts/run_cache.py` used 290 labelled pairs: 120
paraphrases and 170 hard negatives (negations, changed numbers, changed entities), embedded
with `BAAI/bge-small-en-v1.5`. "False-hit rate" is the share of cache hits that give a wrong
answer.

| Threshold | Paraphrases that hit | Hits that are wrong |
|---|---|---|
| 0.90 | 95.0% | 57.0% |
| 0.95 | 33.3% | 68.0% |
| 0.98 (spec) | 6.7% | 80.5% |
| 0.999 | 0.0% | 100% |

No threshold from 0.90 to 0.999 keeps wrong hits under 1% while it still hits. A long
invoice that differs in one amount scores 0.9999: one number barely moves the vector, and the
model reads at most 512 tokens. A semantic lookup also costs 35.6 ms at p50 and 169 ms at p99
on CPU, because it must embed the prompt. The target is under 10 ms at p99.

## Decision
`CACHE_DEFAULT_THRESHOLD=1.0`. At 1.0 the cache is in exact mode: a hit needs the same schema
hash and the same prompt text, found through an indexed `prompt_hash` column. Exact mode
does not embed at lookup (p50 0.71 ms, p99 3.31 ms). A schema can set a lower threshold in
the `schemas` table to turn on semantic search when paraphrase hits are safe for its data.

## Alternatives considered
- **Keep 0.98.** 80.5% of hits were wrong answers on the hard negatives. Rejected: a wrong
  answer that is schema-valid is worse than a miss.
- **A second-stage check (NLI model, or a guard on numbers and names).** It could make
  near-threshold hits safe, but it adds a model or brittle rules and more latency on 8 GB
  RAM. Kept as future work (spec 18).
- **A larger embedding model.** More latency and memory, and the number problem stays.

## Consequences
- By default, paraphrases never hit. The cache helps with repeated identical prompts
  (retries, reloads, dashboards) and costs almost nothing on a miss.
- H3 fails as stated in the spec. The README reports this as a measured result.
- The UI shows the mode per schema, and the Dashboard explains that false hits are measured
  offline, not live.
