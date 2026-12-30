"""BookingDesk HTTP API: chat over SSE, then choose an option, confirm, or read a session.

Run: uv run uvicorn --factory agent.api:create_app --port 8003
"""

from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

import httpx
import psycopg
import structlog
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sse_starlette import EventSourceResponse

from agent import accounts, answers, bookings, google, india, ledger, sgd, ticket
from agent.audit import clean as audit
from agent.cities import known_city
from agent.core import Agent, Event, Gate, JsonSource, Search, State, Writer
from agent.dates import INDIA, india_today
from agent.db import Database, open_database
from agent.help import about_app
from agent.llm import Gemma
from agent.money import Currency
from agent.script import QUESTIONS, Script, check_live
from agent.tools import RUN_CREDITS, Stopped, Tools
from agent.travel import Offer, Travel
from agent.trip import Refused, Trip, TripField, change, cheaper, missing, understand
from agent.verify import Plan
from agent.words import asks_cheaper
from gateway.middleware import LOCAL_HOSTS, install

log = structlog.get_logger()
payer: ContextVar[str] = ContextVar("payer", default="")  # whose run pays for a search
CURRENCY: Currency = "INR"  # of every price and limit: the reader and the plans know rupees only
SESSION_ID = r"^[0-9a-f]{32}$"
PAGE = 20  # trips in one answer of the history
MAX_BODY = 64_000  # bytes of one request: the page sends one message or one field
MAX_LIST = 50  # values of one field
MAX_HISTORY = 100  # messages kept per session (even: pairs stay whole); turns keeps every turn
RUN_S = 100  # a run gives the plan that it has before the host ends it (vercel.json: 120 s)
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, updated TEXT NOT NULL, "user" TEXT NOT NULL DEFAULT ''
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
Updated = Annotated[str, Query(pattern=r"^\d{4}-\d\d-\d\dT[\d:.]{8,15}\+00:00$")]  # of a `TripRow`
NOTHING_NEW = (
    "I found nothing new to search in that message. "
    "Change a detail of the trip, or give another wish."
)
NO_SESSION = {"code": "session_not_found", "message": "no such session: start a new chat"}
CHANGED = {"code": "trip_changed", "message": "This trip changed in another window."}


class AgentSettings(BaseSettings):
    # An error at the start goes to the log, and the settings have keys in them.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    gemini_api_key: SecretStr = SecretStr("")
    travelpayouts_token: SecretStr = SecretStr("")  # recent flight prices, asked first
    hasdata_api_key: SecretStr = SecretStr("")  # hotels, and flights with no recent price
    hasdata_daily_credits: int = 100  # a hotel search takes 10 credits, a flight search 15
    hasdata_monthly_credits: int = 500  # the free plan has 1,000
    region: str = Field("in", pattern=r"^[a-z]{2}$")
    # "restaurant" is sample data, not real places.
    topics: list[sgd.Domain] = Field(["hotel", "flight"], min_length=1)
    # Who plans: "script" finds a whole trip with fixed rules, and "classic" is the agent of before,
    # which searches one thing at a time.
    planner: Literal["script", "classic"] = "script"
    gemma_model: str = "gemini-3.1-flash-lite"
    gateway_url: str = "http://127.0.0.1:8000"
    agent_db_path: Path = Path("data/agent.db")
    database_url: SecretStr = SecretStr("")  # a Postgres in place of the file (deploy/README.md)
    keep_days: int = Field(30, ge=1)  # a conversation is deleted this long after its last turn
    # Where a user can write to. The page shows it. Empty: the page says that there is none.
    contact_email: str = Field("", pattern=rf"^$|{accounts.EMAIL}")
    allowed_hosts: list[str] = [*LOCAL_HOSTS]  # names that clients may use for the agent
    # The header in which a web server with a login names the user (deploy/README.md). Empty: one
    # user on one computer. Only that web server may reach this port, because it is believed.
    user_header: str = ""
    # The header in which the host gives the network address of the visitor. Empty: the address of
    # the connection. Only a host that writes this header itself can be believed (Vercel does).
    address_header: str = ""
    # "google": each user logs in at Google (agent/google.py). "email": with a link, on this
    # computer only (agent/accounts.py). "off": see `user_header`.
    login: Literal["off", "email", "google"] = "off"
    google_client_id: str = Field("", pattern=r"^$|^[\w-]+\.apps\.googleusercontent\.com$")
    google_client_secret: SecretStr = SecretStr("")
    public_url: str = "http://localhost:5174"  # of the page: a login ends there
    # For each user. With no login, for each network address, and with no limit on this computer.
    user_daily_messages: int = Field(100, ge=1)
    user_daily_credits: int = Field(60, ge=0)  # of `hasdata_daily_credits`
    sgd_path: Path = sgd.DATA_PATH

    @model_validator(mode="after")
    def login_can_work(self) -> Self:
        if self.login == "off":
            if not self.user_header and not set(self.allowed_hosts) <= set(LOCAL_HOSTS):
                raise ValueError("ALLOWED_HOSTS has a public name: set LOGIN, or USER_HEADER")
            return self
        if self.user_header or self.planner == "classic":
            raise ValueError("LOGIN works with PLANNER=script and with no USER_HEADER")
        url = urlsplit(self.public_url)
        local = url.hostname in LOCAL_HOSTS
        if self.login == "email" and not local:
            raise ValueError("LOGIN=email writes the link to the log: PUBLIC_URL must be local")
        if self.login == "google":
            if not (self.google_client_id and self.google_client_secret.get_secret_value()):
                raise ValueError("LOGIN=google needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")
            if url.scheme != "https" and not local:
                raise ValueError("LOGIN=google needs a PUBLIC_URL with https")
        return self


Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]


