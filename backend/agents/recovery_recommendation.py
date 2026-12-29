"""Recovery Recommendation Agent: proposes what an operator should do next.

It only proposes. `finalise` passes the proposal through the safety engine before it becomes a
recommendation, and no other code creates one.
"""

import logging

from pydantic import BaseModel, Field

from backend.agents.base import AgentResult
from backend.agents.evidence_critic import evidence_pool, unknown_identifiers
from backend.domain import (
    CaseStatus,
    DiscrepancyCode,
    ProposedRecovery,
    ReasoningSource,
    Recommendation,
    RecoveryAction,
)
from backend.safety.engine import enforce
from backend.services.llm import LLMError
from backend.services.telemetry import LLM_CALLS
from backend.text import plural
from backend.workflows.state import InvestigationContext, InvestigationState

logger = logging.getLogger(__name__)

_TASK = (
    "Recommend the recovery actions for this payment and explain why in two or three sentences for the operator. "
    "`safety` is the deterministic verdict. You may recommend something stricter than it, such as adding ESCALATE "
    "when the evidence is unclear, but anything looser will be discarded. Cite the event_id of every event you "
    "rely on, chosen only from `citable_event_ids`."
)

_DISCREPANCY_STEPS = {
    DiscrepancyCode.ACCEPTED_NOT_POSTED: "Post the missing ledger entry against the original processor reference.",
    DiscrepancyCode.POSTED_NOT_ACCEPTED: "Ask the processor whether it has a charge for this record.",
    DiscrepancyCode.DUPLICATE_CAPTURE: "Confirm with the processor which charges were captured.",
    DiscrepancyCode.DUPLICATE_LEDGER_POST: "Check which ledger entry is the correct one.",
    DiscrepancyCode.LEDGER_AMOUNT_MISMATCH: "Compare the ledger amount with the processor's record.",
    DiscrepancyCode.SETTLEMENT_OVERDUE: "Look for this reference in the latest settlement file, then ask the processor.",
    DiscrepancyCode.SETTLEMENT_AMOUNT_MISMATCH: "Check the settlement file for fees or adjustments on this reference.",
}


class RecoveryDraft(BaseModel):
    """The shape Gemini must answer in."""

    actions: list[RecoveryAction] = Field(min_length=1, max_length=3)
    rationale: str = Field(min_length=1, max_length=900)
    evidence_event_ids: list[str] = Field(min_length=1)


async def propose_recovery(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    verdict, cause = state["verdict"], state["root_cause"]
    proposal = ProposedRecovery(
        actions=verdict.actions, rationale=verdict.reason, evidence_event_ids=cause.evidence_event_ids
    )
    note = ""
    if context.reasoner:
        try:
            proposal = await _ask_model(state, context)
            LLM_CALLS.labels("recovery_recommendation", "used").inc()
        except LLMError as error:
            LLM_CALLS.labels("recovery_recommendation", "failed").inc()
            logger.warning("Recovery for %s fell back to rules: %s", state["case_id"], error)
            note = f" Gemini was not used: {error}."
    return AgentResult(
        {"proposal": proposal}, f"Proposed: {_join(proposal.actions)}.{note}", proposal.evidence_event_ids, proposal.source
    )


async def _ask_model(state: InvestigationState, context: InvestigationContext) -> ProposedRecovery:
    citable = [event.event_id for event in evidence_pool(state)]
    evidence = {
        "status": state["status"],
        "root_cause": state["root_cause"].model_dump(mode="json", include={"code", "summary", "evidence_event_ids"}),
        "discrepancies": [d.model_dump(mode="json") for d in state["reconciliation"].discrepancies],
        "safety": state["verdict"].model_dump(mode="json"),
        "citable_event_ids": citable,
    }
    draft = await context.reasoner.answer(_TASK, evidence, RecoveryDraft)
    if unknown := set(draft.evidence_event_ids) - set(citable):
        raise LLMError(f"it cited {plural(len(unknown), 'event')} outside this payment")
    if invented := unknown_identifiers(draft.rationale, state):
        raise LLMError(f"it mentioned {', '.join(invented)}, which the evidence does not")
    return ProposedRecovery(
        actions=list(dict.fromkeys(draft.actions)),
        rationale=draft.rationale,
        evidence_event_ids=draft.evidence_event_ids,
        source=ReasoningSource.GEMINI,
    )


async def finalise(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    proposal, verdict = state["proposal"], state["verdict"]
    actions = enforce(proposal.actions, verdict)
    overridden = set(actions) != set(proposal.actions)
    recommendation = Recommendation(
        actions=actions,
        # An explanation of a rejected proposal would argue for the wrong action.
        rationale=verdict.reason if overridden else proposal.rationale,
        next_steps=_next_steps(state, actions),
        evidence_event_ids=proposal.evidence_event_ids,
        proposed_actions=proposal.actions,
        overridden=overridden,
        source=ReasoningSource.RULES if overridden else proposal.source,
    )
    summary = (
        f"Proposal rejected. Required: {_join(actions)}."
        if overridden
        else f"Approved: {_join(actions)}."
    )
    return AgentResult({"recommendation": recommendation}, summary, recommendation.evidence_event_ids)


def _next_steps(state: InvestigationState, actions: list[RecoveryAction]) -> list[str]:
    snapshot, incident = state["snapshot"], state.get("incident")
    steps: list[str] = []
    if RecoveryAction.RETRY in actions:
        steps.append(f"Retry with the original idempotency key, {snapshot.idempotency_keys[0]}.")
        steps.append("Confirm the processor's answer before closing the case.")
    if state["status"] is CaseStatus.DECLINED:
        steps.append("Ask the customer for another payment method.")
    elif RecoveryAction.RETRY not in actions and len(actions) > 1:
        steps.append("Block further automatic retries for this payment.")
    if RecoveryAction.HOLD_FOR_VERIFICATION in actions:
        if incident and incident.is_open:
            steps.append(f"Wait until {incident.resource} recovers, then investigate again.")
        else:
            keys = ", ".join(snapshot.idempotency_keys) or "the trace ID"
            steps.append(f"Ask the processor for the status of {keys}.")
            steps.append("Investigate again once the processor has answered.")
    if state["suspected_duplicate_ids"]:
        steps.append(f"Compare with {', '.join(state['suspected_duplicate_ids'])} before doing anything else.")
    if {RecoveryAction.RECONCILE, RecoveryAction.ESCALATE} & set(actions):
        steps.extend(_DISCREPANCY_STEPS[d.code] for d in state["reconciliation"].discrepancies)
    if RecoveryAction.ESCALATE in actions:
        steps.append("Hand the case to a payment specialist with this evidence attached.")
    return steps or ["Nothing to do."]


def _join(actions: list[RecoveryAction]) -> str:
    return ", ".join(action.replace("_", " ").lower() for action in actions)
