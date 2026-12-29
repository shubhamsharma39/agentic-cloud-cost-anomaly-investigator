"""Reconciliation Analysis Agent: compares processor, ledger and settlement."""

from backend.agents.base import AgentResult
from backend.reconciliation.engine import reconcile
from backend.workflows.state import InvestigationContext, InvestigationState


async def analyse_reconciliation(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    report = reconcile(state["transaction"], state["snapshot"], context.policy, context.now)
    if report.consistent:
        summary = "No disagreement between processor, ledger and settlement."
    else:
        summary = " ".join(discrepancy.detail for discrepancy in report.discrepancies)
    evidence = list(dict.fromkeys(event_id for d in report.discrepancies for event_id in d.event_ids))
    return AgentResult({"reconciliation": report}, summary, evidence)
