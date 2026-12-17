"""BookingDesk HTTP API: chat over SSE, then choose an option, confirm, or read a session.

Run: uv run uvicorn --factory agent.api:create_app --port 8003
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from weakref import WeakValueDictionary

import aiosqlite
import structlog
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict
from sse_starlette import EventSourceResponse

from agent import sgd
from agent.core import Agent, Event, Gate, JsonSource, Search, State, Writer
from agent.llm import Gemma
from agent.money import Currency
from agent.travel import Travel
from gateway.middleware import LOCAL_HOSTS, install

log = structlog.get_logger()
SESSION_ID = r"^[0-9a-f]{32}$"
MAX_HISTORY = 100  # messages kept per session (even: pairs stay whole); turns keeps every turn
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
  id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, ts TEXT NOT NULL,
  kind TEXT NOT NULL, input TEXT NOT NULL, events TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_updated ON sessions(updated);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session_id);
CREATE TABLE IF NOT EXISTS used (
  day TEXT NOT NULL, what TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (day, what)
);
"""
SessionId = Annotated[str, PathParam(pattern=SESSION_ID)]
NO_SESSION = {"code": "session_not_found", "message": "no such session: start a new chat"}


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: SecretStr = SecretStr("")
    travelpayouts_token: SecretStr = SecretStr("")  # recent flight prices, asked first
    hasdata_api_key: SecretStr = SecretStr("")  # hotels, and flights with no recent price
    hasdata_daily_credits: int = 100  # a hotel search takes 10 credits, a flight search 15
    hasdata_monthly_credits: int = 500  # the free plan has 1,000
    # One app searches, compares and shows prices in one currency, as one country sees them.
    currency: Currency = "INR"
    region: str = Field("in", pattern=r"^[a-z]{2}$")
    # "restaurant" is sample data, not real places.
    topics: list[sgd.Domain] = Field(["hotel", "flight"], min_length=1)
    gemma_model: str = "gemini-3.1-flash-lite"
    gateway_url: str = "http://127.0.0.1:8000"
    agent_db_path: Path = Path("data/agent.db")
    keep_days: int = Field(30, ge=1)  # a conversation is deleted this long after its last turn
    allowed_hosts: list[str] = [*LOCAL_HOSTS]  # names that clients may use for the agent
    # The header in which a web server with a login names the user (deploy/README.md). Empty: one
    # user on one computer. Only that web server may reach this port, because it is believed.
    user_header: str = ""
    user_daily_messages: int = Field(100, ge=1)
    sgd_path: Path = sgd.DATA_PATH


class ChatRequest(BaseModel):
    session_id: str | None = Field(None, pattern=SESSION_ID)  # none: start a session
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class SelectRequest(BaseModel):
    index: int = Field(ge=0, le=9)


class ConfirmRequest(BaseModel):
    accept: bool


class Session(BaseModel):
    session_id: str
    state: State


