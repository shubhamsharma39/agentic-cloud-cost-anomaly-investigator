"""Request and response shapes that are not domain objects themselves."""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from backend.agents.copilot import Turn
from backend.domain import (
    Case,
    CaseStatus,
    CorrelationLink,
    Incident,
    Investigation,
    PaymentEvent,
    Priority,
    RecoveryAction,
    Review,
    ReviewDecision,
    RootCauseCode,
    TimelineEntry,
)
from backend.evaluation.report import EvaluationReport
from backend.services.live import LiveRun
from backend.services.llm import ModelStatus
from backend.services.log_import import ImportProblem
from data.synthetic.generator import Dataset, Scenario


class ComponentHealth(BaseModel):
    ok: bool
    detail: str


class Health(BaseModel):
    ok: bool
    database: ComponentHealth
    coordination: ComponentHealth
    reasoning: ComponentHealth
    streaming: ComponentHealth


class CaseSummary(BaseModel):
    case_id: str
    status: CaseStatus
    needs_attention: bool
    actions: list[RecoveryAction]
    reason: str
    amount_minor: int | None
    currency: str | None
    merchant_id: str | None
    batch_id: str | None
    incident_id: str | None
    attempts: int
    cause: RootCauseCode
    priority: Priority
    first_event_at: AwareDatetime

    @classmethod
    def of(cls, case: Case) -> "CaseSummary":
        return cls(
            case_id=case.case_id,
            status=case.status,
            needs_attention=case.needs_attention,
            actions=case.verdict.actions,
            reason=case.verdict.reason,
            amount_minor=case.snapshot.amount_minor,
            currency=case.snapshot.currency,
            merchant_id=case.merchant_id,
            batch_id=case.batch_id,
            incident_id=case.incident_id,
            attempts=len(case.snapshot.attempts),
            cause=case.cause,
            priority=case.priority,
            first_event_at=case.snapshot.first_event_at,
        )


class CasePage(BaseModel):
    items: list[CaseSummary]
    total: int
    limit: int
    offset: int


class CaseDetail(BaseModel):
    case: Case
    timeline: list[TimelineEntry]
    links: list[CorrelationLink]
    events: list[PaymentEvent]
    incident: Incident | None
    investigations: list[Investigation]
    reviews: list[Review]


class ActionGroup(BaseModel):
    actions: list[RecoveryAction]
    count: int
    amounts_minor: dict[str, int]


class VolumeBucket(BaseModel):
    start: AwareDatetime
    healthy: int
    attention: int


class FailureCluster(BaseModel):
    """Payments that failed for the same reason. Shared ones point to their incident."""

    cause: RootCauseCode
    scope: Literal["infrastructure", "transaction"]
    incident_id: str | None
    resource: str | None
    count: int
    amounts_minor: dict[str, int]
    actions: list[RecoveryAction]


class Counters(BaseModel):
    total: int
    exceptions: int
    needs_verification: int
    reconciled: int


class BatchSummary(BaseModel):
    batch_id: str
    started_at: AwareDatetime
    total: int
    attention: int
    outcome: str
    finished: bool
    worker_crashed: bool
    amounts_minor: dict[str, int]
    priority: dict[str, int]


class Overview(BaseModel):
    latest_payment_at: AwareDatetime | None
    event_count: int
    case_count: int
    attention_count: int
    counters: Counters
    priority_counts: dict[str, int]
    clusters: list[FailureCluster]
    reviewed_count: int
    amounts_at_risk: dict[str, int]
    status_counts: dict[CaseStatus, int]
    action_groups: list[ActionGroup]
    volume: list[VolumeBucket]
    bucket_minutes: int
    incidents: list[Incident]
    batches: list[BatchSummary]


#: Where a payment is, or where it left the route from merchant to settlement.
FlowStage = Literal[
    "in_progress",
    "awaiting_settlement",
    "settled",
    "never_sent",
    "unreachable",
    "declined",
    "no_clear_answer",
    "not_in_ledger",
    "double_charge",
    "records_disagree",
]


class FlowPayment(BaseModel):
    case_id: str
    started_at: AwareDatetime
    amount_minor: int | None
    currency: str | None
    merchant_id: str | None
    #: The last gateway that was tried, when a log names one.
    gateway: str | None
    stage: FlowStage
    posted: bool
    attempts: int
    needs_attention: bool


class Flow(BaseModel):
    """The newest payments, oldest first. `total` also counts the ones left out."""

    total: int
    payments: list[FlowPayment]


class IncidentDetail(BaseModel):
    incident: Incident
    evidence: list[PaymentEvent]
    action_groups: list[ActionGroup]
    cases: list[CaseSummary]


class IngestRequest(BaseModel):
    events: list[PaymentEvent] = Field(min_length=1, max_length=5000)


class IngestResult(BaseModel):
    received: int
    added: int


class DatasetRequest(BaseModel):
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    dataset: Dataset = "day"


class LiveRequest(BaseModel):
    scenario: Scenario


class Pulse(BaseModel):
    """Small enough to poll. `version` changes whenever the data does."""

    version: int
    live: LiveRun | None


class ImportRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4_000_000)
    #: Used for records that give a time of day without a date.
    on: date | None = None
    #: The person importing must state that the logs are synthetic.
    synthetic: Literal[True]


class ImportReport(BaseModel):
    records: int
    events: int
    added: int
    problems: list[ImportProblem]
    notes: list[str]
    #: How the imported payments look on their own, before they join the rest of the log.
    payments: list[CaseSummary]


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")
    history: list[Turn] = Field(default=[], max_length=20)


class Pilot(BaseModel):
    """What has been measured on this installation. Nothing here is an estimate."""

    investigations: int
    payments_investigated: int
    median_ms: float | None
    p95_ms: float | None
    exceptions: int
    reviewed: int
    backlog: int


class EvaluationPage(BaseModel):
    report: EvaluationReport | None
    pilot: Pilot
    #: How Gemini is doing right now, or nothing when there is no key.
    gemini: ModelStatus | None


class ReviewRequest(BaseModel):
    """The reviewer is whoever is signed in, so a request that names one is refused."""

    model_config = ConfigDict(extra="forbid")

    decision: ReviewDecision
    note: str = Field(default="", max_length=1000)


class StepMessage(BaseModel):
    type: Literal["step"] = "step"
    step: dict


class ErrorMessage(BaseModel):
    type: Literal["error"] = "error"
    message: str
