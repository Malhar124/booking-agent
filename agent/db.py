"""Where the agent saves: a SQLite file on one computer, or with DATABASE_URL a Postgres that all
servers of a host share (docs/decisions/026-a-hosted-database.md).

One text of SQL works on both. Each value is a ?. "user" has quotes, because Postgres reads the
word alone as the name of its own login. The tests of the API run on both (CI).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Protocol

import aiosqlite
from psycopg import AsyncConnection, OperationalError
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from gateway.middleware import LOCAL_HOSTS

Row = tuple[Any, ...]
NUL = re.compile(r"(\\\\)|\\u0000|\0")  # Postgres refuses it, also in JSON. A pair \\ stays
WRITER = 26  # the name of the lock that each save takes


class Database(Protocol):
    async def execute(self, query: str, values: Sequence[object] = ()) -> list[Row]: ...


class Sqlite:
    name = "sqlite"
    json = "TEXT"  # the type that has ->>

    def __init__(self, file: aiosqlite.Connection) -> None:
        self.file, self.writing = file, asyncio.Lock()

    async def execute(self, query: str, values: Sequence[object] = ()) -> list[Row]:
        return [tuple(row) for row in await self.file.execute_fetchall(query, values)]

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Database]:
        """All of it is saved, or nothing. All sessions share one connection, so one at a time."""
        async with self.writing:
            try:
                yield self
                await self.file.commit()
            except BaseException:  # also when the client leaves: no half of a turn
                await self.file.rollback()
                raise

    async def wipe(self) -> None:
        """Deleted text is also in the write-ahead log: empty it now."""
        async with self.writing:
            await self.file.execute_fetchall("PRAGMA wal_checkpoint(TRUNCATE)")


class _Connection:
    def __init__(self, server: AsyncConnection[Row]) -> None:
        self.server = server

    async def execute(self, query: str, values: Sequence[object] = ()) -> list[Row]:
        clean = [NUL.sub(lambda m: m[1] or "", v) if isinstance(v, str) else v for v in values]
        answer = await self.server.execute(query.replace("?", "%s"), clean or None)
        return await answer.fetchall() if answer.description else []


class Postgres:
    name = "postgres"
    json = "JSON"

    def __init__(self, url: str) -> None:
        given = conninfo_to_dict(url)
        if given.get("host") not in (None, *LOCAL_HOSTS) and "sslmode" not in given:
            # Alone, the driver also talks to a server that proves nothing, and in plain text.
            url = make_conninfo(url, sslmode="verify-full")
        self.address = url
        self.writing = asyncio.Lock()

    async def _connect(self) -> _Connection:
        """shortcut: a new one for each use, some milliseconds each. A pool would keep connections
        that die while the host freezes a function, and the next request then waits on them."""
        # The pooler of Supabase knows no prepared statements in transaction mode.
        options: dict[str, Any] = {"prepare_threshold": None, "connect_timeout": 10}
        try:
            return _Connection(await AsyncConnection.connect(self.address, **options))
        except OperationalError as e:
            # The steps of the driver hold the password, and a log can print their variables.
            raise OperationalError(str(e)) from None

    async def execute(self, query: str, values: Sequence[object] = ()) -> list[Row]:
        db = await self._connect()
        async with db.server:
            return await db.execute(query, values)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Database]:
        """All of it is saved, or nothing. shortcut: one at a time for all servers, as in SQLite, so
        a limit or a deleted account needs no lock of its own. Lock rows when saves wait."""
        async with self.writing:
            db = await self._connect()
            async with db.server:
                await db.execute("SELECT pg_advisory_xact_lock(?)", (WRITER,))
                yield db

    async def wipe(self) -> None:
        """Nothing to do: Postgres clears the place of deleted rows itself (autovacuum)."""


@asynccontextmanager
async def open_database(url: str, file: Path, schema: str) -> AsyncIterator[Sqlite | Postgres]:
    if url:
        server = Postgres(url)
        async with server.transaction() as db:  # also when many servers start at the same time
            if await db.execute("SELECT 1 WHERE current_schema() = 'public'"):
                raise RuntimeError(
                    "DATABASE_URL opens the schema public, which Supabase shows to the internet: "
                    "use the login of deploy/supabase.sql"
                )
            number = "INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
            await db.execute(schema.replace("INTEGER PRIMARY KEY", number))
        yield server
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(file) as conn:
        await conn.execute("PRAGMA journal_mode=WAL")  # a reader does not stop a save
        await conn.execute("PRAGMA secure_delete=ON")  # deleted text does not stay in the file
        await conn.executescript(schema)
        columns = [row[1] for row in await conn.execute_fetchall("PRAGMA table_info(sessions)")]
        if "user" not in columns:  # a file from before the users
            await conn.execute("ALTER TABLE sessions ADD COLUMN user TEXT NOT NULL DEFAULT ''")
        yield Sqlite(conn)
