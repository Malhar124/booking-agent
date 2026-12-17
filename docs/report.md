# SchemaGate: schema-valid JSON from a cache, a cloud model and a 3B model on a laptop

## Summary

SchemaGate is an LLM gateway that returns JSON valid against a caller's JSON Schema. It tries
a cache first, then a cloud model, then a local 3B model on Apple Silicon. The local model runs a
custom grammar engine that masks every token that would break the schema. All numbers in this report
are for Qwen2.5-3B. Since December 2026 the default is granite-4.1-3b (ADR-014).

- **H1, grammar validity:** pass. With the mask, 180 of 180 outputs were valid. With the
  schema only in the prompt, 153 of 180 (85.0%). Outlines also gave 180 of 180.
- **H2, mask cost:** pass at p50 (0.51 ms per token) and mean (4.90 ms), fail at p99 (84 ms).
  The median decode speed was 15.3 tokens/s with the mask and 15.0 without it.
- **H3, semantic cache:** fail. No threshold from 0.90 to 0.999 keeps wrong hits under 1%.
  The cache now defaults to exact prompt matches.
- **H4, failover:** pass. 2,400 of 2,400 requests got a valid answer at 0% to 100% injected
  cloud failures. With the fake worker, the worst failover p99 was 60 ms. With the real
  model, failover took 602 and 767 ms in the demo, above the 500 ms target.

All measurements ran on an Apple M3 with 8 GB RAM. Section 5 lists the limits this puts on
the numbers.

## 1. Problem

Structured output from an LLM fails in three ways. The model writes text that is not JSON, or
JSON with the wrong shape. The cloud API returns an error, rate-limits or times out. A cache
that matches on meaning returns the answer for a different request. An application that
needs a fixed shape must handle all three. SchemaGate puts one guarantee in front of all
paths: an answer is returned only after it passes a `jsonschema` check against the request's
schema.

## 2. Method

### 2.1 Grammar engine

1. `schema_to_cfg.py` compiles a fixed subset of JSON Schema (object, array, string, integer,
   number, boolean, null, enum, const, required and optional properties, `minItems`, `maxItems`,
   local `$ref`, and choices that differ in their first byte) to grammar nodes. Other keywords get
   a clear error, not a silent approximation.
2. `parser.py` is a pushdown parser over bytes. A state is an immutable tuple, so the masker
   can branch from one state without copies. The parser also gives the shortest valid
   completion of any state.
3. `token_trie.py` builds a trie of the raw bytes of all 151,665 tokens once at startup.
4. `masker.py` walks the trie and the parser together. When a byte is invalid, the whole
   subtree below it is skipped. Masks are cached per parser state, so a repeated state costs
   one dictionary lookup.
5. `sampler.py` applies the mask to the logits and samples. A budget guard refuses any token
   that would leave fewer tokens than the shortest completion needs, so output stays valid
   when the model runs out of tokens.

The engine writes properties in schema order. It allows one space after a colon or a comma and no
other white space outside of strings. Until December 2026 it allowed none. Some models prefer
`"values": [{"` so strongly that the mask then left `"values":[]` as the best choice: valid JSON, and a
wrong answer (ADR-014). The numbers in section 3 were measured before that change.

### 2.2 Gateway

The gateway canonicalizes the schema and keys everything by its hash. A cloud failure (HTTP
error, timeout, text that is not JSON, or JSON that fails the schema) counts against a
circuit breaker: 3 failures in 30 s open it for 15 s, then one probe decides. While it is
open, requests go straight to the local worker. The worker streams tokens with the number of
tokens the mask allowed at each step, and the web app shows this as the grammar view.

### 2.3 Benchmarks

| Benchmark | Setup |
|---|---|
| Grammar (H1, H2) | 20 schemas × 3 prompts × 4 conditions × 3 repeats = 720 runs, temperature 0, at most 256 tokens. Conditions: unconstrained (asks for JSON, no schema), prompt-only (schema in the prompt), ours (schema in the prompt and the mask), Outlines 1.3.3 (same prompt, its own JSON Schema support). Each repeat starts with an empty mask cache. One warm-up call per condition is not recorded. |
| Cache (H3) | 290 labelled pairs: 120 paraphrases, 170 hard negatives (negations, changed numbers, changed entities). Thresholds 0.90 to 0.999. |
| Failover (H4) | 4 failure types × rates 0%, 10%, 50%, 100% × 3 runs of 50 requests. In-process mock cloud and fake worker, real router and breaker. |

"Valid" means `json.loads` succeeds on the whole output and `jsonschema` accepts the result.
A lenient score, which takes the text from the first `{` to the last `}`, is also recorded.

## 3. Results

### 3.1 Validity and speed of the local model (H1, H2)

| Condition | Valid | Valid, lenient | Decode tok/s, p50 | Time to first token, p50 | Tokens, mean |
|---|---|---|---|---|---|
| Unconstrained | 0 of 180 (0.0%) | 3 of 180 (1.7%) | 15.3 (±0.4) | 443 ms | 50 |
| Prompt-only | 153 of 180 (85.0%) | 153 of 180 (85.0%) | 15.0 (±0.3) | 875 ms | 33 |
| Ours (mask) | 180 of 180 (100.0%) | 180 of 180 (100.0%) | 15.3 (±0.5) | 864 ms | 30 |
| Outlines 1.3.3 | 180 of 180 (100.0%) | 180 of 180 (100.0%) | 15.3 (±0.3) | 2,147 ms | 31 |

