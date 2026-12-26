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

# Tasks: eight improvements (ADR-010, 011, 015)

- [x] 21. The rules pick each step; Gemini answers only what they cannot. Tests. (M)
- [x] 22. A daily limit for paid searches. Tests. (S)
- [x] 23. Conversations go after 30 days, or with the Delete key. Tests. (M)
- [x] 24. The page shows that the model loads. Vitest. (S)
- [x] 25. CI actions on Node.js 24. Proved by the first CI run after a push. (XS)
- [x] 26. SchemaGate compiles local `$ref`, nullable fields and lists of types. No schema can make it call an address. Tests. (M)
- [x] 27. Public address: an owner for each conversation, a limit for each user, files in `deploy/`. Tests. Not deployed, and the Caddyfile was not run. (M)

# Tasks: from a form to an agent (ADR-012, 013, 014)

- [x] 28. 70 full conversations with a check of the result; score of the old agent. (M)
- [x] 29. "yes", "no", "not Delta", "any airline is fine". Tests. (M)
- [x] 30. Each wish filters the options or is named as not checked. Tests. (M)
- [x] 31. A search that finds nothing is tried again with one wish less. Tests. (M)
- [x] 32. "Is there a cheaper one?" and one trip with one budget. Tests. (M)
- [x] 33. The grammar allows one space after a colon and a comma. Tests. (S)
- [x] 34. Local model chosen on new SGD turns and on the conversations; one call of a stronger model measured. (M)
- [x] 35. The only day in a message is read by code, and the cheapest hotels come first without the price limit. Found in the browser check. Tests. (S)
- [x] 36. The planner benchmark also runs with the agent's own intent. (S)

### Checkpoint D: 66 of 70 conversations right with the default model (32 of the 35 unread ones).

# Tasks: phase 0, repair (ADR-016)

- [x] 37. Typed "yes" and "no", comma spacing, and wishes that the user removes. Done in tasks 29 and 33. (M)
- [x] 38. Rupees: currency and region are settings, sent to both sources; limits read in rupees. Tests. (M)
- [x] 39. Cities of India and short names from a table; a guessed city is asked and never searched. Tests. (M)
- [x] 40. Met, not met or not checked for each wish, in the state and on the page. Tests. (M)
- [x] 41. No restaurants in the app. The benchmarks keep them. Tests. (M)
- [ ] 42. Phase 3: remove `select` and `confirm` from the agent API. Only the benchmarks use them now. (S)
- [x] 43. One real HasData answer in rupees, for a hotel (10 credits) and a flight (15). It found the price before taxes. Tests. (XS)
- [x] 44. A limit of 500 paid credits a month. Tests. (XS)

# Tasks: phase 1, test system (ADR-017)

- [x] 45. Recorded prices, 50 goals and a score that knows the truth. A test proves that each goal is possible or impossible. (M)
- [x] 46. One trip for the flight and the hotel, read from a whole goal by rules. Tests. (M)
- [x] 47. The lowest free price of each day in a month, and a lowest hotel rating. Tests. (S)
- [x] 48. A fixed script that plans a whole trip, as baseline and as fallback. Tests. (M)
- [x] 49. One command that scores the app and the script with no network. (M)
- [ ] 50. Before phase 3: 30 harder goals that the script cannot do by design, with messages of real people. (M)
- [ ] 51. Phase 3: the script with the planner's model as reader is a third baseline. (S)

### Checkpoint E: the app reaches 37 of 100, the script 97. The 70 conversations stay at 66.

# Tasks: phase 2, a whole trip on the page, and Vercel (ADR-018)

- [x] 52. Change one field of a trip with checks, and endpoints for runs and trips. Tests. (M)
- [x] 53. The page for a whole trip: details that change in place, steps, Stop, one plan. Tests. (M)
- [x] 54. A package for Vercel with no model, no key and no data in it, checked on Python 3.13. (S)
- [x] 55. The first deploy, open only to the owner, and a check of the live address. (S)
- [ ] 56. Before other people use the address: a hosted database for trips and paid credits. (M)

# Tasks: the five advantages (next.md)

- [x] 57. Ink navy, a softer white, and room for the lower name on the map. Tests. (S)
- [x] 58. Phase A: on how many days the free source has a price, for 20 routes. (S)
- [x] 59. Phase A: real HasData answers (25 credits). Ads are apart, hotel prices are before taxes, few sellers are named, no expiry time (ADR-020). (S)
- [ ] 60. Phase A: the same 50 goals for a general chat assistant, scored by the same code. It needs a choice of assistant. (M)
- [x] 61. Phase C: hotel tax in the total and the budget, holidays, long weekends, train booking dates, airports, number format (ADR-019). Tests. (M)
- [ ] 62. Phase C: a place with no airport names the nearest ones, and the user chooses. State holidays. (M)
- [x] 63. Phase B: fact ledger, number and name checks, source lines, "Why this plan" (ADR-020). Tests. (M)
- [ ] 64. Before a model writes the text of a plan: find a true amount in the wrong place, and numbers in words. (S)
- [x] 65. Phase D: `agent/solver.py`, three plans, trade-offs, what would fit, and the costs on the page (ADR-021). Tests. (L)
- [x] 66. Phase D: "Check live price" on the page, then all plans are compared again. 15 credits, only when the user asks (ADR-022). Tests. (M)
- [ ] 67. Phase D: "morning flight" as a cost and not a limit, and the travel time of paid flight answers. (S)
- [x] 68. Phase E: the solver sees no seller, the source line, "Other sellers" (ADR-022). Tests. (M)
- [x] 69. Phase E: the seller list with one real answer (45 credits). It found that the airline itself was dropped: fixed. (S)
- [x] 70. Phase F: login by link, the trips of an account, limits for each user, delete account (ADR-023). Tests. (M)
- [ ] 71. Phase G, before a public address: send the link by email, limit the links for each network address, and use a hosted database. (M)
- [x] 72. Refine the page: boarding pass, rows, parts that open, and a map that opens on India (ADR-024). Tests. (M)

### Checkpoint F: the script stays at 97 of 100 with the hotel tax in the budget.
