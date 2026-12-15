# SchemaGate

An application that asks an LLM for JSON needs JSON that matches its schema every time. Cloud
models sometimes return broken JSON or a wrong shape, and cloud APIs fail or rate-limit.
SchemaGate is a gateway that returns output valid against a JSON Schema from three paths: a
cache, a cloud model, and a local 3B model on Apple Silicon. The local model uses a custom
grammar engine that masks every token that would break the schema, so the last path cannot
return invalid JSON.

![Demo: a cloud outage, failover to the local model, the grammar view and a cache hit](docs/demo.gif)

## How it works

```
 client ── POST /v1/generate {prompt, schema, options} ──┐
                                                         v
 ┌──────────────────────── gateway (FastAPI, :8000) ─────────────────────────┐
 │ 1. Canonicalize the schema and compile its grammar. 400 if unsupported.   │
 │ 2. Cache: same schema hash and same prompt (exact mode, the default),     │──hit──> path = cache
 │    or cosine similarity >= the schema's threshold (semantic mode).        │
 │ 3. Cloud, if the circuit breaker is closed. Check the answer with         │──valid─> path = cloud
 │    jsonschema. Error, timeout, bad JSON or a schema error: go to step 4.  │
 │ 4. Local worker (:8002): Qwen2.5-3B-Instruct-4bit on MLX, grammar mask    │──SSE──> path = local
 │    on every token. Tokens stream to the client.                           │
 │ 5. Check the answer with jsonschema again, then store it in the cache.    │
 └───────────────────────────────────────────────────────────────────────────┘
   SQLite: requests, cache entries, schemas      numpy index per schema hash
   Mock cloud (:8001): canned answers, or an OpenAI-compatible API, with chaos injection
```

- The circuit breaker opens after 3 failures in 30 s. After 15 s it lets one probe through.
- The local queue holds at most 8 requests. More requests get 429.
- No path returns an answer that fails the jsonschema check (spec 6.2).
- The web app (React, :5173) has a Playground, Chaos, Dashboard, Cache and Benchmarks page.
  The Playground shows, for each token, how many vocabulary tokens the mask allowed.

## Results

Apple M3, 8 GB RAM, macOS 26.5.1. The Mac swapped during all runs, so absolute speeds are low.
Every number below comes from a file in `bench/results/`.

| Hypothesis | Result | Verdict |
|---|---|---|
| H1: the grammar gives 100% valid outputs; prompt-only gives less | Ours 180 of 180 (100.0%); prompt-only 153 of 180 (85.0%); unconstrained 0 of 180 (0.0%); Outlines 180 of 180 (100.0%) | Pass |
| H2: the mask adds < 5 ms per token | Per token: p50 0.51 ms, mean 4.90 ms, p99 84 ms | Pass at p50 and mean, fail at p99 |
| H3: per-schema thresholds keep false hits < 1% with a useful hit rate | No threshold from 0.90 to 0.999 does this. At the spec's 0.98, 6.7% of paraphrases hit and 80.5% of hits are wrong. | Fail |
| H4: at 50% cloud failures, every request still gets a valid output | 600 of 600 valid at 50%, and 2,400 of 2,400 over all rates and failure types | Pass |

| Target (spec 4.2) | Measured | Verdict |
|---|---|---|
| Schema-valid rate, all paths | Local with grammar 180 of 180 (100.0%). Failover benchmark 2,400 of 2,400. The cache stores only checked answers. | Pass |
| Cache lookup p99 < 10 ms | Exact mode 3.31 ms. Semantic mode 169 ms (embedding on CPU). | Pass in exact mode (default), fail in semantic mode |
| Cache false-hit rate < 1% | 57% to 100% of hits wrong at every threshold that hits | Fail |
| Mask < 5 ms per token | Per token: p50 0.51 ms, mean 4.90 ms, p99 84 ms | Pass at p50 and mean, fail at p99 |
| Failover < 500 ms after the error | Gateway switch (fake worker): worst p99 60 ms. Real model (demo): 602 and 767 ms, because the first local token waits for the model. | Pass for the switch, fail with the real 3B model on this Mac |
| Local decode speed with and without the mask | Decode p50: 15.3 tok/s with the mask, 15.0 tok/s prompt-only without it | Reported |

### Grammar engine (H1, H2)

| Condition | Valid | Valid, lenient | Decode tok/s, p50 | Time to first token, p50 | Tokens, mean |
|---|---|---|---|---|---|
| Unconstrained | 0 of 180 (0.0%) | 3 of 180 (1.7%) | 15.3 (±0.4) | 443 ms | 50 |
| Prompt-only | 153 of 180 (85.0%) | 153 of 180 (85.0%) | 15.0 (±0.3) | 875 ms | 33 |
| Ours (mask) | 180 of 180 (100.0%) | 180 of 180 (100.0%) | 15.3 (±0.5) | 864 ms | 30 |
| Outlines 1.3.3 | 180 of 180 (100.0%) | 180 of 180 (100.0%) | 15.3 (±0.3) | 2,147 ms | 31 |