class Body(BaseModel):
    """What the page sends: these fields, and no other."""

    model_config = ConfigDict(extra="forbid")


class ChatRequest(Body):
    session_id: str | None = Field(None, pattern=SESSION_ID)  # none: start a session
    message: Message


class LoginRequest(Body):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, max_length=254, pattern=accounts.EMAIL
        ),
    ]


class LinkRequest(Body):
    token: str = Field(pattern=accounts.KEY)


class Account(BaseModel):
    email: str


class TripRow(BaseModel):
    trip_id: str
    trip: Trip
    updated: str
    said: str  # the message that began it


class TripList(BaseModel):
    trips: list[TripRow]
    more: bool  # there are older ones: ask with `before`, the `updated` of the last row


class RunRequest(Body):
    trip_id: str | None = Field(None, pattern=SESSION_ID)  # none: a new trip
    message: Message | None = None  # none: search again for the trip as it is now
    # Ask one thing about a flight of the last answer, in place of a new search. It can cost
    # credits: "live" 15, "sellers" up to 45.
    about: Literal["live", "sellers"] | None = None
    plan: int = Field(0, ge=0, le=2)  # 0: the best plan. 1 and 2: `others`


class TicketRequest(Body):
    text: Annotated[str, StringConstraints(min_length=1, max_length=20_000)]


class BookingRequest(bookings.Booking, Body):
    pass


class PriceRequest(Body):
    live: bool = False  # ask Google Flights: 15 credits


class BookingView(BaseModel):
    id: str
    booking: bookings.Booking
    guard: bookings.Guard


class BookingList(BaseModel):
    bookings: list[BookingView]  # those that have not left first, by day


class FieldRequest(Body):
    field: str = Field(max_length=40)
    # null removes it
    value: (
        ShortText
        | int
        | float
        | bool
        | Annotated[list[ShortText], Field(max_length=MAX_LIST)]
        | None
    )


class TripState(BaseModel):
    """What is kept of a trip between two runs."""

    trip: Trip = Field(default_factory=Trip)
    asked: TripField | None = None  # the field that the last question was about
    plan: Plan | None = None
    # The offers that `plan` was chosen from, for the live price. Not in an answer of the API.
    pool: list[Offer] = Field(default_factory=list)

    def shown(self, n: int) -> Plan | None:
        all_ = [self.plan, *self.plan.others] if self.plan else []
        return all_[n] if n < len(all_) and all_[n].flight else None


class TripView(TripState):
    trip_id: str
    runs: list[dict[str, Any]] = Field(default_factory=list)  # run_id, input, events
    busy: bool = False  # the last run still works: ask again for its next events


@dataclass
class Running:
    user: str
    trip_id: str
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    late: bool = False  # the time ended it, not the user

    def end_late(self) -> None:
        self.late = not self.stop.is_set()
        self.stop.set()


class SelectRequest(Body):
    index: int = Field(ge=0, le=9)


class ConfirmRequest(Body):
    accept: bool


class Session(BaseModel):
    session_id: str
    state: State


class SSEResponse(EventSourceResponse):
    media_type = "text/event-stream"  # at class level, so the OpenAPI document shows it


def _error(status: int, code: str, message: str) -> HTTPException:
    if status in (401, 429):  # many of these are an attack. The line has no name and no address
        log.warning("refused", code=code)
    return HTTPException(status, detail={"code": code, "message": message})


