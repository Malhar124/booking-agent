"""How many of the 50 goals (bench/goals/goals.py), each in two wordings, does each system reach?
No network, no credits.

Systems:
  app     the current app: the local model reads each message, rules plan one search at a time
  script  agent/script.py: rules read the goal, and a fixed order of searches makes one plan

Both get the same recorded prices (bench/goals/world.py), and code decides if the answer is right
(bench/goals/score.py). Writes bench/results/goals.json and, for each goal, goals.csv.

  uv run python bench/scripts/run_goals.py [--system script] [--set dev] [--words own]
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import itertools
import json
import logging
import re
import sys
import time
from pathlib import Path
from statistics import median
from typing import Any

import structlog
from common import RESULTS, header

sys.path.insert(0, str(Path(__file__).parents[2]))  # for bench.goals

from agent.script import Script
from agent.tools import Tools
from agent.travel import Check, Travel
from agent.trip import Trip, read
from agent.verify import Plan
from bench.goals.goals import GOALS, GOALS_IN_OTHER_WORDS, Goal
from bench.goals.score import Outcome, score
from bench.goals.world import TODAY, World

Json = dict[str, Any]
MODEL = "mlx-community/granite-4.1-3b-4bit"
NO = r"\b(?:no|not|nothing|cannot)\b|n't"


def admitted(checks: list[Check], text: str) -> tuple[list[str], list[str]]:
    """What an answer says that it does not meet, and what it says that it did not check."""
    lines = [s for s in re.split(r"(?<=[.?!])\s|\n", text) if re.search(NO, s, re.I)]
    unsure = [s for s in lines if "could not check" in s]
    return (
        [c.wish for c in checks if c.result == "not met"] + [s for s in lines if s not in unsure],
        [c.wish for c in checks if c.result == "not checked"] + unsure,
    )


async def script(goal: Goal, travel: Travel) -> list[Outcome]:
    trip, got, asked = Trip(), None, list[str]()
    answers = dict(goal["answers"])
    for line in goal["say"]:
        say, field = line, None
        while say:
            trip = read(say, trip, TODAY, field)
            got = await Script(Tools(travel, trip)).run()
            field = got.ask
            asked += [field] if field else []
            say = answers.pop(field, None)
    assert got
    admits, open_ = admitted(got.checks, got.text)
    return [planned(got, admits, open_, asked)]


def planned(got: Plan, admits: list[str], open_: list[str], asked: list[str]) -> Outcome:
    flight, hotel = got.flight and got.flight.option, got.hotel and got.hotel.option
    stay = (got.hotel.day, got.hotel.nights) if got.hotel else None
    return Outcome(flight, hotel, got.total, admits, open_, got.text, asked, stay)


# What the app asks for, and the field of the goal.
FIELD = {"origin_city": "origin", "destination_city": "destination", "destination": "destination"}
FIELD |= {"departure_date": "date", "check_in_date": "date", "number_of_days": "nights"}


def app(gate: Any, ds: Any) -> Any:
    from run_conversations import Recorder

    from agent.core import Agent, State
    from agent.dates import to_count, to_date

    async def run(goal: Goal, travel: Recorder) -> list[Outcome]:
        """The app finds one thing at a time, so the user then says "Now the hotel" or "Now the
        flight". The user can choose each option on the screen: the best choice counts."""
        agent = Agent(ds, gate, None, travel)
        state, answers, asked = State(currency="INR"), dict(goal["answers"]), list[str]()
        seen: dict[str, tuple[list[Json], list[str], list[str]]] = {}
        stay, text = None, ""
        wanted = [k for k in ("flight", "hotel") if k in goal["want"]]
        for line in [*goal["say"], *(f"Now the {k}" for k in wanted)]:
            if line.startswith("Now the") and (len(wanted) == 1 or line.split()[-1] in seen):
                continue
            say: str | None = line
            while say:
                events = [e async for e in agent.turn(state, say)]
                missing = next((e["missing"] for e in events if e.get("missing")), None)
                text = next(e["text"] for e in events if e["type"] == "reply")
                if state.searched:
                    kind = "hotel" if state.searched == "SearchHotel" else "flight"
                    seen[kind] = (state.results, *admitted(state.checks, text))
                    if kind == "hotel" and travel.last and "check_in_date" in travel.last:
                        day = to_date(travel.last["check_in_date"], TODAY)
                        stay = (day or "", to_count(travel.last["number_of_days"]) or 0)
                field = FIELD.get(missing[0], missing[0]) if missing else None
                asked += [field] if field else []
                say = answers.pop(field, None)
        shown = [seen.get(k, ([], [], [])) for k in wanted]
        admits, open_ = ([x for s in shown for x in s[n]] for n in (1, 2))
        outs = []
        for choice in itertools.product(*(s[0] or [None] for s in shown)):
            picked = dict(zip(wanted, choice, strict=True))
            outs.append(
                Outcome(
                    picked.get("flight"),
                    picked.get("hotel"),
                    None,
                    admits or ([text] if re.search(NO, text, re.I) else []),
                    open_,
                    text,
                    asked,
                    stay,
                )
            )
        return outs

    return run


