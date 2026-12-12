from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import Database
from app.main import create_app
from app.models import Base
from app.seed import demo_user_id, seed_reference_data

STUB_HEADER = "X-Stub-User"

#: Point this at a server-backed database (PostgreSQL 16 in this order) to run
#: the very same suite on the target engine. Left unset, the suite keeps its
#: original in-memory SQLite behaviour.
TEST_DATABASE_URL_ENV = "SOP_TEST_DATABASE_URL"

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Tables truncated between tests in server mode. `alembic_version` is absent on
#: purpose: the schema is built once by the migration and must stay at head for
#: the whole run.
DATA_TABLES = ("sop_step", "sop_template", "iam_user_stub", "iam_role_dictionary")


def resolved_database_url() -> str:
    return (
        os.environ.get(TEST_DATABASE_URL_ENV)
        or os.environ.get("DATABASE_URL")
        or "sqlite+pysqlite:///:memory:"
    )


def run_migrations(url: str) -> None:
    """Build the server schema through Alembic, never `Base.metadata.create_all`.

    PostgreSQL 16 is the order's target database, and the seq resequencing the
    step order depends on is enforced by a *partial* unique index
    (`uq_sop_step_template_seq_active`, `postgresql_where="deleted_at IS NULL"`)
    that only the migration creates. Building tables with `create_all` would
    silently test a different index, so server runs always start with
    `alembic upgrade head`.
    """
    from alembic import command
    from alembic.config import Config

    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    # migrations/env.py resolves the URL from DATABASE_URL, so the connection
    # string travels through the environment instead of the repository.
    os.environ["DATABASE_URL"] = url
    command.upgrade(config, "head")


def truncate_data(database: Database) -> None:
    """Empty every data table between tests, restarting identities."""
    statement = "TRUNCATE TABLE " + ", ".join(DATA_TABLES) + " RESTART IDENTITY CASCADE"
    with database.engine.begin() as connection:
        connection.execute(text(statement))


@pytest.fixture(scope="session")
def _shared_database() -> Iterator[Database]:
    """One database for the whole session.

    Re-creating a TestClient per test leaks one asyncio socketpair each time on
    Windows and eventually trips WinError 10055, so the HTTP client and the
    engine live at session scope and every test resets the data instead.

    In-memory SQLite (the default) keeps its original behaviour: the schema is
    dropped and re-created for every test. A server-backed URL is migrated once
    with `alembic upgrade head` and then truncated per test, so the PostgreSQL
    partial unique index the order ships is the one under test.
    """
    url = resolved_database_url()
    db = Database(url)
    if db.dialect != "sqlite":
        run_migrations(url)
    yield db
    db.engine.dispose()


@pytest.fixture()
def database(_shared_database: Database) -> Database:
    if _shared_database.dialect == "sqlite":
        Base.metadata.drop_all(_shared_database.engine)
        Base.metadata.create_all(_shared_database.engine)
    else:
        truncate_data(_shared_database)
    with _shared_database.session() as session:
        seed_reference_data(session)
    return _shared_database


@pytest.fixture(scope="session")
def app(_shared_database: Database):
    return create_app(db=_shared_database, seed=False)


@pytest.fixture(scope="session")
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


class Api:
    """Small test client bound to one stub identity."""

    def __init__(self, client: TestClient, user_id: uuid.UUID) -> None:
        self.client = client
        self.user_id = user_id
        self.headers = {STUB_HEADER: str(user_id)}

    def get(self, url: str, **kwargs: Any):
        return self.client.get(url, headers=self.headers, **kwargs)

    def post(self, url: str, json: Any = None, **kwargs: Any):
        return self.client.post(url, headers=self.headers, json=json, **kwargs)

    def patch(self, url: str, json: Any = None, **kwargs: Any):
        return self.client.patch(url, headers=self.headers, json=json, **kwargs)

    def put(self, url: str, json: Any = None, **kwargs: Any):
        return self.client.put(url, headers=self.headers, json=json, **kwargs)

    def delete(self, url: str, **kwargs: Any):
        return self.client.delete(url, headers=self.headers, **kwargs)


@pytest.fixture()
def api(client: TestClient) -> Callable[[Any], Api]:
    def _factory(key: Any) -> Api:
        user_id = key if isinstance(key, uuid.UUID) else demo_user_id(str(key))
        return Api(client, user_id)

    return _factory


@pytest.fixture()
def anonymous(client: TestClient) -> TestClient:
    return client