Mask time per token over 180 runs, each repeat with an empty mask cache: p50 0.51 ms, mean 4.90 ms, p99 84 ms. The trie takes 2.15 s to build at startup. ± is half the spread (max minus min) of the value across the 3 repeats.

Unconstrained output almost never matches: the model does not see the schema, so it picks its own keys (3 lenient passes). Of the prompt-only failures, 21 echoed the schema's own structure, 6 wrote JSON with a wrong type or a missing field. The mask removes the whole class: the same prompt with the mask was valid every time.

### Cache (H3)

290 labelled pairs: 120 paraphrases and 170 hard negatives (negations, changed numbers,
changed entities), embedded with `BAAI/bge-small-en-v1.5` (`bench/scripts/run_cache.py`).
"Wrong hits" is the share of cache hits that return the answer for a different request.

| Threshold | Paraphrases that hit | Hits that are wrong | Hard negatives that hit |
|---|---|---|---|
| 0.90 | 95.0% | 57.0% | 88.8% |
| 0.95 | 33.3% | 68.0% | 50.0% |
| 0.98 (spec) | 6.7% | 80.5% | 19.4% |
| 0.999 | 0.0% | 100% | 5.9% |

A long invoice that differs in one amount scores 0.9999 against the original: one number
barely moves the vector. So the default is exact mode (`CACHE_DEFAULT_THRESHOLD=1.0`), and a
schema can opt in to semantic hits. See [ADR-002](docs/decisions/002-exact-cache-mode-by-default.md).

### Failover (H4)

50 requests per run, 3 runs per cell, in-process mock cloud and fake worker
(`bench/scripts/run_failover.py`). Failover time is from the cloud error to the first local
token. The `timeout` end-to-end latency includes the 2 s cloud timeout. The fake worker answers
at once, so these numbers are the gateway's switch time. With the real model, the first local
token also waits for the model to read the prompt: 602 and 767 ms in the demo recording, and a
time to first token of 864 ms at p50 in the grammar benchmark.

| Failure type | Valid outputs (all rates) | Answered locally at 10% / 50% / 100% | Failover p99, worst rate | End-to-end p99 at 50% |
|---|---|---|---|---|
| `503` | 100% of 600 | 59% / 88% / 100% | 60 ms | 35 ms |
| `429` | 100% of 600 | 39% / 91% / 100% | 25 ms | 29 ms |
| `timeout` | 100% of 600 | 39% / 97% / 100% | 47 ms | 2,042 ms |
| `invalid_json` | 100% of 600 | 50% / 91% / 100% | 40 ms | 36 ms |

At 10% the local share is well above 10%. Requests arrive faster than one per second, so 3
failures in 30 s come quickly and the breaker opens. That is the intended trade: fewer slow
cloud errors for a short period of local answers.

### Cost (spec 15.4)

100 prompts, each asked twice with the cache on. A cloud call costs $0.0005
(`CLOUD_COST_PER_REQUEST_USD`); cache and local answers cost nothing. The baseline sends every
request to the cloud and pays only for successful calls.

| Cloud failure rate | Cache / cloud / local answers | Failed | Gateway cost per 1k | All-cloud cost per 1k | All-cloud failures per 1k |
|---|---|---|---|---|---|
| 0% | 100 / 100 / 0 | 0 | $0.2500 | $0.5000 | 0 |
| 10% | 100 / 45 / 55 | 0 | $0.1125 | $0.4500 | 100 |

The cache hits here are exact repeats. With the default exact mode, paraphrases do not hit.

### Plots

![Grammar: valid rate and decode speed per condition](bench/results/grammar.png)
![Cache: hit rate and wrong-hit rate per threshold](bench/results/cache_sweep.png)
![Failover p99 per failure type and rate](bench/results/failover.png)

## Setup

Needs an Apple Silicon Mac, `uv` and `pnpm`. uv installs Python 3.11.

```bash
make setup   # uv sync, pnpm install, .env from .env.example, pre-commit hooks
make dev     # worker :8002, mock cloud :8001, gateway :8000, web app :5173
```

The first `make dev` downloads the local model (1.7 GB) and the embedding model. The default
`CLOUD_MODE=canned` needs no API key. Open http://localhost:5173, then use the Chaos page to
simulate an outage.

| Command | What it does |
|---|---|
| `make test` | pytest (unit, property-based, brute-force mask checks) and vitest |
| `make e2e` | Playwright: outage, local answer, then a cache hit. Needs ports 8000 to 8002 and 5173 free. |
| `make lint` | ruff, mypy (strict) on `gateway/grammar` and `gateway/core`, tsc, prettier |
| `make types` | Writes `web/openapi.json` from the app and regenerates `web/src/api/schema.ts` |
| `make bench` | All benchmarks, then `summary.json` and the plots. The grammar run takes about 1 hour. |

