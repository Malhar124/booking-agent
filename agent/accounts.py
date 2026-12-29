"""Who the user is: an email address, proved with a link that works once, or an account at Google
(agent/google.py).

A link and a cookie are long random keys. The database has only their hashes, so a copy of it logs
nobody in. Each function runs in a transaction of agent/api.py.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network

import structlog

from agent.db import Database, Postgres, Sqlite

log = structlog.get_logger()
COOKIE = "desk"
LINK_MINUTES = 15
LOGIN_DAYS = 30
IDLE_DAYS = 7  # a login that nobody uses ends sooner
LINKS_A_DAY = 5  # to one email address, for each network address that asks
LINKS_FROM = 20  # a day from one network address, to all email addresses
LOGINS_FROM = 100  # with Google, the same: many phones can share one network address
KEY = r"^[\w-]{43}$"  # secrets.token_urlsafe(32)
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS links (
  key TEXT PRIMARY KEY, email TEXT NOT NULL, expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS browsers (
  key TEXT PRIMARY KEY, "user" TEXT NOT NULL, expires TEXT NOT NULL
);
"""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def user_id(who: str) -> str:
    """Of an email address, or of "google:" and the number there. Always the same for one person:
    who deletes an account does not get new limits."""
    return _hash(who)[:32]


def network_id(address: str) -> str:
    """A hash of a network address, for the limits of a day. Empty for this computer, and when the
    address is not known. One home can have a whole /64 of IPv6 addresses: they count as one."""
    try:
        ip = ip_address(address.strip())
    except ValueError:
        return ""
    if ip.is_loopback:
        return ""
    return _hash(str(ip) if ip.version == 4 else str(ip_network((ip, 64), strict=False)))[:32]


def _in(**time: int) -> str:
    return (datetime.now(UTC) + timedelta(**time)).isoformat()


def _until(end: str) -> str:
    """`browsers.expires`: the end when nobody uses the login from now on, and after a space its
    last end. The first of the two decides in SQL. shortcut: two dates in one text, so the live
    database needs no new column. Make it a column with the next change of the tables."""
    return f"{min(_in(days=IDLE_DAYS), end)} {end}"


async def new_link(db: Database, email: str) -> str:
    key = secrets.token_urlsafe(32)
    expires = _in(minutes=LINK_MINUTES)
    await db.execute("INSERT INTO links VALUES (?, ?, ?)", (_hash(key), email, expires))
    return key


def send(url: str, key: str) -> None:
    """shortcut: the link goes to the log of this computer. The settings refuse a public address
    until phase G sends email. Then also limit the links to one email address from all networks.

    The key is after the #: a browser does not send that part to a server."""
    log.info("login_link", link=f"{url}/#login={key}")


async def use_link(db: Database, key: str) -> tuple[str, str] | None:
    """The address, and the key for the cookie. None: the link is old, used or unknown."""
    query = "DELETE FROM links WHERE key = ? RETURNING email, expires"  # one of two requests wins
    rows = await db.execute(query, (_hash(key),))
    if not rows or rows[0][1] < _in():
        return None
    email = str(rows[0][0])
    return email, await log_in(db, user_id(email), email)


async def log_in(db: Database, user: str, email: str) -> str:
    """The key for the cookie of this browser. An address can change at Google: we keep the last."""
    query = "INSERT INTO users VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET email = excluded.email"
    await db.execute(query, (user, email))
    cookie, expires = secrets.token_urlsafe(32), _until(_in(days=LOGIN_DAYS))
    await db.execute("INSERT INTO browsers VALUES (?, ?, ?)", (_hash(cookie), user, expires))
    return cookie


async def user_of(db: Sqlite | Postgres, cookie: str) -> str | None:
    if not re.match(KEY, cookie):  # anybody can send this: it costs no question to the database
        return None
    query = 'SELECT "user", expires FROM browsers WHERE key = ? AND expires > ?'
    rows = await db.execute(query, (_hash(cookie), _in()))
    if not rows:
        return None
    user, expires = map(str, rows[0])
    until = _until(expires.split()[-1])
    if until[:10] != expires[:10]:  # a use is saved once a day
        async with db.transaction() as change:
            query = "UPDATE browsers SET expires = ? WHERE key = ?"
            await change.execute(query, (until, _hash(cookie)))
    return user


async def email_of(db: Database, user: str) -> str:
    rows = await db.execute("SELECT email FROM users WHERE id = ?", (user,))
    return str(rows[0][0]) if rows else ""


async def log_out(db: Database, cookie: str) -> None:
    await db.execute("DELETE FROM browsers WHERE key = ?", (_hash(cookie),))


async def log_out_everywhere(db: Database, user: str) -> None:
    await db.execute('DELETE FROM browsers WHERE "user" = ?', (user,))


async def remove(db: Database, user: str) -> None:
    """The account. The caller deletes its trips in the same transaction."""
    query = "DELETE FROM links WHERE email = (SELECT email FROM users WHERE id = ?)"
    await db.execute(query, (user,))
    await log_out_everywhere(db, user)
    await db.execute("DELETE FROM users WHERE id = ?", (user,))


async def forget_old(db: Database) -> None:
    """Also an address that has no login and no trip left."""
    await db.execute("DELETE FROM links WHERE expires < ?", (_in(),))
    await db.execute("DELETE FROM browsers WHERE expires < ?", (_in(),))
    await db.execute(
        'DELETE FROM users WHERE id NOT IN (SELECT "user" FROM browsers) '
        'AND id NOT IN (SELECT "user" FROM sessions)'
    )
