"""The lookups an agent may make. Every one is read-only.

Tools see the data through `EvidenceSource`, which has no method that writes. An agent therefore cannot
change anything, whatever a model or a log message asks for.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.agents.base import evidence_for_model
from backend.correlation.engine import INFRASTRUCTURE_EVENTS, chronological
from backend.domain import Case, Incident, PaymentEvent, ReasoningSource, ToolCall
from backend.domain import EventType as E
from backend.safety.policy import RecoveryPolicy
from backend.text import plural

#: How far either side of a payment counts as "at the same time".
NEARBY = timedelta(minutes=10)
_EVENTS_SHOWN_TO_MODEL = 20


class EvidenceSource(Protocol):
    async def get_case(self, case_id: str) -> Case | None: ...
    async def events_by_id(self, event_ids: list[str]) -> list[PaymentEvent]: ...
    async def events_with_identifier(self, value: str) -> list[PaymentEvent]: ...
    async def resource_events(self, start: datetime, end: datetime) -> list[PaymentEvent]: ...
    async def batch_log(self, batch_id: str) -> list[PaymentEvent]: ...
    async def get_incident(self, incident_id: str) -> Incident | None: ...
    async def infrastructure_events(self, start: datetime, end: datetime) -> list[PaymentEvent]: ...


class MemorySource:
    """Serves evidence from a list of events. Used by evaluations, simulations and tests."""

    def __init__(self, events: list[PaymentEvent], cases: list[Case], incidents: list[Incident]) -> None:
        self._events = {event.event_id: event for event in events}
        self._cases = {case.case_id: case for case in cases}
        self._incidents = {incident.incident_id: incident for incident in incidents}
        self._infrastructure = chronological(e for e in events if e.event_type in INFRASTRUCTURE_EVENTS)
        self._by_identifier: dict[str, list[PaymentEvent]] = {}
        for event in events:
            for value in identifiers(event):
                self._by_identifier.setdefault(value, []).append(event)
        self._with_resource = [event for event in events if event.resource]

    async def get_case(self, case_id: str) -> Case | None:
        return self._cases.get(case_id)

    async def events_by_id(self, event_ids: list[str]) -> list[PaymentEvent]:
        return chronological(self._events[i] for i in event_ids if i in self._events)

    async def events_with_identifier(self, value: str) -> list[PaymentEvent]:
        return chronological(self._by_identifier.get(value, []))

    async def resource_events(self, start: datetime, end: datetime) -> list[PaymentEvent]:
        return [event for event in self._with_resource if start <= event.timestamp <= end]

    async def batch_log(self, batch_id: str) -> list[PaymentEvent]:
        return chronological(e for e in self._by_identifier.get(batch_id, []) if e.event_type in INFRASTRUCTURE_EVENTS)

    async def get_incident(self, incident_id: str) -> Incident | None:
        return self._incidents.get(incident_id)

    async def infrastructure_events(self, start: datetime, end: datetime) -> list[PaymentEvent]:
        return [event for event in self._infrastructure if start <= event.timestamp <= end]


def identifiers(event: PaymentEvent) -> set[str]:
    values = (event.transaction_id, event.trace_id, event.idempotency_key, event.processor_ref, event.batch_id)
    return {value for value in values if value}


@dataclass(frozen=True)
class Finding:
    text: str
    events: list[PaymentEvent] = field(default_factory=list)


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IdentifierArguments(_Arguments):
    value: str = Field(max_length=128, description="A transaction ID, trace ID, idempotency key or processor reference")


class ResourceArguments(_Arguments):
    resource: str = Field(max_length=64, description="A gateway, database or batch worker name from an event's `resource`")


class BatchArguments(_Arguments):
    batch_id: str = Field(max_length=64)


class PaymentArguments(_Arguments):
    payment_id: str = Field(max_length=64)


class NoArguments(_Arguments):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    run: Callable[..., Awaitable[Finding]]


class Toolbox:
    """The tools for one investigation. It remembers every event they returned, which is all an agent may cite."""

    def __init__(
        self,
        source: EvidenceSource,
        policy: RecoveryPolicy,
        *,
        around: datetime,
        known: list[PaymentEvent],
        model_budget: int = 0,
    ) -> None:
        self._source, self._policy, self._around = source, policy, around
        self._model_budget = model_budget
        self._known = {event.event_id for event in known}
        self.found: dict[str, PaymentEvent] = {}
        self.calls: list[ToolCall] = []
        self.tools = {
            tool.name: tool
            for tool in (
                Tool("trace_identifier", "Find every event in the whole log that carries one identifier, including events not yet linked to this payment.", IdentifierArguments, self._trace_identifier),
                Tool("check_resource", "Compare how many operations failed on one resource with the others, around the time of this payment.", ResourceArguments, self._check_resource),
                Tool("check_batch", "Read the batch's own log: when it started, whether a worker crashed, how it finished.", BatchArguments, self._check_batch),
                Tool("read_payment", "Read the state and safety verdict of another payment.", PaymentArguments, self._read_payment),
                Tool("read_policy", "Read the recovery policy that the safety engine enforces.", NoArguments, self._read_policy),
            )
        }

    async def call(self, name: str, arguments: dict, *, requested_by: ReasoningSource = ReasoningSource.RULES) -> Finding:
        tool = self.tools.get(name)
        if tool is None:
            return Finding(f"There is no tool called {name}.")
        try:
            parsed = tool.arguments.model_validate(arguments)
        except ValidationError as error:
            return Finding(f"Those arguments are not valid: {error.errors(include_url=False)[0]['msg']}.")
        values = parsed.model_dump()
        if any(call.tool == name and call.arguments == values for call in self.calls):
            return Finding("Already looked up. The answer has not changed.")
        finding = await tool.run(**values)
        self.found.update({e.event_id: e for e in finding.events if e.event_id not in self._known})
        self.calls.append(
            ToolCall(
                tool=name, arguments=values, finding=finding.text, requested_by=requested_by,
                evidence_event_ids=[e.event_id for e in finding.events][:_EVENTS_SHOWN_TO_MODEL],
            )
        )
        return finding

    async def call_for_model(self, name: str, arguments: dict) -> dict:
        """The budget is kept here as well as in the client, so no model can talk its way past it."""
        if self._model_budget <= 0:
            return {"error": "No lookups left."}
        self._model_budget -= 1
        finding = await self.call(name, arguments, requested_by=ReasoningSource.GEMINI)
        return {"finding": finding.text, "events": evidence_for_model(finding.events[:_EVENTS_SHOWN_TO_MODEL])}

    # --- The tools ---------------------------------------------------------------------------

    async def _trace_identifier(self, value: str) -> Finding:
        events = await self._source.events_with_identifier(value)
        if not events:
            return Finding(f"Nothing in the log carries {value}.")
        services = len({event.service for event in events})
        new = sum(event.event_id not in self._known for event in events)
        tail = f"{plural(new, 'event')} not linked to this payment yet" if new else "all already part of this payment"
        return Finding(f"{plural(len(events), 'event')} from {plural(services, 'service')} carry {value}, {tail}.", events)

    async def _check_resource(self, resource: str) -> Finding:
        nearby = await self._source.resource_events(self._around - NEARBY, self._around + NEARBY)
        own = [event for event in nearby if event.resource == resource]
        if not own:
            return Finding(f"{resource} logged nothing within 10 minutes of this payment.")
        failed, total = _failures(own)
        alerts = [event for event in own if event.event_type in INFRASTRUCTURE_EVENTS]
        noun = "ledger writes" if any(e.event_type in _LEDGER_WRITES for e in own) else "requests"
        text = f"{failed} of {total} {noun} on {resource} failed within 10 minutes of this payment"
        others = [e for e in nearby if e.resource != resource and (e.event_type in _LEDGER_WRITES) == (noun == "ledger writes")]
        if others and total:
            other_failed, other_total = _failures(others)
            text += f", against {other_failed} of {other_total} elsewhere" if other_total else ""
        text += f". It raised {plural(len(alerts), 'alert')}." if alerts else ". It raised no alert."
        return Finding(text, alerts or [e for e in own if e.event_type in _FAILED][:3])

    async def _check_batch(self, batch_id: str) -> Finding:
        events = await self._source.batch_log(batch_id)
        if not events:
            return Finding(f"{batch_id} has no batch log.")
        crashed = any(event.event_type is E.BATCH_WORKER_CRASHED for event in events)
        finish = next((e.message for e in events if e.event_type is E.BATCH_FINISHED), "it has not finished")
        return Finding(f"{batch_id}: {'a worker crashed' if crashed else 'no worker crashed'}, {finish}.", events)

    async def _read_payment(self, payment_id: str) -> Finding:
        case = await self._source.get_case(payment_id)
        if case is None:
            return Finding(f"There is no payment {payment_id}.")
        snapshot = case.snapshot
        actions = " and ".join(action.replace("_", " ").lower() for action in case.verdict.actions)
        return Finding(
            f"{payment_id} is {case.status.replace('_', ' ').lower()}: processor {_words(snapshot.processor_state)}, "
            f"ledger {_words(snapshot.ledger_state)}, settlement {_words(snapshot.settlement_state)}. Verdict: {actions}.",
            await self._source.events_by_id(case.event_ids),
        )

    async def _read_policy(self) -> Finding:
        policy = self._policy
        return Finding(
            f"Policy {policy.version}: at most {policy.max_attempts} attempts, and only for "
            f"{', '.join(sorted(policy.retryable_reason_codes))}."
        )


_LEDGER_WRITES = frozenset({E.LEDGER_POSTED, E.LEDGER_POST_FAILED, E.DB_CONNECTION_ERROR, E.DB_POOL_EXHAUSTED, E.DB_POOL_RECOVERED})
_WORKED = frozenset({E.PROCESSOR_ACCEPTED, E.PROCESSOR_REJECTED, E.LEDGER_POSTED})
_FAILED = frozenset({E.PROCESSOR_UNREACHABLE, E.DB_CONNECTION_ERROR, E.BATCH_ITEM_FAILED})


def _failures(events: list[PaymentEvent]) -> tuple[int, int]:
    failed = sum(event.event_type in _FAILED for event in events)
    return failed, failed + sum(event.event_type in _WORKED for event in events)


def _words(state: str) -> str:
    return state.replace("_", " ").lower()
