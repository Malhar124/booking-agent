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
