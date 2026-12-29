"""Derives what each system believes about a payment, using only its events.

When evidence is missing, the outcome is recorded as unknown rather than failed. A payment counts
as "not charged" only when something positively says so.
"""

from collections import defaultdict
from datetime import datetime

from backend.domain import (
    AttemptOutcome,
    CorrelatedTransaction,
    DatabaseState,
    LedgerState,
    PaymentEvent,
    PaymentState,
    ProcessorAttempt,
    ProcessorState,
    SettlementState,
    TransactionSnapshot,
)
from backend.domain import EventType as E
from backend.safety.idempotency import classify_idempotency

_ATTEMPT_EVENTS = frozenset(
    {
        E.PAYMENT_INITIATED,
        E.PAYMENT_TIMEOUT,
        E.PAYMENT_COMPLETED,
        E.PAYMENT_FAILED,
        E.RETRY_ATTEMPTED,
        E.PROCESSOR_REQUEST_SENT,
        E.PROCESSOR_ACCEPTED,
        E.PROCESSOR_REJECTED,
        E.PROCESSOR_UNREACHABLE,
        E.BATCH_ITEM_FAILED,
    }
)
_ATTEMPT_STARTS = frozenset({E.PAYMENT_INITIATED, E.RETRY_ATTEMPTED})

_PAYMENT_STATES = {
    E.PAYMENT_INITIATED: PaymentState.INITIATED,
    E.PAYMENT_TIMEOUT: PaymentState.TIMEOUT,
    E.PAYMENT_COMPLETED: PaymentState.COMPLETED,
    E.PAYMENT_FAILED: PaymentState.FAILED,
}


def build_snapshot(transaction: CorrelatedTransaction) -> TransactionSnapshot:
    events = transaction.events
    accepted = _of(events, E.PROCESSOR_ACCEPTED)
    accepted_refs = list(dict.fromkeys(e.processor_ref or f"unreferenced:{e.trace_id or e.event_id}" for e in accepted))
    rejected_refs = {e.processor_ref for e in _of(events, E.PROCESSOR_REJECTED) if e.processor_ref}
    attempts = _attempts(events)
    posted = _of(events, E.LEDGER_POSTED)
    settled = _of(events, E.SETTLEMENT_SETTLED)
    policies = _of(events, E.POLICY_RECORDED)
    limits = [e.retry_limit for e in policies if e.retry_limit is not None]

    return TransactionSnapshot(
        payment_state=next(
            (_PAYMENT_STATES[e.event_type] for e in reversed(events) if e.event_type in _PAYMENT_STATES),
            PaymentState.UNKNOWN,
        ),
        processor_state=_processor_state(attempts, bool(accepted)),
        database_state=(
            DatabaseState.CONNECTION_ERROR if _of(events, E.DB_CONNECTION_ERROR) else DatabaseState.HEALTHY
        ),
        ledger_state=_ledger_state(events),
        settlement_state=(
            SettlementState.SETTLED
            if settled
            else SettlementState.PENDING
            if _of(events, E.SETTLEMENT_PENDING)
            else SettlementState.NONE
        ),
        idempotency_state=classify_idempotency(events),
        attempts=attempts,
        accepted_refs=accepted_refs,
        conflicting_refs=[ref for ref in accepted_refs if ref in rejected_refs],
        idempotency_keys=list(dict.fromkeys(e.idempotency_key for e in events if e.idempotency_key)),
        retry_forbidden=any(e.retry_allowed is False for e in policies),
        retry_limit=min(limits, default=None),
        amount_minor=next((e.amount_minor for e in events if e.amount_minor is not None), None),
        currency=next((e.currency for e in events if e.currency), None),
        ledger_amount_minor=posted[-1].amount_minor if posted else None,
        settlement_amount_minor=sum(e.amount_minor or 0 for e in settled) if settled else None,
        accepted_at=accepted[0].timestamp if accepted else None,
        first_event_at=events[0].timestamp,
        last_event_at=events[-1].timestamp,
    )


def _of(events: list[PaymentEvent], kind: E) -> list[PaymentEvent]:
    return [e for e in events if e.event_type is kind]


def _ledger_state(events: list[PaymentEvent]) -> LedgerState:
    posted = len(_of(events, E.LEDGER_POSTED))
    if posted > 1:
        return LedgerState.POSTED_TWICE
    if posted == 1:
        return LedgerState.POSTED
    return LedgerState.POST_FAILED if _of(events, E.LEDGER_POST_FAILED) else LedgerState.NOT_POSTED


