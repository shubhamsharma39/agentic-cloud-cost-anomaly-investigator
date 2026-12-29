"""Tests every known cause against the evidence, and records why each one was kept or ruled out.

A cause is a list of signs that must all be present. Routes are tried from the most specific to the
least, so the first complete route is the leading explanation. Everything here is deterministic: the
model may explain a cause that survives, but it cannot revive one that was ruled out.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from backend.domain import (
    CaseStatus,
    DatabaseState,
    DiscrepancyCode,
    Hypothesis,
    Incident,
    IncidentKind,
    LedgerState,
    PaymentEvent,
    PaymentState,
    ProcessorState,
    ReconciliationReport,
    RootCause,
    RootCauseCode,
    TransactionSnapshot,
)
from backend.domain import EventType as E

C = RootCauseCode


@dataclass(frozen=True)
class Facts:
    """Everything a cause may be tested against."""

    status: CaseStatus
    snapshot: TransactionSnapshot
    reconciliation: ReconciliationReport
    incident: Incident | None
    suspected_duplicate_ids: list[str]
    events: list[PaymentEvent]

    def ids(self, *kinds: E) -> list[str]:
        return [event.event_id for event in self.events if event.event_type in kinds]

    def has_discrepancy(self, code: DiscrepancyCode) -> bool:
        return any(found.code is code for found in self.reconciliation.discrepancies)

    def in_incident(self, kind: IncidentKind) -> bool:
        return self.incident is not None and self.incident.kind is kind


@dataclass(frozen=True)
class Sign:
    """One observable fact, and what to say when it is absent."""

    present: Callable[[Facts], bool]
    absent: str


@dataclass(frozen=True)
class Route:
    code: RootCauseCode
    confidence: Literal["high", "medium", "low"]
    signs: tuple[Sign, ...]
    #: The events that show this cause. An explanation must cite at least one of them.
    shown_by: tuple[E, ...]
    explain: Callable[[Facts], str]
    scope: Literal["infrastructure", "transaction"] = "transaction"


def _incident_sign(kind: IncidentKind, absent: str) -> Sign:
    return Sign(lambda f: f.in_incident(kind), absent)


def _shared(facts: Facts, text: str) -> str:
    affected = len(facts.incident.case_ids) if facts.incident else 0
    return f"{text} The same incident on {facts.incident.resource} hit {affected} payments." if affected > 1 else text


def _reason(facts: Facts, kind: E) -> str:
    reason = next((e.reason_code for e in facts.events if e.event_type is kind and e.reason_code), None)
    return f" ({reason})" if reason else ""


_ACCEPTED = Sign(lambda f: bool(f.snapshot.accepted_refs), "The processor never confirmed a charge.")
_NOT_POSTED = Sign(
    lambda f: f.snapshot.ledger_state in (LedgerState.NOT_POSTED, LedgerState.POST_FAILED), "The ledger has the entry."
)
_NO_DB_INCIDENT = Sign(
    lambda f: not f.in_incident(IncidentKind.DB_POOL_EXHAUSTION),
    "The ledger failed because its database had run out of connections, which is the deeper cause.",
)

#: Most specific first. Contradictions and duplicate charges outrank the incident that led to them.
ROUTES: tuple[Route, ...] = (
    Route(
        C.CONFLICTING_ACKNOWLEDGEMENTS, "high",
        (Sign(lambda f: f.status is CaseStatus.CONFLICTING, "The processor's answers agree with each other."),),
        (E.PROCESSOR_ACCEPTED, E.PROCESSOR_REJECTED),
        lambda f: "The processor reported both an acceptance and a rejection for the same charge.",
    ),
    Route(
        C.DUPLICATE_RETRY, "high",
        (Sign(lambda f: f.status is CaseStatus.DUPLICATE, "Only one charge was recorded."),),
        (E.PAYMENT_TIMEOUT, E.RETRY_ATTEMPTED, E.PROCESSOR_ACCEPTED, E.LEDGER_POSTED),
        lambda f: (
            f"A retry was sent after a timeout, and the payment was charged {len(f.snapshot.accepted_refs)} times "
            f"({', '.join(f.snapshot.accepted_refs)})."
            if len(f.snapshot.accepted_refs) > 1
            else "The ledger recorded this payment more than once."
        ),
    ),
    Route(
        C.DB_POOL_EXHAUSTION, "high",
        (_incident_sign(IncidentKind.DB_POOL_EXHAUSTION, "No database pool alert covers this payment."), _ACCEPTED, _NOT_POSTED),
        (E.DB_POOL_EXHAUSTED, E.DB_CONNECTION_ERROR, E.LEDGER_POST_FAILED, E.PROCESSOR_ACCEPTED),
        lambda f: _shared(
            f, "The processor accepted the charge, but the ledger could not get a database connection to record it."
        ),
        "infrastructure",
    ),
    Route(
        C.GATEWAY_OUTAGE, "high",
        (_incident_sign(IncidentKind.GATEWAY_OUTAGE, "No gateway outage covers this payment."),
         Sign(lambda f: f.snapshot.processor_state is ProcessorState.UNREACHABLE, "The gateway could be reached.")),
        (E.PROCESSOR_OUTAGE_STARTED, E.PROCESSOR_UNREACHABLE),
        lambda f: _shared(f, "The gateway refused the connection, so the charge request was never delivered."),
        "infrastructure",
    ),
    Route(
        C.BATCH_WORKER_CRASH, "high",
        (_incident_sign(IncidentKind.BATCH_WORKER_CRASH, "No batch worker crash covers this payment."),
         Sign(lambda f: f.snapshot.processor_state is ProcessorState.NOT_SENT, "The charge request had already been sent.")),
        (E.BATCH_WORKER_CRASHED, E.BATCH_ITEM_FAILED),
        lambda f: _shared(f, "The batch worker crashed before it sent this payment."),
        "infrastructure",
    ),
    Route(
        C.DB_CONNECTION_FAILURE, "high",
        (_ACCEPTED, _NOT_POSTED,
         Sign(lambda f: f.snapshot.database_state is DatabaseState.CONNECTION_ERROR, "No database error was logged for this payment."),
         _NO_DB_INCIDENT),
        (E.PROCESSOR_ACCEPTED, E.DB_CONNECTION_ERROR, E.LEDGER_POST_FAILED),
        lambda f: "The processor accepted the charge, but a database connection error stopped the ledger entry.",
        "infrastructure",
    ),
    Route(
        C.LEDGER_POSTING_FAILURE, "high",
        (_ACCEPTED,
         Sign(lambda f: f.snapshot.ledger_state is LedgerState.POST_FAILED, "The ledger never refused an entry."),
         Sign(lambda f: f.snapshot.database_state is DatabaseState.HEALTHY,
              "The ledger failed because its database was unreachable, not because it refused the entry.")),
        (E.PROCESSOR_ACCEPTED, E.LEDGER_POST_FAILED),
        lambda f: f"The processor accepted the charge, but the ledger refused the entry{_reason(f, E.LEDGER_POST_FAILED)}.",
    ),
    Route(
        C.LOST_ACKNOWLEDGEMENT, "high",
        (_ACCEPTED,
         Sign(lambda f: f.snapshot.payment_state is PaymentState.TIMEOUT, "The payment service did not time out."),
         Sign(lambda f: f.snapshot.ledger_state is LedgerState.NOT_POSTED, "The ledger was reached, so the acceptance was not lost."),
         Sign(lambda f: f.snapshot.database_state is DatabaseState.HEALTHY, "A database error explains the missing entry.")),
        (E.PROCESSOR_ACCEPTED, E.PAYMENT_TIMEOUT),
        lambda f: "The processor accepted the charge, but the acceptance never reached the payment service, "
        "so nothing was posted to the ledger.",
    ),
    Route(
        C.LOST_ACKNOWLEDGEMENT, "medium",
        (_ACCEPTED,
         Sign(lambda f: f.snapshot.ledger_state is LedgerState.NOT_POSTED, "The ledger was reached, so the acceptance was not lost."),
         Sign(lambda f: f.has_discrepancy(DiscrepancyCode.ACCEPTED_NOT_POSTED), "The ledger entry is not overdue.")),
        (E.PROCESSOR_ACCEPTED,),
        lambda f: "The processor accepted the charge, but nothing was posted to the ledger. The acceptance was probably lost.",
    ),
    Route(
        C.LEDGER_MISMATCH, "high",
        (Sign(lambda f: f.has_discrepancy(DiscrepancyCode.LEDGER_AMOUNT_MISMATCH), "The ledger amount matches the payment."),),
        (E.LEDGER_POSTED,),
        lambda f: "The ledger recorded a different amount than was charged.",
    ),
    Route(
        C.SETTLEMENT_MISMATCH, "high",
        (Sign(lambda f: f.has_discrepancy(DiscrepancyCode.SETTLEMENT_AMOUNT_MISMATCH), "No settlement for a different amount exists."),),
        (E.PROCESSOR_ACCEPTED, E.LEDGER_POSTED, E.SETTLEMENT_SETTLED),
        lambda f: "The payment settled for a different amount than was charged.",
    ),
    Route(
        C.SETTLEMENT_DELAY, "medium",
        (Sign(lambda f: f.has_discrepancy(DiscrepancyCode.SETTLEMENT_OVERDUE), "Settlement is not overdue."),),
        (E.PROCESSOR_ACCEPTED, E.LEDGER_POSTED, E.SETTLEMENT_PENDING),
        lambda f: "The charge and ledger entry are fine, but settlement has not arrived within its time limit.",
    ),
    Route(
        C.UNMATCHED_RECORD, "medium",
        (Sign(lambda f: f.has_discrepancy(DiscrepancyCode.POSTED_NOT_ACCEPTED), "Every record traces back to a processor answer."),),
        (E.LEDGER_POSTED, E.SETTLEMENT_PENDING, E.SETTLEMENT_SETTLED),
        lambda f: "The ledger or settlement has a record of this payment, but the processor's own answer is missing.",
    ),
    Route(
        C.NO_ACKNOWLEDGEMENT, "medium",
        (Sign(lambda f: f.snapshot.processor_state is ProcessorState.NO_ACK, "The processor gave an answer or was never reached."),
         Sign(lambda f: not f.snapshot.captured, "Another system shows that the money moved.")),
        (E.PROCESSOR_REQUEST_SENT, E.PAYMENT_TIMEOUT, E.PAYMENT_INITIATED),
        lambda f: "The request was sent but the processor never answered, so whether it charged the customer is unknown.",
    ),
    Route(
        C.ISSUER_DECLINE, "high",
        (Sign(lambda f: f.snapshot.processor_state is ProcessorState.REJECTED, "The issuer did not decline the charge."),),
        (E.PROCESSOR_REJECTED,),
        lambda f: f"The issuer declined the charge{_reason(f, E.PROCESSOR_REJECTED)}.",
    ),
    Route(
        C.GATEWAY_OUTAGE, "low",
        (Sign(lambda f: f.snapshot.processor_state is ProcessorState.UNREACHABLE, "The gateway could be reached."),),
        (E.PROCESSOR_UNREACHABLE,),
        lambda f: "The gateway refused the connection. No wider outage was reported at the time.",
    ),
    Route(
        C.BATCH_WORKER_CRASH, "low",
        (Sign(lambda f: f.snapshot.processor_state is ProcessorState.NOT_SENT, "The charge request had already been sent."),),
        (E.BATCH_ITEM_FAILED,),
        lambda f: "The batch gave up on this payment before sending it. No worker crash was reported.",
    ),
    Route(
        C.DUPLICATE_RETRY, "medium",
        (Sign(lambda f: bool(f.suspected_duplicate_ids), "No matching payment was found."),),
        (E.PAYMENT_INITIATED,),
        lambda f: f"This looks like the same purchase as {', '.join(f.suspected_duplicate_ids)}, sent again with a "
        "new idempotency key.",
    ),
)


def weigh(facts: Facts) -> tuple[RootCause, list[Hypothesis]]:
    """Return the leading cause, and one line per cause saying where it stands."""
    leading: Route | None = None
    best: dict[RootCauseCode, tuple[Hypothesis, bool]] = {}
    for route in ROUTES:
        missing = [sign for sign in route.signs if not sign.present(facts)]
        if not missing and leading is None:
            leading = route
        complete = not missing
        candidate = Hypothesis(
            code=route.code,
            verdict="leading" if route is leading else "possible" if complete else "ruled_out",
            scope=route.scope,
            reason=route.explain(facts) if complete else missing[0].absent,
            signs_found=len(route.signs) - len(missing),
            signs_needed=len(route.signs),
            evidence_event_ids=facts.ids(*route.shown_by) if complete else [],
        )
        # A cause with several routes is as strong as its first complete one.
        if route.code not in best or (complete and not best[route.code][1]):
            best[route.code] = (candidate, complete)

    order = {"leading": 0, "possible": 1, "ruled_out": 2}
    hypotheses = sorted(
        (hypothesis for hypothesis, _ in best.values()),
        key=lambda h: (order[h.verdict], -h.signs_found / h.signs_needed),
    )
    if leading is None:
        return RootCause(
            code=C.UNKNOWN, scope="transaction", confidence="low",
            summary="The events do not show why this payment is in this state.",
            evidence_event_ids=[facts.events[-1].event_id],
        ), hypotheses
    return RootCause(
        code=leading.code,
        scope=leading.scope,
        summary=leading.explain(facts),
        confidence=leading.confidence,
        evidence_event_ids=facts.ids(*leading.shown_by) or [facts.events[-1].event_id],
    ), hypotheses


def kinds_that_show(code: RootCauseCode) -> frozenset[E]:
    return frozenset(kind for route in ROUTES if route.code is code for kind in route.shown_by)
