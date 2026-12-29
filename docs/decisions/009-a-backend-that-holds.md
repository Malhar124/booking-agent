# ADR-009: A backend that holds under faults

## Status
Accepted

## Date
2026-12-16

## Context
An audit of `agent/` and `gateway/` looked for faults that the tests did not show. The load is one
user on one laptop (Apple M3, 8 GB). Each program is one process and listens on 127.0.0.1 only. Each
fault below was first reproduced with a small program or a failing test, then fixed.

## Decision
**Secrets and access**
- A traceback in the log shows no local variables. Before, an unexpected error in a paid search
  wrote the API key to the log.
- The four programs accept known host names only (`ALLOWED_HOSTS`). They have no login. A web page
  whose own name points at 127.0.0.1 (DNS rebinding) could read the cached prompts.

**Work that nobody waits for**
- The gateway stops a generation when its client leaves. The local model does one job at a time, so
  the next user waited for answers that nobody read.
- A worker that stops answering gives an error after `WORKER_TIMEOUT_S` (300 s), not never.

**Answers and data**
- A fault of the request log or the cache does not take the answer with it.
- The agent saves a turn before it sends the reply, and saves all of it or nothing. A client that
  gets a reply can continue that session.
- An expired cache entry is deleted at the start and at the next store. It holds a user's words.

**Paid and limited services**
- The same paid search is paid once in 30 minutes, also when two users ask at the same time or the
  first one leaves. A failure is not kept. A price can thus be 30 minutes old.
- A Gemini call counts in the limit before it starts, not after its answer.

**What the user and the operator see**
- When the model is down, loading or full, the agent says so and keeps an open booking.
  `GET :8003/healthz` has `"model": "ok"` or `"down"`.
- One request ID (`x-request-id`) goes from the agent to the gateway and the worker, and into each
  log line. The agent writes one `turn` line for each message: the time of each step, the planner and
  the outcome, with no words of the user.

**Memory**
- MLX may keep 256 MB of freed memory. Its default is about the memory of the computer.
- The embedding model loads only when a schema uses the semantic cache mode.
- A schema whose shortest valid output is over 4,096 bytes is refused before that output is built.

## Measurements
2026-12-16, on the laptop above.

| Check | Before | After |
|---|---|---|
| Eight real calls of the agent on the local model | 37 to 45 s | 20 s, same output |
| Memory of the worker after them | 5.4 GB | 2.5 GB |
| Peak memory of MLX for a prompt of 20,000 characters | 4.1 GB | 2.8 GB |
| Memory of the gateway | 384 to 423 MB | 56 MB |
| Start of the gateway | 6.8 to 16.5 s | 0.1 s |
| Wait of the next user after four clients left | 11.7 s | 2.3 s |
| Paid calls for the same search, three times in a row and three at once | 6 | 1 |
| Gemini calls sent at once with a limit of 15 a minute | 40 of 40 | 15 of 40 |
| Memory for a schema with `"minItems": 10000000` | 636 MB | 0 MB |
| Locks in memory after 500 requests for unknown sessions | 501 | 2 |

The time of the eight calls depends on how much the computer swaps. With more free memory the gain is
smaller.

## Alternatives considered

### A library for retries, caches or rate limits
- Rejected: each fix is a few lines with asyncio and SQLite, and adds no dependency.

### Keep paid answers in the database
- Pros: they stay after a restart.
- Rejected: prices change, and a restart is rare. On Vercel it is not: built on 2026-12-29
  ([ADR-031](031-paid-answers-for-all-servers.md)).

### One HTTP client for all calls of the agent
- Rejected after a measurement: a new client costs 7.6 ms, less than 1% of a turn.

### A login for the programs
- Rejected for now: they listen on this computer only. Add one before they listen on a network.

## Consequences
- The first semantic lookup after a start takes about 7 s, because the model loads then.
- Session locks and the Gemini limit live in memory. A second agent process needs a shared store for both.
- With no `DATABASE_URL` ([ADR-026](026-a-hosted-database.md)), `data/agent.db` is in WAL mode, so `agent.db-wal` and `agent.db-shm` lie next to it. Copy the three
  files together, or stop the agent first.
- No automatic test covers the MLX numbers, because CI has no Mac. Measure again after an update of
  MLX.
- Not done: a daily budget for paid searches, and a time limit for saved conversations and for the
  request log.
