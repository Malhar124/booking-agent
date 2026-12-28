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
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

import aiosqlite
import structlog
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi import Path as PathParam
from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sse_starlette import EventSourceResponse

from agent import accounts, ledger, sgd
from agent.audit import clean as audit
from agent.core import Agent, Event, Gate, JsonSource, Search, State, Writer
from agent.dates import india_today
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
MAX_HISTORY = 100  # messages kept per session (even: pairs stay whole); turns keeps every turn
RUN_S = 100  # a run gives the plan that it has before the host ends it (vercel.json: 120 s)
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
NOTHING_NEW = (
    "I found nothing new to search in that message. "
    "Change a detail of the trip, or give another wish."
)
NO_SESSION = {"code": "session_not_found", "message": "no such session: start a new chat"}


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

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
    # "email": each user logs in with a link (agent/accounts.py). "off": see `user_header`.
    login: Literal["off", "email"] = "off"
    public_url: str = "http://localhost:5174"  # of the page: a login link opens it
    # For each user. With no login, for each network address, and with no limit on this computer.
    user_daily_messages: int = Field(100, ge=1)
    user_daily_credits: int = Field(60, ge=0)  # of `hasdata_daily_credits`
    sgd_path: Path = sgd.DATA_PATH

    @model_validator(mode="after")
    def login_can_work(self) -> Self:
        if self.login == "email":
            if urlsplit(self.public_url).hostname not in LOCAL_HOSTS:
                raise ValueError("LOGIN=email writes the link to the log: PUBLIC_URL must be local")
            if self.user_header or self.planner == "classic":
                raise ValueError("LOGIN=email works with PLANNER=script and with no USER_HEADER")
        return self


Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]


class ChatRequest(BaseModel):
    session_id: str | None = Field(None, pattern=SESSION_ID)  # none: start a session
    message: Message


class LoginRequest(BaseModel):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, max_length=254, pattern=accounts.EMAIL
        ),
    ]


class LinkRequest(BaseModel):
    token: str = Field(pattern=accounts.KEY)


class Account(BaseModel):
    email: str


class TripRow(BaseModel):
    trip_id: str
    trip: Trip
    updated: str


class TripList(BaseModel):
    trips: list[TripRow]


class RunRequest(BaseModel):
    trip_id: str | None = Field(None, pattern=SESSION_ID)  # none: a new trip
    message: Message | None = None  # none: search again for the trip as it is now
    # Ask one thing about a flight of the last answer, in place of a new search. It can cost
    # credits: "live" 15, "sellers" up to 45.
    about: Literal["live", "sellers"] | None = None
    plan: int = Field(0, ge=0, le=2)  # 0: the best plan. 1 and 2: `others`


