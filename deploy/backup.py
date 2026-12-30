"""A copy of the database of the public address, and the way back (deploy/README.md):

  uv run python -m deploy.backup                   writes data/backups/bookingdesk-<time>.json
  uv run python -m deploy.backup restore <file>    fills an empty database

The address is DATABASE_URL, or the one in data/supabase.env. A copy has the messages of the users.
So only you can read the file, git ignores it, and the next copy deletes those above 30 days. It
has no logins: a login that ended does not come back. It has no paid answers: they are old by then.

shortcut: all of it is in memory. Use pg_dump above 100 MB."""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agent import accounts, bookings, ledger
from agent.api import SCHEMA, AgentSettings
from agent.db import Postgres, open_database

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "data" / "backups"
TABLES = ("users", "sessions", "turns", "facts", "used", "bookings")
KEEP_DAYS = 30  # as long as a trip


def _name(time: datetime) -> str:
    return f"bookingdesk-{time:%Y-%m-%dT%H%M%S}.json"


async def save(url: str, folder: Path = FOLDER) -> Path:
    async with Postgres(url).transaction() as db:  # nobody saves between two tables
        query = "SELECT coalesce(json_agg(t), '[]') FROM {} t"
        data = {table: (await db.execute(query.format(table)))[0][0] for table in TABLES}
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = datetime.now(UTC)
    file = folder / _name(now)
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump(data, out, ensure_ascii=False)
    for old in folder.glob("bookingdesk-????-??-??T??????.json"):
        if old.name < _name(now - timedelta(days=KEEP_DAYS)):
            old.unlink()
    return file


async def restore(url: str, file: Path) -> None:
    data = json.loads(file.read_text())
    schema = SCHEMA + ledger.SCHEMA + accounts.SCHEMA + bookings.SCHEMA
    async with open_database(url, Path(), schema) as server, server.transaction() as db:
        for table in TABLES:
            if await db.execute(f"SELECT 1 FROM {table} LIMIT 1"):
                raise SystemExit(f"The table {table} is not empty: nothing was changed.")
        for table in TABLES:
            await db.execute(
                f"INSERT INTO {table} OVERRIDING SYSTEM VALUE "
                f"SELECT * FROM json_populate_recordset(NULL::{table}, ?)",
                (json.dumps(data.get(table, [])),),  # a copy of before has no bookings
            )
        for table in ("turns", "facts"):  # the next number comes after the last one
            await db.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), max(id)) FROM {table}"
            )


if __name__ == "__main__":
    os.environ.setdefault("PGSSLROOTCERT", str(ROOT / "deploy/vercel/supabase-ca.crt"))
    settings = AgentSettings(_env_file=ROOT / "data/supabase.env")
    url = settings.database_url.get_secret_value()
    match sys.argv[1:]:
        case _ if not url:
            sys.exit("There is no DATABASE_URL.")
        case []:
            print(asyncio.run(save(url)))
        case ["restore", file]:
            asyncio.run(restore(url, Path(file)))
            print("All trips are back. Each user must log in again.")
        case _:
            sys.exit(__doc__)
