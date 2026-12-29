"""Joins events from different services into one transaction.

Services log different identifiers, so no single key covers a payment. Events that share a
transaction ID, trace ID, idempotency key, or processor reference are merged transitively with a
union-find. Batch IDs and timestamps are too broad to merge on; they only attach context.
"""

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from datetime import timedelta

from backend.domain import CorrelatedTransaction, CorrelationLink, EventType, PaymentEvent

STRONG_KEYS = ("transaction_id", "idempotency_key", "trace_id", "processor_ref")

#: Events about shared infrastructure. They never belong to a single payment.
INFRASTRUCTURE_EVENTS = frozenset(
    {
        EventType.PROCESSOR_OUTAGE_STARTED,
        EventType.PROCESSOR_OUTAGE_ENDED,
        EventType.DB_POOL_EXHAUSTED,
        EventType.DB_POOL_RECOVERED,
        EventType.BATCH_WORKER_CRASHED,
        EventType.BATCH_WORKER_RECOVERED,
        EventType.BATCH_STARTED,
        EventType.BATCH_FINISHED,
    }
)

#: Events that show money moved.
_CHARGE_EVENTS = frozenset(
    {EventType.PROCESSOR_ACCEPTED, EventType.LEDGER_POSTED, EventType.SETTLEMENT_PENDING, EventType.SETTLEMENT_SETTLED}
)

#: When clocks agree to the millisecond, fall back to the order these things must happen in.
_CAUSAL_ORDER = {
    EventType.PAYMENT_INITIATED: 0,
    EventType.RETRY_ATTEMPTED: 1,
    EventType.PROCESSOR_REQUEST_SENT: 2,
    EventType.PROCESSOR_UNREACHABLE: 3,
    EventType.PROCESSOR_ACCEPTED: 3,
    EventType.PROCESSOR_REJECTED: 3,
    EventType.DB_CONNECTION_ERROR: 4,
    EventType.LEDGER_POSTED: 5,
    EventType.LEDGER_POST_FAILED: 5,
}


def chronological(events: Iterable[PaymentEvent]) -> list[PaymentEvent]:
    return sorted(events, key=lambda e: (e.timestamp, _CAUSAL_ORDER.get(e.event_type, 9), e.event_id))


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, item: int) -> int:
        while self._parent[item] != item:
            self._parent[item] = self._parent[self._parent[item]]
            item = self._parent[item]
        return item

    def union(self, a: int, b: int) -> None:
        self._parent[self.find(a)] = self.find(b)


def correlate(events: Iterable[PaymentEvent]) -> list[CorrelatedTransaction]:
    """Group transaction events, oldest transaction first. Infrastructure events are left out."""
    ordered = chronological(e for e in events if e.event_type not in INFRASTRUCTURE_EVENTS)
    index = _index_by_key(ordered)

    groups = _UnionFind(len(ordered))
    for (key, _), members in index.items():
        if _is_shared_across_payments(key, [ordered[i] for i in members]):
            continue
        for member in members[1:]:
            groups.union(members[0], member)

    by_root: dict[int, list[PaymentEvent]] = defaultdict(list)
    for position, event in enumerate(ordered):
        by_root[groups.find(position)].append(event)
    return sorted((_build(group) for group in by_root.values()), key=lambda t: (t.events[0].timestamp, t.case_id))


def flag_suspected_duplicates(
    transactions: Iterable[CorrelatedTransaction], window: timedelta
) -> dict[str, list[str]]:
    """Find separate payments that look like one purchase.

    Same merchant, customer, currency and amount within the window, but different idempotency keys:
    the client probably retried without reusing its key.
    """
    by_fingerprint: dict[tuple, list[CorrelatedTransaction]] = defaultdict(list)
    for transaction in transactions:
        initiated = next((e for e in transaction.events if e.event_type is EventType.PAYMENT_INITIATED), None)
        if initiated and initiated.customer_id and initiated.merchant_id and initiated.amount_minor is not None:
            fingerprint = (initiated.merchant_id, initiated.customer_id, initiated.currency, initiated.amount_minor)
            by_fingerprint[fingerprint].append(transaction)

    suspects: dict[str, list[str]] = defaultdict(list)
    for candidates in by_fingerprint.values():
        for position, first in enumerate(candidates):
            for second in candidates[position + 1 :]:
                if abs(second.events[0].timestamp - first.events[0].timestamp) <= window:
                    suspects[first.case_id].append(second.case_id)
                    suspects[second.case_id].append(first.case_id)
    return dict(suspects)