def create_app(
    settings: AgentSettings | None = None,
    ds: sgd.Dataset | None = None,
    gate: JsonSource | None = None,
    llm: Writer | None = None,
    travel: Search | None = None,
    google_http: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    cfg = settings or AgentSettings()
    page = cfg.public_url.rstrip("/")
    # shortcut: in-process locks. Many servers: a run compares `updated` before each save, and ends
    # when another server saved. A lock that nobody holds or waits for is deleted by itself.
    locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
    running: dict[int, Running] = {}  # the ID of a run -> its Stop
    at_work: set[asyncio.Task[None]] = set()  # the loop itself keeps no reference to a task

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if cfg.planner == "classic" and ds is None and not cfg.sgd_path.exists():
            raise RuntimeError(f"{cfg.sgd_path} is missing: run `make sgd` first")
        app.state.travel = live = travel or Travel(
            cfg.travelpayouts_token.get_secret_value(),
            cfg.hasdata_api_key.get_secret_value(),
            spend=spend,
            currency=CURRENCY,
            region=cfg.region,
            monthly=cfg.hasdata_monthly_credits,
            recall=recall,
            remember=remember,
        )
        app.state.spend = spend
        app.state.agent = None  # the script needs no model, no SchemaGate and no SGD data
        if cfg.planner == "classic":
            app.state.agent = Agent(
                ds or sgd.load(cfg.sgd_path),
                gate or Gate(cfg.gateway_url),
                llm or Gemma(cfg.gemini_api_key.get_secret_value(), cfg.gemma_model),
                live,
                currency=CURRENCY,
                topics=cfg.topics,
            )
        schema = SCHEMA + ledger.SCHEMA + accounts.SCHEMA + answers.SCHEMA + bookings.SCHEMA
        url = cfg.database_url.get_secret_value()
        async with open_database(url, cfg.agent_db_path, schema) as app.state.db:
            async with app.state.db.transaction() as db:
                await forget_old(db)
            yield
            for run in running.values():  # each one saves the plan that it has
                run.stop.set()
            if at_work:
                _, slow = await asyncio.wait(at_work, timeout=5)
                for task in slow:
                    task.cancel()
                await asyncio.gather(*slow, return_exceptions=True)

    # No openapi_url: the list of all routes, and the pages that show it, are not for visitors.
    app = FastAPI(title="BookingDesk", version="0.1.0", lifespan=lifespan, openapi_url=None)
    install(app, cfg.allowed_hosts, MAX_BODY)

    def turns_of(sid: str) -> asyncio.Lock:
        """One turn at a time for each session."""
        return locks.setdefault(sid, asyncio.Lock())

    async def user_of(request: Request) -> str:
        """Who sends this request. Nobody has a name when there is no login."""
        if cfg.login != "off":
            cookie = request.cookies.get(accounts.COOKIE, "")
            if user := await accounts.user_of(app.state.db, cookie):
                return user
            raise _error(401, "no_login", "You are logged out. Reload the page to log in.")
        if not cfg.user_header:
            return ""
        if name := request.headers.get(cfg.user_header):
            return name
        raise _error(401, "no_login", "log in first")

    async def has_account(db: Database, user: str) -> bool:
        return cfg.login == "off" or bool(await accounts.email_of(db, user))

    def network_of(request: Request) -> str:
        """Where this request is from. Empty: from this computer."""
        given = request.headers.get(cfg.address_header, "") if cfg.address_header else ""
        address = given.rpartition(",")[2] or (request.client.host if request.client else "")
        return accounts.network_id(address)

    async def limited(request: Request, user: str = Depends(user_of)) -> str:
        """Whose limits of the day count: of the user, or of the network when nobody has a name."""
        return user or network_of(request)

    async def saved(sid: str, user: str, db: Database | None = None) -> dict[str, Any] | None:
        """What is saved under this ID, when it belongs to the user: a session or a trip."""
        query = 'SELECT state FROM sessions WHERE id = ? AND "user" = ?'
        rows = await (db or app.state.db).execute(query, (sid, user))
        return json.loads(rows[0][0]) if rows else None

    def classic() -> Agent:
        agent: Agent | None = app.state.agent
        if agent is None:
            raise _error(404, "planner_off", "the agent of before is off: set PLANNER=classic")
        return agent

    async def get(sid: str, user: str) -> State | None:
        data = await saved(sid, user)
        if data is None or "trip" in data:
            return None
        return classic().fit(State.model_validate(data))

    async def get_trip(tid: str, user: str, db: Database | None = None) -> TripState | None:
        data = await saved(tid, user, db)
        return None if data is None or "trip" not in data else TripState.model_validate(data)

    async def need(sid: str, user: str) -> State:
        state = await get(sid, user)
        if state is None:
            raise HTTPException(404, detail=NO_SESSION)
        return state

    async def forget(db: Database, where: str, *values: str) -> None:
        """Delete conversations, in a transaction. `where` is text of this file, never input."""
        ids = f"SELECT id FROM sessions WHERE {where}"
        await db.execute(f"DELETE FROM turns WHERE session_id IN ({ids})", values)
        await db.execute(f"DELETE FROM facts WHERE trip_id IN ({ids})", values)
        await db.execute(f"DELETE FROM sessions WHERE {where}", values)

    async def forget_old(db: Database) -> None:
        oldest = datetime.now(UTC) - timedelta(days=cfg.keep_days)
        await forget(db, "updated < ?", oldest.isoformat())
        await accounts.forget_old(db)
        await answers.forget_old(db)
        await bookings.forget_old(db, app.state.travel.today() - timedelta(days=cfg.keep_days))

    async def claim(n: int, *limits: tuple[str, int, int | None]) -> bool:
        """Count n uses today of each (what, the most a day, the most a month). False, and nothing
        is counted, when one of them passes its limit."""
        day = india_today().isoformat()
        async with app.state.db.transaction() as db:  # nobody else counts between these steps
            # Only the total of the credits counts for a month. The rest is about a person.
            old = "DELETE FROM used WHERE day < ? AND (day < ? OR what != 'credits')"
            await db.execute(old, (day, f"{day[:8]}01"))
            for what, limit, monthly in limits:
                query = "SELECT day, n FROM used WHERE what = ?"
                used = dict(await db.execute(query, (what,)))
                if used.get(day, 0) + n > limit:
                    return False
                if monthly is not None and sum(used.values()) + n > monthly:
                    return False
            for what, _, _ in limits:
                await db.execute(
                    "INSERT INTO used VALUES (?, ?, ?) "
                    "ON CONFLICT (day, what) DO UPDATE SET n = used.n + excluded.n",
                    (day, what, n),
                )
        return True

    async def spend(credits: int) -> bool:
        limits: list[tuple[str, int, int | None]] = [
            ("credits", cfg.hasdata_daily_credits, cfg.hasdata_monthly_credits)
        ]
        if user := payer.get():
            limits.append((f"credits of {user}", cfg.user_daily_credits, None))
        return await claim(credits, *limits)

    async def recall(search: str, now: float) -> dict[str, Any] | None:
        return await answers.load(app.state.db, search, now)

    async def remember(search: str, body: dict[str, Any]) -> None:
        """It is paid: a fault of the database must not take it from the user who waits for it."""
        try:
            async with app.state.db.transaction() as db:
                await answers.save(db, search, body)
        except (sqlite3.Error, psycopg.Error) as e:
            log.warning("answer_not_kept", error=type(e).__name__)

    async def count_message(who: str) -> None:
        most = cfg.user_daily_messages
        if who and not await claim(1, (f"messages of {who}", most, None)):
            raise _error(429, "daily_limit", f"You sent {most} messages today. Come back tomorrow.")

    async def keep(db: Database, sid: str, user: str, state: BaseModel) -> str:
        """Save a session or a trip, in a transaction. Its new `updated`."""
        now = datetime.now(UTC).isoformat()
        await db.execute(
            'INSERT INTO sessions (id, "user", state, updated) VALUES (?, ?, ?, ?) '
            "ON CONFLICT(id) DO UPDATE SET state = excluded.state, updated = excluded.updated",
            (sid, user, state.model_dump_json(), now),
        )
        return now

    async def save(
        sid: str, user: str, state: State, kind: str, given: str, events: list[Event]
    ) -> None:
        state.history = state.history[-MAX_HISTORY:]
        now = datetime.now(UTC).isoformat()
        async with app.state.db.transaction() as db:
            await keep(db, sid, user, state)
            await db.execute(
                "INSERT INTO turns (session_id, ts, kind, input, events) VALUES (?, ?, ?, ?, ?)",
                (sid, now, kind, given, json.dumps(events, ensure_ascii=False)),
            )
            await forget_old(db)

    @app.post(
        "/v1/agent/chat",
        response_class=SSEResponse,
        responses={200: {"description": "SSE: step* then reply (with session_id) | error"}},
    )
    async def chat(
        req: ChatRequest, user: str = Depends(user_of), who: str = Depends(limited)
    ) -> SSEResponse:
        agent = classic()
        if req.session_id:
            await need(req.session_id, user)  # 404 before the stream starts
        await count_message(who)
        sid = req.session_id or uuid.uuid4().hex

        async def stream() -> AsyncIterator[dict[str, str]]:
            async with turns_of(sid):
                state = await get(sid, user)
                if state is None and req.session_id:  # deleted while this message waited
                    yield {"event": "error", "data": json.dumps(NO_SESSION)}
                    return
                state = state or State(currency=CURRENCY)
                events: list[Event] = []
                steps: dict[str, Event] = {}
                ms: dict[str, int] = {}
                before = time.perf_counter()
                try:
                    async for e in agent.turn(state, req.message):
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

    # --- Trips: one run finds a whole plan ----------------------------------------------------

    async def need_trip(tid: str, user: str, db: Database | None = None) -> TripState:
        if state := await get_trip(tid, user, db):
            return state
        raise _error(404, "trip_not_found", "no such trip: start a new request")

    def stop_runs(tid: str, user: str) -> None:
        for run in running.values():
            if (run.trip_id, run.user) == (tid, user):
                run.stop.set()

    async def work(state: TripState, message: str | None, tools: Tools) -> Event:
        """The last event of a run: a question or a plan."""
        before, refused = state.trip, list[str]()
        if message:
            state.trip, refused = understand(message, before, tools.travel.today(), state.asked)
            if state.plan and state.plan.price and asks_cheaper(message):
                state.trip = cheaper(state.trip, state.plan.price, message)
        # "What do you do with my data?" looks like a wish: with a "?" only the rest counts, and
        # words in quotes (no rule reads them) never do
        rest = {
            "prefer": [
                f
                for f in state.trip.prefer
                if f in before.prefer or not ("?" in (message or "") or str(f.value)[0] == '"')
            ]
        }
        about = about_app(message, cfg.keep_days, cfg.contact_email) if message else None
        if about and state.trip.model_copy(update=rest) == before:
            state.trip, state.asked = before, missing(before)
            ask = f" {QUESTIONS[state.asked]}" if state.asked else ""
            return {"type": "question", "field": state.asked, "text": about + ask}
        state.asked, tools.trip = None, state.trip
        tools.emit({"type": "trip", "trip": state.trip.model_dump(exclude_none=True)})
        if refused:  # a search for a part of the message can cost credits for the wrong trip
            state.asked = missing(state.trip)
            text = [*refused, QUESTIONS[state.asked]] if state.asked else refused
            return {"type": "question", "field": state.asked, "text": " ".join(text)}
        if message and state.plan and state.trip.same_as(before):
            return {"type": "question", "field": None, "text": NOTHING_NEW}
        script = Script(tools)
        plan = await script.run()
        if plan.ask:
            state.asked = plan.ask
            return {"type": "question", "field": plan.ask, "text": plan.text}
        days = {h.day for h in script.hotels}
        state.pool = [f for f in script.flights if not days or f.day in days] + script.hotels
        hide_unproved(state, plan, tools)
        return finish(state, plan, tools)

    def hide_unproved(
        state: TripState, plan: Plan, tools: Tools, asked: Offer | None = None
    ) -> None:
        if hidden := audit(state.trip, plan, [*state.pool, *tools.offers.values()], asked):
            log.error("audit_refused", problems=hidden)

    def finish(state: TripState, plan: Plan, tools: Tools, open_: int = 0) -> Event:
        """`open`: the plan that the page shows first."""
        state.plan = plan
        stopped = tools.stop.is_set()
        return {"type": "plan", "plan": plan.model_dump(), "stopped": stopped, "open": open_}

    async def ask_about(state: TripState, req: RunRequest, tools: Tools) -> Event:
        """The last event of a run that asks for a live price or for sellers."""
        chosen = state.shown(req.plan)
        if not chosen or not chosen.flight or not state.plan:  # changed while this one waited
            return {"type": "question", "field": None, "text": "This plan has no flight now."}
        flight, plan = chosen.flight, state.plan.model_copy(deep=True)
        tools.emit({"type": "trip", "trip": state.trip.model_dump(exclude_none=True)})
        tools.sources = dict.fromkeys(plan.checked, True)
        try:
            if req.about == "sellers":
                chosen = [plan, *plan.others][req.plan]
                chosen.sellers = await tools.sellers(flight)
                return finish(state, plan, tools, req.plan)
            # A trip from before the pool has only the offers of its plans.
            shown = [o for p in [plan, *plan.others] for o in (p.flight, p.hotel) if o]
            pool = state.pool or shown
            plan, state.pool = await check_live(tools, plan, flight, pool)
        except Stopped:
            return finish(state, plan, tools, req.plan)
        if state.pool is not pool:  # else no price came: the plan is the old one, checked before
            hide_unproved(state, plan, tools, flight)
        key = flight.day, flight.nights, flight.time
        flights = [p.flight for p in [plan, *plan.others]]
        same = [n for n, f in enumerate(flights) if f and (f.day, f.nights, f.time) == key]
        return finish(state, plan, tools, same[0] if same else 0)

    @app.post(
        "/v1/agent/runs",
        response_class=SSEResponse,
        responses={
            200: {
                "description": "SSE: trip (trip_id, run_id), step | option, question | plan | error"
            }
        },
    )
    async def start(
        req: RunRequest, user: str = Depends(user_of), who: str = Depends(limited)
    ) -> SSEResponse:
        if req.trip_id:
            await need_trip(req.trip_id, user)  # 404 before the stream starts
        if req.about:
            if not req.trip_id or req.message:
                raise _error(422, "no_trip", "ask this about a plan, and with no message")
            if not (await need_trip(req.trip_id, user)).shown(req.plan):
                raise _error(422, "no_flight", "this plan has no flight")
        elif not req.trip_id and not req.message:
            raise _error(422, "no_message", "say what trip you want")
        await count_message(who)
        tid = req.trip_id or uuid.uuid4().hex
        stop_runs(tid, user)  # a new message replaces the run that is busy

        said = f"/{req.about}" if req.about else ""  # the page has the words for it
        run = Running(user, tid)
        out: asyncio.Queue[tuple[str, Event] | None] = asyncio.Queue()  # what the page gets

        async def carry_out() -> None:
            """The run, one at a time for each trip."""
            timer = asyncio.get_running_loop().call_later(RUN_S, run.end_late)
            try:
                async with turns_of(tid):
                    await events_of_run()
            except Exception:
                log.exception("run_failed", trip_id=tid)
                error = {"code": "agent_error", "message": "The agent failed on this message."}
                out.put_nowait(("error", error))
            finally:
                timer.cancel()

        async def events_of_run() -> None:
            async with app.state.db.transaction() as db:
                state = await get_trip(tid, user, db)
                # The trip or its account was deleted while this message waited.
                if state is None and (req.trip_id or not await has_account(db, user)):
                    out.put_nowait(("error", NO_SESSION))
                    return
                state = state or TripState()
                version = await keep(db, tid, user, state)
                [(run_id,)] = await db.execute(
                    "INSERT INTO turns (session_id, ts, kind, input, events) "
                    "VALUES (?, ?, 'run', ?, '[]') RETURNING id",
                    (tid, datetime.now(UTC).isoformat(), req.message or said),
                )
                await forget_old(db)
            running[run_id] = run
            queue: asyncio.Queue[Event | None] = asyncio.Queue()
            tools = Tools(app.state.travel, state.trip, queue.put_nowait, run.stop)
            began, events = time.perf_counter(), list[Event]()
            written: dict[str, Offer] = {}  # the offers whose facts are in the ledger
            todo = ask_about(state, req, tools) if req.about else work(state, req.message, tools)
            payer.set(who)  # the task gets a copy, and so does each paid search
            task = asyncio.create_task(todo)
            task.add_done_callback(lambda _: queue.put_nowait(None))
            try:
                while True:
                    if (e := await queue.get()) is None:
                        e = task.result()  # or its error
                    if e["type"] == "trip":
                        e |= {"trip_id": tid, "run_id": run_id}
                    if e["type"] == "plan":
                        e |= {"late": run.late}
                    if e.get("done", True):  # each step is saved before the page gets it
                        events.append(e)
                        new = {i: o for i, o in tools.offers.items() if written.get(i) is not o}
                        facts = [(tid, run_id, *f) for f in ledger.facts_of(new)]
                        written |= new
                        async with app.state.db.transaction() as db:
                            query = 'SELECT updated FROM sessions WHERE id = ? AND "user" = ?'
                            there = await db.execute(query, (tid, user))
                            if there != [(version,)]:  # deleted, or another server saved it
                                out.put_nowait(("error", CHANGED if there else NO_SESSION))
                                return
                            version = await keep(db, tid, user, state)
                            await ledger.save(db, facts)
                            await db.execute(
                                "UPDATE turns SET events = ? WHERE id = ?",
                                (json.dumps(events, ensure_ascii=False), run_id),
                            )
                    out.put_nowait((e["type"], e))
                    if e["type"] in ("question", "plan"):
                        break
            finally:
                task.cancel()
                del running[run_id]
            log.info(
                "run",
                trip_id=tid,
                ms=round((time.perf_counter() - began) * 1000),
                steps=tools.steps,
                credits=RUN_CREDITS - tools.left,
                stopped=run.stop.is_set(),
                late=run.late,
                outcome=events[-1]["type"],
            )

        # A task of its own: a page that is closed or loaded again does not end it. The page then
        # reads the saved events (GET /v1/agent/trips/{tid}).
        at_work.add(task := asyncio.create_task(carry_out()))
        task.add_done_callback(at_work.discard)
        task.add_done_callback(lambda _: out.put_nowait(None))

        async def stream() -> AsyncIterator[dict[str, str]]:
            while e := await out.get():
                yield {"event": e[0], "data": json.dumps(e[1], ensure_ascii=False)}

        return SSEResponse(stream())

    @app.post("/v1/agent/runs/{run_id}/stop", status_code=204)
    async def stop_run(run_id: int, user: str = Depends(user_of)) -> None:
        """The stream of the run then ends with the best plan so far."""
        run = running.get(run_id)
        if run is None or run.user != user:
            raise _error(404, "run_not_found", "this search has already ended")
        run.stop.set()

    @app.get("/v1/agent/trips", response_model=TripList)
    async def trips(user: str = Depends(user_of), before: Updated | None = None) -> TripList:
        """The trips of this user, the newest first, a page at a time."""
        db = app.state.db
        found = f"CAST(state AS {db.json}) ->> 'trip'"
        query = (
            f"SELECT id, {found}, updated, COALESCE((SELECT input FROM turns "
            "WHERE session_id = sessions.id AND input <> '' ORDER BY id LIMIT 1), '') "
            f'FROM sessions WHERE "user" = ? AND {found} IS NOT NULL AND updated < ? '
            f"ORDER BY updated DESC LIMIT {PAGE + 1}"
        )
        found_rows = await db.execute(query, (user, before or "9999"))
        rows = [
            TripRow(trip_id=tid, trip=Trip.model_validate_json(trip), updated=updated, said=said)
            for tid, trip, updated, said in found_rows[:PAGE]
        ]
        return TripList(trips=rows, more=len(found_rows) > PAGE)

    @app.get("/v1/agent/trips/{tid}", response_model=TripView)
    async def trip(tid: SessionId, user: str = Depends(user_of)) -> TripView:
        # Asked before the events are read: a run that ends now is busy, and never without its end.
        busy = any(r.trip_id == tid for r in running.values())
        state = await need_trip(tid, user)
        query = "SELECT id, input, events FROM turns WHERE session_id = ? ORDER BY id"
        runs = [
            {"run_id": run_id, "input": said, "events": json.loads(events)}
            for run_id, said, events in await app.state.db.execute(query, (tid,))
        ]
        return TripView(trip_id=tid, runs=runs, busy=busy, **state.model_dump(exclude={"pool"}))

    @app.patch("/v1/agent/trips/{tid}", response_model=TripView)
    async def edit(tid: SessionId, req: FieldRequest, user: str = Depends(user_of)) -> TripView:
        """Change or remove one field, with no model call. It stops a run that is busy."""
        await need_trip(tid, user)
        stop_runs(tid, user)
        async with turns_of(tid), app.state.db.transaction() as db:
            state = await need_trip(tid, user, db)
            try:
                state.trip = change(state.trip, req.field, req.value, app.state.travel.today())
            except Refused as e:
                raise _error(422, "refused", str(e)) from None
            state.asked = None
            await keep(db, tid, user, state)
        return TripView(trip_id=tid, **state.model_dump(exclude={"pool"}))

    # --- Bookings: flights that the user bought on any site (ADR-035) ---------------------------

    def now_in_india() -> datetime:
        """The day is the one of the price service, so that a test can set it."""
        return datetime.combine(app.state.travel.today(), datetime.now(INDIA).timetz())

    def view(bid: str, booking: bookings.Booking) -> BookingView:
        return BookingView(id=bid, booking=booking, guard=bookings.guard(booking, now_in_india()))

    async def need_booking(bid: str, user: str) -> bookings.Booking:
        if booking := (await bookings.all_of(app.state.db, user)).get(bid):
            return booking
        raise _error(404, "booking_not_found", "This booking is not here any more.")

    def fault_of(b: bookings.Booking, today: date) -> str:
        """Why this cannot be a ticket that is still to be used. Empty: it can."""
        for city in (b.origin, b.destination):
            if not india.is_in_india(city):
                return f"I do not know {city} as a city in India with flights."
        if known_city(b.origin) == known_city(b.destination):
            return "The two cities are the same."
        if b.free_until - bookings.FREE > now_in_india():
            return "The time of the booking is after now."
        if b.day < b.booked_on or b.leaves <= now_in_india():
            return "This flight has already left."
        if b.last_day > today + timedelta(days=366):
            return "The flight is more than a year away."
        if b.last_day < b.day:
            return "The flight back is before the first flight."
        return ""

    @app.post("/v1/agent/bookings/read", response_model=ticket.Ticket)
    def read_ticket(req: TicketRequest, user: str = Depends(user_of)) -> ticket.Ticket:
        """What the text of a ticket says about a flight. Nothing is kept. Not `async`: a long text
        takes up to half a second."""
        found = ticket.read(req.text, app.state.travel.today())
        # Names of fields and no values: it says which style of ticket the rules cannot read.
        log.info("ticket_read", missing=[k for k, v in found if v is None and k != "left"])
        return found

    @app.get("/v1/agent/bookings", response_model=BookingList)
    async def booked(user: str = Depends(user_of)) -> BookingList:
        rows = [view(*row) for row in (await bookings.all_of(app.state.db, user)).items()]
        return BookingList(bookings=sorted(rows, key=lambda row: row.guard.state == "left"))

    @app.post("/v1/agent/bookings", response_model=BookingView, status_code=201)
    async def keep_booking(
        req: BookingRequest, user: str = Depends(user_of), who: str = Depends(limited)
    ) -> BookingView:
        if fault := fault_of(req, app.state.travel.today()):
            raise _error(422, "refused", fault)
        await count_message(who)
        bid = uuid.uuid4().hex
        async with app.state.db.transaction() as db:
            if not await has_account(db, user):  # deleted in another window
                raise _error(401, "no_login", "You are logged out. Reload the page to log in.")
            await bookings.save(db, bid, user, req)
            await forget_old(db)
        return view(bid, req)

    @app.delete("/v1/agent/bookings/{bid}", status_code=204)
    async def forget_booking(bid: SessionId, user: str = Depends(user_of)) -> None:
        """Also 204 for one that is already gone, and for the one of another user, which stays."""
        async with app.state.db.transaction() as db:
            await db.execute('DELETE FROM bookings WHERE id = ? AND "user" = ?', (bid, user))
        await app.state.db.wipe()

    @app.post("/v1/agent/bookings/{bid}/price", response_model=bookings.PriceNow)
    async def price_of_booking(
        bid: SessionId,
        req: PriceRequest,
        user: str = Depends(user_of),
        who: str = Depends(limited),
    ) -> bookings.PriceNow:
        booking = await need_booking(bid, user)
        if booking.leaves <= now_in_india():
            raise _error(409, "left", "This flight has left.")
        await count_message(who)
        payer.set(who)
        return await bookings.price_now(app.state.travel, booking, req.live)

    @app.get("/v1/agent/bookings/{bid}/calendar")
    async def calendar_of(bid: SessionId, user: str = Depends(user_of)) -> Response:
        file = bookings.calendar(bid, await need_booking(bid, user), now_in_india())
        name = {"content-disposition": 'attachment; filename="flight.ics"'}
        return Response(file, media_type="text/calendar", headers=name)

    @app.get("/v1/agent/sessions/{sid}", response_model=Session)
    async def session(sid: SessionId, user: str = Depends(user_of)) -> Session:
        return Session(session_id=sid, state=await need(sid, user))

    @app.delete("/v1/agent/sessions/{sid}", status_code=204)
    async def delete(sid: SessionId, user: str = Depends(user_of)) -> None:
        """Also 204 for a session that is already gone, so a request can be sent again, and for
        the session of another user, which stays."""
        stop_runs(sid, user)
        async with turns_of(sid):
            async with app.state.db.transaction() as db:
                await forget(db, 'id = ? AND "user" = ?', sid, user)
            await app.state.db.wipe()

    @app.post("/v1/agent/sessions/{sid}/select")
    async def select(
        sid: SessionId, req: SelectRequest, user: str = Depends(user_of)
    ) -> list[dict[str, Any]]:
        async with turns_of(sid):
            state = await need(sid, user)
            try:
                events: list[Event] = await classic().select(state, req.index)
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
            events: list[Event] = classic().confirm(state, req.accept)
            await save(sid, user, state, "confirm", str(req.accept), events)
            return events

    def only(*logins: str) -> Any:
        async def check() -> None:
            if cfg.login not in logins:
                raise _error(404, "login_off", "this agent has no such login")

        return Depends(check)

    def hide(response: Response, name: str, key: str, seconds: int, **more: Any) -> None:
        """A cookie that no script can read."""
        https = page.startswith("https:")
        response.set_cookie(name, key, max_age=seconds, httponly=True, secure=https, **more)

    def keep_login(response: Response, key: str) -> None:
        days = accounts.LOGIN_DAYS * 24 * 3600
        hide(response, accounts.COOKIE, key, days, samesite="strict")  # no other site can use it

    @app.post("/v1/agent/login", status_code=204, dependencies=[only("email")])
    async def login(req: LoginRequest, request: Request) -> None:
        """Send a link to this address. The answer does not say if it has an account."""
        network = network_of(request)
        links = f"links of {accounts.user_id(req.email)} from {network}"
        if not await claim(
            1,
            (links, accounts.LINKS_A_DAY, None),  # so nobody uses up the links of another person
            *([(f"links from {network}", accounts.LINKS_FROM, None)] if network else []),
        ):
            raise _error(429, "too_many_links", "You asked for too many links today.")
        async with app.state.db.transaction() as db:
            await accounts.forget_old(db)
            key = await accounts.new_link(db, req.email)
        accounts.send(page, key)

    @app.post("/v1/agent/login/confirm", response_model=Account, dependencies=[only("email")])
    async def confirm_login(req: LinkRequest, response: Response) -> Account:
        """The link opens the page, and the page sends this when the user presses. So a program
        that opens each link of an email does not use it up."""
        async with app.state.db.transaction() as db:
            done = await accounts.use_link(db, req.token)
        if done is None:
            raise _error(401, "old_link", "This link is old or was used. Ask for a new one.")
        email, cookie = done
        keep_login(response, cookie)
        log.info("login")
        return Account(email=email)

    @app.get(google.PATH, status_code=303, dependencies=[only("google")])
    async def to_google() -> RedirectResponse:
        """The browser goes to Google, and keeps the proof: only this browser can end the login."""
        proof = secrets.token_urlsafe(32)
        url = google.address(cfg.google_client_id, page + google.DONE, google.state_of(proof))
        response = RedirectResponse(url, 303)
        # "lax": the way back from Google is a link from another site, and must bring it.
        hide(response, google.COOKIE, proof, google.MINUTES * 60, samesite="lax", path=google.PATH)
        return response

    @app.get(google.DONE, status_code=303, dependencies=[only("google")])
    async def from_google(request: Request, state: str = "", code: str = "") -> RedirectResponse:
        """Google sends the browser here. It always ends on the page, logged in or not."""
        key, proof = "", request.cookies.get(google.COOKIE, "")
        if code and google.same(proof, state):
            key = await google_key(request, proof, code)
        response = RedirectResponse("/" if key else "/#login-failed", 303)
        response.delete_cookie(google.COOKIE, path=google.PATH)
        if key:
            keep_login(response, key)
            log.info("login")
        return response

    async def google_key(request: Request, proof: str, code: str) -> str:
        """The key for the cookie of a new login. Empty: no login."""
        network = network_of(request)
        if network and not await claim(1, (f"logins from {network}", accounts.LOGINS_FROM, None)):
            log.warning("too_many_logins")
            return ""
        client = (cfg.google_client_id, cfg.google_client_secret.get_secret_value())
        who = await google.person(code, proof, client, page + google.DONE, google_http)
        if who is None:
            return ""
        async with app.state.db.transaction() as db:
            await accounts.forget_old(db)
            user = accounts.user_id(f"google:{who.sub}")
            return await accounts.log_in(db, user, who.email.lower())

    @app.post("/v1/agent/logout", status_code=204, dependencies=[only("email", "google")])
    async def logout(
        request: Request,
        response: Response,
        user: str = Depends(user_of),
        everywhere: bool = False,  # also in each other browser of this user
    ) -> None:
        async with app.state.db.transaction() as db:
            if everywhere:
                await accounts.log_out_everywhere(db, user)
            else:
                await accounts.log_out(db, request.cookies[accounts.COOKIE])
        response.delete_cookie(accounts.COOKIE)
        log.info("logout", everywhere=everywhere)

    @app.get("/v1/agent/me", response_model=Account, dependencies=[only("email", "google")])
    async def me(user: str = Depends(user_of)) -> Account:
        return Account(email=await accounts.email_of(app.state.db, user))

    @app.get("/v1/agent/me/data", dependencies=[only("email", "google")])
    async def my_data(user: str = Depends(user_of)) -> StreamingResponse:
        """A file with all that is kept of this user. A trip at a time, so it can be long."""
        email = await accounts.email_of(app.state.db, user)
        query = 'SELECT id FROM sessions WHERE "user" = ? ORDER BY updated'
        ids = [tid for (tid,) in await app.state.db.execute(query, (user,))]

        async def file() -> AsyncIterator[str]:
            yield f'{{"email": {json.dumps(email)}, "trips": ['
            comma = ""
            for tid in ids:
                try:
                    view = await trip(tid, user)
                except HTTPException:  # deleted since the list was read
                    continue
                yield comma + view.model_dump_json()
                comma = ","
            rows = (await booked(user)).bookings
            kept = [row.model_dump(mode="json", exclude={"guard"}) for row in rows]
            yield f'], "bookings": {json.dumps(kept, ensure_ascii=False)}}}'

        name = {"content-disposition": 'attachment; filename="bookingdesk.json"'}
        return StreamingResponse(file(), media_type="application/json", headers=name)

    @app.delete("/v1/agent/me", status_code=204, dependencies=[only("email", "google")])
    async def delete_me(response: Response, user: str = Depends(user_of)) -> None:
        """The account and all it has, or nothing. The counts of today stay, with no address."""
        async with app.state.db.transaction() as db:
            await accounts.remove(db, user)
            await db.execute('DELETE FROM bookings WHERE "user" = ?', (user,))
            await forget(db, '"user" = ?', user)
        for run in running.values():  # it finds no trip to save, and ends
            if run.user == user:
                run.stop.set()
        await app.state.db.wipe()
        response.delete_cookie(accounts.COOKIE)
        log.info("account_deleted")

    @app.get("/healthz")
    async def healthz() -> dict[str, str | int]:
        agent: Agent | None = app.state.agent
        hasdata = "hasdata" if cfg.hasdata_api_key.get_secret_value() else "link"
        return {
            "status": "ok",
            "writer": "gemma" if cfg.gemini_api_key.get_secret_value() else "rules",
            "flights": "travelpayouts" if cfg.travelpayouts_token.get_secret_value() else hasdata,
            "hotels": hasdata,
            "planner": cfg.planner,
            "login": cfg.login,
            # In full: the login must begin at the address where Google ends it.
            "login_url": page + google.PATH if cfg.login == "google" else "",
            "database": app.state.db.name,
            "contact": cfg.contact_email,
            "keep_days": cfg.keep_days,
            "model": "ok" if not agent or await agent.gate.ready() else "down",
        }

    return app
