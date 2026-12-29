"""Evidence Investigator: looks beyond the payment's own events before anyone explains it.

A fixed plan always runs, so every investigation has the same minimum evidence. When Gemini is
configured it may then ask for more lookups, within a budget. It can only add evidence, never remove it.
"""

import logging

from backend.agents.base import AgentResult, evidence_for_model
from backend.agents.tools import Toolbox
from backend.domain import AttemptOutcome, IncidentKind, PaymentEvent, ReasoningSource
from backend.domain import EventType as E
from backend.services.llm import LLMError
from backend.services.telemetry import LLM_CALLS, TOOL_CALLS
from backend.text import plural
from backend.workflows.state import InvestigationContext, InvestigationState

logger = logging.getLogger(__name__)

MAX_MODEL_LOOKUPS = 4

_TASK = (
    "Decide whether more evidence is needed to explain this payment. Use the tools to look things up, for example a "
    "late answer from the processor, or whether other payments failed on the same resource. Do not repeat a lookup "
    "that is already in `lookups`. When you have enough, reply with one sentence saying what is still unknown."
)

_TROUBLE = (E.PROCESSOR_UNREACHABLE, E.DB_CONNECTION_ERROR, E.LEDGER_POST_FAILED, E.PROCESSOR_REQUEST_SENT)


async def investigate_evidence(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    if context.source is None:
        return AgentResult({"found_events": []}, "No wider log is available, so only this payment's events were used.")

    known = [*state["transaction"].events, *state["infrastructure_events"]]
    toolbox = Toolbox(
        context.source, context.policy, around=state["snapshot"].first_event_at, known=known, model_budget=MAX_MODEL_LOOKUPS
    )
    for name, arguments in plan(state):
        await toolbox.call(name, arguments)

    source, note = ReasoningSource.RULES, ""
    if context.reasoner:
        try:
            await context.reasoner.use_tools(
                _TASK,
                {
                    "status": state["status"],
                    "lookups": [call.model_dump(include={"tool", "arguments", "finding"}) for call in toolbox.calls],
                    "events": evidence_for_model(known),
                },
                list(toolbox.tools.values()),
                toolbox.call_for_model,
                max_calls=MAX_MODEL_LOOKUPS,
            )
            LLM_CALLS.labels("evidence_investigation", "used").inc()
            source = ReasoningSource.GEMINI
        except LLMError as error:
            LLM_CALLS.labels("evidence_investigation", "failed").inc()
            logger.warning("Evidence plan for %s was not extended: %s", state["case_id"], error)
            note = f" Gemini asked for nothing more: {error}."

    for call in toolbox.calls:
        TOOL_CALLS.labels(call.tool, call.requested_by).inc()
    # Other payments' events are context to read, not evidence about this one.
    related = _related(list(toolbox.found.values()), known)
    summary = f"Made {plural(len(toolbox.calls), 'lookup')}. {_headline(toolbox)}{note}"
    return AgentResult(
        {"found_events": related}, summary, [event.event_id for event in related], source, tool_calls=toolbox.calls
    )


def plan(state: InvestigationState) -> list[tuple[str, dict]]:
    """The lookups every investigation makes, chosen from what the payment's own events show."""
    snapshot, incident = state["snapshot"], state.get("incident")
    lookups: list[tuple[str, dict]] = []

    # Has any system answered late, under an identifier we already know?
    unanswered = any(attempt.outcome is AttemptOutcome.NO_ACK for attempt in snapshot.attempts)
    references = snapshot.accepted_refs[:2] or (snapshot.idempotency_keys[:1] if unanswered else [])
    lookups += [("trace_identifier", {"value": value}) for value in references if not value.startswith("unreferenced:")]

    # Is this payment alone, or did others fail in the same place?
    resources = dict.fromkeys(e.resource for kind in _TROUBLE for e in state["transaction"].events if e.event_type is kind and e.resource)
    lookups += [("check_resource", {"resource": resource}) for resource in list(resources)[:2]]

    if state["transaction"].batch_id and incident and incident.kind is IncidentKind.BATCH_WORKER_CRASH:
        lookups.append(("check_batch", {"batch_id": state["transaction"].batch_id}))
    lookups += [("read_payment", {"payment_id": other}) for other in state["suspected_duplicate_ids"][:2]]
    return lookups or [("read_policy", {})]


def _related(found: list[PaymentEvent], known: list[PaymentEvent]) -> list[PaymentEvent]:
    """Events that share an identifier with this payment, or that describe the infrastructure it used."""
    keys = {value for e in known for value in (e.transaction_id, e.idempotency_key, e.processor_ref) if value}
    resources = {event.resource for event in known if event.resource}
    return [
        event
        for event in found
        if {event.transaction_id, event.idempotency_key, event.processor_ref} & keys
        or (event.resource in resources and event.transaction_id is None and event.trace_id is None)
    ]


def _headline(toolbox: Toolbox) -> str:
    """The lookup that says most about whether this failure is shared."""
    ranked = sorted(toolbox.calls, key=lambda call: call.tool != "check_resource")
    return ranked[0].finding if ranked else "Nothing further was found."
