"""The fact ledger: what each source said, when, and for how long it counts as fresh. One row for
each fact of each offer that a run found. A trip that is deleted takes its rows with it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from agent.db import Database
from agent.travel import Offer

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY, trip_id TEXT NOT NULL, run_id INTEGER NOT NULL,
  offer TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, unit TEXT NOT NULL,
  source TEXT NOT NULL, seller TEXT NOT NULL, fetched_at TEXT NOT NULL, fresh_until TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS facts_trip ON facts(trip_id);
"""
COLUMNS = "trip_id, run_id, offer, kind, value, unit, source, seller, fetched_at, fresh_until"  # 10


class Fact(NamedTuple):
    offer: str  # its ID in the run: "f1", "h2"
    kind: str  # price, time, stops, rating or link
    value: str
    unit: str
    source: str
    seller: str  # "": the source does not name it
    fetched_at: str
    fresh_until: str


async def save(db: Database, facts: Sequence[tuple[str | int, ...]]) -> None:
    """Many rows in one statement: a hosted database is some milliseconds away for each."""
    for n in range(0, len(facts), 1000):  # SQLite takes 32,766 values at a time
        part = facts[n : n + 1000]
        marks = ", ".join(["(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"] * len(part))
        query = f"INSERT INTO facts ({COLUMNS}) VALUES {marks}"
        await db.execute(query, [value for fact in part for value in fact])


def price_unit(offer: Offer) -> str:
    if offer.kind == "hotel":
        net = offer.option.get("price_per_night", "").partition(" ")[2]
        return "INR, one room, one night" + (f", {net}" if net else "")
    people = f", for {offer.people} travellers" if offer.people > 1 else ", for 1 traveller"
    return f"INR{people}" + (", both ways" if offer.nights else "")


def facts_of(offers: Mapping[str, Offer]) -> Iterable[Fact]:
    for id_, o in offers.items():
        said = [
            ("price", o.price, price_unit(o)),
            ("time", o.time or None, "HH:MM, leaves"),
            ("stops", o.stops if o.kind == "flight" else None, "stops, of the way with the most"),
            ("rating", o.rating, "of 5"),
            ("link", o.option.get("link"), "URL"),
        ]
        for kind, value, unit in said:
            if value is not None:
                origin = (o.source, o.seller, o.fetched_at, o.fresh_until)
                yield Fact(id_, kind, str(value), unit, *origin)
