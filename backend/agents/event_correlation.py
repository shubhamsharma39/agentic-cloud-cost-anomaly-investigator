"""Event Correlation Agent: finds every event that belongs to the payment."""

from backend.agents.base import AgentResult
from backend.correlation.engine import correlate
from backend.text import plural
from backend.workflows.state import InvestigationContext, InvestigationState


async def correlate_events(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    transaction = next(t for t in correlate(state["events"]) if t.case_id == state["case_id"])
    services = {event.service for event in transaction.events}
    keys = list(dict.fromkeys(link.key.replace("_", " ") for link in transaction.links))
    joined = f", joined by {', '.join(keys)}" if keys else ""
    return AgentResult(
        updates={"transaction": transaction},
        summary=f"Found {plural(len(transaction.events), 'event')} from {plural(len(services), 'service')}{joined}.",
        evidence_event_ids=[event.event_id for event in transaction.events],
    )