def flag_unclaimed_charges(transactions: Iterable[CorrelatedTransaction], window: timedelta) -> dict[str, list[str]]:
    """Find charges that belong to no known payment but match one that looks uncharged.

    When the log lines that would link a charge to its payment are lost, the charge is left on its own.
    The payment then looks safe to retry although the customer has already paid.
    """
    transactions = list(transactions)
    unclaimed = [
        (transaction.case_id, event)
        for transaction in transactions
        if not transaction.transaction_ids
        for event in transaction.events
        if event.event_type in _CHARGE_EVENTS and event.amount_minor is not None
    ]
    matches: dict[str, list[str]] = {}
    for transaction in transactions if unclaimed else []:
        if not transaction.transaction_ids or any(e.event_type in _CHARGE_EVENTS for e in transaction.events):
            continue
        priced = next((e for e in transaction.events if e.amount_minor is not None), None)
        # Without an amount to compare, any unclaimed charge at the right time could be this payment's.
        found = {
            case_id
            for case_id, charge in unclaimed
            if timedelta() <= charge.timestamp - transaction.events[0].timestamp <= window
            and (priced is None or (charge.amount_minor, charge.currency) == (priced.amount_minor, priced.currency))
        }
        if found:
            matches[transaction.case_id] = sorted(found)
    return matches


def _index_by_key(events: list[PaymentEvent]) -> dict[tuple[str, str], list[int]]:
    index: dict[tuple[str, str], list[int]] = defaultdict(list)
    for position, event in enumerate(events):
        for key in STRONG_KEYS:
            if value := getattr(event, key):
                index[key, value].append(position)
    return index


def _is_shared_across_payments(key: str, events: list[PaymentEvent]) -> bool:
    """Detect a trace or reference that covers several payments, such as one trace per batch.

    Merging on it would fuse unrelated payments into one case.
    """
    if key not in ("trace_id", "processor_ref"):
        return False
    return (
        len({e.transaction_id for e in events if e.transaction_id}) > 1
        and len({e.idempotency_key for e in events if e.idempotency_key}) != 1
    )


def _build(events: list[PaymentEvent]) -> CorrelatedTransaction:
    transaction_ids = list(dict.fromkeys(e.transaction_id for e in events if e.transaction_id))
    return CorrelatedTransaction(
        case_id=transaction_ids[0] if transaction_ids else _orphan_id(events),
        transaction_ids=transaction_ids,
        events=events,
        links=_links(events),
        batch_id=_first(events, "batch_id"),
        merchant_id=_first(events, "merchant_id"),
        customer_id=_first(events, "customer_id"),
    )


def _links(events: list[PaymentEvent]) -> list[CorrelationLink]:
    links = []
    for (key, value), members in _index_by_key(events).items():
        if len(members) > 1:
            linked = [events[i] for i in members]
            links.append(
                CorrelationLink(
                    key=key,
                    value=value,
                    event_ids=[e.event_id for e in linked],
                    services=list(dict.fromkeys(e.service for e in linked)),
                )
            )
    return sorted(links, key=lambda link: STRONG_KEYS.index(link.key))


def _orphan_id(events: list[PaymentEvent]) -> str:
    """A stable ID for events that never mention a transaction, such as an unmatched settlement."""
    anchor = next((getattr(e, k) for e in events for k in reversed(STRONG_KEYS) if getattr(e, k)), events[0].event_id)
    return "ORPHAN-" + hashlib.sha256(anchor.encode()).hexdigest()[:10].upper()


def _first(events: list[PaymentEvent], attribute: str) -> str | None:
    return next((value for e in events if (value := getattr(e, attribute))), None)
