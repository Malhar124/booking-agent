"""On how many days of a month does the free source have a flight price, for 20 routes in India?

It calls the Aviasales Data API: free, no HasData credits, and it needs TRAVELPAYOUTS_TOKEN. The
prices change each day, so this is a measurement, not a test. Writes bench/results/routes.json.

  uv run python bench/scripts/run_routes.py --month 2027-02
"""

from __future__ import annotations

import argparse
import asyncio
import calendar
import json
from datetime import date
from statistics import median

from common import RESULTS

from agent.api import AgentSettings
from agent.travel import Travel

ROUTES = """Delhi-Mumbai Delhi-Goa Delhi-Bengaluru Mumbai-Goa Mumbai-Bengaluru Bengaluru-Goa
Hyderabad-Goa Delhi-Srinagar Delhi-Leh Kolkata-Bagdogra Chennai-Port_Blair Mumbai-Kochi
Delhi-Varanasi Pune-Jaipur Ahmedabad-Udaipur Lucknow-Goa Guwahati-Shillong Indore-Jodhpur
Nagpur-Kochi Patna-Bengaluru"""


async def main(month: str) -> None:
    travel = Travel(
        AgentSettings().travelpayouts_token.get_secret_value(), currency="INR", region="in"
    )
    days = calendar.monthrange(*map(int, month.split("-")))[1]
    found = {}
    for route in ROUTES.split():
        origin, dest = route.replace("_", " ").split("-")
        out, back = [
            await travel.scan_dates(a, b, month) for a, b in ((origin, dest), (dest, origin))
        ]
        found[f"{origin}-{dest}"] = {
            "days_out": len(out.fares),
            "days_back": len(back.fares),
            "note": out.note or back.note,
        }
        print(f"{origin} to {dest}: {len(out.fares)} out, {len(back.fares)} back, of {days}")
    both = [min(r["days_out"], r["days_back"]) for r in found.values()]
    result = {
        "month": month,
        "measured_on": date.today().isoformat(),
        "days_in_month": days,
        "median_days_with_a_price": median(both),
        "routes_with_no_price": sum(n == 0 for n in both),
        "routes": found,
    }
    (RESULTS / "routes.json").write_text(json.dumps(result, indent=2) + "\n")
    print({k: v for k, v in result.items() if k != "routes"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--month", default="2027-02")
    asyncio.run(main(ap.parse_args().month))
