"""Domain model shared by every layer.

Money is always an integer in minor units (paise, cents). Timestamps are always timezone-aware.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


# --- Events -----------------------------------------------------------------------------------


class Service(StrEnum):
    PAYMENT = "payment-service"
    RETRY = "retry-service"
    PROCESSOR = "processor-gateway"
    BATCH = "batch-processor"
    DATABASE = "database"
    LEDGER = "ledger"
    SETTLEMENT = "settlement"
    POLICY = "safety-policy"


class EventType(StrEnum):
    PAYMENT_INITIATED = "PAYMENT_INITIATED"
    PAYMENT_TIMEOUT = "PAYMENT_TIMEOUT"
    PAYMENT_COMPLETED = "PAYMENT_COMPLETED"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    RETRY_ATTEMPTED = "RETRY_ATTEMPTED"

    PROCESSOR_REQUEST_SENT = "PROCESSOR_REQUEST_SENT"
    PROCESSOR_ACCEPTED = "PROCESSOR_ACCEPTED"
    PROCESSOR_REJECTED = "PROCESSOR_REJECTED"
    # The connection was refused, so the request never left our side.
    PROCESSOR_UNREACHABLE = "PROCESSOR_UNREACHABLE"
    PROCESSOR_OUTAGE_STARTED = "PROCESSOR_OUTAGE_STARTED"
    PROCESSOR_OUTAGE_ENDED = "PROCESSOR_OUTAGE_ENDED"

    BATCH_STARTED = "BATCH_STARTED"
    BATCH_ITEM_FAILED = "BATCH_ITEM_FAILED"
    BATCH_WORKER_CRASHED = "BATCH_WORKER_CRASHED"
    BATCH_WORKER_RECOVERED = "BATCH_WORKER_RECOVERED"
    BATCH_FINISHED = "BATCH_FINISHED"

    DB_CONNECTION_ERROR = "DB_CONNECTION_ERROR"
    DB_POOL_EXHAUSTED = "DB_POOL_EXHAUSTED"
    DB_POOL_RECOVERED = "DB_POOL_RECOVERED"

    LEDGER_POSTED = "LEDGER_POSTED"
    LEDGER_POST_FAILED = "LEDGER_POST_FAILED"

    SETTLEMENT_PENDING = "SETTLEMENT_PENDING"
    SETTLEMENT_SETTLED = "SETTLEMENT_SETTLED"

    # Limits set for one payment. They can only be stricter than the global policy.
    POLICY_RECORDED = "POLICY_RECORDED"


class PaymentEvent(BaseModel):
    """One normalized log event from any payment service."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1, max_length=64)
    timestamp: AwareDatetime
    service: Service
    event_type: EventType

    transaction_id: str | None = Field(default=None, max_length=64)
    trace_id: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=128)
    processor_ref: str | None = Field(default=None, max_length=64)
    batch_id: str | None = Field(default=None, max_length=64)

    attempt: int | None = Field(default=None, ge=1)
    amount_minor: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    merchant_id: str | None = Field(default=None, max_length=64)
    customer_id: str | None = Field(default=None, max_length=64)
    # The shared infrastructure involved: a database instance, gateway, or batch worker.
    resource: str | None = Field(default=None, max_length=64)
    reason_code: str | None = Field(default=None, max_length=64)
    message: str = Field(default="", max_length=500)
    retry_allowed: bool | None = None
    retry_limit: int | None = Field(default=None, ge=0)

    # The prototype refuses anything that is not explicitly labelled synthetic.
    synthetic: Literal[True]


# --- Reconstructed transaction state ------------------------------------------------------------


