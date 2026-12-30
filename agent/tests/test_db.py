"""What only a database that many servers share must do. The rest of the API: test_api, test_trips
and test_accounts run on both databases."""

import asyncio
import json
import secrets
import stat
import time
import traceback
from pathlib import Path

import httpx
import psycopg
import pytest

from agent import answers
from agent.db import NUL, Postgres
from agent.tests.conftest import SERVER
from agent.tests.fixtures import rows
from agent.tests.test_accounts import log_in
from agent.tests.test_booking_routes import BOOKINGS, TICKET
from agent.tests.test_trips import FLIGHT, desk, run
from bench.goals.world import World
from deploy import backup

shared = pytest.mark.skipif(not SERVER, reason="needs a Postgres in TEST_DATABASE_URL")


@shared
def test_a_trip_of_one_server_is_there_on_another_and_after_a_restart(tmp_path):
    with desk(tmp_path) as one, desk(tmp_path) as two:
        assert one.get("/healthz").json()["database"] == "postgres"
        tid = run(one, FLIGHT)[0]["trip_id"]
        there = two.get(f"/v1/agent/trips/{tid}").json()
        assert there == one.get(f"/v1/agent/trips/{tid}").json() and there["plan"]
        plan = run(two, "Now the hotel", tid)[-1]["plan"]
        assert plan["hotel"]
    with desk(tmp_path) as three:
        assert three.get(f"/v1/agent/trips/{tid}").json()["plan"] == plan
        assert three.delete(f"/v1/agent/sessions/{tid}").status_code == 204
    for table in ("sessions", "turns", "facts"):
        assert rows(tmp_path, f"SELECT * FROM {table}") == [], table


@shared
async def test_many_servers_start_together_and_count_the_credits_as_one(tmp_path):
    """The free plan of HasData pays for all of them."""
    apps = [desk(tmp_path, hasdata_daily_credits=100).app for _ in range(4)]
    open_ = [app.router.lifespan_context(app) for app in apps]
    await asyncio.gather(*[server.__aenter__() for server in open_])
    paid = await asyncio.gather(*[app.state.spend(15) for app in apps * 5])
    assert paid.count(True) == 6 and rows(tmp_path, "SELECT n FROM used") == [(90,)]
    await asyncio.gather(*[server.__aexit__(None, None, None) for server in open_])


@shared
async def test_a_search_on_another_server_brings_no_deleted_account_back(tmp_path):
    world, asked, go = World(), asyncio.Event(), asyncio.Event()

    async def slow(request):
        if request.url.path.endswith("/google/hotels"):
            asked.set()
            await go.wait()
        return world.answer(request)

    def http(app):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        )

    one = desk(tmp_path, httpx.MockTransport(slow), login="email").app
    two = desk(tmp_path, login="email")
    with two:
        ann = log_in(two, "ann@example.com")
        async with one.router.lifespan_context(one), http(one) as client:
            body = {"message": FLIGHT + ", with a hotel"}
            search = asyncio.create_task(client.post("/v1/agent/runs", json=body, headers=ann))
            await asyncio.wait_for(asked.wait(), 5)
            gone = await asyncio.to_thread(two.delete, "/v1/agent/me", headers=ann)
            assert gone.status_code == 204
            go.set()
            assert "session_not_found" in (await search).text
    for table in ("users", "browsers", "sessions", "turns", "facts"):
        assert rows(tmp_path, f"SELECT * FROM {table}") == [], table


@shared
async def test_a_search_on_another_server_does_not_overwrite_a_newer_change(tmp_path):
    """Each server has locks of its own: only the database knows of the other one."""
    world, asked, go = World(), asyncio.Event(), asyncio.Event()

    async def slow(request):
        if request.url.path.endswith("/google/hotels"):
            asked.set()
            await go.wait()
        return world.answer(request)

    one, two = desk(tmp_path, httpx.MockTransport(slow)).app, desk(tmp_path)
    with two:
        tid = run(two, FLIGHT)[0]["trip_id"]
        transport = httpx.ASGITransport(app=one)
        async with (
            one.router.lifespan_context(one),
            httpx.AsyncClient(transport=transport, base_url="http://localhost") as client,
        ):
            body = {"message": "Now the hotel", "trip_id": tid}
            search = asyncio.create_task(client.post("/v1/agent/runs", json=body))
            await asyncio.wait_for(asked.wait(), 5)
            edit = {"json": {"field": "people", "value": 4}}
            newer = await asyncio.to_thread(two.patch, f"/v1/agent/trips/{tid}", **edit)
            assert newer.status_code == 200
            go.set()
            assert "trip_changed" in (await search).text
        assert two.get(f"/v1/agent/trips/{tid}").json()["trip"] == newer.json()["trip"]


