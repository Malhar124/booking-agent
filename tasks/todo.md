# Tasks: BookingDesk

- [x] 1. SGD data and schemas: download, extraction/tool/domain schemas, turn cases. Tests with a fixture. (S)
- [x] 2. SchemaGate `CLOUD_MODE=off` route and worker warm-up. Tests. (S)
- [x] 3. Gemma client: request format, tool calls, limiter, typed errors. Tests with a mock transport. (M)
- [x] 4. Agent core: state merge, readiness, mock services, Gemma policy, rule fallback, confirmation. Tests with fakes. (M)
- [x] 5. Agent API: `POST /v1/chat` (SSE), `GET /v1/sessions/{id}`, `POST /v1/sessions/{id}/confirm`. Tests. (M)

### Checkpoint A: `make lint`, `make test` pass; agent answers through the API with fakes.

- [x] 6. Chat page: messages, confirmation card, trace panel. Vitest, and a manual run in a real browser on the real stack. No Playwright test: the e2e stack has no SGD data and no agent process. (M)
- [x] 7. Bench: SGD extraction accuracy, grammar vs prompt-only (local model). (M)
- [x] 8. Bench: SGD cache (exact hits, semantic pairs). (S)
- [x] 9. Bench: JSONSchemaBench coverage. (S)
- [x] 10. Bench: planner actions on SGD (rules now, Gemma with a key). (M)

### Checkpoint B: results reviewed; build and e2e pass.

- [x] 11. Docs: README, ADR-003 (agent design), ADR-004 (datasets). (S)

# Tasks: backend hardening (ADR-009)

- [x] 12. Log with no secrets, known hosts only, one request ID. Tests. (S)
- [x] 13. Gateway: stop the work of a client that left; a fault of the log or cache keeps the answer. Tests on real ports. (M)
- [x] 14. Gateway: limits for schemas and the metrics window. Tests. (S)
- [x] 15. Cache: load the embedding model at first use, delete expired entries. Tests, and a run with the real model. (M)
- [x] 16. Agent: save before the reply, all or nothing; one log line for each turn. Tests. (M)
- [x] 17. Agent: say when the model is not ready. Tests. (S)
- [x] 18. Paid searches once in 30 minutes; the Gemini limit counts before the call. Tests. (M)
- [x] 19. Worker: limit the memory that MLX keeps. Measured on the Mac; no test in CI. (S)
- [x] 20. mypy on all of `gateway`. (S)

### Checkpoint C: each new rule was broken one time, and a test failed each time (not task 19).