class AttemptOutcome(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    CONFLICTING = "CONFLICTING"
    NO_ACK = "NO_ACK"  # Sent, never answered. The outcome is unknown.
    UNREACHABLE = "UNREACHABLE"  # Never delivered.
    NOT_SENT = "NOT_SENT"


class PaymentState(StrEnum):
    INITIATED = "INITIATED"
    TIMEOUT = "TIMEOUT"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class ProcessorState(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    CONFLICTING = "CONFLICTING"
    NO_ACK = "NO_ACK"
    UNREACHABLE = "UNREACHABLE"
    NOT_SENT = "NOT_SENT"


class DatabaseState(StrEnum):
    HEALTHY = "HEALTHY"
    CONNECTION_ERROR = "CONNECTION_ERROR"


class LedgerState(StrEnum):
    POSTED = "POSTED"
    POSTED_TWICE = "POSTED_TWICE"
    POST_FAILED = "POST_FAILED"
    NOT_POSTED = "NOT_POSTED"


class SettlementState(StrEnum):
    SETTLED = "SETTLED"
    PENDING = "PENDING"
    NONE = "NONE"


class IdempotencyState(StrEnum):
    UNIQUE = "UNIQUE"  # One key, one attempt.
    REUSED = "REUSED"  # One key carried across retries, as intended.
    CHANGED = "CHANGED"  # A retry used a different key.
    MISMATCHED = "MISMATCHED"  # One key was used for different amounts.
    MISSING = "MISSING"


class CaseStatus(StrEnum):
    COMPLETED = "COMPLETED"
    IN_FLIGHT = "IN_FLIGHT"
    DECLINED = "DECLINED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"
    INCONSISTENT = "INCONSISTENT"
    DUPLICATE = "DUPLICATE"
    CONFLICTING = "CONFLICTING"


#: Statuses that need nothing from an operator.
SETTLED_STATUSES = frozenset({CaseStatus.COMPLETED, CaseStatus.IN_FLIGHT, CaseStatus.DECLINED})


class ProcessorAttempt(BaseModel):
    number: int
    outcome: AttemptOutcome
    started_at: AwareDatetime
    processor_refs: list[str] = []
    idempotency_key: str | None = None
    reason_code: str | None = None
    event_ids: list[str] = []


class TransactionSnapshot(BaseModel):
    """What every system believes about one payment, derived only from its events."""

    payment_state: PaymentState
    processor_state: ProcessorState
    database_state: DatabaseState
    ledger_state: LedgerState
    settlement_state: SettlementState
    idempotency_state: IdempotencyState

    attempts: list[ProcessorAttempt]
    accepted_refs: list[str]
    conflicting_refs: list[str]
    idempotency_keys: list[str]
    # From the payment's own policy record, when it has one.
    retry_forbidden: bool = False
    retry_limit: int | None = None

    amount_minor: int | None
    currency: str | None
    ledger_amount_minor: int | None = None
    settlement_amount_minor: int | None = None

    accepted_at: AwareDatetime | None
    first_event_at: AwareDatetime
    last_event_at: AwareDatetime

    @property
    def captured(self) -> bool:
        """True when any system shows the money moved, even if an acknowledgement is missing."""
        return bool(
            self.accepted_refs
            or self.ledger_state in (LedgerState.POSTED, LedgerState.POSTED_TWICE)
            or self.settlement_state is not SettlementState.NONE
        )


# --- Correlation ----------------------------------------------------------------------------------


class CorrelationLink(BaseModel):
    """Why a set of events was joined: they share this identifier value."""

    key: str
    value: str
    event_ids: list[str]
    services: list[Service]


class CorrelatedTransaction(BaseModel):
    case_id: str
    transaction_ids: list[str]
    events: list[PaymentEvent]
    links: list[CorrelationLink]
    batch_id: str | None = None
    merchant_id: str | None = None
    customer_id: str | None = None


class TimelineEntry(BaseModel):
    event_id: str
    timestamp: AwareDatetime
    offset_ms: int
    service: Service
    event_type: EventType
    title: str
    detail: str
    tone: Literal["neutral", "good", "warning", "critical"]
    # True for infrastructure events that belong to an incident rather than this payment.
    context: bool = False


class IncidentKind(StrEnum):
    DB_POOL_EXHAUSTION = "DB_POOL_EXHAUSTION"
    GATEWAY_OUTAGE = "GATEWAY_OUTAGE"
    BATCH_WORKER_CRASH = "BATCH_WORKER_CRASH"
    # Many payments failed the same way at once, with no infrastructure event to explain it.
    SHARED_FAILURE = "SHARED_FAILURE"


class Incident(BaseModel):
    incident_id: str
    kind: IncidentKind
    title: str
    resource: str
    started_at: AwareDatetime
    ended_at: AwareDatetime | None
    case_ids: list[str]
    #: Total at risk per currency, because amounts in different currencies cannot be added.
    amounts_minor: dict[str, int]
    evidence_event_ids: list[str]

    @property
    def is_open(self) -> bool:
        return self.ended_at is None


# --- Reconciliation -------------------------------------------------------------------------------


class DiscrepancyCode(StrEnum):
    ACCEPTED_NOT_POSTED = "ACCEPTED_NOT_POSTED"
    POSTED_NOT_ACCEPTED = "POSTED_NOT_ACCEPTED"
    DUPLICATE_CAPTURE = "DUPLICATE_CAPTURE"
    DUPLICATE_LEDGER_POST = "DUPLICATE_LEDGER_POST"
    LEDGER_AMOUNT_MISMATCH = "LEDGER_AMOUNT_MISMATCH"
    SETTLEMENT_OVERDUE = "SETTLEMENT_OVERDUE"
    SETTLEMENT_AMOUNT_MISMATCH = "SETTLEMENT_AMOUNT_MISMATCH"


class Discrepancy(BaseModel):
    code: DiscrepancyCode
    detail: str
    event_ids: list[str]


class SystemRecord(BaseModel):
    system: Literal["processor", "ledger", "settlement"]
    state: str
    amount_minor: int | None
    reference: str | None
    event_ids: list[str]


class ReconciliationReport(BaseModel):
    records: list[SystemRecord]
    discrepancies: list[Discrepancy]

    @property
    def consistent(self) -> bool:
        return not self.discrepancies


# --- Safety ---------------------------------------------------------------------------------------


class RecoveryAction(StrEnum):
    RETRY = "RETRY"
    DO_NOT_RETRY = "DO_NOT_RETRY"
    HOLD_FOR_VERIFICATION = "HOLD_FOR_VERIFICATION"
    RECONCILE = "RECONCILE"
    ESCALATE = "ESCALATE"


class SafetyCheck(BaseModel):
    rule: str
    label: str
    passed: bool
    detail: str
    event_ids: list[str] = []


class SafetyVerdict(BaseModel):
    """The deterministic decision. No agent can loosen it."""

    actions: list[RecoveryAction]
    reason: str
    checks: list[SafetyCheck]
    policy_version: str

    @property
    def retry_permitted(self) -> bool:
        return self.actions == [RecoveryAction.RETRY]


# --- Investigation --------------------------------------------------------------------------------


class ReasoningSource(StrEnum):
    RULES = "rules"
    GEMINI = "gemini"


class RootCauseCode(StrEnum):
    DB_POOL_EXHAUSTION = "DB_POOL_EXHAUSTION"
    GATEWAY_OUTAGE = "GATEWAY_OUTAGE"
    BATCH_WORKER_CRASH = "BATCH_WORKER_CRASH"
    LOST_ACKNOWLEDGEMENT = "LOST_ACKNOWLEDGEMENT"
    NO_ACKNOWLEDGEMENT = "NO_ACKNOWLEDGEMENT"
    DUPLICATE_RETRY = "DUPLICATE_RETRY"
    CONFLICTING_ACKNOWLEDGEMENTS = "CONFLICTING_ACKNOWLEDGEMENTS"
    DB_CONNECTION_FAILURE = "DB_CONNECTION_FAILURE"
    LEDGER_POSTING_FAILURE = "LEDGER_POSTING_FAILURE"
    LEDGER_MISMATCH = "LEDGER_MISMATCH"
    UNMATCHED_RECORD = "UNMATCHED_RECORD"
    SETTLEMENT_DELAY = "SETTLEMENT_DELAY"
    SETTLEMENT_MISMATCH = "SETTLEMENT_MISMATCH"
    ISSUER_DECLINE = "ISSUER_DECLINE"
    NO_FAILURE = "NO_FAILURE"
    UNKNOWN = "UNKNOWN"


class RootCause(BaseModel):
    code: RootCauseCode
    scope: Literal["infrastructure", "transaction"]
    summary: str
    confidence: Literal["high", "medium", "low"]
    evidence_event_ids: list[str]
    source: ReasoningSource = ReasoningSource.RULES
    # What the rules concluded, kept when the LLM reached a different code.
    rule_code: RootCauseCode | None = None


class Hypothesis(BaseModel):
    """One possible cause, tested against the evidence."""

    code: RootCauseCode
    verdict: Literal["leading", "possible", "ruled_out"]
    #: Whether this cause would be shared with other payments or belong to this one.
    scope: Literal["infrastructure", "transaction"] = "transaction"
    #: What supports the cause, or the first sign that is missing.
    reason: str
    signs_found: int
    signs_needed: int
    evidence_event_ids: list[str] = []


class ToolCall(BaseModel):
    """One read-only lookup made during an investigation."""

    tool: str
    arguments: dict[str, str]
    finding: str
    evidence_event_ids: list[str] = []
    #: Who asked for it: the fixed plan, or the model.
    requested_by: ReasoningSource = ReasoningSource.RULES


class CritiqueCheck(BaseModel):
    label: str
    passed: bool
    detail: str


class Critique(BaseModel):
    """A deterministic review of the root cause. An explanation that fails it is never shown as fact."""

    approved: bool
    checks: list[CritiqueCheck]
    #: How many model answers were rejected before this one was approved.
    rejected_answers: int = 0


class ProposedRecovery(BaseModel):
    actions: list[RecoveryAction]
    rationale: str
    evidence_event_ids: list[str]
    source: ReasoningSource = ReasoningSource.RULES


class Recommendation(BaseModel):
    actions: list[RecoveryAction]
    rationale: str
    next_steps: list[str]
    evidence_event_ids: list[str]
    proposed_actions: list[RecoveryAction]
    # True when the safety engine replaced what the recovery agent proposed.
    overridden: bool
    source: ReasoningSource


class AgentStep(BaseModel):
    agent: str
    label: str
    summary: str
    source: ReasoningSource = ReasoningSource.RULES
    duration_ms: float = 0
    evidence_event_ids: list[str] = []
    tool_calls: list[ToolCall] = []


class Investigation(BaseModel):
    investigation_id: str
    case_id: str
    started_at: AwareDatetime
    duration_ms: float
    steps: list[AgentStep]
    root_cause: RootCause
    hypotheses: list[Hypothesis] = []
    critique: Critique | None = None
    reconciliation: ReconciliationReport
    verdict: SafetyVerdict
    recommendation: Recommendation


class PriorityFactor(BaseModel):
    label: str
    points: int


class Priority(BaseModel):
    """How soon a person should look at a payment, and exactly why."""

    level: Literal["high", "medium", "low", "none"] = "none"
    score: int = 0
    factors: list[PriorityFactor] = []


class Case(BaseModel):
    """The stored read model for one payment. Rebuilt from events on every ingestion."""

    case_id: str
    transaction_ids: list[str]
    event_ids: list[str]
    batch_id: str | None
    merchant_id: str | None
    customer_id: str | None
    incident_id: str | None
    suspected_duplicate_ids: list[str]
    status: CaseStatus
    snapshot: TransactionSnapshot
    reconciliation: ReconciliationReport
    verdict: SafetyVerdict
    #: What the rules think went wrong, so failures can be grouped before anyone investigates.
    cause: RootCauseCode = RootCauseCode.NO_FAILURE
    cause_scope: Literal["infrastructure", "transaction"] = "transaction"
    priority: Priority = Priority()

    @property
    def needs_attention(self) -> bool:
        return self.status not in SETTLED_STATUSES or bool(self.suspected_duplicate_ids)


class ReviewDecision(StrEnum):
    ACKNOWLEDGED = "ACKNOWLEDGED"
    ESCALATED = "ESCALATED"
    DISPUTED = "DISPUTED"


class Review(BaseModel):
    case_id: str
    decision: ReviewDecision
    reviewer: str
    note: str
    created_at: AwareDatetime


class AuditEntry(BaseModel):
    audit_id: int
    created_at: datetime
    actor: str
    action: str
    case_id: str | None
    detail: dict
