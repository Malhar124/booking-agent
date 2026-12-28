"""Each test has a database of its own: a file, or a schema of the Postgres in TEST_DATABASE_URL."""

import os
import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

SERVER = os.environ.get("TEST_DATABASE_URL", "")


@pytest.fixture(autouse=True)
def database_url(monkeypatch):
    """Also with no Postgres: a DATABASE_URL of the shell must not get the rows of a test."""
    if not SERVER:
        monkeypatch.setenv("DATABASE_URL", "")
        yield ""
        return
    schema = f"test_{uuid.uuid4().hex}"
    url = make_conninfo(SERVER, options=f"-csearch_path={schema}")
    with psycopg.connect(SERVER, autocommit=True) as server:
        server.execute(f"CREATE SCHEMA {schema}")
        monkeypatch.setenv("DATABASE_URL", url)
        yield url
        server.execute(f"DROP SCHEMA {schema} CASCADE")
