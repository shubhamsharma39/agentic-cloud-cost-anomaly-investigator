"""Orders the queue: how soon a person should look at a payment, and why.

The score is a plain sum of the factors shown to the operator. It decides reading order only. It has no
effect on what the safety engine allows.
"""

from datetime import datetime

from backend.domain import Case, CaseStatus, Incident, Priority, PriorityFactor

_SEVERITY = {
    CaseStatus.DUPLICATE: (65, "Charged more than once"),
    CaseStatus.CONFLICTING: (50, "The processor contradicts itself"),
    CaseStatus.INCONSISTENT: (35, "Money moved but records disagree"),
    CaseStatus.UNCERTAIN: (35, "Nobody knows if the customer was charged"),
    CaseStatus.FAILED: (15, "The customer has not been charged"),
}
_SUSPECTED_DUPLICATE = (35, "May repeat another payment")

#: Minor units of the payment's own currency. Rough bands are enough for ordering.
_AMOUNT_BANDS = ((10_000_000, 30, "Very large amount"), (1_000_000, 20, "Large amount"), (100_000, 10, "Medium amount"))
_AGE_BANDS = ((24, 20, "Waiting over a day"), (4, 12, "Waiting over 4 hours"), (1, 6, "Waiting over an hour"))

_HIGH, _MEDIUM = 65, 45


def prioritise(case: Case, incident: Incident | None, now: datetime) -> Priority:
    if not case.needs_attention:
        return Priority()
    points, label = _SEVERITY.get(case.status, _SUSPECTED_DUPLICATE)
    factors = [PriorityFactor(label=label, points=points)]

    amount = case.snapshot.amount_minor or 0
    if band := next((b for b in _AMOUNT_BANDS if amount >= b[0]), None):
        factors.append(PriorityFactor(label=band[2], points=band[1]))
    hours = (now - case.snapshot.first_event_at).total_seconds() / 3600
    if band := next((b for b in _AGE_BANDS if hours >= b[0]), None):
        factors.append(PriorityFactor(label=band[2], points=band[1]))
    if incident and incident.is_open:
        factors.append(PriorityFactor(label="Cannot move until the outage ends", points=-10))

    score = sum(factor.points for factor in factors)
    level = "high" if score >= _HIGH else "medium" if score >= _MEDIUM else "low"
    return Priority(level=level, score=score, factors=factors)
