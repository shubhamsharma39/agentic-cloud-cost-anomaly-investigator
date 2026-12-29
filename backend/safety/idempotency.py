"""Idempotency keys: how they were used, and whether another attempt could charge twice."""

from collections import defaultdict

from backend.domain import (
    EventType,
    IdempotencyState,
    PaymentEvent,
    SafetyCheck,
    TransactionSnapshot,
)

_REASONS = {
    IdempotencyState.UNIQUE: "One key, used for one attempt.",
    IdempotencyState.REUSED: "Every attempt carried the same key.",
    IdempotencyState.CHANGED: "A retry used a different key, so the processor cannot recognise a repeat.",
    IdempotencyState.MISMATCHED: "One key was used for different amounts.",
    IdempotencyState.MISSING: "At least one attempt has no key, so a repeat cannot be recognised.",
}


def classify_idempotency(events: list[PaymentEvent]) -> IdempotencyState:
    starts = [e for e in events if e.event_type in (EventType.PAYMENT_INITIATED, EventType.RETRY_ATTEMPTED)]
    keyed = [e for e in events if e.idempotency_key]
    if not keyed or any(e.idempotency_key is None for e in starts):
        return IdempotencyState.MISSING

    amounts: dict[str, set[int]] = defaultdict(set)
    for event in keyed:
        if event.amount_minor is not None:
            amounts[event.idempotency_key].add(event.amount_minor)
    if any(len(values) > 1 for values in amounts.values()):
        return IdempotencyState.MISMATCHED
    if len({e.idempotency_key for e in keyed}) > 1:
        return IdempotencyState.CHANGED
    return IdempotencyState.REUSED if len(starts) > 1 else IdempotencyState.UNIQUE


def check_idempotency_key(snapshot: TransactionSnapshot) -> SafetyCheck:
    state = snapshot.idempotency_state
    return SafetyCheck(
        rule="idempotency_key",
        label="Idempotency key",
        passed=state in (IdempotencyState.UNIQUE, IdempotencyState.REUSED),
        detail=_REASONS[state],
    )


def check_duplicate_attempts(snapshot: TransactionSnapshot, suspected_duplicate_ids: list[str]) -> SafetyCheck:
    if len(snapshot.accepted_refs) > 1:
        passed, detail = False, f"Already charged {len(snapshot.accepted_refs)} times: {', '.join(snapshot.accepted_refs)}."
    elif suspected_duplicate_ids:
        passed, detail = False, f"Looks like the same purchase as {', '.join(suspected_duplicate_ids)}."
    else:
        passed, detail = True, "No other charge or matching payment found."
    return SafetyCheck(rule="duplicate_attempts", label="Duplicate attempts", passed=passed, detail=detail)
