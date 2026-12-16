"""Intent accuracy on SGD: does the agent's word rule (agent/words.py next_intent) reach the
same intent as SGD's dialogue state after each user turn? No model runs.

Each turn starts from SGD's intent before it (oracle), so only one step is measured. Turns
where SGD's intent becomes NONE (the user is done) are left out: the agent picks no tool then.
  keep_current  the intent before the turn; a first turn takes the service's first search.
  rule          agent.words.next_intent.
Writes bench/results/sgd_intent_summary.json.
"""

from __future__ import annotations

import json

from common import RESULTS, header

from agent import sgd
from agent.words import next_intent


def main() -> None:
    ds = sgd.load()
    before: dict[tuple[str, str], str | None] = {}
    rows: list[tuple[bool, bool, bool]] = []  # stated, keep_current right, rule right
    for c in sgd.cases(ds):
        key = (c.dialogue_id, c.service)
        current = before.get(key)
        before[key] = None if c.active_intent == "NONE" else c.active_intent
        if c.active_intent == "NONE":
            continue
        service = ds.services[c.service]
        first = next(i["name"] for i in service["intents"] if not i["is_transactional"])
        rule = next_intent(service, current, c.context, c.message)
        rows.append(
            (bool(c.intent), (current or first) == c.active_intent, rule == c.active_intent)
        )

    stated = [r for r in rows if r[0]]
    summary = {
        "turns": len(rows),
        "turns_where_the_user_states_an_intent": len(stated),
        **{
            name: {
                "after_turn": round(sum(r[i] for r in rows) / len(rows), 4),
                "when_stated": round(sum(r[i] for r in stated) / len(stated), 4),
            }
            for i, name in ((1, "keep_current"), (2, "rule"))
        },
    }
    (RESULTS / "sgd_intent_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(header(), json.dumps(summary, indent=2), sep="")


if __name__ == "__main__":
    main()
