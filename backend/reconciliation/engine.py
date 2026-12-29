"""Compares processor, ledger and settlement records, and classifies the payment."""

from datetime import datetime

from backend.domain import (
    AttemptOutcome,
    CaseStatus,
    CorrelatedTransaction,
    Discrepancy,
    DiscrepancyCode,
    EventType,
    LedgerState,
    ProcessorState,
    ReconciliationReport,
    SettlementState,
    SystemRecord,
    TransactionSnapshot,
)
from backend.reconciliation.snapshot import seconds_since
from backend.safety.policy import RecoveryPolicy

_POSTED = (LedgerState.POSTED, LedgerState.POSTED_TWICE)


def reconcile(
    transaction: CorrelatedTransaction, snapshot: TransactionSnapshot, policy: RecoveryPolicy, now: datetime
) -> ReconciliationReport:
    def ids(*kinds: EventType) -> list[str]:
        return [e.event_id for e in transaction.events if e.event_type in kinds]

    processor_ids = ids(EventType.PROCESSOR_ACCEPTED, EventType.PROCESSOR_REJECTED, EventType.PROCESSOR_UNREACHABLE)
    ledger_ids = ids(EventType.LEDGER_POSTED, EventType.LEDGER_POST_FAILED)
    settlement_ids = ids(EventType.SETTLEMENT_PENDING, EventType.SETTLEMENT_SETTLED)
    reference = snapshot.accepted_refs[0] if snapshot.accepted_refs else None

    records = [
        SystemRecord(
            system="processor",
            state=snapshot.processor_state,
            amount_minor=snapshot.amount_minor if snapshot.accepted_refs else None,
            reference=", ".join(snapshot.accepted_refs) or None,
            event_ids=processor_ids,
        ),
        SystemRecord(
            system="ledger",
            state=snapshot.ledger_state,
            amount_minor=snapshot.ledger_amount_minor,
            reference=reference if snapshot.ledger_state in _POSTED else None,
            event_ids=ledger_ids,
        ),
        SystemRecord(
            system="settlement",
            state=snapshot.settlement_state,
            amount_minor=snapshot.settlement_amount_minor,
            reference=reference if snapshot.settlement_state is not SettlementState.NONE else None,
            event_ids=settlement_ids,
        ),
    ]

    found: list[Discrepancy] = []

    def report(code: DiscrepancyCode, detail: str, event_ids: list[str]) -> None:
        found.append(Discrepancy(code=code, detail=detail, event_ids=event_ids))

    accepted, posted = bool(snapshot.accepted_refs), snapshot.ledger_state in _POSTED

    if len(snapshot.accepted_refs) > 1:
        report(
            DiscrepancyCode.DUPLICATE_CAPTURE,
            f"The processor accepted {len(snapshot.accepted_refs)} separate charges for one payment.",
            ids(EventType.PROCESSOR_ACCEPTED),
        )
    if snapshot.ledger_state is LedgerState.POSTED_TWICE:
        report(DiscrepancyCode.DUPLICATE_LEDGER_POST, "The ledger holds more than one entry.", ledger_ids)

    if accepted and not posted:
        overdue = seconds_since(snapshot.accepted_at, now) > policy.ledger_grace_seconds
        if overdue or snapshot.ledger_state is LedgerState.POST_FAILED:
            report(
                DiscrepancyCode.ACCEPTED_NOT_POSTED,
                "The processor accepted the charge, but the ledger has no entry for it.",
                ids(EventType.PROCESSOR_ACCEPTED, EventType.LEDGER_POST_FAILED),
            )
    if not accepted and (posted or snapshot.settlement_state is not SettlementState.NONE):
        report(
            DiscrepancyCode.POSTED_NOT_ACCEPTED,
            "The ledger or settlement has a record, but the processor never confirmed the charge.",
            ledger_ids + settlement_ids,
        )

    if posted and snapshot.ledger_state is LedgerState.POSTED and _differs(snapshot.ledger_amount_minor, snapshot):
        report(DiscrepancyCode.LEDGER_AMOUNT_MISMATCH, "The ledger amount differs from the payment.", ledger_ids)

    if snapshot.settlement_state is SettlementState.SETTLED:
        if len(snapshot.accepted_refs) == 1 and _differs(snapshot.settlement_amount_minor, snapshot):
            report(
                DiscrepancyCode.SETTLEMENT_AMOUNT_MISMATCH, "The settled amount differs from the payment.", settlement_ids
            )
    elif accepted:
        hours = seconds_since(snapshot.accepted_at, now) / 3600
        if hours > policy.settlement_sla_hours:
            report(
                DiscrepancyCode.SETTLEMENT_OVERDUE,
                f"Not settled {hours:.0f} hours after acceptance. The limit is {policy.settlement_sla_hours:g} hours.",
                ids(EventType.PROCESSOR_ACCEPTED, EventType.SETTLEMENT_PENDING),
            )
    return ReconciliationReport(records=records, discrepancies=found)


def _differs(amount_minor: int | None, snapshot: TransactionSnapshot) -> bool:
    return None not in (amount_minor, snapshot.amount_minor) and amount_minor != snapshot.amount_minor


def classify(
    snapshot: TransactionSnapshot, report: ReconciliationReport, policy: RecoveryPolicy, now: datetime
) -> CaseStatus:
    codes = {d.code for d in report.discrepancies}
    if snapshot.processor_state is ProcessorState.CONFLICTING or snapshot.conflicting_refs:
        return CaseStatus.CONFLICTING
    if codes & {DiscrepancyCode.DUPLICATE_CAPTURE, DiscrepancyCode.DUPLICATE_LEDGER_POST}:
        return CaseStatus.DUPLICATE
    if codes:
        return CaseStatus.INCONSISTENT
    if snapshot.captured:
        settled = snapshot.settlement_state is SettlementState.SETTLED
        return CaseStatus.COMPLETED if settled else CaseStatus.IN_FLIGHT
    if snapshot.processor_state is ProcessorState.NO_ACK:
        started = snapshot.attempts[-1].started_at if snapshot.attempts else snapshot.last_event_at
        waiting = seconds_since(started, now) <= policy.acknowledgement_grace_seconds
        return CaseStatus.IN_FLIGHT if waiting else CaseStatus.UNCERTAIN
    if any(
        attempt.outcome is AttemptOutcome.REJECTED and attempt.reason_code not in policy.retryable_reason_codes
        for attempt in snapshot.attempts
    ):
        return CaseStatus.DECLINED
    return CaseStatus.FAILED
