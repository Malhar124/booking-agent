"""Schema-Guided Dialogue (SGD) data for the booking agent: download, schemas and test cases.

SGD is CC BY-SA 4.0, so its text stays out of git: `download()` writes it to data/ (gitignored).
Only the train split has a flight service with reservations (Flights_1), so all three domains
use train-split services. The agent trains on nothing, so evaluating on this split is fair.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

COMMIT = "e852981ae34990f4358979625854259302feaa78"  # pinned: raw files at a commit never change
BASE = f"https://raw.githubusercontent.com/google-research-datasets/dstc8-schema-guided-dialogue/{COMMIT}/train"
N_FILES = 127
DATA_PATH = Path("data/sgd/booking.json")

Domain = Literal["restaurant", "hotel", "flight"]
SERVICES: dict[Domain, str] = {
    "restaurant": "Restaurants_1",
    "hotel": "Hotels_1",
    "flight": "Flights_1",
}
DOMAIN_OF = {service: domain for domain, service in SERVICES.items()}
DONTCARE = "dontcare"
# search intent -> (booking intent, fields shown for each result; the first one names it)
SEARCHES = {
    "FindRestaurants": (
        "ReserveRestaurant",
        ["restaurant_name", "cuisine", "price_range", "street_address"],
    ),
    "SearchHotel": (
        "ReserveHotel",
        ["hotel_name", "star_rating", "price_per_night", "rating", "street_address"],
    ),
    "SearchOnewayFlight": (
        "ReserveOnewayFlight",
        [
            "airlines",
            "origin_airport",
            "destination_airport",
            "outbound_departure_time",
            "number_stops",
            "price",
        ],
    ),
    "SearchRoundtripFlights": (
        "ReserveRoundtripFlights",
        [
            "airlines",
            "origin_airport",
            "destination_airport",
            "outbound_departure_time",
            "number_stops",
            "inbound_departure_time",
            "return_stops",
            "return_flight",
            "price",
        ],
    ),
}

Json = dict[str, Any]


def download(path: Path = DATA_PATH) -> Path:
    """Fetch the train split once and keep only dialogues that use the three booking services."""
    if path.exists():
        return path
    keep = set(SERVICES.values())
    with httpx.Client(timeout=120, follow_redirects=True) as client:

        def get(name: str) -> Any:
            r = client.get(f"{BASE}/{name}")
            r.raise_for_status()
            return r.json()

        schemas = [s for s in get("schema.json") if s["service_name"] in keep]
        if len(schemas) != len(keep):
            raise RuntimeError(f"expected {sorted(keep)} in schema.json")
        dialogues: list[Json] = []
        for i in range(1, N_FILES + 1):
            dialogues += [d for d in get(f"dialogues_{i:03}.json") if set(d["services"]) <= keep]
            print(f"\r{i}/{N_FILES} files, {len(dialogues)} dialogues", end="", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"commit": COMMIT, "schemas": schemas, "dialogues": dialogues}))
    tmp.replace(path)  # no half-written file if the download stops
    return path


@dataclass(frozen=True)
class Dataset:
    services: dict[str, Json]  # service name -> SGD schema
    dialogues: list[Json]


def load(path: Path = DATA_PATH) -> Dataset:
    raw = json.loads(path.read_text())
    return Dataset({s["service_name"]: s for s in raw["schemas"]}, raw["dialogues"])


# --- JSON Schemas built from SGD -------------------------------------------------------------

LIMITS = ("max_price", "number_stops")  # code reads them (agent/words.py), so no model is asked


def with_wishes(service: Json) -> Json:
    """The service with slots for what users wish and no intent of SGD takes: a price limit, the
    stops of a flight, and `wish` for anything else. Only a search has them."""
    wish = "Any other wish, in the user's words, such as: with a pool, near the beach, quiet"
    own = [("max_price", "The highest price in dollars"), ("wish", wish)]
    slots = [
        {"name": n, "description": d, "is_categorical": False, "possible_values": []}
        for n, d in own
    ]
    names = [s["name"] for s in [*service["slots"], *slots] if s["name"] in (*LIMITS, "wish")]
    optional = dict.fromkeys(names, DONTCARE)
    return service | {
        "slots": [*service["slots"], *slots],
        "intents": [
            i if i["is_transactional"] else i | {"optional_slots": i["optional_slots"] | optional}
            for i in service["intents"]
        ],
    }


def slot_schema(slot: Json) -> Json:
    # Categorical slots have a closed value list: the grammar can then only pick one of them.
    if slot["is_categorical"]:
        return {"enum": [*slot["possible_values"], DONTCARE], "description": slot["description"]}
    return {"type": "string", "description": slot["description"]}


def extraction_schema(service: Json) -> Json:
    """Everything one message can say about this service, as slot/value pairs. All optional.

    Pairs, not one property per slot: the grammar writes properties in schema order, so the
    model could not add a slot after one listed later (ADR-003 has the numbers).
    read_extraction checks the enum values.
    Only slots that some intent takes are offered: users never give result details such as a
    phone number, and in SGD's train split no user value falls outside them.
    """
    takes = {s for i in service["intents"] for s in [*i["required_slots"], *i["optional_slots"]]}
    slots = [s for s in service["slots"] if s["name"] in takes and s["name"] not in LIMITS]
    listed = "; ".join(
        f"{s['name']}: {', '.join(s['possible_values'])}" for s in slots if s["is_categorical"]
    )
    pair = {
        "type": "object",
        "properties": {
            "slot": {
                "enum": [s["name"] for s in slots],
                "description": "; ".join(f"{s['name']}: {s['description']}" for s in slots),
            },
            "value": {
                "type": "string",
                "description": f"Enum slots take one of: {listed}; or {DONTCARE}",
            },
        },
        "required": ["slot", "value"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "values": {"type": "array", "items": pair, "maxItems": 8},
        },
        "additionalProperties": False,
    }


def read_extraction(out: Json, service: Json) -> Json:
    """{slot: value} from extraction_schema output. An enum slot keeps only a listed
    value, in its listed spelling; a slot given twice keeps its first value."""
    listed = {
        s["name"]: {v.lower(): v for v in [*s["possible_values"], DONTCARE]}
        for s in service["slots"]
        if s["is_categorical"]
    }
    values: Json = {}
    for pair in out.get("values", []):
        slot, value = pair["slot"], pair["value"]
        if slot in listed:
            value = listed[slot].get(value.strip().lower())
        if value:
            values.setdefault(slot, value)
    return values


def domain_schema() -> Json:
    return {
        "type": "object",
        "properties": {
            "domain": {
                "enum": [*SERVICES, "other"],
                "description": "What the message is about",
            }
        },
        "required": ["domain"],
        "additionalProperties": False,
    }


def tool_schema(service: Json, intent: Json) -> Json:
    """The arguments of one intent: its required slots plus its optional slots."""
    slots = {s["name"]: s for s in service["slots"]}
    names = [*intent["required_slots"], *intent["optional_slots"]]
    return {
        "type": "object",
        "properties": {n: slot_schema(slots[n]) for n in names},
        "required": list(intent["required_slots"]),
        "additionalProperties": False,
    }


def results_pool(ds: Dataset) -> dict[str, list[dict[str, str]]]:
    """Every option SGD's services returned, per method, each once: the mock services' data."""
    pool: dict[str, dict[str, dict[str, str]]] = {}
    for d in ds.dialogues:
        for turn in d["turns"]:
            for frame in turn["frames"]:
                if call := frame.get("service_call"):
                    seen = pool.setdefault(call["method"], {})
                    for e in frame.get("service_results", []):
                        seen.setdefault(json.dumps(e, sort_keys=True), e)
    return {method: list(seen.values()) for method, seen in pool.items()}


# --- Test cases: one per user turn ----------------------------------------------------------

Action = str  # "respond", "confirm:<intent>" or "call:<method>"


@dataclass(frozen=True)
class Case:
    dialogue_id: str
    turn: int
    service: str
    context: str  # the previous system message, "" for the first turn
    message: str
    intent: str | None  # intent the user states in this turn
    active_intent: str  # SGD's dialogue state after this turn
    slots: dict[str, list[str]]  # slot -> accepted values (spoken and canonical) for this turn
    state: dict[str, list[str]]  # all slot values known after this turn
    action: Action  # what SGD's system did next
    call: Json | None  # SGD's service call in the next turn, if any
    affirm: bool  # the user accepts a confirmation (the agent's button covers this)


def _turn_gold(frame: Json) -> tuple[str | None, dict[str, list[str]], bool]:
    intent, slots, affirm = None, {}, False
    for act in frame["actions"]:
        if act["act"] == "INFORM_INTENT":
            intent = act["values"][0]
        elif act["act"] in ("INFORM", "SELECT") and act["slot"] and act["values"]:
            values = [*act["values"], *act.get("canonical_values", [])]
            slots[act["slot"]] = list(dict.fromkeys(values))
        elif act["act"] == "AFFIRM":
            affirm = True
    return intent, slots, affirm


def _next_action(system_frame: Json | None, active_intent: str) -> tuple[Action, Json | None]:
    if system_frame is None:
        return "respond", None
    if call := system_frame.get("service_call"):
        return f"call:{call['method']}", call
    if any(a["act"] == "CONFIRM" for a in system_frame["actions"]):
        return f"confirm:{active_intent}", None
    return "respond", None


def score(pred: dict[str, Any], gold: dict[str, list[str]]) -> int:
    """How many predicted slot values match one of SGD's accepted values (case ignored)."""
    return sum(
        isinstance(v, str) and v.strip().lower() in {g.lower() for g in gold.get(k, [])}
        for k, v in pred.items()
    )


def cases(ds: Dataset) -> list[Case]:
    out: list[Case] = []
    for d in ds.dialogues:
        turns = d["turns"]
        for t, turn in enumerate(turns):
            if turn["speaker"] != "USER":
                continue
            frame = next((f for f in turn["frames"] if f["actions"]), None)
            if frame is None:
                continue
            nxt = turns[t + 1] if t + 1 < len(turns) else None
            sys_frame = (
                next((f for f in nxt["frames"] if f["service"] == frame["service"]), None)
                if nxt
                else None
            )
            intent, slots, affirm = _turn_gold(frame)
            action, call = _next_action(sys_frame, frame["state"]["active_intent"])
            out.append(
                Case(
                    dialogue_id=d["dialogue_id"],
                    turn=t,
                    service=frame["service"],
                    context=turns[t - 1]["utterance"] if t else "",
                    message=turn["utterance"],
                    intent=intent,
                    active_intent=frame["state"]["active_intent"],
                    slots=slots,
                    state={k: list(v) for k, v in frame["state"]["slot_values"].items()},
                    action=action,
                    call=call,
                    affirm=affirm,
                )
            )
    return out


if __name__ == "__main__":
    print(download())
