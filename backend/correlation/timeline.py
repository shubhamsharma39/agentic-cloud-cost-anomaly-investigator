"""Turns correlated events into a readable, ordered timeline."""

from collections.abc import Iterable

from backend.correlation.engine import INFRASTRUCTURE_EVENTS, chronological
from backend.domain import EventType as E
from backend.domain import PaymentEvent, TimelineEntry

_TITLES: dict[E, tuple[str, str]] = {
    E.PAYMENT_INITIATED: ("Payment initiated", "neutral"),
    E.PAYMENT_TIMEOUT: ("Payment service timed out", "warning"),
    E.PAYMENT_COMPLETED: ("Payment completed", "good"),
    E.PAYMENT_FAILED: ("Payment failed", "critical"),
    E.RETRY_ATTEMPTED: ("Retry attempted", "warning"),
    E.PROCESSOR_REQUEST_SENT: ("Request sent to processor", "neutral"),
    E.PROCESSOR_ACCEPTED: ("Processor accepted", "good"),
    E.PROCESSOR_REJECTED: ("Processor rejected", "critical"),
    E.PROCESSOR_UNREACHABLE: ("Processor unreachable", "critical"),
    E.PROCESSOR_OUTAGE_STARTED: ("Gateway outage started", "critical"),
    E.PROCESSOR_OUTAGE_ENDED: ("Gateway recovered", "good"),
    E.BATCH_STARTED: ("Batch started", "neutral"),
    E.BATCH_ITEM_FAILED: ("Batch item failed", "critical"),
    E.BATCH_WORKER_CRASHED: ("Batch worker crashed", "critical"),
    E.BATCH_WORKER_RECOVERED: ("Batch worker recovered", "good"),
    E.BATCH_FINISHED: ("Batch finished", "neutral"),
    E.DB_CONNECTION_ERROR: ("Database connection error", "critical"),
    E.DB_POOL_EXHAUSTED: ("Database pool exhausted", "critical"),
    E.DB_POOL_RECOVERED: ("Database pool recovered", "good"),
    E.LEDGER_POSTED: ("Ledger posted", "good"),
    E.LEDGER_POST_FAILED: ("Ledger posting failed", "critical"),
    E.SETTLEMENT_PENDING: ("Settlement pending", "neutral"),
    E.SETTLEMENT_SETTLED: ("Settled", "good"),
    E.POLICY_RECORDED: ("Retry policy recorded", "neutral"),
}


def reconstruct(events: Iterable[PaymentEvent], context: Iterable[PaymentEvent] = ()) -> list[TimelineEntry]:
    """Order a payment's events, with infrastructure events interleaved as context.

    Offsets count from the payment's own first event, so context before it is negative.
    """
    own = chronological(events)
    if not own:
        return []
    origin = own[0].timestamp
    entries = []
    for event in chronological([*own, *context]):
        title, tone = _TITLES[event.event_type]
        entries.append(
            TimelineEntry(
                event_id=event.event_id,
                timestamp=event.timestamp,
                offset_ms=round((event.timestamp - origin).total_seconds() * 1000),
                service=event.service,
                event_type=event.event_type,
                title=title,
                detail=event.message,
                tone=tone,
                context=event.event_type in INFRASTRUCTURE_EVENTS,
            )
        )
    return entries
