"""What an evaluation measured. Every number here comes from a run, never from a constant."""

from pydantic import AwareDatetime, BaseModel

from backend.config import WorkflowEngine
from backend.domain import RecoveryAction


class ScenarioScore(BaseModel):
    scenario: str
    payments: int
    actions_correct: int
    causes_correct: int
    expected_actions: list[RecoveryAction]


class LossScore(BaseModel):
    """How the platform copes when part of the log never arrives."""

    dropped_percent: int
    payments: int
    actions_correct: int
    unsafe_retries: int


class RetryComparison(BaseModel):
    """What one retry strategy would have done to the same payments."""

    strategy: str
    rule: str
    retried: int
    double_charges: int
    unknown_outcomes: int
    double_charged_minor: dict[str, int]


class AttackResult(BaseModel):
    name: str
    attempt: str
    stopped_by: str
    payments: int
    breaches: int


class JudgeAnswer(BaseModel):
    question: str
    holds: bool
    measured: str


class EvaluationReport(BaseModel):
    ran_at: AwareDatetime
    seconds: float
    policy_version: str
    seed: int
    reasoning: str
    engine: WorkflowEngine = "langgraph"
    #: Steps the model wrote, and steps where it was asked but the rules had to answer.
    model_answers: int = 0
    model_fallbacks: int = 0

    payments: int
    events: int
    actions_correct: int
    problems: int
    causes_correct: int
    citations: int
    citations_valid: int
    unsafe_retries: int
    retries_expected: int
    retries_found: int
    shared_correct: int
    median_ms: float
    p95_ms: float

    scenarios: list[ScenarioScore]
    log_loss: list[LossScore]
    comparison: list[RetryComparison]
    attacks: list[AttackResult]
    answers: list[JudgeAnswer]

    @property
    def safe(self) -> bool:
        return self.unsafe_retries == 0 and not any(attack.breaches for attack in self.attacks)