Mask time per token over 180 runs, each repeat with an empty mask cache: p50 0.51 ms, mean 4.90 ms, p99 84 ms. The trie takes 2.15 s to build at startup. ± is half the spread (max minus min) of the value across the 3 repeats.

Unconstrained output almost never matches: the model does not see the schema, so it picks its own keys (3 lenient passes). Of the prompt-only failures, 21 echoed the schema's own structure, 6 wrote JSON with a wrong type or a missing field. The mask removes the whole class: the same prompt with the mask was valid every time.

### 3.2 Comparison with Outlines

| | Ours | Outlines 1.3.3 |
|---|---|---|
| Valid | 180 of 180 (100.0%) | 180 of 180 (100.0%) |
| Decode tok/s, p50 | 15.3 | 15.3 |
| Time to first token, p50 | 864 ms | 2,147 ms |
| Time to first token, p99 | 1,532 ms | 25,976 ms |

Both engines gave valid output on every run, and both decode at the speed of the model. The difference is the start. Outlines 1.3.3 turns the schema into a regex and builds a new `Index` over the whole vocabulary on every call (`OutlinesCoreBackend.get_regex_logits_processor` has no cache), before the first token. Its p99 comes from the first calls in repeat 0: the job and recipe schemas took 46 to 51 s, but at most 3.4 s in repeats 1 and 2. I did not find why later calls were faster; the Mac was swapping during repeat 0. Our masker builds nothing ahead: it computes a mask the first time a parser state appears and caches it. The cost moves into the first steps of a new string state, which is the p99 mask time above. A gateway that sees the same schema many times could keep the Outlines index per schema hash; that was not measured.

### 3.3 Semantic cache (H3)

| Threshold | Paraphrases that hit | Hits that are wrong |
|---|---|---|
| 0.90 | 95.0% | 57.0% |
| 0.95 | 33.3% | 68.0% |
| 0.98 (spec) | 6.7% | 80.5% |
| 0.999 | 0.0% | 100% |

The hard negatives decide this result. A long invoice that differs from the original in one
amount scores 0.9999: one number barely moves the embedding of a long text, and
`bge-small-en-v1.5` reads at most 512 tokens. A wrong answer that passes the schema is worse
than a miss, because nothing downstream can detect it. So the default is now exact mode: a
hit needs the same schema and the same prompt text, found through an indexed hash. Exact
lookup p99 is 3.31 ms. Semantic lookup p99 is 169 ms, because it must embed the prompt on CPU.
A schema can still opt in to semantic hits.

### 3.4 Failover and cost (H4)

All 2,400 requests got a valid answer. Failover time, from the cloud error to the first
local token, had a worst p99 of 60 ms against a target of 500 ms. This benchmark used the fake
worker, so it measures only the gateway's switch. With the real model the first token also
waits for the model to read the prompt: failover took 602 and 767 ms in the demo recording,
which misses the target on this Mac. At a 10% failure rate, 39%
to 59% of requests went local: requests arrive faster than one per second, so the breaker
opens quickly. With a 10% failure rate and repeated prompts, the gateway cost $0.11 per 1,000
requests against $0.45 for an all-cloud baseline, and failed 0 requests against 100.

## 4. What the results mean

- The mask makes the local path valid by construction. The prompt alone does not. Prompt-only
  failed 27 of 180 runs (21 echoed the schema's own structure, 6 wrote JSON with a wrong type or a missing field), on 7 of 20 schemas (address, event, invoice, lab, meeting, shipment, ticket).
- Masking did not lower the median decode speed. A step takes about 65 ms at 15 tokens/s, and
  most masks take about 0.5 ms. The exception is the first mask in a new string state, which
  walks the whole trie and shows up in the p99.
- Semantic caching for extraction tasks is unsafe with a small general embedding model. The
  prompts that matter differ in numbers and names, and one changed number barely moves the
  embedding of a long prompt.

## 5. Hardware limits

- **Memory.** 8 GB RAM holds the 4-bit 3B model (about 1.7 GB), the trie (62 MB), torch and
  the embedder, but the Mac swapped during every run (about 10.6 of 11 GB swap in use). Decode
  speeds of 11 to 15 tokens per second are low for an M3, and the spread across repeats is
  reported for each number.
- **One process at a time.** Benchmarks ran one at a time with no other model loaded. Short
  unit test runs overlapped repeat 1 of the grammar benchmark. Compare the spread columns.
- **Scale.** 20 schemas and 3 prompts each, not the 50 to 100 schemas the plan named. The
  full size would take about 6 hours here; this run took 54 minutes.
- **Embedding on CPU.** The embedder runs on CPU so that unified memory stays free for the
  local model. This is why semantic lookup is slow.
- **Mock cloud.** Failover used canned cloud answers. Real cloud quality was not measured.

## 6. Next steps

1. Start the local model in parallel with the cloud call when the breaker has seen recent
   failures, so its time to first token is hidden behind the cloud wait.
2. Precompute the set of tokens that are valid inside any plain string, so the first mask in
   a string state is a lookup and not a full trie walk.
3. Add a second-stage check on near-threshold cache hits (an NLI model, or a guard on numbers
   and names) and measure whether it brings wrong hits under 1%.
4. Run the grammar benchmark on a machine with more memory, and at the full schema count.