Tests use a fake inference backend and a hashing embedder, so CI runs on Linux without MLX.

## Repository layout

| Path | Contents |
|---|---|
| `gateway/grammar` | Schema compiler, byte-level pushdown parser, token trie, masker, sampler |
| `gateway/core` | Router, cache, circuit breaker, cloud and local clients, metrics |
| `gateway/api` | FastAPI app: `/v1/generate`, `/v1/generate/stream` (SSE), metrics, cache, chaos, bench |
| `gateway/worker` | Inference worker: MLX backend and a fake backend |
| `gateway/mock_cloud` | Mock cloud with chaos injection (503, 429, timeout, invalid JSON) |
| `web` | Vite, React 19, TypeScript, Tailwind 4, shadcn/ui, TanStack Query |
| `bench` | Datasets, benchmark scripts, results and plots |
| `docs/decisions` | Architecture decision records |

### Grammar engine

| Module | Job |
|---|---|
| `schema_to_cfg.py` | Compiles the v1 schema subset to grammar nodes. Rejects other keywords with a clear error. |
| `parser.py` | Pushdown parser over bytes. States are immutable tuples, so a copy is free. Also gives the shortest valid completion of any state. |
| `token_trie.py` | Trie of raw token bytes (GPT-2 byte-level BPE mapping). |
| `masker.py` | Walks trie and parser together, prunes invalid subtrees, caches masks per parser state. |
| `sampler.py` | Masked temperature and top-p sampling, and the generation loop. |

Output form: compact JSON, properties in schema order, no additional properties.

Budget guard: no token may leave fewer tokens than the shortest completion needs. At the end
of the budget the loop emits that completion, so a model that loops inside a string still
ends with valid output.

## Decisions that differ from the spec

- **Vector index:** a numpy flat inner-product index, not `faiss-cpu`. faiss and torch each
  load an OpenMP runtime, and together they crashed the process.
  [ADR-001](docs/decisions/001-numpy-flat-index-instead-of-faiss.md).
- **Cache default:** exact mode (threshold 1.0), not 0.98.
  [ADR-002](docs/decisions/002-exact-cache-mode-by-default.md). `cache_entries` has two extra
  columns: `prompt_hash` (indexed) and `last_similarity`.
- **Parser API:** functional (`advance(state, byte) -> state | None`), with no `copy` method.
  Immutable states make copies free.
- **EOS:** in an accept state, EOS is allowed together with any token that can still extend
  the document. "EOS only" would cut a top-level `12` to `1`.
- **Numbers:** no exponent, at most 15 digits in each part, so floats stay finite.
- **Schema subset:** `anyOf` (planned for v1.1) is not built. Benchmark schemas use optional
  fields instead.
- **Benchmark scale:** 20 schemas × 3 prompts × 3 repeats, not 50 to 100 schemas × 5 prompts.
  75 schemas × 5 prompts would take about 6 hours on this Mac (this run took 54 minutes).
- **Unconstrained condition:** the prompt asks for JSON but does not show the schema. The
  prompt-only condition shows the schema.
- **Outlines baseline:** in the `baseline` uv dependency group, so a normal install does not
  pull it in. Outlines 1.3.3 builds a new index from the schema on every call, which is part
  of its time to first token.
- **No locust load test:** the failover benchmark drives the app in-process with an HTTP
  client, so it measures the gateway and not the network stack.
- **Frontend:** `react-router` v8 (it replaces `react-router-dom`), TypeScript pinned to 5.9,
  light theme only. API types come from the app's OpenAPI schema, not a running server.
- **pre-commit:** local hooks that run the project's own ruff, mypy and prettier, so the
  versions match CI.

## Known issues

- **dompurify advisory** (1 moderate, 1 high, versions < 3.5.0), reached through
  `monaco-editor`, which pins 3.4.17. The advisories need the `SAFE_FOR_TEMPLATES` option,
  and no Monaco code sets it. Monaco also bundles its own copy, so a pnpm override would not
  change the code that runs. Review again when Monaco ships dompurify 3.5 or on 2027-03-15.
- **Monaco chunk:** 4.1 MB, loaded only on the Playground. Import only the JSON language if
  the first load time matters.
- **Mask outliers:** the first mask in a new string state walks the whole trie. Later steps
  in that state are cache hits.

## Future work

Spec section 18: `$ref` and recursive schemas, `pattern` through a regex compiler,
speculative decoding with a 0.5B draft model, a complexity router, WebGPU in the browser, and
an NLI check on near-threshold cache hits (ADR-002 names it as the way to make semantic hits
safe).

The write-up, with the method and a comparison with Outlines, is [docs/report.md](docs/report.md).
