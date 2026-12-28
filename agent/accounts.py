"""Who the user is: an email address, proved with a link that works once.

A link and a cookie are long random keys. The database has only their hashes, so a copy of it logs
nobody in. Each function runs in a transaction of agent/api.py.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network

import aiosqlite
import structlog

log = structlog.get_logger()
COOKIE = "desk"
LINK_MINUTES = 15
LOGIN_DAYS = 30
LINKS_A_DAY = 5  # to one email address, for each network address that asks
LINKS_FROM = 20  # a day from one network address, to all email addresses
KEY = r"^[\w-]{43}$"  # secrets.token_urlsafe(32)
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS links (
  key TEXT PRIMARY KEY, email TEXT NOT NULL, expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS browsers (
  key TEXT PRIMARY KEY, user TEXT NOT NULL, expires TEXT NOT NULL
);
"""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def user_id(email: str) -> str:
    """Always the same for one address: who deletes an account does not get new limits."""
    return _hash(email)[:32]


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


async def new_link(db: aiosqlite.Connection, email: str) -> str:
    key = secrets.token_urlsafe(32)
    expires = _in(minutes=LINK_MINUTES)
    await db.execute("INSERT INTO links VALUES (?, ?, ?)", (_hash(key), email, expires))
    return key


def send(url: str, key: str) -> None:
    """shortcut: the link goes to the log of this computer. The settings refuse a public address
    until phase G sends email. Then also limit the links to one email address from all networks.

    The key is after the #: a browser does not send that part to a server."""
    log.info("login_link", link=f"{url}/#login={key}")


async def use_link(db: aiosqlite.Connection, key: str) -> tuple[str, str] | None:
    """The address, and the key for the cookie. None: the link is old, used or unknown."""
    query = "DELETE FROM links WHERE key = ? RETURNING email, expires"  # one of two requests wins
    async with db.execute(query, (_hash(key),)) as cur:
        row = await cur.fetchone()
    if row is None or row[1] < _in():
        return None
    email, cookie = str(row[0]), secrets.token_urlsafe(32)
    user = user_id(email)
    await db.execute("INSERT OR IGNORE INTO users VALUES (?, ?)", (user, email))
    expires = _in(days=LOGIN_DAYS)
    await db.execute("INSERT INTO browsers VALUES (?, ?, ?)", (_hash(cookie), user, expires))
    return email, cookie


async def user_of(db: aiosqlite.Connection, cookie: str) -> str | None:
    query = "SELECT user FROM browsers WHERE key = ? AND expires > ?"
    async with db.execute(query, (_hash(cookie), _in())) as cur:
        row = await cur.fetchone()
    return None if row is None else str(row[0])


async def email_of(db: aiosqlite.Connection, user: str) -> str:
    async with db.execute("SELECT email FROM users WHERE id = ?", (user,)) as cur:
        row = await cur.fetchone()
    return "" if row is None else str(row[0])


async def log_out(db: aiosqlite.Connection, cookie: str) -> None:
    await db.execute("DELETE FROM browsers WHERE key = ?", (_hash(cookie),))


async def remove(db: aiosqlite.Connection, user: str) -> None:
    """The account. The caller deletes its trips in the same transaction."""
    of_user = "(SELECT email FROM users WHERE id = ?)"
    await db.execute(f"DELETE FROM links WHERE email = {of_user}", (user,))
    await db.execute("DELETE FROM browsers WHERE user = ?", (user,))
    await db.execute("DELETE FROM users WHERE id = ?", (user,))


async def forget_old(db: aiosqlite.Connection) -> None:
    """Also an address that has no login and no trip left."""
    await db.execute("DELETE FROM links WHERE expires < ?", (_in(),))
    await db.execute("DELETE FROM browsers WHERE expires < ?", (_in(),))
    await db.execute(
        "DELETE FROM users WHERE id NOT IN (SELECT user FROM browsers) "
        "AND id NOT IN (SELECT user FROM sessions)"
    )
