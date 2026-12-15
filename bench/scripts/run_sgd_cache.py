"""Cache on real booking traffic (SGD): what the exact cache saves, what a semantic cache breaks.

Replays the SGD booking dialogues (agent/sgd.py) as one stream of agent requests, in dataset
order. Each user turn makes the two SchemaGate prompts the agent sends (agent/core.py): the
topic prompt, then the field prompt for that service.
  exact     a hit when the same prompt for the same schema came before (the gateway default).
  semantic  the nearest earlier field prompt of the same service (bge-small cosine). A hit at
            threshold t is wrong when the two turns' gold values (SGD) differ.
The agent's context is SGD's crowd-written system turn, so exact hits are a lower bound for an
agent whose replies are templates.
Writes bench/results/sgd_cache_summary.json.
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
from common import RESULTS, header

from agent import sgd
from agent.core import extract_prompt, route_prompt
from gateway.config import Settings
from gateway.embedding import make_embedder

THRESHOLDS = (0.90, 0.95, 0.97, 0.98, 0.99)


def same_gold(a: sgd.Case, b: sgd.Case) -> bool:
    """Same intent and the same slots, each with a shared accepted value."""
    if a.intent != b.intent or a.slots.keys() != b.slots.keys():
        return False
    low = {k: {v.lower() for v in vs} for k, vs in b.slots.items()}
    return all({v.lower() for v in vs} & low[k] for k, vs in a.slots.items())


def exact_hits(keys: list[str]) -> int:
    seen: set[str] = set()
    hits = 0
    for k in keys:
        hits += k in seen
        seen.add(k)
    return hits


def main() -> None:
    cases = sgd.cases(sgd.load())
    domain_of = sgd.DOMAIN_OF
    route, field, message = [], [], []
    current: str | None = None
    last_dialogue = ""
    for c in cases:
        if c.dialogue_id != last_dialogue:
            current, last_dialogue = None, c.dialogue_id
        route.append(route_prompt(current, c.context, c.message))  # one topic schema for all
        field.append(c.service + "\n" + extract_prompt(c.context, c.message))
        message.append(c.service + "\n" + c.message)
        current = domain_of[c.service]

    n = len(cases)
    summary: dict[str, Any] = {
        "requests": n,
        "exact_hit_rate": {
            "topic_prompt": round(exact_hits(route) / n, 4),
            "field_prompt": round(exact_hits(field) / n, 4),
            "message_only_upper_bound": round(exact_hits(message) / n, 4),
        },
    }

    embedder: Any = make_embedder(Settings())
    prompts = [extract_prompt(c.context, c.message) for c in cases]
    vecs = np.asarray(embedder.model.encode(prompts, batch_size=64, normalize_embeddings=True))
    best = np.full(n, -1.0)
    nearest = np.zeros(n, dtype=int)
    for service in {c.service for c in cases}:
        idx = np.array([i for i, c in enumerate(cases) if c.service == service])
        sims = vecs[idx] @ vecs[idx].T
        sims[np.triu_indices(len(idx))] = -1.0  # only earlier requests are in the cache
        best[idx] = sims.max(axis=1)
        nearest[idx] = idx[sims.argmax(axis=1)]

    sweep = {}
    for t in THRESHOLDS:
        hits = [i for i in range(n) if best[i] >= t]
        wrong = sum(not same_gold(cases[i], cases[nearest[i]]) for i in hits)
        sweep[str(t)] = {
            "hit_rate": round(len(hits) / n, 4),
            "wrong_hit_share": round(wrong / len(hits), 4) if hits else None,
            "wrong_answers_per_1000": round(1000 * wrong / n, 1),
        }
    summary["semantic_field_prompt"] = sweep
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "sgd_cache_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(header(), json.dumps(summary, indent=2), sep="")


if __name__ == "__main__":
    main()