class SSEResponse(EventSourceResponse):
    media_type = "text/event-stream"  # at class level, so the OpenAPI document shows it


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def create_app(
    settings: AgentSettings | None = None,
    ds: sgd.Dataset | None = None,
    gate: JsonSource | None = None,
    llm: Writer | None = None,
    travel: Search | None = None,
) -> FastAPI:
    cfg = settings or AgentSettings()
    # shortcut: in-process locks; fine for one process, else use the DB. A lock that nobody
    # holds or waits for is deleted by itself.
    locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
    writing = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if ds is None and not cfg.sgd_path.exists():
            raise RuntimeError(f"{cfg.sgd_path} is missing: run `make sgd` first")
        app.state.agent = Agent(
            ds or sgd.load(cfg.sgd_path),
            gate or Gate(cfg.gateway_url),
            llm or Gemma(cfg.gemini_api_key.get_secret_value(), cfg.gemma_model),
            travel
            or Travel(
                cfg.travelpayouts_token.get_secret_value(),
                cfg.hasdata_api_key.get_secret_value(),
                spend=lambda credits: claim(
                    "credits", credits, cfg.hasdata_daily_credits, cfg.hasdata_monthly_credits
                ),
                currency=cfg.currency,
                region=cfg.region,
            ),
            currency=cfg.currency,
            topics=cfg.topics,
        )
        cfg.agent_db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(cfg.agent_db_path) as db:
            await db.execute("PRAGMA journal_mode=WAL")  # a reader does not stop a save
            await db.execute("PRAGMA secure_delete=ON")  # deleted text does not stay in the file
            await db.executescript(SCHEMA)
            async with db.execute("PRAGMA table_info(sessions)") as cur:
                if "user" not in [column[1] async for column in cur]:  # from before the users
                    await db.execute(
                        "ALTER TABLE sessions ADD COLUMN user TEXT NOT NULL DEFAULT ''"
                    )
            app.state.db = db
            async with transaction():
                await forget_old()
            yield

    app = FastAPI(title="BookingDesk", version="0.1.0", lifespan=lifespan)
    install(app, cfg.allowed_hosts)

    def turns_of(sid: str) -> asyncio.Lock:
        """One turn at a time for each session."""
        return locks.setdefault(sid, asyncio.Lock())

    def user_of(request: Request) -> str:
        """Who sends this request. Nobody has a name when there is no login."""
        if not cfg.user_header:
            return ""
        if name := request.headers.get(cfg.user_header):
            return name
        raise _error(401, "no_login", "log in first")

    async def get(sid: str, user: str) -> State | None:
        """The session, when it belongs to the user."""
        query = "SELECT state FROM sessions WHERE id = ? AND user = ?"
        async with app.state.db.execute(query, (sid, user)) as cur:
            row = await cur.fetchone()
        return None if row is None else app.state.agent.fit(State.model_validate_json(row[0]))

    async def need(sid: str, user: str) -> State:
        state = await get(sid, user)
        if state is None:
            raise HTTPException(404, detail=NO_SESSION)
        return state

    @asynccontextmanager
    async def transaction() -> AsyncIterator[aiosqlite.Connection]:
        """All of it is saved, or nothing. All sessions share one connection, so one at a time."""
        async with writing:
            try:
                yield app.state.db
                await app.state.db.commit()
            except BaseException:  # also when the client leaves: no half of a turn
                await app.state.db.rollback()
                raise

    async def forget(where: str, *values: str) -> None:
        """Delete conversations, in a transaction. `where` is text of this file, never input."""
        db = app.state.db
        ids = f"SELECT id FROM sessions WHERE {where}"
        await db.execute(f"DELETE FROM turns WHERE session_id IN ({ids})", values)
        await db.execute(f"DELETE FROM sessions WHERE {where}", values)

    async def forget_old() -> None:
        oldest = datetime.now(UTC) - timedelta(days=cfg.keep_days)
        await forget("updated < ?", oldest.isoformat())

    async def claim(what: str, n: int, limit: int, monthly: int | None = None) -> bool:
        """Count n uses of `what` today. False, and nothing is counted, when they pass the limit of
        the day or of the month."""
        day = date.today().isoformat()
        async with transaction() as db:
            await db.execute("DELETE FROM used WHERE day < ?", (f"{day[:8]}01",))  # older months
            await db.execute("INSERT OR IGNORE INTO used VALUES (?, ?, 0)", (day, what))
            done = await db.execute(
                "UPDATE used SET n = n + :n WHERE day = :day AND what = :what AND n + :n <= :limit "
                "AND (:monthly IS NULL OR :n + "
                "(SELECT sum(n) FROM used WHERE what = :what) <= :monthly)",
                {"n": n, "day": day, "what": what, "limit": limit, "monthly": monthly},
            )
        return done.rowcount == 1

    async def save(
        sid: str, user: str, state: State, kind: str, given: str, events: list[Event]
    ) -> None:
        state.history = state.history[-MAX_HISTORY:]
        now = datetime.now(UTC).isoformat()
        async with transaction() as db:
            await db.execute(
                "INSERT INTO sessions (id, user, state, updated) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET state = excluded.state, updated = excluded.updated",
                (sid, user, state.model_dump_json(), now),
            )
            await db.execute(
                "INSERT INTO turns (session_id, ts, kind, input, events) VALUES (?, ?, ?, ?, ?)",
                (sid, now, kind, given, json.dumps(events, ensure_ascii=False)),
            )
            await forget_old()

    @app.post(
        "/v1/agent/chat",
        response_class=SSEResponse,
        responses={200: {"description": "SSE: step* then reply (with session_id) | error"}},
    )
    async def chat(req: ChatRequest, user: str = Depends(user_of)) -> SSEResponse:
        if req.session_id:
            await need(req.session_id, user)  # 404 before the stream starts
        most = cfg.user_daily_messages
        if user and not await claim(f"messages of {user}", 1, most):
            raise _error(429, "daily_limit", f"You sent {most} messages today. Come back tomorrow.")
        sid = req.session_id or uuid.uuid4().hex

        async def stream() -> AsyncIterator[dict[str, str]]:
            async with turns_of(sid):
                state = await get(sid, user)
                if state is None and req.session_id:  # deleted while this message waited
                    yield {"event": "error", "data": json.dumps(NO_SESSION)}
                    return
                state = state or State(currency=cfg.currency)
                events: list[Event] = []
                steps: dict[str, Event] = {}
                ms: dict[str, int] = {}
                before = time.perf_counter()
                try:
                    async for e in app.state.agent.turn(state, req.message):
                        if e["type"] == "reply":  # the last event
                            e = e | {"session_id": sid}
                            # First the save: a reply must not name a session that is not there.
                            await save(sid, user, state, "chat", req.message, [*events, e])
                        else:
                            now = time.perf_counter()
                            steps[e["step"]], ms[e["step"]] = e, round((now - before) * 1000)
                            before = now
                        events.append(e)
                        yield {"event": e["type"], "data": json.dumps(e, ensure_ascii=False)}
                except Exception:
                    log.exception("agent_turn_failed", session_id=sid)
                    error = {"code": "agent_error", "message": "The agent failed on this message."}
                    yield {"event": "error", "data": json.dumps(error)}
                    return
                plan = steps.get("plan", {})
                log.info(
                    "turn",
                    session_id=sid,
                    ms=ms,
                    by=plan.get("by"),
                    gemini=plan.get("error"),
                    outcome=plan.get("tool") or "reply",
                    error=steps.get("error", {}).get("error"),
                )

        return SSEResponse(stream())

    @app.get("/v1/agent/sessions/{sid}", response_model=Session)
    async def session(sid: SessionId, user: str = Depends(user_of)) -> Session:
        return Session(session_id=sid, state=await need(sid, user))

    @app.delete("/v1/agent/sessions/{sid}", status_code=204)
    async def delete(sid: SessionId, user: str = Depends(user_of)) -> None:
        """Also 204 for a session that is already gone, so a request can be sent again, and for
        the session of another user, which stays."""
        async with turns_of(sid):
            async with transaction():
                await forget("id = ? AND user = ?", sid, user)
            async with writing:  # the text is also in the write-ahead log: empty it now
                await app.state.db.execute_fetchall("PRAGMA wal_checkpoint(TRUNCATE)")

    @app.post("/v1/agent/sessions/{sid}/select")
    async def select(
        sid: SessionId, req: SelectRequest, user: str = Depends(user_of)
    ) -> list[dict[str, Any]]:
        async with turns_of(sid):
            state = await need(sid, user)
            try:
                events: list[Event] = await app.state.agent.select(state, req.index)
            except IndexError:
                raise _error(409, "no_such_option", "that option is not shown") from None
            await save(sid, user, state, "select", str(req.index), events)
            return events

    @app.post("/v1/agent/sessions/{sid}/confirm")
    async def confirm(
        sid: SessionId, req: ConfirmRequest, user: str = Depends(user_of)
    ) -> list[dict[str, Any]]:
        async with turns_of(sid):
            state = await need(sid, user)
            events: list[Event] = app.state.agent.confirm(state, req.accept)
            await save(sid, user, state, "confirm", str(req.accept), events)
            return events

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        hasdata = "hasdata" if cfg.hasdata_api_key.get_secret_value() else "link"
        return {
            "status": "ok",
            "writer": "gemma" if cfg.gemini_api_key.get_secret_value() else "rules",
            "flights": "travelpayouts" if cfg.travelpayouts_token.get_secret_value() else hasdata,
            "hotels": hasdata,
            "currency": cfg.currency,
            "model": "ok" if await app.state.agent.gate.ready() else "down",
        }

    return app