TABLES = ("users", "sessions", "turns", "facts", "used", "bookings")


@shared
async def test_a_backup_brings_all_trips_back_and_no_login(tmp_path, database_url):
    folder = tmp_path / "backups"
    with desk(tmp_path, login="email", user_daily_messages=5) as client:
        ann = log_in(client, "ann@example.com")
        tid = run(client, FLIGHT, headers=ann)[0]["trip_id"]
        run(client, r"near a \\ or \\u0000 or 'गोवा'?", tid, headers=ann)
        assert client.post(BOOKINGS, json=TICKET, headers=ann).status_code == 201
        before = {t: rows(tmp_path, f"SELECT * FROM {t} ORDER BY 1, 2") for t in TABLES}
        assert all(before.values())
        file = await backup.save(database_url, folder)
        with pytest.raises(SystemExit, match="not empty"):  # never over trips that are there
            await backup.restore(database_url, file)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert ann["Cookie"].split("=")[1] not in file.read_text()
    for table in (*TABLES, "browsers", "links"):
        rows(tmp_path, f"DROP TABLE {table}")

    old = json.loads(file.read_text())
    del old["bookings"]  # a copy from before they were kept
    (tmp_path / "old.json").write_text(json.dumps(old))
    await backup.restore(database_url, tmp_path / "old.json")
    for table in TABLES:
        rows(tmp_path, f"DELETE FROM {table}")

    await backup.restore(database_url, file)
    assert {t: rows(tmp_path, f"SELECT * FROM {t} ORDER BY 1, 2") for t in TABLES} == before
    with desk(tmp_path, login="email") as client:
        assert client.get("/v1/agent/me", headers=ann).status_code == 401
        ann = log_in(client, "ann@example.com")
        assert client.get(f"/v1/agent/trips/{tid}", headers=ann).json()["plan"]
        assert run(client, "Now the hotel", tid, headers=ann)[-1]["plan"]["hotel"]  # new numbers


@shared
async def test_an_old_backup_goes_and_other_files_stay(tmp_path, database_url):
    with desk(tmp_path):
        old, other = tmp_path / "bookingdesk-2020-01-01T000000.json", tmp_path / "notes.json"
        for file in (old, other):
            file.write_text("{}")
        new = await backup.save(database_url, tmp_path)
    assert new.exists() and other.exists() and not old.exists()


@shared
def test_another_login_reads_no_row_after_the_last_step_of_supabase_sql(tmp_path, database_url):
    """Row level security: a second lock, for the day on which somebody gives too many rights."""
    sql = Path("deploy/supabase.sql").read_text()
    step = sql[sql.index("do $$") : sql.index("end $$;") + len("end $$;")]
    with desk(tmp_path) as client, psycopg.connect(database_url) as server:
        schema = server.execute("SELECT current_schema()").fetchone()[0]
        tid = run(client, FLIGHT)[0]["trip_id"]
        server.execute(step.replace("'desk'", f"'{schema}'").replace("desk.%I", f"{schema}.%I"))
        server.execute("CREATE ROLE stranger")
        server.execute(f"GRANT USAGE ON SCHEMA {schema} TO stranger")
        server.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO stranger")
        server.execute("SET ROLE stranger")
        for table in (*TABLES, "browsers", "links", "answers"):
            assert server.execute(f"SELECT * FROM {table}").fetchall() == [], table
        server.rollback()
        assert client.get(f"/v1/agent/trips/{tid}").json()["plan"]  # the owner still reads all


