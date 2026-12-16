"""Does the user get the right result? 60 full conversations (bench/conversations/talks.py).

All of the agent runs: the local model through the same prompts and grammar as SchemaGate, the
rules, the searches and the replies. Only the network is made up (bench/conversations/world.py),
so the check knows the truth about each option. A conversation passes when all that it wants is
true at the end. Writes bench/results/conversations.json and, for each talk, conversations.csv.

  uv run python bench/scripts/run_conversations.py [--set dev] [--show]
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from common import RESULTS, header

sys.path.insert(0, str(Path(__file__).parents[2]))  # for bench.conversations

from agent import sgd
from agent.core import Agent, State
from agent.dates import clock_times, to_count, to_date
from agent.travel import Travel
from bench.conversations.talks import TALKS, Talk
from bench.conversations.world import TODAY, World, truth
from gateway.grammar.sampler import generate
from gateway.grammar.schema_to_cfg import compile_schema
from gateway.worker.mlx_backend import MLXBackend
from gateway.worker.prompt import build_messages

Json = dict[str, Any]


class LocalGate:
    """The worker of SchemaGate in this process: same prompt, grammar and model."""

    def __init__(self, backend: MLXBackend) -> None:
        self.backend, self.seen, self.calls = backend, {}, 0
        self.grammars: dict[str, Any] = {}

    async def ready(self) -> bool:
        return True

    async def json(self, prompt: str, schema: Json, max_tokens: int) -> tuple[Any, Json]:
        key = json.dumps([prompt, schema, max_tokens])
        if key not in self.seen:
            self.calls += 1
            name = json.dumps(schema)
            node = self.grammars.setdefault(name, compile_schema(schema))
            logits = self.backend.logits_fn(build_messages(prompt, schema))
            out = b"".join(t.data for t in generate(logits, node, self.backend.masker, max_tokens))
            self.seen[key] = json.loads(out)
        return self.seen[key], {"path": "local"}


class Recorder(Travel):
    """The real Travel; it also keeps what it was asked."""

    last: Json | None = None

    async def search(self, intent: str, args: dict[str, str], *rest: Any, **kw: Any) -> Any:
        self.last = dict(args)
        return await super().search(intent, args, *rest, **kw)


def same(slot: str, got: str | None, want: Any) -> bool:
    if got is None:
        return False
    if "date" in slot:
        return to_date(got, TODAY) == want
    if isinstance(want, int):
        return to_count(got) == want
    if slot == "time":
        return want in clock_times(got) or got == want
    return str(want).lower() in got.lower()


def fits(wish: str, want: Any, t: Json) -> bool:
    """Whether the truth `t` about an option meets one wish."""
    if wish == "near":
        return abs((date.fromisoformat(t["date"]) - date.fromisoformat(want)).days) <= 3
    if wish == "max_stops":
        return bool(t["stops"] <= want)
    if wish in ("max_price", "max_night"):
        return bool(t["price"] <= want)
    if wish == "not_airline":
        return bool(t["airline"] != want)
    if wish == "stars":
        return bool(t["stars"] == want)
    if wish == "wifi":
        return any("Wi-Fi" in a for a in t["amenities"])
    if wish == "amenity":
        return any(want.lower() in a.lower() for a in t["amenities"])
    if wish == "area":
        return want in t["place"].lower()
    return str(t[wish]).lower() == str(want).lower()


def failures(
    want: Json, state: State, events: list[Json], asked: list[str], last: Json
) -> list[str]:
    """What the conversation wanted and did not get. `events` are all events of the talk."""
    bad = []
    replies = [e for e in events if e["type"] == "reply"]
    reply = replies[-1]["text"]
    options = state.results
    if "options" in want:
        if not options:
            bad.append("no options")
        for o in options:
            t = truth(o)
            bad += [f"{w}={v}" for w, v in want["options"].items() if not fits(w, v, t)]
    if len(options) < want.get("options_n", 0):
        bad.append("too few options")
    for word in want.get("admits", []):
        if not any(
            re.search(word, s, re.I) and re.search(r"\bnot\b|n't|cannot", s)
            for s in re.split(r"(?<=[.?!])\s|\n", reply)
        ):
            bad.append(f"does not admit: {word}")
    bad += [
        f"search {k}={v}" for k, v in want.get("search", {}).items() if not same(k, last.get(k), v)
    ]
    bad += [
        f"still searches {k}={last[k]}"
        for k in want.get("search_not", [])
        if last.get(k, sgd.DONTCARE) != sgd.DONTCARE
    ]
    if "says" in want and not re.search(want["says"], reply):
        bad.append(f"does not say {want['says']}")
    bad += [f"asked for {s}" for s in want.get("never_asks", []) if s in asked]
    if "booked" in want:
        args = state.bookings[-1]["args"] if state.bookings else {}
        bad += [f"booked {k}={v}" for k, v in want["booked"].items() if not same(k, args.get(k), v)]
    if "bookings" in want and len(state.bookings) != want["bookings"]:
        bad.append(f"{len(state.bookings)} bookings")
    if "pending" in want and bool(state.pending) != want["pending"]:
        bad.append("a booking still waits")
    if want.get("keeps_options") and (not options or state.pending or asked):
        bad.append("left the options")
    if "opens" in want:
        n, link = want["opens"], replies[-1].get("link", {}).get("url")
        if len(options) <= n or link != options[n]["link"]:
            bad.append("no link to the option")
    return list(dict.fromkeys(bad))


async def talk(agent: Agent, t: Talk) -> tuple[State, list[Json], list[str]]:
    state, events, asked, answers = State(), [], [], dict(t["answers"])
    for line in t["say"]:
        say: str | None = line
        while say:
            if m := re.fullmatch(r"\[choose (\d)\]", say):
                if len(state.results) < int(m[1]):
                    return state, events, asked  # there is no button to press
                got = await agent.select(state, int(m[1]) - 1)
            elif say == "[confirm]":
                got = agent.confirm(state, True)
            else:
                got = [e async for e in agent.turn(state, say)]
            events += [{"type": "user", "text": say}, *got]
            missing = next((e["missing"] for e in got if e.get("missing")), None)
            say = answers.pop(missing[0], None) if missing else None
            if missing:
                asked.append(missing[0])
    return state, events, asked


async def run(agent_of: Any, talks: list[Talk], show: bool) -> list[Json]:
    rows = []
    for t in talks:
        world = World()
        travel = Recorder("token", "key", transport=world.transport, today=lambda: TODAY)
        agent, start = agent_of(travel), time.perf_counter()
        state, events, asked = await talk(agent, t)
        args = travel.last
        if args is None:  # a restaurant: the sample data, so the last search is in the trace
            args = next((e["args"] for e in reversed(events) if "found" in e), {})
        try:
            bad = failures(t["want"], state, events, asked, args)
        except (KeyError, StopIteration) as e:  # an option of another kind than the wish
            bad = [f"other kind of option: {e!r}"]
        rows.append(
            {
                "skill": t["skill"],
                "set": t["set"],
                "ok": not bad,
                "failures": "; ".join(bad),
                "credits": world.credits,
                "seconds": round(time.perf_counter() - start, 1),
                "talk": t["say"][-1],
            }
        )
        print(
            f"{'ok  ' if not bad else 'FAIL'} {t['set']:4} {t['skill']}: {'; '.join(bad)}",
            flush=True,
        )
        if show and bad:
            for e in events:
                if e["type"] == "user":
                    print("    user:", e["text"])
                elif e["type"] == "reply":
                    print("    agent:", e["text"].replace("\n", "\n           "))
                else:
                    print(
                        "      ",
                        json.dumps({k: v for k, v in e.items() if k not in ("type", "path")}),
                    )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="mlx-community/Qwen2.5-3B-Instruct-4bit")
    ap.add_argument("--set", choices=["dev", "held"], help="one half only")
    ap.add_argument("--skill", help="only skills with this text")
    ap.add_argument("--show", action="store_true", help="print the talks that fail")
    ap.add_argument("--out", type=Path, default=RESULTS)
    args = ap.parse_args()
    talks = [
        t
        for t in TALKS
        if args.set in (None, t["set"]) and (not args.skill or args.skill in t["skill"])
    ]
    ds, gate = sgd.load(), LocalGate(MLXBackend(args.model))
    rows = asyncio.run(run(lambda travel: Agent(ds, gate, None, travel), talks, args.show))
    summary = {"model": args.model, "conversations": len(rows)}
    for part in ("dev", "held"):
        if some := [r for r in rows if r["set"] == part]:
            summary[part] = {"right": sum(r["ok"] for r in some), "of": len(some)}
    summary["credits"] = sum(r["credits"] for r in rows)
    summary["model_calls"] = gate.calls
    summary["seconds_a_conversation"] = round(sum(r["seconds"] for r in rows) / len(rows), 1)
    print(header(), json.dumps(summary, indent=2), sep="")
    if args.set or args.skill:
        return  # a part is not the published result
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "conversations.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (args.out / "conversations.csv").open("w", newline="") as f:
        f.write(header(model=args.model))
        w = csv.DictWriter(
            f, fieldnames=[k for k in rows[0] if k != "seconds"], extrasaction="ignore"
        )
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
