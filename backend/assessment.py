"""Runs the whole deterministic pipeline over a set of events."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from backend.agents.hypotheses import Facts, weigh
from backend.correlation.engine import INFRASTRUCTURE_EVENTS, correlate, flag_suspected_duplicates, flag_unclaimed_charges
from backend.correlation.incidents import detect_incidents
from backend.domain import Case, CaseStatus, Incident, PaymentEvent
from backend.reconciliation.engine import classify, reconcile
from backend.reconciliation.snapshot import build_snapshot
from backend.safety.engine import SafetyInput, evaluate
from backend.safety.policy import RecoveryPolicy
from backend.triage import prioritise


@dataclass(frozen=True)
class Assessment:
    cases: list[Case]
    incidents: list[Incident]


def assess(events: list[PaymentEvent], policy: RecoveryPolicy, now: datetime) -> Assessment:
    transactions = correlate(events)
    duplicate_window = timedelta(minutes=policy.duplicate_window_minutes)
    duplicates = flag_suspected_duplicates(transactions, duplicate_window)
    for case_id, charges in flag_unclaimed_charges(transactions, duplicate_window).items():
        duplicates[case_id] = [*duplicates.get(case_id, []), *charges]
    incidents = detect_incidents(
        transactions,
        [e for e in events if e.event_type in INFRASTRUCTURE_EVENTS],
        shared_failure_minimum=policy.shared_failure_minimum,
        shared_failure_window=timedelta(minutes=policy.shared_failure_window_minutes),
    )
    incident_by_case = {case_id: incident for incident in incidents for case_id in incident.case_ids}

    cases = []
    for transaction in transactions:
        snapshot = build_snapshot(transaction)
        report = reconcile(transaction, snapshot, policy, now)
        status = classify(snapshot, report, policy, now)
        incident = incident_by_case.get(transaction.case_id)
        suspects = duplicates.get(transaction.case_id, [])
        case = Case(
            case_id=transaction.case_id,
            transaction_ids=transaction.transaction_ids,
            event_ids=[e.event_id for e in transaction.events],
            batch_id=transaction.batch_id,
            merchant_id=transaction.merchant_id,
            customer_id=transaction.customer_id,
            incident_id=incident.incident_id if incident else None,
            suspected_duplicate_ids=suspects,
            status=status,
            snapshot=snapshot,
            reconciliation=report,
            verdict=evaluate(SafetyInput(transaction, snapshot, report, status, incident, suspects), policy),
        )
        found = {"priority": prioritise(case, incident, now)}
        if case.needs_attention or status is CaseStatus.DECLINED:
            cause, _ = weigh(Facts(status, snapshot, report, incident, suspects, transaction.events))
            found |= {"cause": cause.code, "cause_scope": cause.scope}
        cases.append(case.model_copy(update=found))
    return Assessment(cases=cases, incidents=incidents)