def _processor_state(attempts: list[ProcessorAttempt], accepted: bool) -> ProcessorState:
    outcomes = {attempt.outcome for attempt in attempts}
    if AttemptOutcome.CONFLICTING in outcomes:
        return ProcessorState.CONFLICTING
    if accepted:
        return ProcessorState.ACCEPTED
    # One unanswered attempt leaves the payment unknown, whatever later attempts report.
    if not attempts or AttemptOutcome.NO_ACK in outcomes:
        return ProcessorState.NO_ACK
    return ProcessorState(attempts[-1].outcome.value)


def _attempts(events: list[PaymentEvent]) -> list[ProcessorAttempt]:
    """Split a payment's events into processor attempts and work out how each one ended."""
    relevant = [e for e in events if e.event_type in _ATTEMPT_EVENTS]
    numbers_by_trace: dict[str, set[int]] = defaultdict(set)
    for event in relevant:
        if event.trace_id and event.attempt:
            numbers_by_trace[event.trace_id].add(event.attempt)

    key_by_ref: dict[str, str] = {}
    grouped: dict[str, list[PaymentEvent]] = {}
    for event in relevant:
        key = _attempt_key(event, relevant, numbers_by_trace, key_by_ref)
        if event.processor_ref:
            key_by_ref.setdefault(event.processor_ref, key)
        grouped.setdefault(key, []).append(event)

    ordered = sorted(grouped.values(), key=lambda group: group[0].timestamp)
    return [_attempt(number, group) for number, group in enumerate(ordered, start=1)]


def _attempt_key(
    event: PaymentEvent,
    events: list[PaymentEvent],
    numbers_by_trace: dict[str, set[int]],
    key_by_ref: dict[str, str],
) -> str:
    # Normally each attempt has its own trace. If a trace spans attempts it cannot tell them apart.
    if event.trace_id and len(numbers_by_trace[event.trace_id]) <= 1:
        return event.trace_id
    if event.processor_ref in key_by_ref:
        return key_by_ref[event.processor_ref]
    starts = [
        e
        for e in events
        if e.event_type in _ATTEMPT_STARTS
        and e.timestamp <= event.timestamp
        and (event.transaction_id is None or e.transaction_id == event.transaction_id)
    ]
    if not starts:
        # Raw logs often name the trace on only one line. With a single known attempt, it belongs there.
        single = len(numbers_by_trace) == 1 and max(next(iter(numbers_by_trace.values()))) == 1
        return next(iter(numbers_by_trace)) if single else "unattributed"
    latest = starts[-1]
    if latest.trace_id and len(numbers_by_trace[latest.trace_id]) <= 1:
        return latest.trace_id
    return f"{latest.transaction_id}#{latest.attempt}"


#: The event that explains each outcome. Its reason wins over the payment service's own guess.
_REASON_EVENTS = {
    AttemptOutcome.REJECTED: E.PROCESSOR_REJECTED,
    AttemptOutcome.UNREACHABLE: E.PROCESSOR_UNREACHABLE,
    AttemptOutcome.NOT_SENT: E.BATCH_ITEM_FAILED,
}


def _attempt(number: int, events: list[PaymentEvent]) -> ProcessorAttempt:
    outcome = _outcome(events)
    explaining = _of(events, _REASON_EVENTS[outcome]) if outcome in _REASON_EVENTS else events
    return ProcessorAttempt(
        number=number,
        outcome=outcome,
        started_at=events[0].timestamp,
        processor_refs=list(dict.fromkeys(e.processor_ref for e in events if e.processor_ref)),
        idempotency_key=next((e.idempotency_key for e in events if e.idempotency_key), None),
        reason_code=next((e.reason_code for e in reversed(explaining) if e.reason_code), None),
        event_ids=[e.event_id for e in events],
    )


def _outcome(events: list[PaymentEvent]) -> AttemptOutcome:
    kinds = {e.event_type for e in events}
    rejections = {e.processor_ref or e.event_id for e in _of(events, E.PROCESSOR_REJECTED)}
    sent = len(_of(events, E.PROCESSOR_REQUEST_SENT))

    if E.PROCESSOR_ACCEPTED in kinds:
        return AttemptOutcome.CONFLICTING if rejections else AttemptOutcome.ACCEPTED
    # More requests than answers means at least one request is still unaccounted for.
    if rejections and len(rejections) >= sent:
        return AttemptOutcome.REJECTED
    if sent or E.PAYMENT_TIMEOUT in kinds:
        return AttemptOutcome.NO_ACK
    if E.PROCESSOR_UNREACHABLE in kinds:
        return AttemptOutcome.UNREACHABLE
    if E.BATCH_ITEM_FAILED in kinds:
        return AttemptOutcome.NOT_SENT
    return AttemptOutcome.NO_ACK


def seconds_since(moment: datetime, now: datetime) -> float:
    return (now - moment).total_seconds()