async def measure(name: str, system: Any, goals: list[Goal], show: bool) -> list[Json]:
    from run_conversations import Recorder

    rows = []
    for goal in goals:
        world = World()
        travel = Recorder(
            "token",
            "key",
            transport=world.transport,
            today=lambda: TODAY,
            currency="INR",
            region="in",
        )
        start = time.perf_counter()
        outs = await system(goal, travel)
        seconds = time.perf_counter() - start
        result, out = min(((score(goal, o), o) for o in outs), key=lambda r: len(r[0]["failures"]))
        rows.append(
            {
                "system": name,
                "id": goal["id"],
                "set": goal["set"],
                "words": goal["words"],
                "ok": result["ok"],
                "failures": "; ".join(result["failures"]),
                "silent": len(result["silent"]),
                "invented": len(result["invented"]),
                "planner_calls": out.planner_calls,
                "credits": world.credits,
                "missing": world.missing,
                "seconds": round(seconds, 2),
            }
        )
        print(
            f"{'ok  ' if result['ok'] else 'FAIL'} {name:6} {goal['set']:4} {goal['words']:5} "
            f"{goal['id']}: {'; '.join(result['failures'])}",
            flush=True,
        )
        if show and not result["ok"]:
            print("    user:", " / ".join(goal["say"]))
            print("    answer:", out.text.replace("\n", "\n            "))
    return rows


def summary(rows: list[Json]) -> Json:
    out: Json = {}
    for part, words in itertools.product(("dev", "held"), ("own", "other")):
        if some := [r for r in rows if (r["set"], r["words"]) == (part, words)]:
            out[f"{part}, {words} words"] = f"{sum(r['ok'] for r in some)} of {len(some)}"
    honest = [r for r in rows if r["id"].startswith("impossible")]
    return out | {
        "groups": {
            g: f"{sum(r['ok'] for r in some)} of {len(some)}"
            for g in dict.fromkeys(r["id"].rsplit("-", 1)[0] for r in rows)
            if (some := [r for r in rows if r["id"].startswith(g)])
        },
        "limits_broken_and_not_said": sum(r["silent"] for r in rows),
        "invented": sum(r["invented"] for r in rows),
        "right_no_plan_fits": f"{sum(r['ok'] for r in honest)} of {len(honest)}",
        "planner_calls_median": median(r["planner_calls"] for r in rows),
        "seconds_median": round(median(r["seconds"] for r in rows), 2),
        "credits_most": max(r["credits"] for r in rows),
        "credits_mean": round(sum(r["credits"] for r in rows) / len(rows), 1),
        "searches_not_recorded": sum(r["missing"] for r in rows),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", choices=["app", "script"], help="one system only")
    ap.add_argument("--set", choices=["dev", "held"], help="a part of the goals only")
    ap.add_argument("--words", choices=["own", "other"], help="one wording of the goals only")
    ap.add_argument("--show", action="store_true", help="print the answers that fail")
    ap.add_argument("--out", type=Path, default=RESULTS)
    args = ap.parse_args()
    goals = [
        g
        for g in [*GOALS, *GOALS_IN_OTHER_WORDS]
        if args.set in (None, g["set"]) and args.words in (None, g["words"])
    ]
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))
    rows = []
    for name in [args.system] if args.system else ["app", "script"]:
        system = script
        if name == "app":  # only this one needs the model and the SGD schemas
            from run_conversations import LocalGate

            from agent import sgd
            from gateway.worker.mlx_backend import MLXBackend

            system = app(LocalGate(MLXBackend(MODEL)), sgd.load())
        rows += asyncio.run(measure(name, system, goals, args.show))
    names = dict.fromkeys(r["system"] for r in rows)
    result = {n: summary([r for r in rows if r["system"] == n]) for n in names}
    print(header(), json.dumps(result, indent=2), sep="")
    if args.system or args.set or args.words:
        return  # a part is not the published result
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "goals.json").write_text(json.dumps({"model": MODEL} | result, indent=2) + "\n")
    with (args.out / "goals.csv").open("w", newline="") as f:
        f.write(header(model=MODEL))
        fields = [k for k in rows[0] if k != "seconds"]
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
