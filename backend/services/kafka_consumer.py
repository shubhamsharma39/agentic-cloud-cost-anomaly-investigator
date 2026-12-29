"""Optional Kafka ingestion. Runs only when KAFKA_BOOTSTRAP_SERVERS is set."""

import asyncio
import logging

from aiokafka import AIOKafkaConsumer
from pydantic import ValidationError

from backend.config import Settings
from backend.domain import PaymentEvent
from backend.services.operations import Operations
from backend.services.telemetry import EVENTS_REJECTED

logger = logging.getLogger(__name__)

_RETRY_SECONDS = 5


async def consume_forever(settings: Settings, operations: Operations) -> None:
    """Consume until cancelled, reconnecting after any failure."""
    while True:
        try:
            await _consume(settings, operations)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Kafka consumer stopped. Reconnecting in %d s", _RETRY_SECONDS)
            await asyncio.sleep(_RETRY_SECONDS)


async def _consume(settings: Settings, operations: Operations) -> None:
    consumer = AIOKafkaConsumer(
        settings.kafka_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.kafka_group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )
    try:
        await consumer.start()
        logger.info("Consuming %s from %s", settings.kafka_topic, settings.kafka_bootstrap_servers)
        while True:
            batches = await consumer.getmany(timeout_ms=1000, max_records=500)
            messages = [message for batch in batches.values() for message in batch]
            if not messages:
                continue
            # Commit only after storing. A crash in between replays the batch, and replays are ignored.
            await operations.ingest(parse_messages(m.value for m in messages), source="kafka")
            await consumer.commit()
    finally:
        await consumer.stop()


def parse_messages(values) -> list[PaymentEvent]:
    """Keep valid events. One malformed message must not block the stream."""
    events = []
    for value in values:
        try:
            events.append(PaymentEvent.model_validate_json(value or b""))
        except ValidationError as error:
            EVENTS_REJECTED.inc()
            logger.warning("Skipped an invalid stream message: %s", error.errors(include_input=False, include_url=False))
    return events
