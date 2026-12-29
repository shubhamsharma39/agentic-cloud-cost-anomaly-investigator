"""Answers "what would the safety engine do?" for a payment built from a few facts.

It writes a small log from the facts and runs the real pipeline on it. Nothing is stored.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from backend.agents.tools import MemorySource
from backend.assessment import assess
from backend.config import WorkflowEngine
from backend.correlation.engine import correlate
from backend.correlation.timeline import reconstruct
from backend.domain import (
    Case,
    Investigation,
    PaymentEvent,
    RecoveryAction,
    Service,
    TimelineEntry,
)
from backend.domain import EventType as E
from backend.safety.engine import enforce
from backend.safety.policy import RecoveryPolicy
from backend.workflows.investigation import investigate, surrounding_infrastructure

_GATEWAY = "gw-halcyon"
_KEY = "idem_simulated"


class SimulationRequest(BaseModel):
    """The facts of an imaginary payment, and what an imaginary model says to do about it."""

    processor: Literal["accepted", "declined", "temporary_decline", "unreachable", "no_answer", "conflicting", "not_sent"] = "accepted"
    timed_out: bool = True
    ledger: Literal["posted", "failed", "missing"] = "missing"
    database_error: bool = False
    failed_attempts_before: int = Field(default=0, ge=0, le=4)
    idempotency_key: Literal["reused", "changed", "missing"] = "reused"
    outage_open: bool = False
    retry_forbidden: bool = False
    amount_minor: int = Field(default=500_000, ge=100, le=100_000_000)
    model_says: list[RecoveryAction] = Field(default=[RecoveryAction.RETRY], min_length=1, max_length=3)


class SimulationResult(BaseModel):
    case: Case
    timeline: list[TimelineEntry]
    investigation: Investigation
    model_says: list[RecoveryAction]
    final_actions: list[RecoveryAction]
    overridden: bool


async def simulate(
    request: SimulationRequest, policy: RecoveryPolicy, engine: WorkflowEngine = "langgraph"
) -> SimulationResult:
    now = datetime.now(UTC)
    events = _write_log(request, now - timedelta(minutes=20))
    assessment = assess(events, policy, now)
    [case] = assessment.cases
    source = MemorySource(events, assessment.cases, assessment.incidents)
    async for item in investigate(case, source, policy=policy, now=now, engine=engine):
        pass
    final = enforce(request.model_says, case.verdict)
    [transaction] = correlate(events)
    return SimulationResult(
        case=case,
        timeline=reconstruct(transaction.events, await surrounding_infrastructure(case, source)),
        investigation=item,
        model_says=request.model_says,
        final_actions=final,
        overridden=set(final) != set(request.model_says),
    )


def _write_log(facts: SimulationRequest, start: datetime) -> list[PaymentEvent]:
    events: list[PaymentEvent] = []

    def add(seconds: float, service: Service, kind: E, message: str, **fields) -> None:
        events.append(
            PaymentEvent(
                event_id=f"evt_sim_{len(events) + 1}", timestamp=start + timedelta(seconds=seconds), service=service,
                event_type=kind, message=message, synthetic=True, **fields,
            )
        )

    money = {"amount_minor": facts.amount_minor, "currency": "INR"}
    if facts.outage_open:
        add(0, Service.PROCESSOR, E.PROCESSOR_OUTAGE_STARTED, "Health check failing", resource=_GATEWAY, reason_code="gateway_unavailable")

    attempts = facts.failed_attempts_before + 1
    for number in range(1, attempts + 1):
        at, trace = 1 + (number - 1) * 60, f"tr_sim_{number}"
        key = None if facts.idempotency_key == "missing" else _KEY
        if number > 1 and facts.idempotency_key == "changed":
            key = f"{_KEY}_{number}"
        who = {"transaction_id": "TXN-SIM", "trace_id": trace, "idempotency_key": key, "attempt": number}
        if number == 1:
            add(at, Service.PAYMENT, E.PAYMENT_INITIATED, "Payment started", **who, **money)
            if facts.retry_forbidden:
                add(at, Service.POLICY, E.POLICY_RECORDED, "Automatic retry not allowed", transaction_id="TXN-SIM", retry_allowed=False, retry_limit=3)
        else:
            add(at, Service.RETRY, E.RETRY_ATTEMPTED, f"Attempt {number}", **who)
        outcome = facts.processor if number == attempts else "unreachable"
        _write_attempt(add, outcome, at, trace, f"PR-SIM{number}", facts)
    return events


def _write_attempt(add, outcome: str, at: float, trace: str, reference: str, facts: SimulationRequest) -> None:
    sent = {"transaction_id": "TXN-SIM", "trace_id": trace, "resource": _GATEWAY}
    answered = {"trace_id": trace, "processor_ref": reference, "resource": _GATEWAY}
    if outcome == "unreachable":
        add(at + 1, Service.PROCESSOR, E.PROCESSOR_UNREACHABLE, "Connection refused", **sent, reason_code="connection_refused")
        return
    if outcome == "not_sent":
        add(at + 1, Service.BATCH, E.BATCH_ITEM_FAILED, "Abandoned before it was sent", transaction_id="TXN-SIM", reason_code="worker_crashed")
        return
    add(at + 1, Service.PROCESSOR, E.PROCESSOR_REQUEST_SENT, "Charge request sent", **sent)
    if outcome in ("accepted", "conflicting"):
        add(at + 2, Service.PROCESSOR, E.PROCESSOR_ACCEPTED, "Charge accepted", **answered)
    if outcome in ("declined", "temporary_decline", "conflicting"):
        reason = "issuer_unavailable" if outcome == "temporary_decline" else "do_not_honor"
        add(at + 3, Service.PROCESSOR, E.PROCESSOR_REJECTED, "Charge declined", **answered, reason_code=reason)
    if facts.database_error:
        add(at + 4, Service.DATABASE, E.DB_CONNECTION_ERROR, "Could not get a connection", trace_id=trace, reason_code="pool_timeout", resource="ledger-db-primary")
    if facts.ledger != "missing":
        posted = facts.ledger == "posted"
        add(
            at + 5, Service.LEDGER, E.LEDGER_POSTED if posted else E.LEDGER_POST_FAILED,
            "Entry posted" if posted else "Entry refused", processor_ref=reference, trace_id=trace,
            amount_minor=facts.amount_minor, currency="INR", reason_code=None if posted else "account_locked",
        )
    if facts.timed_out:
        add(at + 31, Service.PAYMENT, E.PAYMENT_TIMEOUT, "No response within 30 s", transaction_id="TXN-SIM", trace_id=trace, reason_code="timeout")