@shared
async def test_a_save_that_ends_in_the_middle_leaves_nothing_and_holds_nobody_up(database_url):
    db = Postgres(database_url)
    async with db.transaction() as one:
        await one.execute("CREATE TABLE t (n INTEGER)")

    async def leaves():
        async with db.transaction() as one:
            await one.execute("INSERT INTO t VALUES (?)", (1,))
            await asyncio.sleep(60)

    task = asyncio.create_task(leaves())
    await asyncio.sleep(0.2)
    task.cancel()
    async with asyncio.timeout(5), db.transaction() as one:
        assert await one.execute("SELECT * FROM t") == []


@shared
def test_the_schema_that_supabase_shows_to_the_internet_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", SERVER)  # the login of the dashboard: schema public
    with pytest.raises(RuntimeError, match="supabase.sql"), desk(tmp_path):
        pass
    with psycopg.connect(SERVER) as server:
        assert server.execute("SELECT to_regclass('public.sessions')").fetchone() == (None,)


def test_a_database_that_does_not_answer_stops_the_start_and_hides_the_password(
    tmp_path, monkeypatch, capfd
):
    monkeypatch.setenv("DATABASE_URL", "postgresql://desk:hush-hush@127.0.0.1:1/postgres")
    with pytest.raises(psycopg.OperationalError) as e, desk(tmp_path):
        pass
    assert "hush-hush" not in f"{e.value!r}{capfd.readouterr()}"


async def test_a_log_that_prints_variables_does_not_print_the_password():
    with pytest.raises(psycopg.OperationalError) as e:
        await Postgres("postgresql://desk:hush-hush@127.0.0.1:1/postgres").execute("SELECT 1")
    of_the_app = e.value.__traceback__.tb_next  # this test itself has the password
    steps = [step.f_locals for step, _ in traceback.walk_tb(of_the_app)]
    assert len(steps) == 2 and "hush-hush" not in str(steps)
    assert e.value.__suppress_context__


async def test_the_credits_of_a_month_have_a_limit_of_their_own(tmp_path):
    app = desk(tmp_path, hasdata_daily_credits=100, hasdata_monthly_credits=40).app
    async with app.router.lifespan_context(app):
        assert [await app.state.spend(15) for _ in range(3)] == [True, True, False]
        assert await app.state.spend(10)  # a refused search counted nothing


async def test_a_paid_search_with_a_long_token_is_kept_and_a_newer_answer_takes_its_place(tmp_path):
    """An index of Postgres takes 2,704 bytes, and a token of Google can be longer."""
    app = desk(tmp_path).app
    search, now = f"flights?bookingtoken={secrets.token_hex(5000)}", time.time()
    async with app.router.lifespan_context(app):
        for price in (100, 200):
            body = {"fetched_at": now, "name": "गोवा", "price": price}
            async with app.state.db.transaction() as db:
                await answers.save(db, search, body)
        assert await answers.load(app.state.db, search, now) == body
        assert await answers.load(app.state.db, search, now + 31 * 60) is None
        assert await answers.load(app.state.db, search + "x", now) is None


def test_a_server_on_the_internet_must_prove_its_name():
    far = "postgresql://desk:x@aws-1-ap-south-1.pooler.supabase.com:6543/postgres"
    assert "sslmode=verify-full" in Postgres(far).address
    assert Postgres(f"{far}?sslmode=require").address == f"{far}?sslmode=require"
    assert "sslmode" not in Postgres("postgresql://desk@127.0.0.1/postgres").address


def test_a_message_with_a_character_that_postgres_refuses_is_saved(tmp_path):
    with desk(tmp_path) as client:
        tid = run(client, FLIGHT + " \0 \\u0000")[0]["trip_id"]
        assert [t["trip_id"] for t in client.get("/v1/agent/trips").json()["trips"]] == [tid]


@pytest.mark.parametrize("text", ["a\0b", "a\\", "\\\0", "\\u0000", "\\\\u0000", '"\\"'])
def test_json_stays_json_without_that_character(text):
    clean = NUL.sub(lambda m: m[1] or "", json.dumps({"t": text}))
    assert json.loads(clean) == {"t": text.replace("\0", "")}
