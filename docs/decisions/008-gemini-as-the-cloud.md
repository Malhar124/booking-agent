# ADR-008: Gemini as SchemaGate's cloud

## Status
Accepted. ADR-010 replaces the part about the planner.

## Date
2026-12-16

## Context
The cloud path gave canned answers, so the console showed no real cloud model. The project already
has a Gemini API key for BookingDesk. `CLOUD_MODE=real` already forwards to any OpenAI-compatible
API, and Gemini has such an endpoint.

## Decision
- **Settings, not new code.** `.env` sets `CLOUD_MODE=real`, Gemini's OpenAI-compatible base URL, the
  key, `CLOUD_MODEL=gemini-3.5-flash-lite` and `CLOUD_TIMEOUT_S=6.0`. The defaults in the repository
  stay `canned` and 2 s, so a new copy, the tests and the benchmarks need no key and no network.
- **Requests still go through the mock cloud (:8001).** The Chaos page can then break the real cloud
  too.
- **BookingDesk does not change.** It sends `options.cloud = false`, so booking values never go to
  the cloud path (ADR-003).

Two faults that the canned answers had hidden are fixed:
- httpx stopped each cloud call at its own default of 5 s, also when `CLOUD_TIMEOUT_S` was longer.
- A provider answer with no text crashed the mock cloud. It is now a 502, and the gateway uses the
  local model.

## Measurements
2026-12-16, free tier, short made-up prompts, one call at a time. These are small samples.

| Model | Valid JSON | Time (median, max) |
|---|---|---|
| `gemini-3.5-flash-lite` | 12 of 12 | 2.7 s, 4.7 s |
| `gemini-3.1-flash-lite` | 12 of 12 | 3.3 s, 7.4 s |
| `gemma-4-26b-a4b-it` | 0 of 12 (8 were 503) | none |

Through the gateway with a 6 s limit, 18 of 24 calls gave a valid answer (median 2.5 s, max 5.6 s).
10 of the 18 took more than 2 s, so the default limit would have lost them. The other 6 were 429.

### BookingDesk's planner
On the same day, Gemma 4 31B planned 1 of 5 messages. The API was unavailable for the others (a
5xx answer or a timeout), and the rules planned them. `GEMMA_MODEL` can name a Gemini model, with no code change.
Limits are per model, so a planner model other than `CLOUD_MODEL` keeps its own 15 requests a minute.
`gemini-3.1-flash-lite` planned 10 of 10 messages in the app (median 3.7 s, max 9.2 s).

The next step on the same 40 SGD turns, with SGD's own values (the method of `run_sgd_planner.py`):

| Planner | Correct | Time (median) |
|---|---|---|
| Rules, no network | 39 of 40 | 0 s |
| `gemini-3.1-flash-lite` | 36 of 40 | 1.7 s |
| `gemini-3.5-flash-lite` | 34 of 40 | 2.3 s |

Each wrong step of 3.1 was a search in place of a reply. The app also showed this after "Thanks,
bye"; code now answers that message (ADR-003). The app's own limit is now 15 requests a minute,
not 30.

The app waits 5 s for the whole planner call; then the rules plan the step. Before, the limit was
30 s for each network step. The rules are safe here: they chose 39 of the 40 steps above. The same
call 24 times, before and after:

| Limit | Median | Slowest | Rules planned |
|---|---|---|---|
| 30 s | 1.9 s | 10.1 s | 0 of 24 |
| 5 s | 2.1 s | 5.0 s | 4 of 24 |

Gemma 4 31B does not fit this limit: 7 of 8 calls took more than 5 s, and only 2 of 8 gave an answer.
So the repository's default is now `gemini-3.1-flash-lite`. The planner benchmark still waits 30 s,
because it grades the choice and not the speed.

## Alternatives considered

### `response_format: json_schema`
- Pros: the provider enforces the schema.
- Cons: not each OpenAI-compatible API or model has it.
- Rejected for now: `json_object` gave valid answers, and the gateway checks each one.

### Use `GEMINI_API_KEY` when `CLOUD_API_KEY` is empty
- Rejected: the gateway would send a Google key to whatever `CLOUD_API_BASE` names.

## Consequences
- The free tier allowed 15 requests a minute for each model. After that, Gemini answers 429, the
  breaker opens and the local model answers. The limit for a day was not measured.
- Prompts to the cloud path leave the computer. On the free tier, Google can use them to improve its
  products, so send test data only.
- `CLOUD_COST_PER_REQUEST_USD` is a fixed estimate. The dashboard's cost is not a Gemini bill.
- The failover numbers in the README come from canned answers, not from Gemini.
