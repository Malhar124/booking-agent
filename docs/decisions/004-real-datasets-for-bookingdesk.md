# ADR-004: Measure BookingDesk on SGD and the grammar on JSONSchemaBench

## Status
Accepted

## Date
2026-12-15

## Context
The first benchmarks use 20 hand-written schemas and paraphrase pairs (`bench/datasets`).
They cannot show whether the agent extracts the right values, whether the cache helps on real
dialogue, or how much of real-world JSON Schema the grammar engine compiles.

## Decision
Use two public datasets. Neither is committed: each is downloaded once into `data/`, which
git ignores. The repository commits only code and aggregate results.

**Schema-Guided Dialogue (SGD).** Rastogi et al., "Towards Scalable Multi-domain
Conversational Agents: The Schema-Guided Dialogue Dataset", AAAI 2020.
https://github.com/google-research-datasets/dstc8-schema-guided-dialogue, licence CC BY-SA 4.0.
`make sgd` fetches the train split at commit `e852981ae34990f4358979625854259302feaa78` and
keeps the 1,446 dialogues that use only Restaurants_1, Hotels_1 and Flights_1 (Flights_1 is
the only flight service with a booking intent). It gives:

- the extraction schemas and the tool schemas (slot descriptions, enum values, required slots);
- the mock search results (`service_results`);
- the gold values, gold next steps and request stream for `make bench-sgd`.

**JSONSchemaBench.** Geng et al., "Generating Structured Outputs from Language Models:
Benchmark and Studies", arXiv:2501.10868. https://huggingface.co/datasets/epfl-dlab/JSONSchemaBench,
MIT licence. `bench/scripts/run_jsonschemabench.py` reads its 10 subsets through the Hugging
Face rows API and records whether each schema compiles.

## Alternatives considered
- **MultiWOZ.** It has restaurant and hotel bookings but no flight domain. Rejected.
- **Commit a small SGD sample as fixtures.** CC BY-SA 4.0 would then apply to those files.
  Rejected: the test fixtures (`agent/tests/fixtures.py`) are written by hand.
- **`datasets.load_dataset` for JSONSchemaBench.** The package is only a transitive
  dependency here. Rejected for the rows API and httpx, which the project already uses.

## Consequences
- `make dev` and `make bench-sgd` need network access once, to fetch the data.
- The rows API answers 429 on bursts. The script waits and retries. It serves 9,542 rows: the
  dataset card says 16 long schemas were dropped in March 2025 (9,558 - 16).
- Anyone who commits SGD text later must keep the attribution above and the CC BY-SA 4.0
  licence on that material.
