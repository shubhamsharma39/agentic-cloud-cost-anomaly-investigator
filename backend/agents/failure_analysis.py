"""Failure Analysis Agent: works out each system's state, and whether the failure is shared."""

from backend.agents.base import AgentResult
from backend.domain import CaseStatus, RootCause, RootCauseCode
from backend.reconciliation.engine import classify, reconcile
from backend.reconciliation.snapshot import build_snapshot
from backend.text import plural
from backend.workflows.state import InvestigationContext, InvestigationState

_FINDINGS = {
    CaseStatus.COMPLETED: "The payment completed.",
    CaseStatus.IN_FLIGHT: "The payment is still moving and within its time limits.",
    CaseStatus.DECLINED: "The issuer declined the payment.",
    CaseStatus.FAILED: "No attempt charged the customer.",
    CaseStatus.UNCERTAIN: "At least one attempt never got an answer.",
    CaseStatus.INCONSISTENT: "The money moved, but the records do not agree.",
    CaseStatus.DUPLICATE: "The payment was recorded more than once.",
    CaseStatus.CONFLICTING: "The processor contradicted itself.",
}


async def analyse_failure(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    transaction, incident = state["transaction"], state.get("incident")
    snapshot = build_snapshot(transaction)
    status = classify(snapshot, reconcile(transaction, snapshot, context.policy, context.now), context.policy, context.now)

    summary = _FINDINGS[status]
    if incident:
        others = len(incident.case_ids) - 1
        summary += f" {incident.title} on {incident.resource} also hit {plural(others, 'other payment')}."
    updates = {"snapshot": snapshot, "status": status}
    if not needs_root_cause({**state, **updates}):
        updates["root_cause"] = RootCause(
            code=RootCauseCode.NO_FAILURE,
            scope="transaction",
            summary=summary,
            confidence="high",
            evidence_event_ids=[transaction.events[-1].event_id],
        )
    return AgentResult(updates, summary, incident.evidence_event_ids[:2] if incident else [])


def needs_root_cause(state: InvestigationState) -> bool:
    healthy = state["status"] in (CaseStatus.COMPLETED, CaseStatus.IN_FLIGHT)
    return not healthy or bool(state["suspected_duplicate_ids"])
