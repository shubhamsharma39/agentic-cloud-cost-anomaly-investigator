"""Shared fixtures. Tests use a temporary SQLite file and in-memory locks, and never reach the internet.

Set TEST_DATABASE_URL and TEST_REDIS_URL to run the same tests on PostgreSQL and Redis. Each use creates its own
database on that server and drops it afterwards, so existing databases are never touched.
"""

import asyncio
import os
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import pytest
from fastapi import FastAPI
from sqlalchemy import make_url

from backend.assessment import Assessment, assess
from backend.auth.access import signed_in
from backend.auth.users import Role, User
from backend.config import PROJECT_ROOT, Settings
from backend.domain import Case, EventType, PaymentEvent, Service
from backend.safety.policy import RecoveryPolicy
from data.synthetic.generator import SyntheticGenerator

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

_SERVICES = {
    "PAYMENT": Service.PAYMENT,
    "RETRY": Service.RETRY,
    "PROCESSOR": Service.PROCESSOR,
    "BATCH": Service.BATCH,
    "DB": Service.DATABASE,
    "LEDGER": Service.LEDGER,
    "SETTLEMENT": Service.SETTLEMENT,
    "POLICY": Service.POLICY,
}


def sign_in_as(app: FastAPI, name: str = "Asha") -> None:
    """Skip the sign-in for tests about other things. This person holds every role between them."""
    user = User(provider="test", subject="s1", name=name, roles=[Role.ADMIN, Role.AUDITOR])
    app.dependency_overrides[signed_in] = lambda: user


class EventLog:
    """Writes a small event log for one test. `at` counts seconds from an hour before NOW."""

    def __init__(self) -> None:
        self.events: list[PaymentEvent] = []

    def add(self, kind: str, at: float = 0, **fields) -> PaymentEvent:
        event = PaymentEvent(
            event_id=f"e{len(self.events) + 1}",
            timestamp=NOW - timedelta(hours=1) + timedelta(seconds=at),
            service=_SERVICES[kind.split("_")[0]],
            event_type=EventType(kind),
            synthetic=True,
            **fields,
        )
        self.events.append(event)
        return event

    def start(self, txn: str = "T1", at: float = 0, *, key: str | None = "k1", trace: str = "tr1", **fields) -> None:
        fields = {"amount_minor": 50_000, "currency": "INR", "attempt": 1, **fields}
        self.add("PAYMENT_INITIATED", at, transaction_id=txn, trace_id=trace, idempotency_key=key, **fields)


@contextmanager
def empty_database(directory: Path) -> Iterator[str]:
    server = os.environ.get("TEST_DATABASE_URL")
    if not server:
        yield f"sqlite+aiosqlite:///{(directory / 'test.db').as_posix()}"
        return

    async def run(statement: str) -> None:
        connection = await asyncpg.connect(server)
        try:
            await connection.execute(statement)
        finally:
            await connection.close()

    name = f"test_{uuid.uuid4().hex}"
    asyncio.run(run(f"CREATE DATABASE {name}"))
    try:
        yield make_url(server).set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(run(f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.fixture
def database_url(tmp_path: Path) -> Iterator[str]:
    with empty_database(tmp_path) as url:
        yield Settings(_env_file=None, database_url=url).database_url


@pytest.fixture(scope="module")
def app_settings(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Settings]:
    with empty_database(tmp_path_factory.mktemp("db")) as url:
        yield Settings(_env_file=None, database_url=url, redis_url=os.environ.get("TEST_REDIS_URL"))


@pytest.fixture
def log() -> EventLog:
    return EventLog()


@pytest.fixture(scope="session")
def policy() -> RecoveryPolicy:
    return RecoveryPolicy.load(PROJECT_ROOT / "data" / "policies" / "recovery_policy.json")


@pytest.fixture
def assess_one(policy: RecoveryPolicy) -> Callable[[EventLog], Case]:
    """Assess a log that should contain exactly one payment."""

    def run(log: EventLog, now: datetime = NOW) -> Case:
        [case] = assess(log.events, policy, now).cases
        return case

    return run


@pytest.fixture(scope="session")
def dataset() -> list[PaymentEvent]:
    return SyntheticGenerator(seed=42, anchor=NOW).generate()


@pytest.fixture(scope="session")
def assessed(dataset: list[PaymentEvent], policy: RecoveryPolicy) -> Assessment:
    return assess(dataset, policy, NOW)
