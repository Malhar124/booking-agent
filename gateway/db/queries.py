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


async def insert_request(db: aiosqlite.Connection, row: dict[str, Any], keep_days: int) -> None:
    """Log one request, and delete the rows that are older than `keep_days`."""
    await db.execute("DELETE FROM requests WHERE ts < ?", (now_iso(-keep_days * 86400),))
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


async def upsert_schema(
    db: aiosqlite.Connection, schema_hash: str, schema_json: str, threshold: float
) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO schemas (schema_hash, schema_json, threshold, created_at)"
        " VALUES (?, ?, ?, ?)",
        (schema_hash, schema_json, threshold, now_iso()),
    )


async def schema_threshold(db: aiosqlite.Connection, schema_hash: str, default: float) -> float:
    cur = await db.execute("SELECT threshold FROM schemas WHERE schema_hash = ?", (schema_hash,))
    row = await cur.fetchone()
    return float(row[0]) if row else default


async def insert_cache_entry(
    db: aiosqlite.Connection,
    schema_hash: str,
    prompt: str,
    prompt_hash: str,
    output_json: str,
    ttl_s: float,
) -> int:
    cur = await db.execute(
        "INSERT INTO cache_entries (schema_hash, prompt, prompt_hash, output_json, faiss_id,"
        " created_at, expires_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
        (schema_hash, prompt, prompt_hash, output_json, now_iso(), now_iso(ttl_s)),
    )
    entry_id = int(cur.lastrowid or 0)
    await db.execute("UPDATE cache_entries SET faiss_id = id WHERE id = ?", (entry_id,))
    await db.commit()
    return entry_id


async def cache_entry(db: aiosqlite.Connection, entry_id: int) -> dict[str, Any] | None:
    cur = await db.execute("SELECT * FROM cache_entries WHERE id = ?", (entry_id,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def cache_ids_by_prompt(
    db: aiosqlite.Connection, schema_hash: str, prompt_hash: str, prompt: str
) -> list[int]:
    cur = await db.execute(  # the index finds the hash; the text check rules out collisions
        "SELECT id FROM cache_entries WHERE schema_hash = ? AND prompt_hash = ? AND prompt = ?"
        " ORDER BY id DESC LIMIT 4",
        (schema_hash, prompt_hash, prompt),
    )
    return [int(r[0]) for r in await cur.fetchall()]


async def record_cache_hit(db: aiosqlite.Connection, entry_id: int, similarity: float) -> None:
    await db.execute(
        "UPDATE cache_entries SET hits = hits + 1, last_similarity = ? WHERE id = ?",
        (similarity, entry_id),
    )
    await db.commit()


async def delete_cache_entry(db: aiosqlite.Connection, entry_id: int) -> None:
    await db.execute("DELETE FROM cache_entries WHERE id = ?", (entry_id,))
    await db.commit()


async def clear_cache(db: aiosqlite.Connection) -> int:
    cur = await db.execute("DELETE FROM cache_entries")
    await db.commit()
    return cur.rowcount


async def delete_expired(db: aiosqlite.Connection) -> list[tuple[int, str]]:
    """Returns the (id, schema_hash) of each deleted entry."""
    cur = await db.execute(
        "DELETE FROM cache_entries WHERE expires_at <= ? RETURNING id, schema_hash", (now_iso(),)
    )
    gone = [(int(r[0]), str(r[1])) for r in await cur.fetchall()]
    await db.commit()
    return gone


async def semantic_schemas(db: aiosqlite.Connection) -> list[str]:
    cur = await db.execute("SELECT schema_hash FROM schemas WHERE threshold < 1.0")
    return [str(r[0]) for r in await cur.fetchall()]


async def cache_prompts(db: aiosqlite.Connection, schema_hash: str) -> list[tuple[int, str]]:
    cur = await db.execute(
        "SELECT id, prompt FROM cache_entries WHERE schema_hash = ? ORDER BY id", (schema_hash,)
    )
    return [(int(r[0]), str(r[1])) for r in await cur.fetchall()]


async def cache_listing(db: aiosqlite.Connection) -> list[dict[str, Any]]:
    cur = await db.execute(
        "SELECT e.*, s.schema_json, s.threshold FROM cache_entries e"
        " JOIN schemas s USING (schema_hash) ORDER BY e.schema_hash, e.id DESC"
    )
    return [dict(r) for r in await cur.fetchall()]
