import asyncio
import json
import os
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from backend.agents.tools import MemorySource
from backend.assessment import assess
from backend.config import PROJECT_ROOT, Settings
from backend.domain import PaymentEvent
from backend.services.coordination import Busy, create_coordinator
from backend.services.database import create_engine, create_tables
from backend.services.kafka_consumer import parse_messages
from backend.services.repository import Repository
from data.synthetic.generator import SyntheticGenerator
from tests.conftest import NOW


def test_plain_postgres_urls_get_the_async_driver():
    settings = Settings(_env_file=None, database_url="postgresql://u:p@h/d", gemini_api_key=" ")
    assert settings.database_url == "postgresql+asyncpg://u:p@h/d"
    assert settings.gemini_api_key is None


def test_bad_stream_messages_are_skipped():
    good = json.dumps(
        {"event_id": "x1", "timestamp": NOW.isoformat(), "service": "payment-service",
         "event_type": "PAYMENT_INITIATED", "synthetic": True}
    ).encode()
    assert [e.event_id for e in parse_messages([b"{", None, good])] == ["x1"]


async def test_lock_is_exclusive_and_released():
    coordinator, key = create_coordinator(os.environ.get("TEST_REDIS_URL")), uuid.uuid4().hex
    async with coordinator.lock(key, ttl=5):
        with pytest.raises(Busy):
            async with coordinator.lock(key, ttl=5):
                pass
        with pytest.raises(Busy):
            async with coordinator.lock(key, ttl=5, wait=0.05):
                pass
    async with asyncio.timeout(1):
        async with coordinator.lock(key, ttl=5):
            pass
    await coordinator.close()


async def test_cached_values_come_back_until_dropped():
    coordinator, key = create_coordinator(os.environ.get("TEST_REDIS_URL")), uuid.uuid4().hex
    assert await coordinator.get(key) is None
    await coordinator.put(key, {"amount": "₹5,000"}, ttl=5)
    assert await coordinator.get(key) == {"amount": "₹5,000"}
    await coordinator.drop(key)
    assert await coordinator.get(key) is None
    await coordinator.close()


def test_generator_is_deterministic_and_never_writes_the_future():
    first, second = (SyntheticGenerator(seed=3, anchor=NOW).generate() for _ in range(2))
    assert first == second
    assert max(event.timestamp for event in first) <= NOW
    assert len({event.event_id for event in first}) == len(first)


def test_published_event_schema_is_current():
    published = json.loads((PROJECT_ROOT / "data/schemas/payment_event.schema.json").read_text(encoding="utf-8"))
    assert published == PaymentEvent.model_json_schema(), "Regenerate it: see docs/architecture.md"


async def test_an_older_read_model_is_replaced_and_events_are_kept(database_url):
    engine = create_engine(database_url)
    await create_tables(engine)
    repository = Repository(engine)
    await repository.add_events(SyntheticGenerator(seed=3, anchor=NOW).generate("batch"))
    async with engine.begin() as connection:
        await connection.execute(text("DROP TABLE cases"))
        await connection.execute(text("CREATE TABLE cases (case_id VARCHAR PRIMARY KEY, status VARCHAR)"))
    await create_tables(engine)
    assert await repository.case_facts() == []
    assert await repository.count_events() > 100
    await engine.dispose()


async def test_database_lookups_match_the_in_memory_ones(database_url, policy):
    """Evaluation reads from memory and the live app from the database, so both must see the same evidence."""
    events = SyntheticGenerator(seed=3, anchor=NOW).generate("batch")
    result = assess(events, policy, NOW)
    engine = create_engine(database_url)
    await create_tables(engine)
    stored, memory = Repository(engine), MemorySource(events, result.cases, result.incidents)
    await stored.add_events(events)
    window = (NOW - timedelta(minutes=95), NOW - timedelta(minutes=90))

    def ids(found):
        return {event.event_id for event in found}

    reference = result.cases[0].snapshot.accepted_refs[0]
    assert ids(await stored.events_with_identifier(reference)) == ids(await memory.events_with_identifier(reference)) != set()
    assert ids(await stored.resource_events(*window)) == ids(await memory.resource_events(*window)) != set()
    assert ids(await stored.batch_log("BATCH-001")) == ids(await memory.batch_log("BATCH-001")) != set()
    assert ids(await stored.infrastructure_events(*window)) == ids(await memory.infrastructure_events(*window)) != set()
    await engine.dispose()
