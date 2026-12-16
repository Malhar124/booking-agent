"""Planner accuracy on SGD: does the agent take the same next step as SGD's system?

Each user turn gets SGD's gold state (oracle values, so only the planner is measured). The
agent's step maps to SGD's labels: a search runs -> call:<intent>; a booking waits for the
confirm card -> confirm:<intent>; an ask or a reply -> respond. Turns where the user affirms a
confirmation are left out: in BookingDesk the Confirm button books, not the planner.
All turns, no network: the rules pick each step (ADR-010). Writes
bench/results/sgd_planner_rules.json.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from typing import Any

from common import RESULTS, header

from agent import sgd
from agent.core import Agent, State


class NoGate:
    async def ready(self) -> bool:
        return False

    async def json(self, prompt: str, schema: dict[str, Any], max_tokens: int) -> Any:
        raise RuntimeError("the planner bench uses SGD's gold values, not SchemaGate")


def oracle_state(c: sgd.Case) -> State:
    domain = sgd.DOMAIN_OF[c.service]
    return State(
        domain=domain,
        intents={domain: c.active_intent} if c.active_intent != "NONE" else {},
        slots={domain: {k: v[0] for k, v in c.state.items()}},
        history=[("user", "(earlier turns omitted)"), ("model", c.context), ("user", c.message)],
    )


async def step(agent: Agent, c: sgd.Case) -> str:
    """The agent's step as an SGD label."""
    state = oracle_state(c)
    tool, _ = agent.rules(state, changed=bool(c.slots or c.intent))
    if not tool:
        return "respond"
    _, act = await agent._act(
        state, tool
    )  # the agent's own step, so the bench cannot drift from it
    if "missing" in act or "error" in act:
        return "respond"
    return f"confirm:{tool}" if state.pending else f"call:{tool}"


async def main() -> None:
    ds = sgd.load()
    cases = [c for c in sgd.cases(ds) if not c.affirm]
    agent = Agent(ds, NoGate(), None)

    rows: list[dict[str, Any]] = []
    for c in cases:
        got = await step(agent, c)
        gold = c.action.split(":")[0]
        rows.append({"gold": c.action, "got": got, "kind": gold, "ok": got == c.action})
    by_kind = {
        k: round(sum(r["ok"] for r in rows if r["kind"] == k) / n, 4)
        for k, n in Counter(r["kind"] for r in rows).items()
    }
    confusion = Counter(f"{r['gold'].split(':')[0]} -> {r['got'].split(':')[0]}" for r in rows)
    summary = {
        "planner": "rules",
        "turns": len(rows),
        "accuracy": round(sum(r["ok"] for r in rows) / len(rows), 4),
        "accuracy_by_gold_step": by_kind,
        "gold_steps": dict(Counter(r["kind"] for r in rows)),
        "confusion": dict(confusion.most_common()),
    }
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / "sgd_planner_rules.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(header(), json.dumps(summary, indent=2), sep="")


if __name__ == "__main__":
    asyncio.run(main())
