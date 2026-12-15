# Plan: BookingDesk agent on SchemaGate

## Overview

BookingDesk is a chat agent that searches and books restaurants, hotels and flights. Gemma 4 31B
(Gemini API, free tier) plans each step. SchemaGate's local 3B model with the grammar mask is the
only source of slot values. Code holds the state, builds tool arguments from it, and runs a
booking only after the user confirms. If Gemma fails, fixed rules from the SGD schema take over.

## Architecture decisions

1. **Services:** `Restaurants_1`, `Hotels_1`, `Flights_1` from the SGD train split. Only
   `Flights_1` has flight reservations. Nothing is trained, so evaluating on this split is fair.
2. **Schemas from SGD only:** one extraction schema per service (intent enum plus one optional
   field per slot), one tool schema per intent (required and optional slots), one domain schema.
3. **Values only from SchemaGate:** Gemma's tools take no arguments. Code fills them from the state
   and validates them with jsonschema. Gemma cannot invent a value.
4. **Bookings:** a transactional tool only creates a pending booking. It runs on `POST /confirm`.
5. **SchemaGate route:** `CLOUD_MODE=off` gives cache, then local. No cloud model for schemas.
6. **Data out of git:** SGD (CC BY-SA 4.0) and JSONSchemaBench download to `data/` (gitignored).
7. **Gemma client:** Google's native `generateContent` API (documented for Gemma function calling),
   httpx, request and token limiter (30 per minute, 16K tokens per minute).

## Datasets

- **SGD, correct values:** extraction accuracy per field, planner action accuracy.
- **SGD, cache:** exact-cache hit rate on real traffic; semantic wrong-hit rate on SGD pairs.
- **JSONSchemaBench, real schemas:** share of real-world schemas the grammar engine compiles.

## Phases

1. SGD data and schemas (`agent/sgd.py`).
2. SchemaGate: `CLOUD_MODE=off`, worker warm-up.
3. Gemma client (`agent/llm.py`).
4. Agent core: state, tools, mock services, policy, fallback (`agent/core.py`).
5. Agent API with SQLite sessions (`agent/api.py`).
6. Chat page in the web app.
7. Benchmarks: SGD extraction, SGD cache, JSONSchemaBench coverage, agent planner (rules now,
   Gemma when a key exists).
8. Docs: README, ADR-003, ADR-004.

## Risks

| Risk | Mitigation |
|---|---|
| Gemma's free limit is 16K tokens per minute | Short prompts: state summary, last 6 messages, tools without parameters |
| No Gemini key in this session | Mock transport in tests; the Gemma run waits for `GEMINI_API_KEY` |
| SGD values are spoken ("7 pm"), service calls canonical ("19:00") | Score a value as right if it matches any listed variant |
| 8 GB RAM | One local model; bench runs one at a time |

## Open questions

- None blocking. The Gemma smoke test needs your key in `.env`.
