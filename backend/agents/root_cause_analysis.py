"""Root Cause Analysis Agent: explains why the payment failed, citing the events that show it.

Deterministic hypothesis testing always produces an answer. When Gemini is configured it explains the same
evidence in its own words, and the evidence critic then decides whether that explanation may be used.
"""

import logging
from typing import Literal

from pydantic import BaseModel, Field

from backend.agents.base import AgentResult, evidence_for_model
from backend.agents.evidence_critic import evidence_pool
from backend.agents.hypotheses import Facts, weigh
from backend.domain import ReasoningSource, RootCause, RootCauseCode
from backend.services.llm import LLMError
from backend.services.telemetry import LLM_CALLS
from backend.workflows.state import InvestigationContext, InvestigationState

logger = logging.getLogger(__name__)

_TASK = (
    "Explain the root cause of this payment's problem in two or three sentences, and cite the event_id of every event "
    "you rely on. `hypotheses` lists every known cause: choose the code of one that is leading or possible, or UNKNOWN. "
    "A cause marked ruled_out contradicts the evidence. Use the `scope` given for the cause you choose: infrastructure "
    "means it is shared with other payments. If `rejected_because` is present, your previous answer was "
    "rejected for those reasons, so fix them."
)


class RootCauseDraft(BaseModel):
    """The shape Gemini must answer in."""

    code: RootCauseCode
    scope: Literal["infrastructure", "transaction"]
    summary: str = Field(min_length=1, max_length=900)
    confidence: Literal["high", "medium", "low"]
    evidence_event_ids: list[str] = Field(min_length=1, max_length=60)


async def analyse_root_cause(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    facts = Facts(
        status=state["status"],
        snapshot=state["snapshot"],
        reconciliation=state["reconciliation"],
        incident=state.get("incident"),
        suspected_duplicate_ids=state["suspected_duplicate_ids"],
        events=evidence_pool(state),
    )
    rule_cause, hypotheses = weigh(facts)
    updates = {"rule_cause": rule_cause, "hypotheses": hypotheses}
    cause, note = rule_cause, ""
    if context.reasoner:
        try:
            cause = await _ask_model({**state, **updates}, context, rule_cause)
            LLM_CALLS.labels("root_cause_analysis", "used").inc()
        except LLMError as error:
            LLM_CALLS.labels("root_cause_analysis", "failed").inc()
            logger.warning("Root cause for %s fell back to rules: %s", state["case_id"], error)
            note = f" Gemini was not used: {error}."
    ruled_out = sum(hypothesis.verdict == "ruled_out" for hypothesis in hypotheses)
    if cause.source is ReasoningSource.RULES:
        note = f" Ruled out {ruled_out} of {len(hypotheses)} known causes.{note}"
    return AgentResult({**updates, "root_cause": cause}, cause.summary + note, cause.evidence_event_ids, cause.source)


async def _ask_model(state: InvestigationState, context: InvestigationContext, rule: RootCause) -> RootCause:
    incident, critique = state.get("incident"), state.get("critique")
    evidence = {
        "status": state["status"],
        "states": state["snapshot"].model_dump(mode="json", include={
            "payment_state", "processor_state", "database_state", "ledger_state", "settlement_state", "idempotency_state",
        }),
        "incident": incident and {
            "title": incident.title, "resource": incident.resource,
            "affected_payments": len(incident.case_ids), "still_open": incident.is_open,
        },
        "hypotheses": [h.model_dump(mode="json", include={"code", "verdict", "scope", "reason"}) for h in state["hypotheses"]],
        "lookups": [call.finding for step in state["steps"] for call in step.tool_calls],
        "events": evidence_for_model(evidence_pool(state)),
    }
    if critique:
        evidence["rejected_because"] = [check.detail for check in critique.checks if not check.passed]
    draft = await context.reasoner.answer(_TASK, evidence, RootCauseDraft)
    return RootCause(
        **draft.model_dump(),
        source=ReasoningSource.GEMINI,
        rule_code=rule.code if rule.code is not draft.code else None,
    )
