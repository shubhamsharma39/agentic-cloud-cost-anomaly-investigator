"""Checks a payment's recorded state, and that each charge moved through legal states."""

from dataclasses import dataclass
from datetime import timedelta

from backend.domain import (
    AttemptOutcome,
    CorrelatedTransaction,
    EventType,
    LedgerState,
    PaymentEvent,
    SafetyCheck,
    SettlementState,
    TransactionSnapshot,
)

A = EventType.PROCESSOR_ACCEPTED
R = EventType.PROCESSOR_REJECTED
P = EventType.LEDGER_POSTED
F = EventType.LEDGER_POST_FAILED
W = EventType.SETTLEMENT_PENDING
S = EventType.SETTLEMENT_SETTLED

#: What may follow each state of one processor charge. `None` is the starting point. Ledger posting
#: and settlement run independently after acceptance, so they may interleave. A repeated acceptance
#: is the processor replaying its answer to a request with the same idempotency key.
ALLOWED_TRANSITIONS: dict[EventType | None, frozenset[EventType]] = {
    None: frozenset({A, R}),
    A: frozenset({A, P, F, W, S}),
    R: frozenset({R}),
    F: frozenset({A, F, P, W, S}),
    P: frozenset({A, W, S}),
    W: frozenset({A, F, P, W, S}),
    S: frozenset({A, F, P, S}),
}

_CAUSAL_RANK = {A: 0, R: 0, F: 1, P: 1, W: 2, S: 3}


@dataclass(frozen=True)
class TransitionViolation:
    processor_ref: str
    previous: EventType | None
    event: PaymentEvent

    def describe(self) -> str:
        after = self.previous.value if self.previous else "nothing"
        return f"{self.processor_ref}: {self.event.event_type.value} after {after}"


def find_violations(transaction: CorrelatedTransaction, clock_skew: timedelta) -> list[TransitionViolation]:
    charges: dict[str, list[PaymentEvent]] = {}
    for event in transaction.events:
        if event.processor_ref and event.event_type in _CAUSAL_RANK:
            charges.setdefault(event.processor_ref, []).append(event)

    violations = []
    for reference, events in charges.items():
        previous: EventType | None = None
        for event in _absorb_clock_skew(events, clock_skew):
            if event.event_type not in ALLOWED_TRANSITIONS[previous]:
                violations.append(TransitionViolation(reference, previous, event))
            previous = event.event_type
    return violations


def _absorb_clock_skew(events: list[PaymentEvent], tolerance: timedelta) -> list[PaymentEvent]:
    """Restore causal order between events so close together that service clocks may disagree."""
    ordered = list(events)
    for end in range(len(ordered) - 1, 0, -1):
        for i in range(end):
            first, second = ordered[i], ordered[i + 1]
            close = abs(second.timestamp - first.timestamp) <= tolerance
            if close and _CAUSAL_RANK[first.event_type] > _CAUSAL_RANK[second.event_type]:
                ordered[i], ordered[i + 1] = second, first
    return ordered


_NOT_CHARGED = {
    AttemptOutcome.REJECTED: "rejected",
    AttemptOutcome.UNREACHABLE: "never delivered",
    AttemptOutcome.NOT_SENT: "never sent",
}


def check_processor_acknowledgement(snapshot: TransactionSnapshot) -> SafetyCheck:
    """Passes only when every attempt is positively known not to have charged the customer."""
    unsettled = [a for a in snapshot.attempts if a.outcome not in _NOT_CHARGED]
    if snapshot.accepted_refs:
        passed, detail = False, f"The processor accepted {', '.join(snapshot.accepted_refs)}."
    elif not snapshot.attempts:
        passed, detail = False, "No processor attempt was found, so the outcome is unknown."
    elif unsettled:
        numbers = ", ".join(str(a.number) for a in unsettled)
        passed, detail = False, f"No final answer for attempt {numbers}, so the outcome is unknown."
    else:
        outcomes = ", ".join(f"attempt {a.number} {_NOT_CHARGED[a.outcome]}" for a in snapshot.attempts)
        passed, detail = True, f"No charge was made: {outcomes}."
    return SafetyCheck(
        rule="processor_acknowledgement",
        label="Processor acknowledgement",
        passed=passed,
        detail=detail,
        event_ids=[event_id for a in snapshot.attempts for event_id in a.event_ids],
    )


def check_transaction_state(snapshot: TransactionSnapshot) -> SafetyCheck:
    posted = snapshot.ledger_state in (LedgerState.POSTED, LedgerState.POSTED_TWICE)
    settling = snapshot.settlement_state is not SettlementState.NONE
    found = [name for name, present in (("a ledger entry", posted), ("a settlement record", settling)) if present]
    return SafetyCheck(
        rule="transaction_state",
        label="Transaction state",
        passed=not found,
        detail=f"Found {' and '.join(found)}." if found else "No ledger entry or settlement record exists.",
    )


def check_state_transitions(violations: list[TransitionViolation]) -> SafetyCheck:
    return SafetyCheck(
        rule="state_transitions",
        label="State transitions",
        passed=not violations,
        detail="; ".join(v.describe() for v in violations) or "Every recorded state change is allowed.",
        event_ids=[v.event.event_id for v in violations],
    )