class FieldRequest(BaseModel):
    field: str = Field(max_length=40)
    value: ShortText | int | float | bool | list[ShortText] | None  # null removes it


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
    running: dict[int, Running] = {}  # the ID of a run -> its Stop
    at_work: set[asyncio.Task[None]] = set()  # the loop itself keeps no reference to a task
    writing = asyncio.Lock()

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
        cfg.agent_db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(cfg.agent_db_path) as db:
            await db.execute("PRAGMA journal_mode=WAL")  # a reader does not stop a save
            await db.execute("PRAGMA secure_delete=ON")  # deleted text does not stay in the file
            await db.executescript(SCHEMA + ledger.SCHEMA + accounts.SCHEMA)
            async with db.execute("PRAGMA table_info(sessions)") as cur:
                if "user" not in [column[1] async for column in cur]:  # from before the users
                    await db.execute(
                        "ALTER TABLE sessions ADD COLUMN user TEXT NOT NULL DEFAULT ''"
                    )
            app.state.db = db
            async with transaction():
                await forget_old()
            yield
            for run in running.values():  # each one saves the plan that it has
                run.stop.set()
            if at_work:
                _, slow = await asyncio.wait(at_work, timeout=5)
                for task in slow:
                    task.cancel()
                await asyncio.gather(*slow, return_exceptions=True)

    app = FastAPI(title="BookingDesk", version="0.1.0", lifespan=lifespan)
    install(app, cfg.allowed_hosts)

    def turns_of(sid: str) -> asyncio.Lock:
        """One turn at a time for each session."""
        return locks.setdefault(sid, asyncio.Lock())

    async def user_of(request: Request) -> str:
        """Who sends this request. Nobody has a name when there is no login."""
        if cfg.login == "email":
            cookie = request.cookies.get(accounts.COOKIE, "")
            if user := await accounts.user_of(app.state.db, cookie):
                return user
            raise _error(401, "no_login", "You are logged out. Reload the page to log in.")
        if not cfg.user_header:
            return ""
        if name := request.headers.get(cfg.user_header):
            return name
        raise _error(401, "no_login", "log in first")

    def network_of(request: Request) -> str:
        """Where this request is from. Empty: from this computer."""
        given = request.headers.get(cfg.address_header, "") if cfg.address_header else ""
        address = given.rpartition(",")[2] or (request.client.host if request.client else "")
        return accounts.network_id(address)

    async def limited(request: Request, user: str = Depends(user_of)) -> str:
        """Whose limits of the day count: of the user, or of the network when nobody has a name."""
        return user or network_of(request)

    async def saved(sid: str, user: str) -> dict[str, Any] | None:
        """What is saved under this ID, when it belongs to the user: a session or a trip."""
        query = "SELECT state FROM sessions WHERE id = ? AND user = ?"
        async with app.state.db.execute(query, (sid, user)) as cur:
            row = await cur.fetchone()
        return None if row is None else json.loads(row[0])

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

    async def get_trip(tid: str, user: str) -> TripState | None:
        data = await saved(tid, user)
        return None if data is None or "trip" not in data else TripState.model_validate(data)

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
        await db.execute(f"DELETE FROM facts WHERE trip_id IN ({ids})", values)
        await db.execute(f"DELETE FROM sessions WHERE {where}", values)

    async def forget_old() -> None:
        oldest = datetime.now(UTC) - timedelta(days=cfg.keep_days)
        await forget("updated < ?", oldest.isoformat())
        await accounts.forget_old(app.state.db)

    async def wipe() -> None:
        """Deleted text is also in the write-ahead log: empty it now."""
        async with writing:
            await app.state.db.execute_fetchall("PRAGMA wal_checkpoint(TRUNCATE)")

    async def claim(n: int, *limits: tuple[str, int, int | None]) -> bool:
        """Count n uses today of each (what, the most a day, the most a month). False, and nothing
        is counted, when one of them passes its limit."""
        day = india_today().isoformat()
        async with transaction() as db:
            # Only the total of the credits counts for a month. The rest is about a person.
            old = "DELETE FROM used WHERE day < ? AND (day < ? OR what != 'credits')"
            await db.execute(old, (day, f"{day[:8]}01"))
            for what, limit, monthly in limits:
                await db.execute("INSERT OR IGNORE INTO used VALUES (?, ?, 0)", (day, what))
                done = await db.execute(
                    "UPDATE used SET n = n + :n "
                    "WHERE day = :day AND what = :what AND n + :n <= :limit "
                    "AND (:monthly IS NULL OR :n + "
                    "(SELECT sum(n) FROM used WHERE what = :what) <= :monthly)",
                    {"n": n, "day": day, "what": what, "limit": limit, "monthly": monthly},
                )
                if done.rowcount != 1:
                    await db.rollback()
                    return False
        return True

    async def spend(credits: int) -> bool:
        limits: list[tuple[str, int, int | None]] = [
            ("credits", cfg.hasdata_daily_credits, cfg.hasdata_monthly_credits)
        ]
        if user := payer.get():
            limits.append((f"credits of {user}", cfg.user_daily_credits, None))
        return await claim(credits, *limits)

    async def count_message(who: str) -> None:
        most = cfg.user_daily_messages
        if who and not await claim(1, (f"messages of {who}", most, None)):
            raise _error(429, "daily_limit", f"You sent {most} messages today. Come back tomorrow.")

    async def keep(db: aiosqlite.Connection, sid: str, user: str, state: BaseModel) -> None:
        """Save a session or a trip, in a transaction."""
        await db.execute(
            "INSERT INTO sessions (id, user, state, updated) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET state = excluded.state, updated = excluded.updated",
            (sid, user, state.model_dump_json(), datetime.now(UTC).isoformat()),
        )

    async def save(
        sid: str, user: str, state: State, kind: str, given: str, events: list[Event]
    ) -> None:
        state.history = state.history[-MAX_HISTORY:]
        now = datetime.now(UTC).isoformat()
        async with transaction() as db:
            await keep(db, sid, user, state)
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

    async def need_trip(tid: str, user: str) -> TripState:
        if state := await get_trip(tid, user):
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
        # "What do you do with my data?" looks like a wish: with a "?" only the rest counts
        rest = {"prefer": before.prefer} if message and "?" in message else {}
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
        if message and state.plan and state.trip == before:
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
            state = await get_trip(tid, user)
            if state is None and req.trip_id:  # deleted while this message waited
                out.put_nowait(("error", NO_SESSION))
                return
            state = state or TripState()
            async with transaction() as db:
                await keep(db, tid, user, state)
                row = await db.execute(
                    "INSERT INTO turns (session_id, ts, kind, input, events) "
                    "VALUES (?, ?, 'run', ?, '[]')",
                    (tid, datetime.now(UTC).isoformat(), req.message or said),
                )
                run_id = int(row.lastrowid or 0)
                await forget_old()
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
                        async with transaction() as db:
                            if await saved(tid, user) is None:  # its account was deleted
                                out.put_nowait(("error", NO_SESSION))
                                return
                            await keep(db, tid, user, state)
                            await db.executemany(ledger.INSERT, facts)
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
    async def trips(user: str = Depends(user_of)) -> TripList:
        """The trips of this user, the newest first. shortcut: the last 20, with no next page."""
        query = (
            "SELECT id, json_extract(state, '$.trip'), updated FROM sessions "
            "WHERE user = ? AND json_extract(state, '$.trip') IS NOT NULL "
            "ORDER BY updated DESC LIMIT 20"
        )
        async with app.state.db.execute(query, (user,)) as cur:
            rows = [
                TripRow(trip_id=row[0], trip=Trip.model_validate_json(row[1]), updated=row[2])
                async for row in cur
            ]
        return TripList(trips=rows)

    @app.get("/v1/agent/trips/{tid}", response_model=TripView)
    async def trip(tid: SessionId, user: str = Depends(user_of)) -> TripView:
        # Asked before the events are read: a run that ends now is busy, and never without its end.
        busy = any(r.trip_id == tid for r in running.values())
        state = await need_trip(tid, user)
        query = "SELECT id, input, events FROM turns WHERE session_id = ? ORDER BY id"
        async with app.state.db.execute(query, (tid,)) as cur:
            runs = [
                {"run_id": row[0], "input": row[1], "events": json.loads(row[2])}
                async for row in cur
            ]
        return TripView(trip_id=tid, runs=runs, busy=busy, **state.model_dump(exclude={"pool"}))

    @app.patch("/v1/agent/trips/{tid}", response_model=TripView)
    async def edit(tid: SessionId, req: FieldRequest, user: str = Depends(user_of)) -> TripView:
        """Change or remove one field, with no model call. It stops a run that is busy."""
        await need_trip(tid, user)
        stop_runs(tid, user)
        async with turns_of(tid), transaction() as db:
            state = await need_trip(tid, user)
            try:
                state.trip = change(state.trip, req.field, req.value, app.state.travel.today())
            except Refused as e:
                raise _error(422, "refused", str(e)) from None
            state.asked = None
            await keep(db, tid, user, state)
        return TripView(trip_id=tid, **state.model_dump(exclude={"pool"}))

    @app.get("/v1/agent/sessions/{sid}", response_model=Session)
    async def session(sid: SessionId, user: str = Depends(user_of)) -> Session:
        return Session(session_id=sid, state=await need(sid, user))

    @app.delete("/v1/agent/sessions/{sid}", status_code=204)
    async def delete(sid: SessionId, user: str = Depends(user_of)) -> None:
        """Also 204 for a session that is already gone, so a request can be sent again, and for
        the session of another user, which stays."""
        stop_runs(sid, user)
        async with turns_of(sid):
            async with transaction():
                await forget("id = ? AND user = ?", sid, user)
            await wipe()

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

    async def login_on() -> None:
        if cfg.login == "off":
            raise _error(404, "login_off", "this agent has no accounts")

    @app.post("/v1/agent/login", status_code=204, dependencies=[Depends(login_on)])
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
        async with transaction() as db:
            await accounts.forget_old(db)
            key = await accounts.new_link(db, req.email)
        accounts.send(cfg.public_url.rstrip("/"), key)

    @app.post("/v1/agent/login/confirm", response_model=Account, dependencies=[Depends(login_on)])
    async def confirm_login(req: LinkRequest, response: Response) -> Account:
        """The link opens the page, and the page sends this when the user presses. So a program
        that opens each link of an email does not use it up."""
        async with transaction() as db:
            done = await accounts.use_link(db, req.token)
        if done is None:
            raise _error(401, "old_link", "This link is old or was used. Ask for a new one.")
        email, cookie = done
        response.set_cookie(
            accounts.COOKIE,
            cookie,
            max_age=accounts.LOGIN_DAYS * 24 * 3600,
            httponly=True,  # no script can read it
            samesite="strict",  # no other site can use it
            secure=cfg.public_url.startswith("https:"),
        )
        return Account(email=email)

    @app.post("/v1/agent/logout", status_code=204, dependencies=[Depends(login_on)])
    async def logout(request: Request, response: Response, user: str = Depends(user_of)) -> None:
        async with transaction() as db:
            await accounts.log_out(db, request.cookies[accounts.COOKIE])
        response.delete_cookie(accounts.COOKIE)

    @app.get("/v1/agent/me", response_model=Account, dependencies=[Depends(login_on)])
    async def me(user: str = Depends(user_of)) -> Account:
        return Account(email=await accounts.email_of(app.state.db, user))

    @app.delete("/v1/agent/me", status_code=204, dependencies=[Depends(login_on)])
    async def delete_me(response: Response, user: str = Depends(user_of)) -> None:
        """The account and all its trips, or nothing. The counts of today stay, with no address."""
        async with transaction() as db:
            await accounts.remove(db, user)
            await forget("user = ?", user)
        for run in running.values():  # it finds no trip to save, and ends
            if run.user == user:
                run.stop.set()
        await wipe()
        response.delete_cookie(accounts.COOKIE)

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
            "contact": cfg.contact_email,
            "keep_days": cfg.keep_days,
            "model": "ok" if not agent or await agent.gate.ready() else "down",
        }

    return app
