"""The deterministic safety engine.

It runs without any LLM input. A retry is permitted only when all seven checks pass, and
`enforce` is the single path from an agent's proposal to a recommendation.
"""

from dataclasses import dataclass, field
from datetime import timedelta

from backend.domain import (
    CaseStatus,
    CorrelatedTransaction,
    Incident,
    ReconciliationReport,
    RecoveryAction,
    SafetyVerdict,
    TransactionSnapshot,
)
from backend.safety.idempotency import check_duplicate_attempts, check_idempotency_key
from backend.safety.policy import RecoveryPolicy
from backend.safety.retry_policy import check_recovery_policy, check_retry_limit, exceeds_ceiling
from backend.safety.transaction_validator import (
    check_processor_acknowledgement,
    check_state_transitions,
    check_transaction_state,
    find_violations,
)

RETRY = RecoveryAction.RETRY
DO_NOT_RETRY = RecoveryAction.DO_NOT_RETRY
HOLD = RecoveryAction.HOLD_FOR_VERIFICATION
RECONCILE = RecoveryAction.RECONCILE
ESCALATE = RecoveryAction.ESCALATE


@dataclass(frozen=True)
class SafetyInput:
    transaction: CorrelatedTransaction
    snapshot: TransactionSnapshot
    reconciliation: ReconciliationReport
    status: CaseStatus
    incident: Incident | None = None
    suspected_duplicate_ids: list[str] = field(default_factory=list)


def evaluate(case: SafetyInput, policy: RecoveryPolicy) -> SafetyVerdict:
    snapshot = case.snapshot
    violations = find_violations(case.transaction, timedelta(seconds=policy.clock_skew_tolerance_seconds))
    checks = [
        check_processor_acknowledgement(snapshot),
        check_transaction_state(snapshot),
        check_state_transitions(violations),
        check_idempotency_key(snapshot),
        check_duplicate_attempts(snapshot, case.suspected_duplicate_ids),
        check_retry_limit(snapshot, policy),
        check_recovery_policy(snapshot, policy, case.incident),
    ]
    failed = {check.rule: check.detail for check in checks if not check.passed}
    actions, reason = _decide(case, policy, failed)
    return SafetyVerdict(actions=actions, reason=reason, checks=checks, policy_version=policy.version)


def _decide(
    case: SafetyInput, policy: RecoveryPolicy, failed: dict[str, str]
) -> tuple[list[RecoveryAction], str]:
    """Most dangerous situation first. RETRY is reachable only when nothing failed."""
    if not failed:
        return [RETRY], "Every attempt is confirmed not to have charged the customer, and policy allows another."
    if case.status is CaseStatus.CONFLICTING:
        return [HOLD, ESCALATE], "The processor reported both an acceptance and a rejection for the same charge."
    if "state_transitions" in failed:
        return [DO_NOT_RETRY, ESCALATE], "The records show a state change that should not be possible."
    if case.status is CaseStatus.DUPLICATE:
        return [DO_NOT_RETRY, ESCALATE], "The payment was recorded more than once. A person must decide on any refund."

    if case.snapshot.captured:
        if case.reconciliation.discrepancies:
            return [DO_NOT_RETRY, RECONCILE], (
                f"{case.reconciliation.discrepancies[0].detail} Another attempt could charge the customer twice."
            )
        if case.suspected_duplicate_ids:
            return [DO_NOT_RETRY, ESCALATE], failed["duplicate_attempts"]
        return [DO_NOT_RETRY], "The charge went through and the records agree."

    if "processor_acknowledgement" in failed:
        return [HOLD], "The processor never confirmed an outcome. The customer may already have been charged."
    if case.status is CaseStatus.DECLINED:
        return [DO_NOT_RETRY], "The issuer gave a final decline. Another attempt would be declined too."
    if "retry_limit" in failed or exceeds_ceiling(case.snapshot, policy):
        return [DO_NOT_RETRY, ESCALATE], failed.get("retry_limit") or failed["recovery_policy"]
    return [HOLD], next(iter(failed.values()))


def enforce(proposed: list[RecoveryAction], verdict: SafetyVerdict) -> list[RecoveryAction]:
    """Apply the verdict to a proposal. A proposal can make the outcome stricter, never looser."""
    if verdict.retry_permitted:
        # Choosing to wait or ask a person is always acceptable. Mixed signals are not.
        return proposed if proposed in ([RETRY], [HOLD], [ESCALATE], [HOLD, ESCALATE]) else verdict.actions
    if ESCALATE in proposed and ESCALATE not in verdict.actions:
        return [*verdict.actions, ESCALATE]
    return verdict.actions
