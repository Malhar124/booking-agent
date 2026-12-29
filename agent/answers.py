"""The paid answers of HasData, for all servers and after a restart (ADR-031). An answer is used
again for as long as its prices count as fresh. It belongs to a search, not to a user."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from agent.db import Database
from agent.travel import stamp

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
  search TEXT PRIMARY KEY, expires TEXT NOT NULL, body TEXT NOT NULL
);
"""


def _key(search: str) -> str:
    """A hash: with a token of Google, a search is too long for an index of Postgres."""
    return hashlib.sha256(search.encode()).hexdigest()


def _iso(at: float) -> str:
    return stamp(at)["fetched_at"]


async def load(db: Database, search: str, now: float) -> dict[str, Any] | None:
    query = "SELECT body FROM answers WHERE search = ? AND expires > ?"
    rows = await db.execute(query, (_key(search), _iso(now)))
    body: dict[str, Any] | None = json.loads(rows[0][0]) if rows else None
    return body


async def save(db: Database, search: str, body: dict[str, Any]) -> None:
    expires = stamp(body["fetched_at"])["fresh_until"]
    await db.execute(
        "INSERT INTO answers (search, expires, body) VALUES (?, ?, ?) "
        "ON CONFLICT (search) DO UPDATE SET expires = excluded.expires, body = excluded.body",
        (_key(search), expires, json.dumps(body)),
    )


async def forget_old(db: Database) -> None:
    await db.execute("DELETE FROM answers WHERE expires <= ?", (_iso(time.time()),))
