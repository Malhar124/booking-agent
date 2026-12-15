# Tasks: BookingDesk

- [ ] 1. SGD data and schemas: download, extraction/tool/domain schemas, turn cases. Tests with a fixture. (S)
- [ ] 2. SchemaGate `CLOUD_MODE=off` route and worker warm-up. Tests. (S)
- [ ] 3. Gemma client: request format, tool calls, limiter, typed errors. Tests with a mock transport. (M)
- [ ] 4. Agent core: state merge, readiness, mock services, Gemma policy, rule fallback, confirmation. Tests with fakes. (M)
- [ ] 5. Agent API: `POST /v1/chat` (SSE), `GET /v1/sessions/{id}`, `POST /v1/sessions/{id}/confirm`. Tests. (M)

### Checkpoint A: `make lint`, `make test` pass; agent answers through the API with fakes.

- [ ] 6. Chat page: messages, confirmation card, trace panel. Vitest and Playwright. (M)
- [ ] 7. Bench: SGD extraction accuracy, grammar vs prompt-only (local model). (M)
- [ ] 8. Bench: SGD cache (exact hits, semantic pairs). (S)
- [ ] 9. Bench: JSONSchemaBench coverage. (S)
- [ ] 10. Bench: planner actions on SGD (rules now, Gemma with a key). (M)

### Checkpoint B: results reviewed; build and e2e pass.

- [ ] 11. Docs: README, ADR-003 (agent design), ADR-004 (datasets). (S)
