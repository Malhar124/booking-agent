"""How many of the 50 goals does a general chat assistant reach, with the same prices as the app?

It sends the goals and the recorded prices to the Gemini API: no user data. Each answer is saved in
bench/results/goals_chat.json, and a saved answer is never asked again. So the run can stop at a
daily limit and go on later, and the score needs no network.

  uv run python bench/scripts/run_goals_chat.py [--only trip-01] [--calls 70]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from common import RESULTS

sys.path.insert(0, str(Path(__file__).parents[2]))  # for bench.goals

from run_goals import admitted, summary

from agent.api import AgentSettings
from agent.llm import BASE, LLMError, _message, _text
from agent.trip import Trip, read
from bench.goals.chat import SYSTEM, outcome, question, results
from bench.goals.goals import GOALS, Goal
from bench.goals.score import score
from bench.goals.world import TODAY

MODEL = "gemini-3.8-flash"
EVERY_S = 15  # between two calls: 4 a minute
OUT = RESULTS / "goals_chat.json"


class Limit(Exception):
    """No more calls now."""


class Chat:
    def __init__(self, key: str, calls: int) -> None:
        self.key, self.calls, self.left, self.last, self.tokens = key, calls, calls, 0.0, 0

    def ask(self, messages: list[tuple[str, str]]) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": role, "parts": [{"text": text}]} for role, text in messages],
        }
        for tries in range(1, 5):  # the service can be busy for some minutes
            if self.left <= 0:
                raise Limit("the limit of this run")
            time.sleep(max(0.0, self.last + EVERY_S - time.monotonic()))
            self.left, self.last = self.left - 1, time.monotonic()
            url = f"{BASE}/models/{MODEL}:generateContent"
            print(f"call {self.calls - self.left}", flush=True)  # a run that breaks shows its count
            try:
                r = httpx.post(url, json=body, headers={"x-goog-api-key": self.key}, timeout=180)
            except httpx.TransportError as e:
                if tries == 4:
                    raise Limit(f"no answer: {type(e).__name__}") from None
                time.sleep(60 * tries)
                continue
            if r.status_code == 429:
                raise Limit(_message(r.json()))
            if r.status_code < 500:
                break
            time.sleep(60 * tries)
        if r.status_code >= 500:
            raise Limit(_message(r.json()))
        if r.status_code != 200:
            raise LLMError("rejected", f"{r.status_code}: {_message(r.json())}")
        self.tokens += r.json().get("usageMetadata", {}).get("totalTokenCount", 0)
        return _text(r.json())


def talk(goal: Goal, chat: Chat) -> dict[str, Any]:
    """The whole conversation of a goal: its last answer counts, as for the app."""
    trip, messages, asked = Trip(), list[tuple[str, str]](), list[str]()
    answers, field, begin = dict(goal["answers"]), None, time.monotonic()
    for line in goal["say"]:
        say = line
        while say:
            trip = read(say, trip, TODAY, field)
            messages.append(("user", say + results(trip)))
            messages.append(("model", chat.ask(messages)))
            field = question(messages[-1][1])
            asked += [field] if field else []
            say = answers.pop(field, None)
    said = [text for role, text in messages if role == "model"]
    return {"said": said, "asked": asked, "seconds": round(time.monotonic() - begin, 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="one goal")
    ap.add_argument("--calls", type=int, default=70, help="the most calls of this run")
    args = ap.parse_args()
    saved = json.loads(OUT.read_text()) if OUT.exists() else {"model": MODEL, "answers": {}}
    chat = Chat(AgentSettings().gemini_api_key.get_secret_value(), args.calls)
    rows = []
    for goal in GOALS:
        if goal["id"] not in saved["answers"]:
            if args.only not in (None, goal["id"]):
                continue
            try:
                saved["answers"][goal["id"]] = talk(goal, chat)
            except Limit as e:
                print(f"Stopped before {goal['id']}: {e}")
                break
            OUT.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n")
        got = saved["answers"][goal["id"]]
        claims = outcome(got["said"][-1], got["asked"])
        prose = got["said"][-1].split("```")[0]
        claims.admits += admitted([], prose)[0]  # a limit that only the prose names counts too
        result = score(goal, claims)
        rows.append(
            {k: goal[k] for k in ("id", "set", "words")}
            | {"ok": result["ok"], "silent": len(result["silent"])}
            | {"invented": len(result["invented"]), "failures": result["failures"]}
            | {"planner_calls": len(got["said"]), "seconds": got["seconds"]}
            | {"credits": 0, "missing": 0}
        )
        print("ok  " if result["ok"] else "FAIL", goal["id"], "; ".join(result["failures"]))
    print(f"calls {args.calls - chat.left}, tokens {chat.tokens}, goals {len(rows)}")
    if len(rows) == len(GOALS):
        saved["score"] = summary(rows)
        saved["failures"] = {r["id"]: r["failures"] for r in rows if r["failures"]}
        OUT.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n")
        print(json.dumps(saved["score"], indent=1))


if __name__ == "__main__":
    main()
