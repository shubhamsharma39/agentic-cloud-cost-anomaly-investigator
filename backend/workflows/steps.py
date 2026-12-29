"""The agents in an investigation, in the order they run. Every workflow engine builds its graph from this list.

    correlation -> timeline -> failure analysis -> reconciliation
        -> [evidence investigation -> root cause <-> evidence critic]
        -> safety engine -> recovery recommendation -> safety enforcement

The bracketed part is skipped for healthy payments (`needs_root_cause`). The critic can send a model's
explanation back to the root cause agent once (`needs_revision`). The safety engine runs before the recovery
agent so the agent can explain the verdict, and again after it so the agent cannot loosen it.
"""

from backend.agents.base import AgentResult, AgentSpec
from backend.agents.event_correlation import correlate_events
from backend.agents.evidence_critic import review_root_cause
from backend.agents.evidence_investigation import investigate_evidence
from backend.agents.failure_analysis import analyse_failure
from backend.agents.reconciliation_analysis import analyse_reconciliation
from backend.agents.recovery_recommendation import finalise, propose_recovery
from backend.agents.root_cause_analysis import analyse_root_cause
from backend.agents.timeline_reconstruction import reconstruct_timeline
from backend.safety.engine import SafetyInput, evaluate
from backend.workflows.state import InvestigationContext, InvestigationState


async def evaluate_safety(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    verdict = evaluate(
        SafetyInput(
            transaction=state["transaction"],
            snapshot=state["snapshot"],
            reconciliation=state["reconciliation"],
            status=state["status"],
            incident=state.get("incident"),
            suspected_duplicate_ids=state["suspected_duplicate_ids"],
        ),
        context.policy,
    )
    passed = sum(check.passed for check in verdict.checks)
    outcome = "A retry is allowed" if verdict.retry_permitted else "A retry is not allowed"
    return AgentResult({"verdict": verdict}, f"{outcome}: {passed} of {len(verdict.checks)} checks passed.")


AGENTS = (
    AgentSpec("event_correlation", "Event correlation", correlate_events),
    AgentSpec("timeline_reconstruction", "Timeline", reconstruct_timeline),
    AgentSpec("failure_analysis", "Failure analysis", analyse_failure),
    AgentSpec("reconciliation_analysis", "Reconciliation", analyse_reconciliation),
    AgentSpec("evidence_investigation", "Evidence search", investigate_evidence),
    AgentSpec("root_cause_analysis", "Root cause", analyse_root_cause),
    AgentSpec("evidence_critic", "Evidence critic", review_root_cause),
    AgentSpec("safety_engine", "Safety engine", evaluate_safety),
    AgentSpec("recovery_recommendation", "Recovery proposal", propose_recovery),
    AgentSpec("safety_enforcement", "Safety sign-off", finalise),
)
