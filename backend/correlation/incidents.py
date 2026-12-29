"""Finds shared failures, so 50 payments broken by one outage are one investigation."""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from backend.correlation.engine import chronological
from backend.domain import (
    CorrelatedTransaction,
    EventType,
    Incident,
    IncidentKind,
    PaymentEvent,
)


@dataclass(frozen=True)
class _Signature:
    kind: IncidentKind
    recovery: EventType
    #: Transaction events that show a payment was hit by this kind of incident.
    symptoms: frozenset[EventType]
    title: str


_SIGNATURES = {
    EventType.DB_POOL_EXHAUSTED: _Signature(
        IncidentKind.DB_POOL_EXHAUSTION, EventType.DB_POOL_RECOVERED,
        frozenset({EventType.DB_CONNECTION_ERROR, EventType.LEDGER_POST_FAILED}), "Database connection pool exhausted",
    ),
    EventType.PROCESSOR_OUTAGE_STARTED: _Signature(
        IncidentKind.GATEWAY_OUTAGE, EventType.PROCESSOR_OUTAGE_ENDED,
        frozenset({EventType.PROCESSOR_UNREACHABLE}), "Payment gateway outage",
    ),
    EventType.BATCH_WORKER_CRASHED: _Signature(
        IncidentKind.BATCH_WORKER_CRASH, EventType.BATCH_WORKER_RECOVERED,
        frozenset({EventType.BATCH_ITEM_FAILED}), "Batch worker crashed",
    ),
}

_FAILURE_EVENTS = frozenset(
    {
        EventType.PROCESSOR_UNREACHABLE,
        EventType.BATCH_ITEM_FAILED,
        EventType.DB_CONNECTION_ERROR,
        EventType.LEDGER_POST_FAILED,
    }
)

#: Symptoms can be logged just before or after the infrastructure event itself.
_WINDOW_SLACK = timedelta(seconds=60)


def detect_incidents(
    transactions: list[CorrelatedTransaction],
    infrastructure: list[PaymentEvent],
    *,
    shared_failure_minimum: int,
    shared_failure_window: timedelta,
) -> list[Incident]:
    """Each payment joins at most one incident: a known outage first, otherwise a shared failure."""
    failures = [
        (event, transaction)
        for transaction in transactions
        for event in transaction.events
        if event.event_type in _FAILURE_EVENTS and event.resource
    ]
    incidents: list[Incident] = []
    claimed: set[str] = set()

    for start, end in _outage_windows(infrastructure):
        signature = _SIGNATURES[start.event_type]
        until = end.timestamp + _WINDOW_SLACK if end else None
        hits = [
            (event, transaction)
            for event, transaction in failures
            if transaction.case_id not in claimed
            and event.resource == start.resource
            and event.event_type in signature.symptoms
            and event.timestamp >= start.timestamp - _WINDOW_SLACK
            and (until is None or event.timestamp <= until)
        ]
        incident = _incident(
            signature.kind, signature.title, start.resource or "unknown", start.timestamp,
            end.timestamp if end else None, hits, [start, *([end] if end else [])],
        )
        incidents.append(incident)
        claimed.update(incident.case_ids)

    unexplained = [(e, t) for e, t in failures if t.case_id not in claimed]
    incidents.extend(_shared_failures(unexplained, shared_failure_minimum, shared_failure_window))
    return sorted(incidents, key=lambda i: i.started_at, reverse=True)


def _outage_windows(infrastructure: list[PaymentEvent]) -> list[tuple[PaymentEvent, PaymentEvent | None]]:
    """Pair each outage start with the next recovery of the same resource."""
    windows: list[tuple[PaymentEvent, PaymentEvent | None]] = []
    open_starts: dict[tuple[str | None, EventType], PaymentEvent] = {}
    for event in chronological(infrastructure):
        if signature := _SIGNATURES.get(event.event_type):
            # A repeated alert for an outage that is already open is the same outage.
            open_starts.setdefault((event.resource, signature.recovery), event)
        elif start := open_starts.pop((event.resource, event.event_type), None):
            windows.append((start, event))
    windows.extend((start, None) for start in open_starts.values())
    return sorted(windows, key=lambda window: window[0].timestamp)


def _shared_failures(
    failures: list[tuple[PaymentEvent, CorrelatedTransaction]], minimum: int, window: timedelta
) -> list[Incident]:
    groups: dict[tuple[str, EventType], list[tuple[PaymentEvent, CorrelatedTransaction]]] = defaultdict(list)
    for event, transaction in failures:
        groups[event.resource or "", event.event_type].append((event, transaction))

    incidents, claimed = [], set()
    for (resource, event_type), hits in groups.items():
        hits.sort(key=lambda hit: hit[0].timestamp)
        for burst in _bursts(hits, window):
            fresh = [(e, t) for e, t in burst if t.case_id not in claimed]
            if len({t.case_id for _, t in fresh}) < minimum:
                continue
            title = f"Repeated {event_type.value.lower().replace('_', ' ')}"
            incident = _incident(
                IncidentKind.SHARED_FAILURE, title, resource, fresh[0][0].timestamp, fresh[-1][0].timestamp, fresh, []
            )
            incidents.append(incident)
            claimed.update(incident.case_ids)
    return incidents


def _bursts(
    hits: list[tuple[PaymentEvent, CorrelatedTransaction]], window: timedelta
) -> list[list[tuple[PaymentEvent, CorrelatedTransaction]]]:
    """Split into runs that each fit in one window, measured from the run's first event."""
    bursts: list[list[tuple[PaymentEvent, CorrelatedTransaction]]] = []
    for hit in hits:
        if bursts and hit[0].timestamp - bursts[-1][0][0].timestamp <= window:
            bursts[-1].append(hit)
        else:
            bursts.append([hit])
    return bursts


def _incident(
    kind: IncidentKind,
    title: str,
    resource: str,
    started_at: datetime,
    ended_at: datetime | None,
    hits: list[tuple[PaymentEvent, CorrelatedTransaction]],
    infrastructure: list[PaymentEvent],
) -> Incident:
    affected = {transaction.case_id: transaction for _, transaction in hits}
    totals: Counter[str] = Counter()
    for transaction in affected.values():
        priced = next((e for e in transaction.events if e.amount_minor is not None and e.currency), None)
        if priced:
            totals[priced.currency] += priced.amount_minor
    digest = hashlib.sha256(f"{kind}|{resource}|{started_at.isoformat()}".encode()).hexdigest()
    return Incident(
        incident_id=f"INC-{digest[:8].upper()}",
        kind=kind,
        title=title,
        resource=resource,
        started_at=started_at,
        ended_at=ended_at,
        case_ids=list(affected),
        amounts_minor=dict(totals),
        evidence_event_ids=[e.event_id for e in infrastructure] + [e.event_id for e, _ in hits],
    )

