"""Recovery policy: the numbers and lists the safety engine enforces."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class RecoveryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    max_attempts: int = Field(ge=1)
    # Any reason code not listed here is treated as final.
    retryable_reason_codes: frozenset[str]
    # A currency with no ceiling can never be retried without a person.
    retry_amount_ceiling_minor: dict[str, int]
    acknowledgement_grace_seconds: int = Field(ge=0)
    ledger_grace_seconds: int = Field(ge=0)
    settlement_sla_hours: float = Field(gt=0)
    duplicate_window_minutes: float = Field(gt=0)
    clock_skew_tolerance_seconds: float = Field(ge=0)
    shared_failure_minimum: int = Field(ge=2)
    shared_failure_window_minutes: float = Field(gt=0)

    @classmethod
    def load(cls, path: Path) -> "RecoveryPolicy":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))
