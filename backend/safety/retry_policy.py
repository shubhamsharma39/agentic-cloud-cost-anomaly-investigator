"""Retry limits and the configured recovery policy."""

from backend.domain import Incident, SafetyCheck, TransactionSnapshot
from backend.safety.policy import RecoveryPolicy


def check_retry_limit(snapshot: TransactionSnapshot, policy: RecoveryPolicy) -> SafetyCheck:
    used = len(snapshot.attempts)
    limit = policy.max_attempts if snapshot.retry_limit is None else min(policy.max_attempts, snapshot.retry_limit)
    return SafetyCheck(
        rule="retry_limit",
        label="Retry limit",
        passed=used < limit,
        detail=f"{used} of {limit} attempts used.",
    )


def exceeds_ceiling(snapshot: TransactionSnapshot, policy: RecoveryPolicy) -> bool:
    """An unknown amount, or a currency with no ceiling, counts as over the limit."""
    ceiling = policy.retry_amount_ceiling_minor.get(snapshot.currency or "")
    return ceiling is None or snapshot.amount_minor is None or snapshot.amount_minor > ceiling


def check_recovery_policy(
    snapshot: TransactionSnapshot, policy: RecoveryPolicy, incident: Incident | None
) -> SafetyCheck:
    reasons = list(dict.fromkeys(attempt.reason_code or "no reason recorded" for attempt in snapshot.attempts))
    final = [reason for reason in reasons if reason not in policy.retryable_reason_codes]
    if snapshot.captured:
        passed, detail = False, "The charge went through, so there is nothing to retry."
    elif snapshot.retry_forbidden:
        passed, detail = False, "This payment's own policy record forbids a retry."
    elif incident and incident.is_open:
        passed, detail = False, f"{incident.title} on {incident.resource} is still open."
    elif final or not reasons:
        passed, detail = False, f"Not a retryable reason: {', '.join(final) or 'no attempt recorded'}."
    elif exceeds_ceiling(snapshot, policy):
        passed, detail = False, "The amount is above the limit for a retry without approval."
    else:
        passed, detail = True, f"Retryable reason ({', '.join(reasons)}), and the amount is within limits."
    return SafetyCheck(rule="recovery_policy", label="Recovery policy", passed=passed, detail=detail)
