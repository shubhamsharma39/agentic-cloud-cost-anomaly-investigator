"""Timeline Reconstruction Agent: puts the payment's events in order, with incident context."""

from backend.agents.base import AgentResult
from backend.correlation.timeline import reconstruct
from backend.text import plural
from backend.workflows.state import InvestigationContext, InvestigationState


async def reconstruct_timeline(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    events = state["transaction"].events
    timeline = reconstruct(events, state["infrastructure_events"])
    seconds = (events[-1].timestamp - events[0].timestamp).total_seconds()
    surrounding = sum(entry.context for entry in timeline)
    extra = f", with {plural(surrounding, 'infrastructure event')} around them" if surrounding else ""
    return AgentResult(
        updates={"timeline": timeline},
        summary=f"Ordered {plural(len(events), 'event')} over {_duration(seconds)}{extra}.",
    )


def _duration(seconds: float) -> str:
    if seconds < 120:
        return f"{seconds:.1f} seconds"
    if seconds < 7200:
        return f"{seconds / 60:.0f} minutes"
    return f"{seconds / 3600:.0f} hours"
