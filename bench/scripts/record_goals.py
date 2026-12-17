"""Record the free flight prices that the goals run on (bench/goals/recordings/flights.json).

Run it only to make a new recording: the goals are checked against the one in the repository, and
new prices can make a goal impossible. It needs TRAVELPAYOUTS_TOKEN and uses no paid call.

  uv run python bench/scripts/record_goals.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).parents[2]))

from agent.api import AgentSettings
from agent.travel import PRICES

OUT = Path(__file__).parents[1] / "goals/recordings/flights.json"
PAIRS = """DEL-GOI BOM-GOI BLR-GOI HYD-GOI DEL-BOM DEL-BLR DEL-VNS DEL-SXR DEL-COK DEL-CCU MAA-DEL
PNQ-DEL BOM-BLR BOM-JAI BOM-UDR""".split()
MONTHS = ("2027-01", "2027-02", "2027-03")


def row(t: dict[str, Any]) -> list[Any]:
    """day, time, airline, stops, price for 1 adult, the two airports; then the way back, if any"""
    out = [t["departure_at"][:10], t["departure_at"][11:16], t["airline"], t["transfers"]]
    out += [t["price"], t["origin_airport"], t["destination_airport"]]
    if t.get("return_at"):
        out += [t["return_at"][:10], t["return_at"][11:16], t["return_transfers"]]
    return out


async def main() -> None:
    token = AgentSettings().travelpayouts_token.get_secret_value()
    some, out = asyncio.Semaphore(4), {}
    async with httpx.AsyncClient(timeout=30, headers={"X-Access-Token": token}) as http:

        async def ask(origin: str, dest: str, month: str, **more: str) -> list[list[Any]]:
            params = {"origin": origin, "destination": dest, "departure_at": month, "limit": "1000"}
            params |= {"currency": "inr", "market": "in", "sorting": "price", "one_way": "true"}
            async with some:
                r = await http.get(PRICES, params=params | more)
            r.raise_for_status()
            return [row(t) for t in r.json()["data"]]

        for pair in PAIRS:
            a, b = pair.split("-")
            for origin, dest in ((a, b), (b, a)):
                got = await asyncio.gather(
                    *(ask(origin, dest, m, direct=d) for m in MONTHS for d in ("false", "true"))
                )
                out[f"{origin}-{dest}"] = sorted({tuple(r) for rows in got for r in rows})
            got = await asyncio.gather(
                *(ask(a, b, m, one_way="false", return_at=m) for m in MONTHS)
            )
            out[f"{a}-{b}-{a}"] = sorted({tuple(r) for rows in got for r in rows})
            print(pair, *(len(out[k]) for k in (f"{a}-{b}", f"{b}-{a}", f"{a}-{b}-{a}")))
    lines = (
        f"{json.dumps(k)}: [\n" + ",\n".join(map(json.dumps, v)) + "\n]" for k, v in out.items()
    )
    OUT.write_text("{\n" + ",\n".join(lines) + "\n}\n")


if __name__ == "__main__":
    asyncio.run(main())
