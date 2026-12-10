from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import create_app
from app.models import Base
from app.seed import demo_user_id, seed_reference_data

STUB_HEADER = "X-Stub-User"


@pytest.fixture(scope="session")
def _shared_database() -> Iterator[Database]:
    """One in-memory database for the whole session.

    Re-creating a TestClient per test leaks one asyncio socketpair each time on
    Windows and eventually trips WinError 10055, so the HTTP client and the
    engine live at session scope and every test resets the schema instead.
    """
    db = Database("sqlite+pysqlite:///:memory:")
    yield db
    db.engine.dispose()


@pytest.fixture()
def database(_shared_database: Database) -> Database:
    Base.metadata.drop_all(_shared_database.engine)
    Base.metadata.create_all(_shared_database.engine)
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

