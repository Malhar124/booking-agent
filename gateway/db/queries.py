"""SQL for request logging. Every query is parameterized."""

from typing import Any

import aiosqlite

from gateway.db.connection import now_iso

_REQUEST_COLS = (
    "schema_hash",
    "prompt_hash",
    "path",
    "valid",
    "fallback_reason",
    "similarity",
    "latency_ms",
    "ttft_ms",
    "tokens",
    "cost_usd",
    "error",
)


async def insert_request(db: aiosqlite.Connection, row: dict[str, Any]) -> None:
    cols = ("ts", *_REQUEST_COLS)
    await db.execute(
        f"INSERT INTO requests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
        (now_iso(), *(row[c] for c in _REQUEST_COLS)),
    )
    await db.commit()


async def recent_requests(db: aiosqlite.Connection, limit: int) -> list[dict[str, Any]]:
    cur = await db.execute("SELECT * FROM requests ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in await cur.fetchall()]


async def requests_since(db: aiosqlite.Connection, since_s: int) -> list[dict[str, Any]]:
    cur = await db.execute("SELECT * FROM requests WHERE ts >= ?", (now_iso(-since_s),))
    return [dict(r) for r in await cur.fetchall()]
